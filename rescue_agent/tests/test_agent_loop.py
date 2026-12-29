import copy
import json
import tempfile
import unittest
from pathlib import Path

from rescue_agent.agent_loop import run_plan
from rescue_agent.contracts import EventLog, PlanValidationError, ToolResult
from test_plan_validator import rescue_plan, tool_catalog


def successful(step, payload=None):
    if payload is None:
        payload = ({'candidate_target_id': 'target_001'} if step.tool_id == 'rescue.search'
                   else {'target_id': step.args.get('target_id'), 'confirmed': True})
    return ToolResult(step.step_id, step.tool_id, True, payload, None, None, 1, False)


def timeout(step, error='timeout', retryable=True):
    return ToolResult(step.step_id, step.tool_id, False, None, error, '模拟故障', 1, retryable)


class AgentLoopTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.plan = rescue_plan()
        self.meta = tool_catalog()
        self.calls = []

    def run_case(self, executor=successful):
        before_plan = copy.deepcopy(self.plan)
        before_meta = copy.deepcopy(self.meta)
        returned = []
        def tracked(step):
            self.calls.append(copy.deepcopy(step))
            result = executor(step)
            if isinstance(result, ToolResult):
                returned.append((result, copy.deepcopy(result)))
            return result
        result = run_plan(plan=self.plan, tool_meta=self.meta, execute_tool=tracked,
                          output_dir=self.directory.name)
        self.assertEqual(self.plan, before_plan)
        self.assertEqual(self.meta, before_meta)
        for original, snapshot in returned:
            self.assertEqual(original, snapshot)
        self.events = [EventLog.from_json(line).to_dict()
                       for line in Path(result.log_path).read_text().splitlines()]
        self.assertEqual(self.events[0]['event'], 'plan')
        self.assertEqual(self.events[-1]['event'], 'final')
        self.assertNotIn('replan', [e['event'] for e in self.events])
        self.assertEqual(sum(e['event'] == 'call' for e in self.events), len(self.calls))
        self.assertEqual(sum(e['event'] == 'result' for e in self.events), len(self.calls))
        return result

    def test_search_verify_success_and_unique_runs(self):
        result = self.run_case()
        self.assertEqual(result.status, 'done')
        self.assertEqual([s.step_id for s in self.calls], ['s1', 's2'])
        self.assertEqual(self.calls[1].args, {'target_id': 'target_001'})
        self.assertEqual(self.events[3]['input'], {'target_id': 'target_001'})
        self.assertTrue(all(s.status == 'running' for s in self.calls))
        other = run_plan(plan=self.plan, tool_meta=self.meta, execute_tool=successful,
                         output_dir=self.directory.name)
        self.assertNotEqual(result.log_path, other.log_path)

    def test_no_target_and_normal_skip_chain(self):
        third = copy.deepcopy(self.plan.steps[1]);third.step_id = 's3';third.depends_on = ['s2']
        third.condition = None;third.args = {'target_id': 'literal'}
        self.plan.steps.append(third)
        result = self.run_case(lambda step: successful(step, {'candidate_target_id': None}))
        self.assertEqual(result.status, 'done');self.assertEqual(result.unfinished_steps, [])
        self.assertEqual(result.step_statuses, {'s1': 'done', 's2': 'skipped', 's3': 'skipped'})
        self.assertEqual(len(self.calls), 1)

    def test_once_timeout_and_rate_limit(self):
        for error in ('timeout', 'rate_limit'):
            with self.subTest(error=error):
                self.calls = []
                def execute(step):
                    return timeout(step, error) if len(self.calls) == 1 else successful(step)
                result = self.run_case(execute)
                self.assertEqual(result.status, 'done')
                self.assertEqual([s.step_id for s in self.calls], ['s1', 's1', 's2'])
                self.assertEqual(self.calls[0].args, self.calls[1].args)

    def test_persistent_timeout_and_failure_chain(self):
        third = copy.deepcopy(self.plan.steps[1]);third.step_id = 's3';third.depends_on = ['s2']
        third.condition = None;third.args = {'target_id': 'literal'};self.plan.steps.append(third)
        result = self.run_case(timeout)
        self.assertEqual(result.status, 'failed')
        self.assertEqual(result.step_statuses, {'s1': 'failed', 's2': 'skipped', 's3': 'skipped'})
        self.assertEqual(len(self.calls), 2)

    def test_independent_step_continues_partial_and_unordered(self):
        extra = copy.deepcopy(self.plan.steps[0]);extra.step_id = 's3'
        self.plan.steps = [self.plan.steps[1], extra, self.plan.steps[0]]
        result = self.run_case(lambda step: timeout(step) if step.step_id == 's1' else successful(step))
        self.assertEqual(result.status, 'partial')
        self.assertEqual(result.step_statuses['s3'], 'done')
        self.assertEqual(set(result.unfinished_steps), {'s1', 's2'})

    def test_unordered_success(self):
        self.plan.steps.reverse()
        self.assertEqual(self.run_case().status, 'done')
        self.assertEqual([s.step_id for s in self.calls], ['s1', 's2'])

    def test_binding_condition_and_real_type_errors(self):
        for payload, no_condition in (({}, False), ({}, True), ({'candidate_target_id': 123}, False)):
            with self.subTest(payload=payload, no_condition=no_condition):
                self.plan = rescue_plan(); self.calls = []
                if no_condition:self.plan.steps[1].condition = None
                result = self.run_case(lambda step: successful(step, payload))
                self.assertEqual(result.status, 'partial')
                self.assertEqual(result.step_statuses['s2'], 'failed')
                self.assertEqual(len(self.calls), 1)
                self.assertIn('s2', self.events[-1]['output']['step_reasons'])

    def test_reject_invalid_initial_state_empty_and_bad_plan(self):
        for change in ('unknown', 'state', 'step_state', 'empty', 'duplicate'):
            with self.subTest(change=change):
                self.plan = rescue_plan();self.calls = []
                if change == 'unknown':self.plan.steps[0].tool_id = 'missing'
                elif change == 'state':self.plan.status = 'running'
                elif change == 'step_state':self.plan.steps[0].status = 'done'
                elif change == 'empty':self.plan.steps = []
                else:self.plan.steps[1].step_id = 's1'
                result = self.run_case()
                self.assertEqual(result.status, 'failed');self.assertEqual(self.calls, [])
                self.assertEqual([e['event'] for e in self.events], ['plan', 'final'])
                self.assertTrue(self.events[0]['decision'])

    def test_bad_identity_and_unserializable_plan_logs(self):
        for key, value in (('objective', None), ('plan_version', None)):
            with self.subTest(key=key):
                plan = rescue_plan();setattr(plan, key, value)
                def forbidden(step):raise AssertionError('不得执行')
                with tempfile.TemporaryDirectory() as directory:
                    with self.assertRaises(PlanValidationError):
                        run_plan(plan=plan, tool_meta=self.meta, execute_tool=forbidden, output_dir=directory)
                    rows = [EventLog.from_json(line).to_dict() for line in next(Path(directory).glob('*/events.jsonl')).read_text().splitlines()]
                    self.assertEqual([r['event'] for r in rows], ['plan', 'final'])
                    self.assertIsNone(rows[0]['input'])
                    self.assertIn(key, rows[0]['decision'])
        for value in (float('nan'), object()):
            with self.subTest(value=value):
                self.plan = rescue_plan();self.calls = []
                self.plan.steps[0].args['bad'] = value
                # 不可序列化对象无法做值相等比较，直接检查未被替换。
                result = run_plan(plan=self.plan, tool_meta=self.meta,
                                  execute_tool=lambda step:self.fail('不应调用'), output_dir=self.directory.name)
                self.assertEqual(result.status, 'failed')
                row = EventLog.from_json(Path(result.log_path).read_text().splitlines()[0])
                self.assertIsNone(row.input);self.assertIn('bad', row.decision)
                self.assertIs(self.plan.steps[0].args['bad'], value)

    def test_executor_exceptions_invalid_returns_and_independent_progress(self):
        for mode in ('exception', 'dict', 'step_id', 'tool_id', 'invalid'):
            with self.subTest(mode=mode):
                self.plan = rescue_plan();self.calls = []
                extra = copy.deepcopy(self.plan.steps[0]);extra.step_id = 's3';self.plan.steps.append(extra)
                def execute(step):
                    if step.step_id != 's1':return successful(step)
                    if mode == 'exception':raise RuntimeError('boom')
                    if mode == 'dict':return {'ok': True}
                    result = successful(step)
                    if mode == 'invalid':result.ok = 'true'
                    else:setattr(result, mode, 'wrong')
                    return result
                result = self.run_case(execute)
                self.assertEqual(result.status, 'partial')
                self.assertEqual([s.step_id for s in self.calls], ['s1', 's3'])
                error = next(e for e in self.events if e['event'] == 'result')
                self.assertIsNone(error['output']);self.assertTrue(error['decision'])

    def test_nonretryable_errors(self):
        for error, retryable in (('bad_args', True), ('not_found', True), ('tool_error', True), ('timeout', False)):
            with self.subTest(error=error):
                self.calls = []
                result = self.run_case(lambda step:timeout(step, error, retryable))
                self.assertEqual(result.status, 'failed');self.assertEqual(len(self.calls), 1)

    def test_step_and_total_budgets(self):
        self.plan.steps[0].retry_policy.max_retry = 1000
        result = self.run_case(timeout)
        self.assertEqual(len(self.calls), 5);self.assertEqual(result.status, 'failed')
        base = copy.deepcopy(self.plan.steps[0]);base.retry_policy.max_retry = 0
        self.plan.steps = []
        for index in range(32):
            step = copy.deepcopy(base);step.step_id = f's{index}';self.plan.steps.append(step)
        self.calls = []
        result = self.run_case(successful)
        self.assertEqual(len(self.calls), 30)
        self.assertEqual(result.status, 'partial')
        self.assertEqual(result.step_statuses['s30'], 'failed')

    def test_executor_mutation_isolation_and_result_ref_as_data(self):
        original_results = []
        def execute(step):
            if step.step_id == 's1' and len(self.calls) == 1:
                step.args['area_id'] = 'corrupted';step.step_id = 'changed'
                return ToolResult('s1', 'rescue.search', False, None, 'timeout', 'retry', 1, True)
            result = successful(step);original_results.append(result);return result
        self.assertEqual(self.run_case(execute).status, 'done')
        self.assertEqual(self.calls[1].args, {'area_id': 'area_a'})
        self.plan = rescue_plan();self.plan.steps[1].condition = None;self.calls = []
        self.meta['tools'][1]['input_schema']['properties']['target_id'] = {
            'type': 'object', 'properties': {'$ref': {'type': 'string'}, 'extra': {'type': 'integer'}},
            'required': ['$ref', 'extra'], 'additionalProperties': False}
        payload = {'candidate_target_id': {'$ref': 'literal-not-a-path', 'extra': 1}}
        result = self.run_case(lambda step:successful(step, payload) if step.step_id == 's1' else successful(step))
        self.assertEqual(result.status, 'done')
        self.assertEqual(self.calls[1].args['target_id'], payload['candidate_target_id'])


if __name__ == '__main__':
    unittest.main()
