from copy import deepcopy
from unittest import TestCase

from src.agent.planner.bind import resolve_args
from src.agent.planner.parse import parse_plan
from src.agent.planner.topo import topo_order
from src.agent.planner.validate import validate_plan


def _report(args, dependencies=None):
    return {
        "step_id": "s3",
        "args": args,
        "depends_on": ["s1"] if dependencies is None else dependencies,
    }


class ResolveArgsTests(TestCase):
    def test_inserts_results_from_multiple_dependencies_into_report_text(self):
        step = _report(
            {"content": "区域 {{s1.result.area.grid_id}}，补给 {{s2.result.value}} 件"},
            ["s1", "s2"],
        )
        results = {"s1": {"area": {"grid_id": "A3"}}, "s2": {"value": 630}}
        original_step = deepcopy(step)
        original_results = deepcopy(results)

        self.assertEqual(
            resolve_args(step, results),
            ({"content": "区域 A3，补给 630 件"}, []),
        )
        self.assertEqual(step, original_step)
        self.assertEqual(results, original_results)

    def test_whole_placeholder_preserves_number_boolean_and_null_types(self):
        step = _report({"value": "{{s1.result.value}}"})
        for value in (630, False, None):
            with self.subTest(value=value):
                args, errors = resolve_args(step, {"s1": {"value": value}})
                self.assertEqual(errors, [])
                self.assertIs(type(args["value"]), type(value))
                self.assertEqual(args["value"], value)

    def test_whole_object_is_copied_before_it_is_returned(self):
        results = {"s1": {"area": {"cells": ["A3"]}}}
        args, errors = resolve_args(_report({"area": "{{s1.result.area}}"}), results)

        self.assertEqual(errors, [])
        args["area"]["cells"].append("A4")
        self.assertEqual(results["s1"]["area"], {"cells": ["A3"]})

    def test_resolves_placeholders_in_nested_arguments(self):
        step = _report({"report": [{"grid_id": "{{s1.result.grid_id}}"}, 37]})

        self.assertEqual(
            resolve_args(step, {"s1": {"grid_id": "A3"}}),
            ({"report": [{"grid_id": "A3"}, 37]}, []),
        )

    def test_reports_missing_upstream_result_without_returning_partial_args(self):
        step = _report({"path": "report.txt", "content": "{{s1.result.grid_id}}"})

        args, (error,) = resolve_args(step, {})

        self.assertIsNone(args)
        self.assertEqual((error["code"], error["step_id"], error["retryable"]),
                         ("bad_args", "s3", False))
        self.assertIn("no completed result for 's1'", error["message"])

    def test_reports_missing_result_field_with_reference_and_argument(self):
        step = _report({"content": "{{s1.result.grid_id}}"})

        args, (error,) = resolve_args(step, {"s1": {"found": True}})

        self.assertIsNone(args)
        self.assertEqual(error["code"], "bad_args")
        self.assertIn("args.content", error["message"])
        self.assertIn("s1.result.grid_id", error["message"])

    def test_declines_references_to_undeclared_dependencies(self):
        step = _report({"content": "{{s2.result.grid_id}}"})

        args, (error,) = resolve_args(step, {"s2": {"grid_id": "A3"}})

        self.assertIsNone(args)
        self.assertEqual(error["code"], "bad_args")
        self.assertIn("not in depends_on", error["message"])

    def test_rejects_malformed_placeholders(self):
        for text in ("{{s1.grid_id}}", "{{s1.result.grid_id"):
            with self.subTest(text=text):
                args, (error,) = resolve_args(_report({"content": text}), {})
                self.assertIsNone(args)
                self.assertEqual(error["code"], "bad_args")
                self.assertIn("invalid placeholder", error["message"])

    def test_inserted_result_text_is_not_resolved_again(self):
        step = _report({"content": "巡查回复：{{s1.result.text}}"})
        results = {"s1": {"text": "{{s9.result.value}}"}}

        self.assertEqual(
            resolve_args(step, results),
            ({"content": "巡查回复：{{s9.result.value}}"}, []),
        )

    def test_embedded_non_string_values_use_json_text(self):
        step = _report({"content": "found={{s1.result.found}}; area={{s1.result.area}}"})
        results = {"s1": {"found": False, "area": {"编号": "A3"}}}

        self.assertEqual(
            resolve_args(step, results),
            ({"content": 'found=false; area={"编号":"A3"}'}, []),
        )

    def test_parse_validate_sort_and_bind_a_fixed_plan(self):
        text = '''
        {
          "plan_version": "v1", "objective": "计算并写入报告", "status": "pending",
          "steps": [
            {"step_id": "s2", "tool_id": "file.write",
             "args": {"path": "report.txt", "content": "结果：{{s1.result.value}}"},
             "depends_on": ["s1"], "retry_policy": {"max_retry": 0, "timeout_s": 3}},
            {"step_id": "s1", "tool_id": "calc.eval", "args": {"expr": "35*18"},
             "depends_on": [], "retry_policy": {"max_retry": 0, "timeout_s": 3}}
          ]
        }
        '''
        tools = [
            {"id": "calc.eval", "args_schema": {"properties": {"expr": {"type": "string"}}}},
            {"id": "file.write", "args_schema": {
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}}
            }},
        ]

        plan, error = parse_plan(text)

        self.assertIsNone(error)
        self.assertEqual(validate_plan(plan, tools), [])
        self.assertEqual(topo_order(plan["steps"]), ["s1", "s2"])
        self.assertEqual(
            resolve_args(plan["steps"][0], {"s1": {"value": 630}}),
            ({"path": "report.txt", "content": "结果：630"}, []),
        )
