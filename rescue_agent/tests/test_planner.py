"""Offline checks of C's v1.0 API and its A/B/D boundaries."""

from copy import deepcopy
import importlib
import json
import sys
from types import ModuleType
from unittest import TestCase
from unittest.mock import Mock, patch


OBJECTIVE = "搜索 A 区域，发现疑似目标后进行复核"
REF = {"$ref": "s1.result.candidate_target_id"}


def _schema(properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


def _tool(tool_id, inputs, results):
    return {"tool_id": tool_id, "mode": "simulated", "timeout_mode": "unsupported",
            "input_schema": _schema(inputs), "result_schema": _schema(results),
            "description": tool_id, "side_effects": []}


TOOLS = {"schema_version": "1.0", "tools": [
    _tool("rescue.search", {"area_id": {"type": "string", "minLength": 1}}, {
        "area_id": {"type": "string"}, "candidate_target_id": {"type": ["string", "null"]},
        "confidence": {"type": "number"},
    }),
    _tool("rescue.verify_target", {"target_id": {"type": "string", "minLength": 1}},
          {"confirmed": {"type": "boolean"}}),
    _tool("file.write", {"path": {"type": "string", "minLength": 1},
                         "content": {"type": "string"}}, {"bytes_written": {"type": "integer"}}),
]}


def _plan():
    return {
        "objective": OBJECTIVE,
        "plan_version": "v1",
        "status": "pending",
        "replan_reason": "",
        "steps": [
            {"step_id": "s1", "tool_id": "rescue.search", "args": {"area_id": "area_a"},
             "depends_on": [], "condition": None, "status": "pending",
             "retry_policy": {"max_retry": 1, "timeout_s": 10}},
            {"step_id": "s2", "tool_id": "rescue.verify_target", "args": {"target_id": deepcopy(REF)},
             "depends_on": ["s1"], "condition": {"op": "not_null", "value": deepcopy(REF)},
             "status": "pending", "retry_policy": {"max_retry": 1, "timeout_s": 10}},
        ],
    }


class PlannerV1Tests(TestCase):
    def setUp(self):
        self.request_json = Mock()
        adapter = ModuleType("rescue_agent.model_adapter")
        adapter.request_json = self.request_json
        substitutes = {"rescue_agent.model_adapter": adapter}
        if importlib.util.find_spec("rescue_agent.contracts") is None:
            contracts = ModuleType("rescue_agent.contracts")
            for name in ("PlanningError", "PlanValidationError", "ModelOutputError"):
                setattr(contracts, name, type(name, (Exception,), {}))
            substitutes["rescue_agent.contracts"] = contracts
        modules = patch.dict(sys.modules, substitutes)
        modules.start()
        self.addCleanup(modules.stop)
        self.planner = importlib.import_module("rescue_agent.planner")
        self.contracts = importlib.import_module("rescue_agent.contracts")

    def test_create_calls_b_with_two_named_prompts_and_initializes_status(self):
        response = _plan()
        response.update(objective="changed", plan_version="v9", status="done", replan_reason="stale")
        response["steps"][0]["status"] = "done"
        del response["steps"][1]["status"]
        self.request_json.return_value = response

        plan = self.planner.create_plan(objective=OBJECTIVE, tool_meta=TOOLS)

        self.assertEqual(plan, _plan())
        self.assertEqual(response["steps"][0]["status"], "done")
        self.request_json.assert_called_once()
        arguments = self.request_json.call_args.kwargs
        self.assertEqual(set(arguments), {"system_prompt", "user_prompt"})
        self.assertEqual(json.loads(arguments["user_prompt"]),
                         {"objective": OBJECTIVE, "tool_meta": TOOLS})
        self.assertIn('"$ref"', arguments["system_prompt"])

    def test_propagates_b_output_failure_without_an_extra_model_call(self):
        failure = self.contracts.ModelOutputError("format retries exhausted")
        self.request_json.side_effect = failure
        with self.assertRaises(self.contracts.ModelOutputError) as caught:
            self.planner.create_plan(objective=OBJECTIVE, tool_meta=TOOLS)
        self.assertIs(caught.exception, failure)
        self.request_json.assert_called_once()

    def test_requires_the_versioned_tool_snapshot(self):
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "versioned tool snapshot"):
            self.planner.create_plan(objective=OBJECTIVE, tool_meta=TOOLS["tools"])
        self.request_json.assert_not_called()

    def test_rejects_unknown_tools_and_cycles(self):
        plan = _plan()
        plan["steps"][0]["tool_id"] = "rescue.unknown"
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "unknown tool"):
            self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)
        plan = _plan()
        plan["steps"][0]["depends_on"] = ["s2"]
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "dependency cycle"):
            self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)

    def test_validates_argument_schema_and_required_condition(self):
        for args in ({}, {"area_id": "   "}, {"area_id": 3}, {"area_id": "area_a", "extra": 1}):
            with self.subTest(args=args):
                plan = _plan()
                plan["steps"][0]["args"] = args
                with self.assertRaises(self.contracts.PlanValidationError):
                    self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)
        plan = _plan()
        del plan["steps"][0]["condition"]
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "condition is required"):
            self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)

    def test_rejects_unsupported_condition_and_legacy_interpolation(self):
        plan = _plan()
        plan["steps"][1]["condition"]["op"] = "eq"
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "not_null"):
            self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)
        plan = _plan()
        plan["steps"][1]["args"]["target_id"] = "{{s1.result.candidate_target_id}}"
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "standalone"):
            self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)

    def test_validates_reference_path_dependency_type_and_nullable_guard(self):
        self.assertIsNone(self.planner.validate_plan_semantics(plan=_plan(), tool_meta=TOOLS))
        for reference, expected in (
            ("s1.result.missing", "unknown result field"),
            ("s3.result.candidate_target_id", "depends_on"),
            ("s1.result.confidence", "result type"),
        ):
            with self.subTest(reference=reference):
                plan = _plan()
                plan["steps"][1]["args"]["target_id"] = {"$ref": reference}
                with self.assertRaisesRegex(self.contracts.PlanValidationError, expected):
                    self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)
        plan = _plan()
        plan["steps"][1]["condition"] = None
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "result type"):
            self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)

    def test_rejects_invalid_retry_values(self):
        for policy in ({"max_retry": True, "timeout_s": 10},
                       {"max_retry": 1, "timeout_s": float("inf")},
                       {"max_retry": 1, "timeout_s": True}):
            with self.subTest(policy=policy):
                plan = _plan()
                plan["steps"][0]["retry_policy"] = policy
                with self.assertRaises(self.contracts.PlanValidationError):
                    self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)

    def test_replan_preserves_completed_step_and_leaves_version_and_state_to_a(self):
        current = _plan()
        current.update(plan_version="v3", status="running")
        current["steps"][0]["status"] = "done"
        current["steps"][1]["status"] = "failed"
        proposed = _plan()
        proposed.update(plan_version="v4", status="pending", replan_reason="修复目标编号")
        proposed["steps"][0]["args"] = {"area_id": "other_area"}
        proposed["steps"][1]["args"] = {"target_id": "target_001"}
        self.request_json.return_value = proposed
        failed = {"step_id": "s2", "ok": False, "error_type": "bad_args"}
        step_results = {"s1": {"ok": True, "result": {"candidate_target_id": "target_001"}},
                        "s2": failed}
        before = deepcopy((current, step_results))

        result = self.planner.replan(plan=current, step_results=step_results,
                                     failed_result=failed, tool_meta=TOOLS)

        self.assertEqual((current, step_results), before)
        self.assertEqual(result["steps"][0], current["steps"][0])
        self.assertEqual(result["steps"][1]["args"], {"target_id": "target_001"})
        self.assertEqual(result["steps"][1]["status"], "failed")
        self.assertEqual((result["plan_version"], result["status"]), ("v3", "running"))
        self.assertEqual(result["replan_reason"], "修复目标编号")
        payload = json.loads(self.request_json.call_args.kwargs["user_prompt"])
        self.assertEqual(payload["failed_result"], failed)
        self.assertIn("bad_args", str(payload["failed_result"]))

    def test_replan_rejects_removal_of_existing_id(self):
        current = _plan()
        proposed = _plan()
        proposed["steps"].pop()
        proposed["replan_reason"] = "missing existing step"
        self.request_json.return_value = proposed
        failed = {"step_id": "s2", "ok": False, "error_type": "timeout"}
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "existing step IDs"):
            self.planner.replan(plan=current, step_results={}, failed_result=failed, tool_meta=TOOLS)

    def test_bad_args_replan_rejects_an_unchanged_candidate(self):
        current = _plan()
        proposed = deepcopy(current)
        proposed["steps"].reverse()
        proposed["replan_reason"] = "只交换列表顺序"
        self.request_json.return_value = proposed
        failed = {"step_id": "s2", "ok": False, "error_type": "bad_args"}
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "must change"):
            self.planner.replan(plan=current, step_results={}, failed_result=failed, tool_meta=TOOLS)
