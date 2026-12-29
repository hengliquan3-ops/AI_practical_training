import json
from unittest import TestCase

from src.agent.planner.prompt import build_plan_prompt


class BuildPlanPromptTests(TestCase):
    def test_keeps_the_chinese_objective_verbatim_as_json_data(self):
        objective = '  清点补给并写入 "A3" 的报告。\n报告里包含区域编号。  '

        prompt = build_plan_prompt(objective, [])
        _, _, input_json = prompt.partition("\n输入数据（JSON）\n")

        self.assertEqual(json.loads(input_json)["objective"], objective)
        self.assertIn("清点补给", input_json)

    def test_renders_the_current_tool_metadata_with_its_fields(self):
        register = {
            "id": "supply.count",
            "description": "清点指定区域的补给",
            "args_schema": {"properties": {"grid_id": {"type": "string"}}},
            "result_schema": {"properties": {"count": {"type": "integer"}}},
        }
        replacement = {"id": "calc.eval", "args_schema": {"properties": {}}}

        first = build_plan_prompt("清点 A3 的补给", [register])
        second = build_plan_prompt("计算补给量", [replacement])

        self.assertEqual(
            json.loads(first.partition("\n输入数据（JSON）\n")[2])["tools_meta"], [register]
        )
        self.assertEqual(
            json.loads(second.partition("\n输入数据（JSON）\n")[2])["tools_meta"], [replacement]
        )
        self.assertNotIn("supply.count", second)

    def test_states_the_initial_plan_and_tool_argument_requirements(self):
        prompt = build_plan_prompt("准备救援报告", [])
        instructions = prompt.partition("\n输入数据（JSON）\n")[0]

        for requirement in (
            "只输出一个 JSON 对象",
            'plan_version 为 "v1"',
            'status 为 "pending"',
            "steps 包含 1 到 8 个步骤",
            "tool_id 只能用 tools_meta 中列出的 id",
            "args_schema.properties",
            "max_retry 和 timeout_s",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, instructions)

    def test_explains_dependencies_and_how_result_references_are_bound(self):
        prompt = build_plan_prompt("把补给总数写入报告", [])

        for rule in (
            "depends_on 只列本步骤必须等待的步骤编号",
            "不要用 depends_on 表达条件",
            "{{s1.result.value}}",
            "引用的步骤必须列入本步 depends_on",
            "占位符独占参数时保留结果类型",
            "嵌入文字时结果会转成文本",
        ):
            with self.subTest(rule=rule):
                self.assertIn(rule, prompt)
