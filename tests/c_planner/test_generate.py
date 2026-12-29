import json
from unittest import TestCase
from unittest.mock import Mock

from src.agent.planner.generate import generate_plan


OBJECTIVE = "计算 35 × 18 得到补给总数。"
TOOLS = [{"id": "calc.eval", "args_schema": {"properties": {"expr": {"type": "string"}}}}]


def _plan(tool_id="calc.eval", objective=OBJECTIVE, status="pending"):
    return {
        "plan_version": "v1",
        "objective": objective,
        "status": status,
        "steps": [{
            "step_id": "s1",
            "tool_id": tool_id,
            "args": {"expr": "35*18"},
            "depends_on": [],
            "retry_policy": {"max_retry": 0, "timeout_s": 3},
        }],
    }


class GeneratePlanTests(TestCase):
    def test_accepts_a_valid_first_plan_and_passes_the_prompt_to_the_adapter(self):
        expected = _plan()
        call_model = Mock(return_value=json.dumps(expected))

        self.assertEqual(generate_plan(OBJECTIVE, TOOLS, {"call_model": call_model}), (expected, None))
        call_model.assert_called_once()
        data = json.loads(call_model.call_args.args[0].partition("\n输入数据（JSON）\n")[2])
        self.assertEqual(data, {"objective": OBJECTIVE, "tools_meta": TOOLS})

    def test_requests_one_correction_with_the_validation_feedback(self):
        expected = _plan()
        call_model = Mock(side_effect=[json.dumps(_plan("calc.unknown")), json.dumps(expected)])

        self.assertEqual(generate_plan(OBJECTIVE, TOOLS, {"call_model": call_model}), (expected, None))
        self.assertEqual(call_model.call_count, 2)
        correction = call_model.call_args.args[0]
        self.assertIn("not_found", correction)
        self.assertIn("calc.unknown", correction)
        self.assertIn(OBJECTIVE, correction)

    def test_returns_violations_from_the_second_plan_and_stops(self):
        bad_args = _plan()
        bad_args["steps"][0]["args"] = {"expr": 630}
        call_model = Mock(side_effect=[json.dumps(_plan("calc.unknown")), json.dumps(bad_args)])

        plan, error = generate_plan(OBJECTIVE, TOOLS, {"call_model": call_model})

        self.assertIsNone(plan)
        self.assertEqual(error["code"], "plan_validation_error")
        self.assertEqual([issue["code"] for issue in error["violations"]], ["bad_args"])
        self.assertEqual(call_model.call_count, 2)

    def test_returns_parse_error_without_repeating_the_model_call(self):
        call_model = Mock(return_value='{"steps":')

        plan, error = generate_plan(OBJECTIVE, TOOLS, {"call_model": call_model})

        self.assertIsNone(plan)
        self.assertEqual(error["code"], "parse_error")
        call_model.assert_called_once()

    def test_rejects_an_altered_objective_or_a_plan_already_running(self):
        call_model = Mock(return_value=json.dumps(_plan(objective="清空库存。", status="running")))

        plan, error = generate_plan(OBJECTIVE, TOOLS, {"call_model": call_model})

        self.assertIsNone(plan)
        self.assertEqual(error["code"], "plan_validation_error")
        self.assertEqual(len(error["violations"]), 2)
        self.assertEqual(call_model.call_count, 2)

    def test_rejects_a_step_already_marked_done(self):
        premature = _plan()
        premature["steps"][0]["status"] = "done"
        call_model = Mock(return_value=json.dumps(premature))

        plan, error = generate_plan(OBJECTIVE, TOOLS, {"call_model": call_model})

        self.assertIsNone(plan)
        self.assertEqual(error["code"], "plan_validation_error")
        self.assertEqual(error["violations"][0]["step_id"], "s1")
        self.assertEqual(call_model.call_count, 2)

    def test_reports_a_model_adapter_failure_without_a_planner_retry(self):
        call_model = Mock(side_effect=RuntimeError("internal adapter details"))

        plan, error = generate_plan(OBJECTIVE, TOOLS, {"call_model": call_model})

        self.assertIsNone(plan)
        self.assertEqual(error["code"], "model_error")
        self.assertNotIn("internal adapter details", error["message"])
        call_model.assert_called_once()

    def test_rejects_invalid_tool_metadata_before_contacting_the_model(self):
        call_model = Mock()

        plan, error = generate_plan(OBJECTIVE, [{"tool_id": "calc.eval"}], {"call_model": call_model})

        self.assertIsNone(plan)
        self.assertEqual(error["code"], "schema_error")
        call_model.assert_not_called()
