import unittest
from rescue_agent.prompts import build_system_prompt, build_user_prompt


class PromptBuilderTests(unittest.TestCase):
    def setUp(self):
        self.meta = {
            "schema_version": "1.0",
            "tools": [{
                "tool_id": "calc.eval",
                "description": "算术",
                "mode": "real",
                "input_schema": {"type": "object", "required": ["expr"]},
            }],
        }

    def test_system_prompt_includes_runtime_catalog_and_contract_rules(self):
        prompt = build_system_prompt(self.meta)
        self.assertIn('"tool_id":"calc.eval"', prompt)
        self.assertIn("schema_version=1.0", prompt)
        self.assertIn("只输出一个合法 JSON 对象", prompt)
        self.assertIn('{"$ref":"s1.result.field_name"}', prompt)
        self.assertIn("不得自造工具", prompt)

    def test_user_prompt_preserves_original_objective(self):
        objective = "搜索 A 区域，发现疑似目标后进行复核"
        self.assertIn(objective, build_user_prompt(objective))

    def test_invalid_tool_metadata_is_rejected(self):
        with self.assertRaises(ValueError):
            build_system_prompt({"schema_version": "1.0", "tools": [{"description": "missing id"}]})

    def test_empty_objective_is_rejected(self):
        with self.assertRaises(ValueError):
            build_user_prompt("  ")


if __name__ == "__main__":
    unittest.main()

