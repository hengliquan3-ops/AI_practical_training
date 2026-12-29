import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rescue_agent import agent_loop
from rescue_agent.contracts import EventLog, ModelOutputError
from test_plan_validator import rescue_plan


_OBJECTIVE = '搜索 area_a，如发现候选目标则复核'


class RunAgentTest(unittest.TestCase):
    def read_log(self, directory):
        runs = list(Path(directory).iterdir())
        self.assertEqual(len(runs), 1)
        log_path = runs[0] / 'events.jsonl'
        self.assertEqual(list(runs[0].iterdir()), [log_path])
        events = [EventLog.from_json(line) for line in log_path.read_text(encoding='utf-8').splitlines()]
        return log_path, events

    def test_plans_once_and_executes_search_and_verify_with_d(self):
        plan = rescue_plan()
        plan.objective = _OBJECTIVE
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(agent_loop, 'get_tool_meta', wraps=agent_loop.get_tool_meta) as get_meta,
            patch.object(agent_loop, '_create_plan', return_value=plan) as create_plan,
            patch.object(agent_loop, 'validate_plan', wraps=agent_loop.validate_plan) as validate,
            patch.object(agent_loop, '_execute_tool', wraps=agent_loop._execute_tool) as execute,
        ):
            result = agent_loop.run_agent(objective=_OBJECTIVE, output_dir=directory)
            log_path, events = self.read_log(directory)

        get_meta.assert_called_once_with()
        create_plan.assert_called_once()
        self.assertEqual(create_plan.call_args.kwargs['objective'], _OBJECTIVE)
        self.assertIs(create_plan.call_args.kwargs['tool_meta'],
                      validate.call_args.kwargs['tool_meta'])
        self.assertEqual(execute.call_count, 2)
        search, verify = [call.args[0] for call in execute.call_args_list]
        self.assertEqual(search['tool_id'], 'rescue.search')
        self.assertEqual(verify['tool_id'], 'rescue.verify_target')
        self.assertEqual(verify['args'], {'target_id': 'target_001'})
        self.assertEqual(result.objective, _OBJECTIVE)
        self.assertEqual(result.status, 'done')
        self.assertEqual(result.step_statuses, {'s1': 'done', 's2': 'done'})
        self.assertEqual(Path(result.log_path), log_path)
        self.assertEqual([event.event for event in events],
                         ['plan', 'call', 'result', 'call', 'result', 'final'])

    def test_model_error_is_logged_safely_and_reraised(self):
        failure = ModelOutputError('mock-api-secret: raw-model-response')
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(agent_loop, 'get_tool_meta', wraps=agent_loop.get_tool_meta) as get_meta,
            patch.object(agent_loop, '_create_plan', side_effect=failure) as create_plan,
            patch.object(agent_loop, '_execute_tool', wraps=agent_loop._execute_tool) as execute,
        ):
            with self.assertRaises(ModelOutputError) as raised:
                agent_loop.run_agent(objective=_OBJECTIVE, output_dir=directory)
            log_path, events = self.read_log(directory)
            log_text = log_path.read_text(encoding='utf-8')

        self.assertIs(raised.exception, failure)
        get_meta.assert_called_once_with()
        create_plan.assert_called_once()
        execute.assert_not_called()
        self.assertEqual([event.event for event in events], ['plan', 'final'])
        self.assertTrue(all(event.plan_version is None for event in events))
        self.assertTrue(all('ModelOutputError' in event.decision for event in events))
        self.assertEqual(events[-1].output['status'], 'failed')
        self.assertNotIn('mock-api-secret', log_text)
        self.assertNotIn('raw-model-response', log_text)
