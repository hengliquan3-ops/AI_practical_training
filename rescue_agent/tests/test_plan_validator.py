import copy
import unittest

from rescue_agent.contracts import Plan, PlanValidationError
from rescue_agent.plan_validator import validate_plan, validate_tool_args


def tool_catalog():
    def tool(tool_id, properties):
        return dict(tool_id=tool_id, description='验收模拟工具', mode='simulated',
                    input_schema=dict(type='object', properties=properties,
                                      required=list(properties), additionalProperties=False),
                    result_schema={'type': 'object'}, side_effects=[], timeout_mode='unsupported')
    return {'schema_version': '1.0', 'tools': [
        tool('rescue.search', {'area_id': {'type': 'string', 'minLength': 1}}),
        tool('rescue.verify_target', {'target_id': {'type': 'string', 'minLength': 1}}),
        tool('file.write', {'path': {'type': 'string', 'minLength': 1}, 'content': {'type': 'string'}}),
    ]}


def rescue_plan():
    def step(step_id, tool_id, args, dependencies, condition=None):
        return dict(step_id=step_id, tool_id=tool_id, args=args, depends_on=dependencies,
                    condition=condition, retry_policy={'max_retry': 1, 'timeout_s': 10}, status='pending')
    reference = {'$ref': 's1.result.candidate_target_id'}
    return Plan.from_dict(dict(plan_version='v1', objective='搜索并复核目标', status='pending',
        replan_reason='', steps=[
            step('s1', 'rescue.search', {'area_id': 'area_a'}, []),
            step('s2', 'rescue.verify_target', {'target_id': reference}, ['s1'],
                 {'op': 'not_null', 'value': reference}),
        ]))


class PlanValidatorTest(unittest.TestCase):
    def setUp(self):
        self.plan = rescue_plan()
        self.meta = tool_catalog()

    def reject(self, text):
        before_plan = copy.deepcopy(self.plan)
        before_meta = copy.deepcopy(self.meta)
        with self.assertRaisesRegex(PlanValidationError, text):
            validate_plan(plan=self.plan, tool_meta=self.meta)
        self.assertEqual(self.plan, before_plan)
        self.assertEqual(self.meta, before_meta)

    def test_real_args_do_not_defer_ref_shaped_data(self):
        schema = self.meta['tools'][1]['input_schema']
        args = {'target_id': {'$ref': 's1.result.x'}}
        with self.assertRaisesRegex(PlanValidationError, '字面值类型'):
            validate_tool_args(args=args, input_schema=schema)
        object_schema = copy.deepcopy(schema)
        object_schema['properties']['target_id'] = {
            'type': 'object', 'properties': {'$ref': {'type': 'string'}},
            'required': ['$ref'], 'additionalProperties': False}
        before = copy.deepcopy(args)
        validate_tool_args(args=args, input_schema=object_schema)
        self.assertEqual(args, before)
        with self.assertRaises(PlanValidationError):
            validate_tool_args(args={'target_id': float('nan')}, input_schema=schema)

    def test_valid_rescue_and_no_mutation(self):
        plan = copy.deepcopy(self.plan); meta = copy.deepcopy(self.meta)
        self.assertIsNone(validate_plan(plan=self.plan, tool_meta=self.meta))
        self.assertEqual(self.plan, plan); self.assertEqual(self.meta, meta)

    def test_unordered_steps_and_not_yet_successful_source(self):
        self.plan.steps.reverse()
        self.assertIsNone(validate_plan(plan=self.plan, tool_meta=self.meta))
        self.assertEqual(self.plan.steps[0].step_id, 's2')

    def test_duplicate_step_and_unknown_tool(self):
        self.plan.steps[1].step_id = 's1'
        self.reject('重复步骤')
        self.plan = rescue_plan(); self.plan.steps[0].tool_id = 'missing'
        self.reject('tool_id.*未知工具')

    def test_bad_dependencies(self):
        for dependencies, message in ((['missing'], '不存在的步骤'), (['s1'], '自依赖'),
                                      (['s2', 's2'], '重复依赖')):
            with self.subTest(dependencies=dependencies):
                self.plan = rescue_plan(); self.plan.steps[0].depends_on = dependencies
                self.reject(message)
        self.plan = rescue_plan(); self.plan.steps[0].depends_on = ['s2']
        self.reject('循环依赖')

    def test_bad_reference_sources_in_args_and_conditions(self):
        for location in ('args', 'condition'):
            for path, dependency, message in (('missing.result.x', ['s1'], '源步骤.*不存在'),
                                              ('s1.result.x', [], '未在 depends_on 声明')):
                with self.subTest(location=location, path=path):
                    self.plan = rescue_plan(); step = self.plan.steps[1]
                    step.depends_on = dependency
                    if location == 'args':
                        step.args['target_id'] = {'$ref': path}
                    else:
                        step.condition.value.ref = path
                        step.args = {'target_id': 'literal'}
                    self.reject(message)

    def test_reference_paths(self):
        for path in ('s1.result', 's1..x', 's1.result.x[0]', 's1.result.', 's1.other.x'):
            for location in ('args', 'condition'):
                with self.subTest(path=path, location=location):
                    self.plan = rescue_plan()
                    if location == 'args':
                        self.plan.steps[1].args['target_id'] = {'$ref': path}
                    else:
                        self.plan.steps[1].condition.value.ref = path
                    self.reject('路径必须')
        self.plan = rescue_plan()
        self.plan.steps[1].args['target_id'] = {'$ref': 's1.result.区域-a.0'}
        validate_plan(plan=self.plan, tool_meta=self.meta)

    def test_missing_extra_and_wrong_literal_args(self):
        for args, message in (({}, '缺少必填'), ({'area_id': 'a', 'extra': 1}, '契约外参数'),
                              ({'area_id': 1}, '字面值类型'), ({'area_id': '  '}, '去空白')):
            with self.subTest(args=args):
                self.plan = rescue_plan(); self.plan.steps[0].args = args
                self.reject(message)

    def test_modified_contract_and_invalid_catalog(self):
        self.plan.steps[0].status = 'partial'; self.reject('status')
        self.plan = rescue_plan(); self.plan.steps[0].retry_policy.max_retry = True
        self.reject('max_retry')
        self.plan = rescue_plan(); self.meta['tools'].append(copy.deepcopy(self.meta['tools'][0]))
        self.reject('重复工具 ID')
        self.meta = tool_catalog(); del self.meta['schema_version']
        self.reject('schema_version')

    def test_root_additional_properties(self):
        for flag in ('missing', True):
            with self.subTest(flag=flag):
                self.meta = tool_catalog()
                schema = self.meta['tools'][0]['input_schema']
                if flag == 'missing': schema.pop('additionalProperties')
                else: schema['additionalProperties'] = flag
                self.reject('根必须声明')

    def test_unsupported_or_malformed_schemas_even_for_reference(self):
        for patch in ({'pattern': 'x'}, {'oneOf': []}, {'$ref': '#/x'},
                      {'additionalProperties': {}}, {'type': ['string', 'string']},
                      {'items': []}, {'minLength': True}, {'minimum': True},
                      {'required': ['x', 'x']}, {'description': 123}):
            with self.subTest(patch=patch):
                self.meta = tool_catalog()
                self.meta['tools'][1]['input_schema']['properties']['target_id'].update(patch)
                self.reject('input_schema')

    def test_nested_objects_arrays_references_and_bounds(self):
        schema = {'type': 'object', 'properties': {
            'items': {'type': 'array', 'items': {'type': 'object', 'properties': {
                'count': {'type': 'integer', 'minimum': 0},
                'name': {'type': ['string', 'null'], 'minLength': 1}},
                'required': ['count'], 'additionalProperties': False}}},
            'required': ['items'], 'additionalProperties': False}
        self.meta['tools'][1]['input_schema'] = schema
        step = self.plan.steps[1]
        step.args = {'items': [{'count': {'$ref': 's1.result.count'}, 'name': None}]}
        validate_plan(plan=self.plan, tool_meta=self.meta)
        for value in (True, -1, '1'):
            with self.subTest(value=value):
                step.args = {'items': [{'count': value}]}
                self.reject('count')
        step.args = {'items': [{'count': 0, 'extra': 1}]}; self.reject('契约外参数')
        nested = schema['properties']['items']['items']
        nested.pop('additionalProperties')
        validate_plan(plan=self.plan, tool_meta=self.meta)
        nested['additionalProperties'] = True
        validate_plan(plan=self.plan, tool_meta=self.meta)

    def test_content_whitespace_and_generic_minlength_extension(self):
        step = self.plan.steps[1]; step.tool_id = 'file.write'; step.condition = None
        for content in ('', '   '):
            step.args = {'path': 'report.txt', 'content': content}
            validate_plan(plan=self.plan, tool_meta=self.meta)
        step.args = {'path': ' ', 'content': ''}; self.reject('去空白')
        self.meta['tools'][2]['input_schema']['properties']['content']['minLength'] = 1
        step.args = {'path': 'report.txt', 'content': ' '}; self.reject('去空白')


if __name__ == '__main__':
    unittest.main()
