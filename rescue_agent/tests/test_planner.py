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


def _failed_result(step, code, *, retryable=False):
    return {"step_id": step["step_id"], "tool_id": step["tool_id"], "ok": False,
            "result": None, "error_type": code, "error_msg": f"test {code}",
            "elapsed_ms": 1, "retryable": retryable}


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

    def test_bad_args_replan_rejects_changes_that_leave_literal_arguments_unchanged(self):
        current = _plan()
        current["steps"][0]["status"] = "failed"
        proposed = deepcopy(current)
        proposed["steps"][1]["retry_policy"]["max_retry"] = 2
        proposed["replan_reason"] = "只改复核步骤"
        self.request_json.return_value = proposed
        failure = _failed_result(current["steps"][0], "bad_args")

        with self.assertRaisesRegex(self.contracts.PlanValidationError, "change the failed arguments"):
            self.planner.replan(plan=current, step_results={"s1": failure},
                                failed_result=failure, tool_meta=TOOLS)

    def test_timeout_replan_can_propose_a_new_policy_without_advancing_version(self):
        tools = deepcopy(TOOLS)
        tools["tools"][0]["timeout_mode"] = "enforced"
        current = _plan()
        current["steps"][0]["status"] = "failed"
        proposed = deepcopy(current)
        proposed["steps"][0]["retry_policy"]["timeout_s"] = 20
        proposed.update(plan_version="v2", replan_reason="调整搜索超时")
        self.request_json.return_value = proposed
        failure = _failed_result(current["steps"][0], "timeout", retryable=True)

        candidate = self.planner.replan(plan=current, step_results={"s1": failure},
                                        failed_result=failure, tool_meta=tools)

        self.assertEqual(candidate["steps"][0]["retry_policy"]["timeout_s"], 20)
        self.assertEqual(candidate["plan_version"], "v1")
        self.assertEqual(candidate["steps"][0]["status"], "failed")

    def test_not_found_replan_can_replace_the_tool_with_a_registered_one(self):
        current = _plan()
        current["steps"][0].update(tool_id="rescue.unknown", status="failed")
        proposed = _plan()
        proposed["replan_reason"] = "改用本次清单中的搜索工具"
        self.request_json.return_value = proposed
        failure = _failed_result(current["steps"][0], "not_found")

        candidate = self.planner.replan(plan=current, step_results={"s1": failure},
                                        failed_result=failure, tool_meta=TOOLS)

        self.assertEqual(candidate["steps"][0]["tool_id"], "rescue.search")
        self.assertEqual(candidate["steps"][0]["step_id"], "s1")
        self.assertEqual(candidate["steps"][1]["args"]["target_id"], REF)

    def test_replan_preserves_a_dependent_skip_until_a_accepts_the_candidate(self):
        current = _plan()
        current["steps"][0]["status"] = "failed"
        current["steps"][1]["status"] = "skipped"
        proposed = _plan()
        proposed["steps"][0]["args"]["area_id"] = "area_a_normalized"
        proposed["replan_reason"] = "修复上游区域编号"
        self.request_json.return_value = proposed
        failure = _failed_result(current["steps"][0], "bad_args")

        candidate = self.planner.replan(plan=current, step_results={"s1": failure},
                                        failed_result=failure, tool_meta=TOOLS)

        self.assertEqual(candidate["steps"][1]["status"], "skipped")
        self.assertEqual(candidate["steps"][1]["depends_on"], ["s1"])
        self.assertEqual(candidate["steps"][0]["args"], {"area_id": "area_a_normalized"})

    def test_replan_with_no_tools_fails_before_contacting_b(self):
        current = _plan()
        failure = _failed_result(current["steps"][0], "not_found")
        with self.assertRaisesRegex(self.contracts.PlanningError, "No tools"):
            self.planner.replan(plan=current, step_results={"s1": failure},
                                failed_result=failure, tool_meta={"schema_version": "1.0", "tools": []})
        self.request_json.assert_not_called()

    def test_create_rejects_invented_tool_for_an_unsupported_objective(self):
        proposed = _plan()
        proposed["steps"][0]["tool_id"] = "travel.book_flight"
        self.request_json.return_value = proposed

        with self.assertRaisesRegex(self.contracts.PlanValidationError, "unknown tool"):
            self.planner.create_plan(objective="帮我订一张去西安的机票", tool_meta=TOOLS)

        self.request_json.assert_called_once()

    def test_rejects_undeclared_retry_policy_fields(self):
        plan = _plan()
        plan["steps"][0]["retry_policy"]["backoff_seconds"] = 2
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "only max_retry and timeout_s"):
            self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)

    def test_rejects_a_dependency_on_an_absent_step(self):
        plan = _plan()
        plan["steps"][1]["depends_on"].append("s99")
        with self.assertRaisesRegex(self.contracts.PlanValidationError, "existing step IDs"):
            self.planner.validate_plan_semantics(plan=plan, tool_meta=TOOLS)

    def test_rejects_references_to_array_indexes(self):
        tools = deepcopy(TOOLS)
        tools["tools"][0]["result_schema"]["properties"]["candidates"] = {
            "type": "array", "items": {"type": "string"},
        }
        for path in ("s1.result.candidates.0", "s1.result.candidates[0]"):
            with self.subTest(path=path):
                plan = _plan()
                plan["steps"][1]["args"]["target_id"] = {"$ref": path}
                with self.assertRaisesRegex(self.contracts.PlanValidationError, "unknown result field"):
                    self.planner.validate_plan_semantics(plan=plan, tool_meta=tools)

    def test_bad_args_replan_rejects_reusing_the_same_reference_to_a_completed_step(self):
        current = _plan()
        current["steps"][0]["status"] = "done"
        current["steps"][1]["status"] = "failed"
        independent = deepcopy(current["steps"][0])
        independent.update(step_id="s3", status="pending")
        current["steps"].append(independent)
        proposed = deepcopy(current)
        proposed["steps"][2]["retry_policy"]["timeout_s"] = 20
        proposed["replan_reason"] = "只调整旁支超时"
        self.request_json.return_value = proposed
        failure = _failed_result(current["steps"][1], "bad_args")
        results = {"s1": {"ok": True, "result": {"candidate_target_id": "target_001"}},
                   "s2": failure}

        with self.assertRaisesRegex(self.contracts.PlanValidationError, "change the failed arguments"):
            self.planner.replan(plan=current, step_results=results,
                                failed_result=failure, tool_meta=TOOLS)

    def test_replan_can_repair_an_unfinished_source_of_the_same_reference(self):
        current = _plan()
        current["steps"][1]["status"] = "failed"
        proposed = deepcopy(current)
        proposed["steps"][0]["args"]["area_id"] = "area_a_normalized"
        proposed["replan_reason"] = "修复还没有成功执行的上游步骤"
        self.request_json.return_value = proposed
        failure = _failed_result(current["steps"][1], "bad_args")

        candidate = self.planner.replan(plan=current, step_results={"s2": failure},
                                        failed_result=failure, tool_meta=TOOLS)

        self.assertEqual(candidate["steps"][0]["args"], {"area_id": "area_a_normalized"})
        self.assertEqual(candidate["steps"][1]["args"]["target_id"], REF)
