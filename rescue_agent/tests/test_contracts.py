import copy
import json
import unittest

from rescue_agent.contracts import (
    Condition, EventLog, Plan, PlanStatus, ResultReference, RetryPolicy,
    RunContext, RunResult, StepStatus, ToolCatalog, ToolMeta, ToolResult,
)


def plan_data():
    return {
        'plan_version': 'v1', 'objective': '搜索 A 区域，发现目标后复核',
        'status': 'pending', 'replan_reason': '',
        'steps': [
            {'step_id': 's1', 'tool_id': 'rescue.search', 'args': {'area_id': 'area_a'},
             'depends_on': [], 'condition': None,
             'retry_policy': {'max_retry': 1, 'timeout_s': 10}, 'status': 'pending'},
            {'step_id': 's2', 'tool_id': 'rescue.verify_target',
             'args': {'target_id': {'$ref': 's1.result.candidate_target_id'}},
             'depends_on': ['s1'],
             'condition': {'op': 'not_null', 'value': {'$ref': 's1.result.candidate_target_id'}},
             'retry_policy': {'max_retry': 1, 'timeout_s': 10}, 'status': 'pending'},
        ],
    }


def result_data():
    return dict(step_id='s1', tool_id='rescue.search', ok=True,
                result={'candidate_target_id': None}, error_type=None, error_msg=None,
                elapsed_ms=0.5, retryable=False)


class ContractsTest(unittest.TestCase):
    def test_rescue_plan_and_reference_roundtrip(self):
        data = plan_data()
        plan = Plan.from_dict(data)
        self.assertEqual(Plan.from_json(plan.to_json()).to_dict(), data)
        self.assertEqual(plan.status, PlanStatus.PENDING)
        self.assertEqual(plan.steps[0].status, StepStatus.PENDING)
        self.assertIsNone(plan.to_dict()['steps'][0]['condition'])
        ref = ResultReference('s1.result.candidate_target_id')
        self.assertEqual(ref.to_dict(), {'$ref': ref.ref})
        self.assertEqual(Condition('not_null', ref).to_dict()['value'], ref.to_dict())

    def test_illegal_states(self):
        for path, value in [('plan', 'skipped'), ('step', 'partial')]:
            data = plan_data()
            target = data if path == 'plan' else data['steps'][0]
            target['status'] = value
            with self.assertRaisesRegex(ValueError, 'status'):
                Plan.from_dict(data)

    def test_retry_policy(self):
        for value in (True, False, -1, 1.5):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'max_retry'):
                RetryPolicy(value, 10)
        for value in (True, False, 0, -1, float('nan'), float('inf'), -float('inf')):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'timeout_s'):
                RetryPolicy(1, value)

    def test_nonfinite_nested_json_and_elapsed(self):
        for value in (float('nan'), float('inf'), -float('inf')):
            data = plan_data(); data['steps'][0]['args']['x'] = [value]
            with self.assertRaises(ValueError):
                Plan.from_dict(data)
            data = result_data(); data['result']['x'] = value
            with self.assertRaises(ValueError):
                ToolResult.from_dict(data)
        for value in (True, -1, float('nan'), float('inf')):
            data = result_data(); data['elapsed_ms'] = value
            with self.assertRaisesRegex(ValueError, 'elapsed_ms'):
                ToolResult.from_dict(data)

    def test_result_combinations(self):
        for changes in ({'result': None}, {'error_type': 'timeout'}, {'error_msg': 'x'},
                        {'ok': False}, {'ok': False, 'result': None, 'error_type': 'timeout'},
                        {'ok': False, 'result': None, 'error_type': 'timeout', 'error_msg': ''}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ToolResult.from_dict(result_data() | changes)
        failed = result_data() | dict(ok=False, result=None, error_type='timeout', error_msg='超时', retryable=True)
        self.assertEqual(ToolResult.from_json(ToolResult.from_dict(failed).to_json()).to_dict(), failed)

    def test_missing_extra_duplicate_fields(self):
        data = plan_data(); data['extra'] = 1
        with self.assertRaisesRegex(ValueError, 'extra'):
            Plan.from_dict(data)
        data = plan_data(); del data['steps'][0]['condition']
        with self.assertRaisesRegex(ValueError, 'condition'):
            Plan.from_dict(data)
        with self.assertRaisesRegex(ValueError, '重复键'):
            ResultReference.from_json('{"$ref":"a", "$ref":"b"}')
        with self.assertRaises(ValueError):
            ResultReference.from_dict({'$ref': 'a', 'extra': True})

    def test_independent_mutable_data_and_export_validation(self):
        data = plan_data(); original = copy.deepcopy(data)
        plan = Plan.from_dict(data)
        plan.steps[0].args['area_id'] = 'changed'
        self.assertEqual(data, original)
        exported = plan.to_dict(); exported['steps'][0]['args']['area_id'] = 'other'
        self.assertEqual(plan.steps[0].args['area_id'], 'changed')
        result_input = result_data(); result = ToolResult.from_dict(result_input)
        result.result['candidate_target_id'] = 'new'
        self.assertIsNone(result_input['result']['candidate_target_id'])
        result.to_dict()['result']['candidate_target_id'] = 'export'
        self.assertEqual(result.result['candidate_target_id'], 'new')
        plan.steps[0].args['bad'] = float('nan')
        with self.assertRaises(ValueError):
            plan.to_json()

    def test_reference_shape_and_nested_error_path(self):
        data = plan_data()
        data['steps'][1]['args']['target_id']['extra'] = True
        with self.assertRaisesRegex(ValueError, r'Plan.steps\[1\].args.target_id.extra'):
            Plan.from_dict(data)
        data = plan_data()
        data['steps'][0]['retry_policy']['max_retry'] = -1
        with self.assertRaisesRegex(ValueError, r'Plan.steps\[0\].retry_policy.max_retry'):
            Plan.from_dict(data)
        for text in ('{"max_retry":1,"timeout_s":NaN}',
                     '{"max_retry":1,"timeout_s":Infinity}'):
            with self.assertRaises(ValueError):
                RetryPolicy.from_json(text)

    def test_catalog(self):
        meta = ToolMeta('file.write', '写文件', 'real', {'type': 'object'},
                        {'type': 'object'}, ['覆盖文件'], 'unsupported')
        catalog = ToolCatalog('1.0', [meta])
        self.assertEqual(ToolCatalog.from_json(catalog.to_json()).to_dict(), catalog.to_dict())
        self.assertEqual(meta.mode.value, 'real')

    def test_replan_optional_step_id(self):
        for step_id in ('s1', None):
            with self.subTest(step_id=step_id):
                event = EventLog('2026-12-11T14:00:00+08:00', 'replan', 'v1',
                                 step_id, None, None, '重新规划', None)
                self.assertEqual(EventLog.from_json(event.to_json()).step_id, step_id)
        for event_type in ('plan', 'final'):
            with self.assertRaisesRegex(ValueError, 'step_id'):
                EventLog('2026-12-11T14:00:00+08:00', event_type, 'v1',
                         's1', None, None, None, None)

    def test_timestamp_requires_time_and_timezone(self):
        for ts in ('2026-12-11', '2026-12-11T14:00:00',
                   '2026-12-11+08:00', '2026-02-30T14:00:00+08:00',
                   '2026-12-11T25:00:00Z'):
            with self.subTest(ts=ts), self.assertRaisesRegex(ValueError, 'EventLog.ts'):
                EventLog(ts, 'plan', 'v1', None, None, None, None, None)
        for ts in ('2026-12-11T14:00:00+08:00', '2026-12-11T06:00:00Z',
                   '2026-12-11T06:00:00.123+00:00', '2026-12-11T01:00:00-05:00'):
            with self.subTest(ts=ts):
                event = EventLog(ts, 'plan', 'v1', None, None, None, None, None)
                self.assertEqual(EventLog.from_json(event.to_json()).ts, ts)

    def test_event_and_final_result(self):
        event = EventLog('2026-12-11T14:00:00+08:00', 'plan', 'v1', None, None, None, None, None)
        self.assertEqual(EventLog.from_json(event.to_json()).to_dict(), event.to_dict())
        EventLog('2026-12-11T14:00:00+08:00', 'final', None, None, None, None, '无法识别版本，拒绝计划', None)
        with self.assertRaises(ValueError):
            EventLog('2026-12-11T14:00:00+08:00', 'call', None, 's1', None, None, None, None)
        kwargs = dict(run_id='run_1', objective='救援', status='failed', answer=None,
                      plan_version='v1', step_statuses={'s1': 'failed'},
                      unfinished_steps=['s1'], log_path='outputs/run_1/events.jsonl')
        self.assertIsNone(json.loads(RunResult(**kwargs).to_json())['answer'])
        for status in ('pending', 'running'):
            with self.assertRaises(ValueError):
                RunResult(**(kwargs | {'status': status}))
        context = RunContext('run_1', Plan.from_dict(plan_data()), {}, {}, 0, 0)
        self.assertEqual(context.total_tool_calls, 0)


if __name__ == '__main__':
    unittest.main()
