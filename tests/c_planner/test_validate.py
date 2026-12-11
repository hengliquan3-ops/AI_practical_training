from copy import deepcopy
from unittest import TestCase

from src.agent.planner.validate import validate_plan


def _tool(tool_id, **parameters):
    return {
        "id": tool_id,
        "args_schema": {
            "type": "object",
            "properties": {key: {"type": value} for key, value in parameters.items()},
        },
    }


TOOLS = [
    _tool("weather.query", city="string", date="string"),
    _tool("file.write", path="string", content="string"),
    _tool("calc.eval", expr="string"),
]


def _step(step_id, tool_id, args, depends_on=None):
    return {
        "step_id": step_id,
        "tool_id": tool_id,
        "args": args,
        "depends_on": [] if depends_on is None else depends_on,
        "retry_policy": {"max_retry": 0, "timeout_s": 3},
    }


def _plan(*steps):
    return {
        "plan_version": "v1",
        "objective": "Review the fixed plan",
        "steps": list(steps),
        "status": "pending",
    }


def _calculation(step_id="s1", depends_on=None):
    return _step(step_id, "calc.eval", {"expr": "35*18"}, depends_on)


class ValidatePlanTests(TestCase):
    def test_accepts_fixed_plan_with_unordered_steps_and_parameter_reference(self):
        plan = _plan(
            _step("s2", "file.write", {
                "path": "reminder.txt", "content": "提醒：{{s1.result.advice}}"
            }, ["s1"]),
            _step("s1", "weather.query", {"city": "西安", "date": "tomorrow"}),
            _calculation("s3"),
        )
        expected = deepcopy(plan)

        self.assertEqual(validate_plan(plan, TOOLS), [])
        self.assertEqual(plan, expected)

    def test_rejects_plan_structure_errors(self):
        missing_objective = _plan(_calculation())
        del missing_objective["objective"]
        self.assertEqual(validate_plan(missing_objective, TOOLS)[0]["code"], "schema_error")

        for changes in (
            {"steps": []},
            {"steps": [_calculation(f"s{i}") for i in range(1, 10)]},
            {"plan_version": "version-one"},
            {"status": []},
            {"extra": True},
        ):
            with self.subTest(changes=changes):
                plan = _plan(_calculation())
                plan.update(changes)
                self.assertEqual(validate_plan(plan, TOOLS)[0]["code"], "schema_error")

    def test_rejects_invalid_step_fields_and_retry_types(self):
        for changes in (
            {"run_if": {}},
            {"step_id": "first"},
            {"retry_policy": {"max_retry": True, "timeout_s": 3}},
            {"retry_policy": {"max_retry": 0, "timeout_s": float("nan")}},
            {"depends_on": ["s2", "s2"]},
        ):
            with self.subTest(changes=changes):
                step = _calculation()
                step.update(changes)
                self.assertEqual(validate_plan(_plan(step), TOOLS)[0]["code"], "schema_error")

    def test_rejects_duplicate_step_ids(self):
        issue, = validate_plan(_plan(_calculation(), _calculation()), TOOLS)

        self.assertEqual((issue["code"], issue["step_id"]), ("schema_error", "s1"))

    def test_reports_unknown_tool_with_affected_step(self):
        plan = _plan(_step("s1", "weather.get_v2", {"city": "西安"}))

        issue, = validate_plan(plan, TOOLS)

        self.assertEqual((issue["code"], issue["step_id"]), ("not_found", "s1"))

    def test_reports_missing_extra_and_wrong_type_tool_arguments(self):
        for args in ({}, {"expr": None}, {"expr": []}, {"expr": "1+1", "mode": "fast"}):
            with self.subTest(args=args):
                issue, = validate_plan(_plan(_step("s1", "calc.eval", args)), TOOLS)

                self.assertEqual((issue["code"], issue["step_id"]), ("bad_args", "s1"))

    def test_reports_missing_dependency_without_calling_it_a_cycle(self):
        plan = _plan(_calculation(), _calculation("s2", ["s9"]))

        issue, = validate_plan(plan, TOOLS)

        self.assertEqual((issue["code"], issue["step_id"]), ("dep_error", "s2"))
        self.assertIn("s9", issue["message"])

    def test_reports_dependency_cycle(self):
        plan = _plan(_calculation("s1", ["s2"]), _calculation("s2", ["s1"]))

        issue, = validate_plan(plan, TOOLS)

        self.assertEqual(issue["code"], "cycle_error")

    def test_reports_reference_that_was_not_declared_as_a_dependency(self):
        plan = _plan(
            _calculation(),
            _step("s2", "file.write", {"path": "result.txt", "content": "{{s1.result.value}}"}),
        )

        issue, = validate_plan(plan, TOOLS)

        self.assertEqual((issue["code"], issue["step_id"]), ("binding_error", "s2"))

    def test_reports_malformed_placeholder_even_when_argument_is_text(self):
        plan = _plan(_calculation(), _calculation("s2", ["s1"]))
        plan["steps"][1]["args"]["expr"] = "{{s1.value}}"

        issue, = validate_plan(plan, TOOLS)

        self.assertEqual(issue["code"], "binding_error")

    def test_allows_literal_closing_braces_in_report_text(self):
        plan = _plan(_step("s1", "file.write", {
            "path": "result.json", "content": '{"result":{"value":630}}'
        }))

        self.assertEqual(validate_plan(plan, TOOLS), [])

    def test_leaves_whole_placeholder_type_check_until_the_value_is_resolved(self):
        tools = TOOLS + [_tool("report.record", count="integer")]
        plan = _plan(
            _calculation(),
            _step("s2", "report.record", {"count": "{{s1.result.value}}"}, ["s1"]),
        )
        self.assertEqual(validate_plan(plan, tools), [])

        plan["steps"][1]["args"]["count"] = "Count: {{s1.result.value}}"
        issue, = validate_plan(plan, tools)
        self.assertEqual(issue["code"], "bad_args")

    def test_invalid_tool_metadata_fails_closed(self):
        issue, = validate_plan(_plan(_calculation()), [{"id": "calc.eval"}])

        self.assertEqual(issue["code"], "schema_error")
        self.assertIn("args_schema", issue["message"])
