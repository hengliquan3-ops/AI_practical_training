from unittest import TestCase

from src.agent.planner.topo import CycleError, topo_order


class TopoOrderTests(TestCase):
    def test_places_dependency_before_the_step_that_needs_it(self):
        steps = [
            {"step_id": "s2", "depends_on": ["s1"]},
            {"step_id": "s1", "depends_on": []},
        ]

        self.assertEqual(topo_order(steps), ["s1", "s2"])
        self.assertEqual(steps[0]["depends_on"], ["s1"])

    def test_chooses_earliest_input_step_when_multiple_steps_are_ready(self):
        steps = [
            {"step_id": "s3", "depends_on": ["s1"]},
            {"step_id": "s1", "depends_on": []},
            {"step_id": "s2", "depends_on": []},
        ]

        self.assertEqual(topo_order(steps), ["s1", "s3", "s2"])

    def test_reports_cycle_even_if_an_independent_step_is_ready(self):
        steps = [
            {"step_id": "s1", "depends_on": ["s2"]},
            {"step_id": "s2", "depends_on": ["s1"]},
            {"step_id": "s3", "depends_on": []},
        ]

        with self.assertRaisesRegex(CycleError, "s1.*s2"):
            topo_order(steps)

    def test_reports_unknown_dependency_separately_from_cycles(self):
        steps = [{"step_id": "s1", "depends_on": ["s9"]}]

        with self.assertRaisesRegex(ValueError, "unknown step 's9'") as raised:
            topo_order(steps)
        self.assertNotIsInstance(raised.exception, CycleError)

    def test_rejects_duplicate_step_ids(self):
        steps = [
            {"step_id": "s1", "depends_on": []},
            {"step_id": "s1", "depends_on": []},
        ]

        with self.assertRaisesRegex(ValueError, "Duplicate step_id: 's1'"):
            topo_order(steps)
