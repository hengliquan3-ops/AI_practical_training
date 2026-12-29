"""A/B/C/D 离线联调。只替换模型 HTTP 请求，使用 D 注册的模拟救援工具。"""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rescue_agent import agent_loop, model_adapter
from rescue_agent.contracts import EventLog, ModelOutputError, PlanningError


def _reply(area):
    target = {"$ref": "s1.result.candidate_target_id"}
    return {
        "objective": f"搜索 {area}，如发现候选目标则复核",
        "plan_version": "v1", "status": "pending", "replan_reason": "",
        "steps": [
            {"step_id": "s1", "tool_id": "rescue.search", "args": {"area_id": area},
             "depends_on": [], "condition": None, "status": "pending",
             "retry_policy": {"max_retry": 1, "timeout_s": 10}},
            {"step_id": "s2", "tool_id": "rescue.verify_target", "args": {"target_id": target},
             "depends_on": ["s1"], "condition": {"op": "not_null", "value": target},
             "status": "pending", "retry_policy": {"max_retry": 1, "timeout_s": 10}},
        ],
    }


@unittest.skipUnless(hasattr(agent_loop, "run_agent"), "需要 A/D 集成分支的 run_agent")
class PlannerIntegrationTests(unittest.TestCase):
    def setUp(self):
        from rescue_agent import fault_config

        self.faults = fault_config
        self.faults.reset_fault_state()
        self.addCleanup(self.faults.reset_fault_state)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output_dir = directory.name
        settings = patch.dict(os.environ, DASHSCOPE_API_KEY="offline-key", MODEL_API_TIMEOUT_S="1")
        settings.start()
        self.addCleanup(settings.stop)
        transport = patch.object(model_adapter, "_post_chat")
        self.post = transport.start()
        self.addCleanup(transport.stop)

    def _events(self):
        paths = list(Path(self.output_dir).glob("*/events.jsonl"))
        self.assertEqual(len(paths), 1)
        text = paths[0].read_text(encoding="utf-8")
        self.assertNotIn("offline-key", text)
        self.assertNotIn("private-model-text", text)
        return [EventLog.from_json(line) for line in text.splitlines()]

    def _run(self, area, call_ids):
        reply = _reply(area)
        self.post.return_value = json.dumps(reply, ensure_ascii=False)
        result = agent_loop.run_agent(objective=reply["objective"], output_dir=self.output_dir)
        self.post.assert_called_once()
        self.assertEqual(result.objective, reply["objective"])
        events = self._events()
        self.assertEqual([e.event for e in events], ["plan"] + ["call", "result"] * len(call_ids) + ["final"])
        self.assertTrue(all(e.plan_version == "v1" for e in events))
        self.assertEqual([e.step_id for e in events if e.event == "call"], call_ids)
        self.assertEqual(events[-1].output["status"], result.status)
        return result, events

    def test_search_binds_target_and_verifies(self):
        result, events = self._run("area_a", ["s1", "s2"])
        self.assertEqual(result.status, "done")
        self.assertEqual(result.step_statuses, {"s1": "done", "s2": "done"})
        self.assertEqual(events[3].input, {"target_id": "target_001"})
        self.assertIs(events[4].output["result"]["confirmed"], True)

    def test_no_target_skips_verify_normally(self):
        result, events = self._run("area_c", ["s1"])
        self.assertIsNone(events[2].output["result"]["candidate_target_id"])
        self.assertEqual(result.status, "done")
        self.assertEqual(result.step_statuses, {"s1": "done", "s2": "skipped"})
        self.assertEqual(result.unfinished_steps, [])

    def test_one_timeout_retries_search_and_recovers(self):
        self.faults.configure_fault(step_id="s1", mode="once_timeout")
        result, events = self._run("area_a", ["s1", "s1", "s2"])
        self.assertEqual(self.faults.get_fault_count("s1"), 1)
        self.assertEqual(events[2].output["error_type"], "timeout")
        self.assertEqual(events[1].input, events[3].input)
        self.assertEqual(result.status, "done")
        self.assertEqual(result.step_statuses, {"s1": "done", "s2": "done"})

    def test_persistent_timeout_exhausts_retry_and_blocks_verify(self):
        self.faults.configure_fault(step_id="s1", mode="always_timeout")
        result, events = self._run("area_a", ["s1", "s1"])
        self.assertEqual(self.faults.get_fault_count("s1"), 2)
        self.assertEqual([e.output["error_type"] for e in events if e.event == "result"],
                         ["timeout", "timeout"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.step_statuses, {"s1": "failed", "s2": "skipped"})
        self.assertEqual(result.unfinished_steps, ["s1", "s2"])

    def _reject(self, raw_reply, error, attempts):
        self.post.return_value = raw_reply
        with self.assertRaises(error):
            agent_loop.run_agent(objective=_reply("area_a")["objective"], output_dir=self.output_dir)
        self.assertEqual(self.post.call_count, attempts)
        events = self._events()
        self.assertEqual([e.event for e in events], ["plan", "final"])
        self.assertTrue(all(e.plan_version is None and error.__name__ in e.decision for e in events))
        self.assertEqual(events[-1].output["status"], "failed")

    def test_malformed_reply_exhausts_b_format_retries(self):
        self._reject("private-model-text", ModelOutputError, 3)

    def test_unknown_tool_rejected_without_format_retry(self):
        reply = _reply("area_a")
        reply["steps"][0]["tool_id"] = "rescue.private-model-text"
        self._reject(json.dumps(reply), PlanningError, 1)

    def test_empty_plan_is_logged_without_a_tool_call(self):
        self._reject('{"steps":[]}', PlanningError, 1)

    def test_cyclic_plan_is_logged_without_a_tool_call(self):
        reply = _reply("area_a")
        reply["steps"][0]["depends_on"] = ["s2"]
        self._reject(json.dumps(reply), PlanningError, 1)

    def test_wrong_argument_type_is_logged_without_a_tool_call(self):
        reply = _reply("area_a")
        reply["steps"][0]["args"]["area_id"] = 3
        self._reject(json.dumps(reply), PlanningError, 1)

    def test_injected_bad_args_does_not_retry_the_same_tool_input(self):
        self.faults.configure_fault(step_id="s2", mode="bad_args")
        result, events = self._run("area_a", ["s1", "s2"])
        self.assertEqual(self.faults.get_fault_count("s2"), 1)
        self.assertEqual(events[4].output["error_type"], "bad_args")
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.unfinished_steps, ["s2"])
