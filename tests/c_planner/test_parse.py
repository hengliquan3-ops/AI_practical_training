from unittest import TestCase

from src.agent.planner.parse import parse_plan


class ParsePlanTests(TestCase):
    def test_plain_json_returns_a_plan_dictionary(self):
        self.assertEqual(
            parse_plan('  {"objective": "巡查 {A3}", "steps": []}  '),
            ({"objective": "巡查 {A3}", "steps": []}, None),
        )

    def test_reads_one_markdown_json_block(self):
        text = '{"objective": "本次巡查", "steps": []}'
        for opening, closing, newline in [
            ("```json", "```", "\n"),
            ("```", "```", "\n"),
            ("```JSON", "```", "\r\n"),
            ("~~~json", "~~~~", "\n"),
        ]:
            with self.subTest(opening=opening, newline=newline):
                wrapped = newline.join((opening, text, closing))
                self.assertEqual(parse_plan(wrapped), parse_plan(text))

    def test_empty_text_or_empty_code_block_is_rejected(self):
        for text in ("", " \t\r\n", "```json\n```"):
            with self.subTest(text=text):
                plan, error = parse_plan(text)
                self.assertIsNone(plan)
                self.assertEqual(error["code"], "parse_error")
                self.assertIn("empty", error["message"])

    def test_malformed_json_reports_line_and_column(self):
        plan, error = parse_plan('{\n"steps": [}')

        self.assertIsNone(plan)
        self.assertEqual(error["code"], "parse_error")
        self.assertIn("line 2, column", error["message"])

    def test_rejects_non_object_json_values(self):
        for text in ("[]", '"plan"', "null"):
            with self.subTest(text=text):
                plan, error = parse_plan(text)
                self.assertIsNone(plan)
                self.assertEqual(error["code"], "parse_error")
                self.assertIn("must be an object", error["message"])

    def test_rejects_multiple_objects_or_explanation_outside_the_plan(self):
        for text in (
            '{} {}',
            'A plan follows:\n{}',
            '```json\n{}\n```\n```json\n{}\n```',
            '```json\n{}',
        ):
            with self.subTest(text=text):
                plan, error = parse_plan(text)
                self.assertIsNone(plan)
                self.assertEqual(error["code"], "parse_error")

    def test_rejects_non_json_numeric_constants(self):
        plan, error = parse_plan('{"timeout_s": NaN}')

        self.assertIsNone(plan)
        self.assertEqual(error["code"], "parse_error")
        self.assertIn("not a JSON number", error["message"])
