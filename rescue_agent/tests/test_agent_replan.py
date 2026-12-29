import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rescue_agent import agent_loop, fault_config, model_adapter
from rescue_agent.contracts import EventLog
from test_planner_integration import _reply


class AgentRecoveryTest(unittest.TestCase):
    def setUp(self):
        fault_config.reset_fault_state()
        self.addCleanup(fault_config.reset_fault_state)

    def run_recovery(self, mode, scenario, extra_candidates=0):
        initial = _reply('area_a')
        initial['steps'][1]['retry_policy']['max_retry'] = 0
        candidate = copy.deepcopy(initial)
        candidate['replan_reason'] = '模拟复核超时，恢复原复核步骤'
        responses = [json.dumps(initial), json.dumps(candidate)]
        if scenario == 'replay':
            duplicate = copy.deepcopy(candidate['steps'][0])
            duplicate['step_id'] = 's3'
            candidate['steps'].append(duplicate)
            responses[1] = json.dumps(candidate)
        if scenario == 'rejected_edit':
            candidate['steps'][1]['condition'] = None
            responses[1] = json.dumps(candidate)
        if scenario == 'bad_json':
            responses[1:] = ['private-model-text'] * 3
        responses.extend([responses[-1]] * extra_candidates)

        fault_config.configure_fault(step_id='s2', mode=mode)
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict('os.environ', {'DASHSCOPE_API_KEY': 'offline-key'}),
            patch.object(model_adapter, '_post_chat', side_effect=responses) as post,
            patch.object(agent_loop, '_execute_tool', wraps=agent_loop._execute_tool) as execute,
        ):
            result = agent_loop.run_agent(objective=initial['objective'], output_dir=directory)
            self.assertEqual(list(Path(directory).glob('*/events.jsonl')), [Path(result.log_path)])
            text = Path(result.log_path).read_text(encoding='utf-8')
            self.assertNotIn('private-model-text', text)
            self.assertNotIn('offline-key', text)
            events = [EventLog.from_json(line).to_dict() for line in text.splitlines()]
        calls = [item.args[0] for item in execute.call_args_list]
        return result, events, calls, post.call_count

    def test_search_preserved_and_verify_recovers(self):
        result, events, calls, requests = self.run_recovery('once_timeout', 'accept')
        self.assertEqual(requests, 2)
        self.assertEqual([call['step_id'] for call in calls], ['s1', 's2', 's2'])
        self.assertEqual(calls[-1]['args'], {'target_id': 'target_001'})
        self.assertEqual(result.status, 'done')
        self.assertEqual(result.step_statuses, {'s1': 'done', 's2': 'done'})
        self.assertEqual(result.plan_version, 'v2')
        self.assertEqual([e['event'] for e in events],
                         ['plan', 'call', 'result', 'call', 'result', 'replan', 'call', 'result', 'final'])
        self.assertEqual(events[5]['output']['accepted_plan_version'], 'v2')
        self.assertEqual([e['plan_version'] for e in events], ['v1'] * 6 + ['v2'] * 3)

    def test_rejected_candidates_keep_partial_result(self):
        for scenario, expected_requests in [('replay', 2), ('rejected_edit', 2), ('bad_json', 4)]:
            with self.subTest(scenario=scenario):
                result, events, calls, requests = self.run_recovery('once_timeout', scenario)
                self.assertEqual(requests, expected_requests)
                self.assertEqual([call['step_id'] for call in calls], ['s1', 's2'])
                self.assertEqual(result.step_statuses, {'s1': 'done', 's2': 'failed'})
                self.assertEqual(result.status, 'partial')
                self.assertEqual(result.plan_version, 'v1')
                self.assertIn('未接纳', events[-2]['decision'])

    def test_persistent_timeout_stops_after_two_replans(self):
        result, events, calls, requests = self.run_recovery('always_timeout', 'accept', extra_candidates=1)
        self.assertEqual(requests, 3)
        self.assertEqual([call['step_id'] for call in calls], ['s1', 's2', 's2', 's2'])
        self.assertEqual(sum(e['event'] == 'replan' for e in events), 2)
        self.assertEqual(result.plan_version, 'v3')
        self.assertEqual(result.status, 'partial')
