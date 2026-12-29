"""Offline checks of C's v1.0 API and its A/B/D boundaries."""

from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

from rescue_agent import contracts, model_adapter, planner, prompts
from rescue_agent.contracts import Plan, ToolResult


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
    return ToolResult(step["step_id"], step["tool_id"], False, None, code,
                      f"test {code}", 1, retryable)


def _search_result():
    return ToolResult("s1", "rescue.search", True, {"area_id": "area_a",
                      "candidate_target_id": "target_001", "confidence": 0.9}, None, None, 1, False)


class PlannerV1Tests(TestCase):
    def setUp(self):
        stub = patch.object(model_adapter, "request_json")
        self.request_json = stub.start()
        self.addCleanup(stub.stop)

    def _reject_response(self, response):
        self.request_json.return_value = response
        with self.assertRaises(contracts.PlanningError) as caught:
            planner.create_plan(objective=OBJECTIVE, tool_meta=TOOLS)
        self.assertIsInstance(caught.exception.__cause__, contracts.PlanValidationError)

    def test_create_calls_b_with_two_named_prompts_and_initializes_status(self):
        response = _plan()
        response.update(objective="changed", plan_version="v9", status="done", replan_reason="stale")
        response["steps"][0]["status"] = "done"
        del response["steps"][1]["status"]
        self.request_json.return_value = response

        plan = planner.create_plan(objective=OBJECTIVE, tool_meta=TOOLS)

        self.assertIsInstance(plan, Plan)
        self.assertEqual(plan.to_dict(), _plan())
        self.assertEqual(response["steps"][0]["status"], "done")
        self.request_json.assert_called_once()
        arguments = self.request_json.call_args.kwargs
        self.assertEqual(set(arguments), {"system_prompt", "user_prompt"})
        self.assertEqual(arguments["user_prompt"], prompts.build_user_prompt(OBJECTIVE))
        self.assertIn(prompts.build_system_prompt(TOOLS), arguments["system_prompt"])
        self.assertIn('"$ref"', arguments["system_prompt"])

    def test_propagates_b_output_failure_without_an_extra_model_call(self):
        failure = contracts.ModelOutputError("format retries exhausted")
        self.request_json.side_effect = failure
        with self.assertRaises(contracts.ModelOutputError) as caught:
            planner.create_plan(objective=OBJECTIVE, tool_meta=TOOLS)
        self.assertIs(caught.exception, failure)
        self.request_json.assert_called_once()

    def test_requires_the_versioned_tool_snapshot(self):
        with self.assertRaisesRegex(contracts.PlanningError, "versioned tool snapshot"):
            planner.create_plan(objective=OBJECTIVE, tool_meta=TOOLS["tools"])
        self.request_json.assert_not_called()

    def test_rejects_unknown_tools_and_cycles(self):
        plan = _plan()
        plan["steps"][0]["tool_id"] = "rescue.unknown"
        with self.assertRaisesRegex(contracts.PlanValidationError, "未知工具"):
            planner.validate_plan_semantics(plan=Plan.from_dict(plan), tool_meta=TOOLS)
        plan = _plan()
        plan["steps"][0]["depends_on"] = ["s2"]
        with self.assertRaisesRegex(contracts.PlanValidationError, "循环依赖"):
            planner.validate_plan_semantics(plan=Plan.from_dict(plan), tool_meta=TOOLS)

    def test_validates_argument_schema_and_required_condition(self):
        for args in ({}, {"area_id": "   "}, {"area_id": 3}, {"area_id": "area_a", "extra": 1}):
            with self.subTest(args=args):
                plan = _plan()
                plan["steps"][0]["args"] = args
                with self.assertRaises(contracts.PlanValidationError):
                    planner.validate_plan_semantics(plan=Plan.from_dict(plan), tool_meta=TOOLS)
        plan = _plan()
        del plan["steps"][0]["condition"]
        self._reject_response(plan)

    def test_rejects_unsupported_condition_and_legacy_interpolation(self):
        plan = _plan()
        plan["steps"][1]["condition"]["op"] = "eq"
        self._reject_response(plan)
        plan = _plan()
        plan["steps"][1]["args"]["target_id"] = "{{s1.result.candidate_target_id}}"
        with self.assertRaisesRegex(contracts.PlanValidationError, "standalone"):
            planner.validate_plan_semantics(plan=Plan.from_dict(plan), tool_meta=TOOLS)

    def test_validates_reference_path_dependency_type_and_nullable_guard(self):
        self.assertIsNone(planner.validate_plan_semantics(plan=Plan.from_dict(_plan()), tool_meta=TOOLS))
        for reference, expected in (
            ("s1.result.missing", "Unknown result field"),
            ("s3.result.candidate_target_id", "不存在"),
            ("s1.result.confidence", "result type"),
        ):
            with self.subTest(reference=reference):
                plan = _plan()
                plan["steps"][1]["args"]["target_id"] = {"$ref": reference}
                with self.assertRaisesRegex(contracts.PlanValidationError, expected):
                    planner.validate_plan_semantics(plan=Plan.from_dict(plan), tool_meta=TOOLS)
        plan = _plan()
        plan["steps"][1]["condition"] = None
        with self.assertRaisesRegex(contracts.PlanValidationError, "result type"):
            planner.validate_plan_semantics(plan=Plan.from_dict(plan), tool_meta=TOOLS)

    def test_rejects_invalid_retry_values(self):
        for policy in ({"max_retry": True, "timeout_s": 10},
                       {"max_retry": 1, "timeout_s": float("inf")},
                       {"max_retry": 1, "timeout_s": True}):
            with self.subTest(policy=policy):
                plan = _plan()
                plan["steps"][0]["retry_policy"] = policy
                self._reject_response(plan)

    def test_replan_preserves_completed_step_and_leaves_version_and_state_to_a(self):
        current = _plan()
        current.update(plan_version="v3", status="running")
        current["steps"][0]["status"] = "done"
        current["steps"][1]["status"] = "failed"
        proposed = _plan()
        proposed.update(plan_version="v4", status="pending", replan_reason="修复目标编号")
        proposed["steps"][0]["args"] = {"area_id": "other_area"}
        current["steps"][1]["args"] = {"target_id": "bad-id"}
        self.request_json.return_value = proposed
        failed = _failed_result(current["steps"][1], "bad_args")
        step_results = {"s1": _search_result(), "s2": failed}
        before = deepcopy((current, step_results))

        result = planner.replan(plan=Plan.from_dict(current), step_results=step_results,
                                failed_result=failed, tool_meta=TOOLS)

        self.assertEqual((current, step_results), before)
        self.assertIsInstance(result, Plan)
        result = result.to_dict()
        self.assertEqual(result["steps"][0], current["steps"][0])
        self.assertEqual(result["steps"][1]["args"], {"target_id": REF})
        self.assertEqual(result["steps"][1]["status"], "failed")
        self.assertEqual((result["plan_version"], result["status"]), ("v3", "running"))
        self.assertEqual(result["replan_reason"], "修复目标编号")
        payload = json.loads(self.request_json.call_args.kwargs["user_prompt"])
        self.assertEqual(payload["failed_result"], failed.to_dict())
        self.assertIn("bad_args", str(payload["failed_result"]))

    def test_replan_rejects_removal_of_existing_id(self):
        current = _plan()
        proposed = _plan()
        proposed["steps"].pop()
        proposed["replan_reason"] = "missing existing step"
        self.request_json.return_value = proposed
        failed = _failed_result(current["steps"][1], "timeout")
        with self.assertRaisesRegex(contracts.PlanValidationError, "existing step IDs"):
            planner.replan(plan=Plan.from_dict(current), step_results={}, failed_result=failed, tool_meta=TOOLS)

    def test_bad_args_replan_rejects_an_unchanged_candidate(self):
        current = _plan()
        proposed = deepcopy(current)
        proposed["steps"].reverse()
        proposed["replan_reason"] = "只交换列表顺序"
        self.request_json.return_value = proposed
        failed = _failed_result(current["steps"][1], "bad_args")
        with self.assertRaisesRegex(contracts.PlanValidationError, "must change"):
            planner.replan(plan=Plan.from_dict(current), step_results={}, failed_result=failed, tool_meta=TOOLS)

    def test_bad_args_replan_rejects_changes_that_leave_literal_arguments_unchanged(self):
        current = _plan()
        current["steps"][0]["status"] = "failed"
        proposed = deepcopy(current)
        proposed["steps"][1]["retry_policy"]["max_retry"] = 2
        proposed["replan_reason"] = "只改复核步骤"
        self.request_json.return_value = proposed
        failure = _failed_result(current["steps"][0], "bad_args")

        with self.assertRaisesRegex(contracts.PlanValidationError, "change the failed arguments"):
            planner.replan(plan=Plan.from_dict(current), step_results={"s1": failure},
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

        candidate = planner.replan(plan=Plan.from_dict(current), step_results={"s1": failure},
                                   failed_result=failure, tool_meta=tools)
        candidate = candidate.to_dict()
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

        candidate = planner.replan(plan=Plan.from_dict(current), step_results={"s1": failure},
                                   failed_result=failure, tool_meta=TOOLS)
        candidate = candidate.to_dict()
        self.assertEqual(candidate["steps"][0]["tool_id"], "rescue.search")
        self.assertEqual(candidate["steps"][0]["step_id"], "s1")
        self.assertEqual(candidate["steps"][1]["args"]["target_id"], REF)

    def test_bad_args_rejects_the_same_bound_value_written_as_a_literal(self):
        current = _plan()
        current["steps"][0]["status"] = "done"
        current["steps"][1]["status"] = "failed"
        response = deepcopy(current)
        response["steps"][1]["args"]["target_id"] = "target_001"
        response["replan_reason"] = "只把引用换成已经返回过的同一编号"
        self.request_json.return_value = response
        failed = _failed_result(current["steps"][1], "bad_args")
        with self.assertRaisesRegex(contracts.PlanValidationError, "change the failed arguments"):
            planner.replan(plan=Plan.from_dict(current), failed_result=failed, tool_meta=TOOLS,
                           step_results={"s1": _search_result(), "s2": failed})

    def test_bad_args_does_not_accept_an_unrelated_edit_with_a_pending_source(self):
        current = _plan()
        proposed = deepcopy(current)
        proposed["steps"][1]["retry_policy"]["timeout_s"] = 20
        proposed["replan_reason"] = "只改变超时时间"
        self.request_json.return_value = proposed
        failed = _failed_result(current["steps"][1], "bad_args")
        with self.assertRaises(contracts.PlanValidationError):
            planner.replan(plan=Plan.from_dict(current), step_results={"s2": failed},
                           failed_result=failed, tool_meta=TOOLS)

    def test_replan_rejects_conflicting_or_mislabeled_history_before_contacting_b(self):
        current = _plan()
        failed = _failed_result(current["steps"][0], "timeout")
        wrong_tool = deepcopy(failed)
        wrong_tool.tool_id = "rescue.verify_target"
        for history in ({"s1": _search_result()}, {"s2": failed}, {"s1": wrong_tool}):
            with self.subTest(history=history), self.assertRaises(contracts.PlanningError):
                planner.replan(plan=Plan.from_dict(current), step_results=history,
                               failed_result=failed, tool_meta=TOOLS)
        self.request_json.assert_not_called()

    def test_rejects_empty_steps_extras_and_duplicate_ids(self):
        for steps in ([], [_plan()["steps"][0]] * 2):
            self._reject_response(dict(_plan(), steps=steps))
        self._reject_response(dict(_plan(), extra=True))

    def test_model_adapter_error_uses_shared_type_without_raw_body(self):
        self.request_json.side_effect = model_adapter.ModelOutputError("private-model-text")
        with self.assertRaises(contracts.ModelOutputError) as caught:
            planner.create_plan(objective=OBJECTIVE, tool_meta=TOOLS)
        self.assertNotIn("private-model-text", str(caught.exception))
        self.request_json.assert_called_once()

    def test_shared_validator_checks_minimum_and_original_inputs_are_unchanged(self):
        tools = deepcopy(TOOLS)
        schema = tools["tools"][0]["input_schema"]["properties"]
        schema["count"] = {"type": "integer", "minimum": 1}
        response = _plan()
        response["steps"][0]["args"]["count"] = 0
        before = deepcopy((tools, response))
        self.request_json.return_value = response
        with self.assertRaises(contracts.PlanningError):
            planner.create_plan(objective=OBJECTIVE, tool_meta=tools)
        self.assertEqual((tools, response), before)

    def test_replan_preserves_a_dependent_skip_until_a_accepts_the_candidate(self):
        current = _plan()
        current["steps"][0]["status"] = "failed"
        current["steps"][1]["status"] = "skipped"
        proposed = _plan()
        proposed["steps"][0]["args"]["area_id"] = "area_a_normalized"
        proposed["replan_reason"] = "修复上游区域编号"
        self.request_json.return_value = proposed
        failure = _failed_result(current["steps"][0], "bad_args")

        candidate = planner.replan(plan=Plan.from_dict(current), step_results={"s1": failure},
                                   failed_result=failure, tool_meta=TOOLS)
        candidate = candidate.to_dict()
        self.assertEqual(candidate["steps"][1]["status"], "skipped")
        self.assertEqual(candidate["steps"][1]["depends_on"], ["s1"])
        self.assertEqual(candidate["steps"][0]["args"], {"area_id": "area_a_normalized"})

    def test_replan_with_no_tools_fails_before_contacting_b(self):
        current = _plan()
        failure = _failed_result(current["steps"][0], "not_found")
        with self.assertRaisesRegex(contracts.PlanningError, "No tools"):
            planner.replan(plan=Plan.from_dict(current), step_results={"s1": failure},
                           failed_result=failure, tool_meta={"schema_version": "1.0", "tools": []})
        self.request_json.assert_not_called()

    def test_create_rejects_invented_tool_for_an_unsupported_objective(self):
        proposed = _plan()
        proposed["steps"][0]["tool_id"] = "travel.book_flight"
        self.request_json.return_value = proposed

        with self.assertRaises(contracts.PlanningError):
            planner.create_plan(objective="帮我订一张去西安的机票", tool_meta=TOOLS)

        self.request_json.assert_called_once()

    def test_rejects_undeclared_retry_policy_fields(self):
        plan = _plan()
        plan["steps"][0]["retry_policy"]["backoff_seconds"] = 2
        self._reject_response(plan)

    def test_rejects_a_dependency_on_an_absent_step(self):
        plan = _plan()
        plan["steps"][1]["depends_on"].append("s99")
        with self.assertRaisesRegex(contracts.PlanValidationError, "不存在的步骤"):
            planner.validate_plan_semantics(plan=Plan.from_dict(plan), tool_meta=TOOLS)

    def test_rejects_references_to_array_indexes(self):
        tools = deepcopy(TOOLS)
        tools["tools"][0]["result_schema"]["properties"]["candidates"] = {
            "type": "array", "items": {"type": "string"},
        }
        for path in ("s1.result.candidates.0", "s1.result.candidates[0]"):
            with self.subTest(path=path):
                plan = _plan()
                plan["steps"][1]["args"]["target_id"] = {"$ref": path}
                with self.assertRaises(contracts.PlanValidationError):
                    planner.validate_plan_semantics(plan=Plan.from_dict(plan), tool_meta=tools)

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
        results = {"s1": _search_result(), "s2": failure}

        with self.assertRaisesRegex(contracts.PlanValidationError, "change the failed arguments"):
            planner.replan(plan=Plan.from_dict(current), step_results=results,
                           failed_result=failure, tool_meta=TOOLS)

    def test_replan_can_repair_an_unfinished_source_of_the_same_reference(self):
        current = _plan()
        current["steps"][1]["status"] = "failed"
        proposed = deepcopy(current)
        proposed["steps"][0]["args"]["area_id"] = "area_a_normalized"
        proposed["replan_reason"] = "修复还没有成功执行的上游步骤"
        self.request_json.return_value = proposed
        failure = _failed_result(current["steps"][1], "bad_args")

        candidate = planner.replan(plan=Plan.from_dict(current), step_results={"s2": failure},
                                   failed_result=failure, tool_meta=TOOLS)
        candidate = candidate.to_dict()
        self.assertEqual(candidate["steps"][0]["args"], {"area_id": "area_a_normalized"})
        self.assertEqual(candidate["steps"][1]["args"]["target_id"], REF)

    def test_guard_path_must_not_be_copied_as_text(self):
        for value in (REF["$ref"], json.dumps(REF)):
            with self.subTest(value=value):
                plan = _plan()
                plan["steps"][1]["args"]["target_id"] = value
                self._reject_response(plan)

    def test_replan_rejects_replay_under_a_new_id(self):
        current = _plan()
        current["steps"][0]["status"] = "done"
        current["steps"][1].update(status="failed", args={"target_id": "bad-id"})
        failure = _failed_result(current["steps"][1], "bad_args")
        for index, reason in ((0, "repeat completed"), (1, "failed arguments")):
            with self.subTest(index=index):
                response = _plan()
                response["replan_reason"] = "另增一步重复调用"
                response["steps"].append(dict(current["steps"][index], step_id="s3"))
                self.request_json.return_value = response
                with self.assertRaisesRegex(contracts.PlanValidationError, reason):
                    planner.replan(plan=Plan.from_dict(current), failed_result=failure,
                                   step_results={"s1": _search_result(), "s2": failure},
                                   tool_meta=TOOLS)
