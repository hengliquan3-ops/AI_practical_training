import copy
import unittest

from rescue_agent.binding import evaluate_condition, resolve_args
from rescue_agent.contracts import BindingError, Condition, ResultReference, ToolResult


def source(result, step_id='s1'):
    return ToolResult(step_id, 'rescue.search', True, result, None, None, 1, False)


def ref(path):
    return {'$ref': path}


def condition(path):
    return {'op': 'not_null', 'value': ref(path)}


class BindingTest(unittest.TestCase):
    def test_target_binding(self):
        results = {'s1': source({'candidate_target_id': 'target_001'})}
        self.assertEqual(resolve_args(args={'target_id': ref('s1.result.candidate_target_id')},
                                      step_results=results), {'target_id': 'target_001'})
        obj = Condition('not_null', ResultReference('s1.result.candidate_target_id'))
        self.assertTrue(evaluate_condition(condition=obj.to_dict(), step_results=results))

    def test_null_and_non_null_conditions(self):
        self.assertTrue(evaluate_condition(condition=None, step_results={}))
        for value in (None, 0, False, '', [], {}):
            with self.subTest(value=value):
                results = {'s1': source({'value': value})}
                self.assertIs(evaluate_condition(condition=condition('s1.result.value'),
                                                  step_results=results), value is not None)
                self.assertEqual(resolve_args(args={'v': ref('s1.result.value')},
                                              step_results=results), {'v': value})

    def test_types_nested_and_numeric_dictionary_keys(self):
        values = [12, 1.5, True, [1, False], {'nested': [None, 2]}]
        for value in values:
            with self.subTest(value=value):
                result = resolve_args(args={'items': [{'v': ref('s1.result.区域-a.0')}]},
                                      step_results={'s1': source({'区域-a': {'0': value}})})
                self.assertEqual(result['items'][0]['v'], value)
                self.assertIs(type(result['items'][0]['v']), type(value))

    def test_source_and_field_errors(self):
        failed = ToolResult('s1', 'rescue.search', False, None, 'timeout', '超时', 3, True)
        for results in ({}, {'s1': failed}, {'s1': source({})},
                        {'s1': source({'x': []})}, {'s1': source({'x': None})},
                        {'s1': source({'x': {'y': 1}}, step_id='s2')}):
            with self.subTest(results=results):
                with self.assertRaises(BindingError) as caught:
                    resolve_args(args={'target': ref('s1.result.x.y')}, step_results=results)
                self.assertIn('args', str(caught.exception))
                self.assertIn('s1.result.x.y', str(caught.exception))
                with self.assertRaises(BindingError):
                    evaluate_condition(condition=condition('s1.result.x.y'), step_results=results)

    def test_bad_reference_and_condition_shapes(self):
        results = {'s1': source({'x': 1})}
        for path in ('', 's1', 's1.result', '.result.x', 's1..x', 's1.result.',
                     's1.result.x..y', 's1.other.x', 's1.result.x[0]', 's1.result[x]', 123):
            with self.subTest(path=path), self.assertRaises(BindingError):
                resolve_args(args={'x': ref(path)}, step_results=results)
        with self.assertRaises(BindingError) as caught:
            resolve_args(args={'x': {'$ref': 's1.result.x', 'extra': 1}}, step_results=results)
        self.assertIsInstance(caught.exception.__cause__, ValueError)
        for value in ({'op': 'unknown', 'value': ref('s1.result.x')},
                      {'op': 'not_null'}, {'op': 'not_null', 'value': 1},
                      {'op': 'not_null', 'value': ref('s1.result.x'), 'extra': True}):
            with self.subTest(value=value), self.assertRaises(BindingError) as caught:
                evaluate_condition(condition=value, step_results=results)
            self.assertIsInstance(caught.exception.__cause__, ValueError)

    def test_no_mutation_or_aliasing(self):
        results = {'s1': source({'x': {'nested': [1, {'key': 'value'}]}})}
        args = {'from_result': ref('s1.result.x'), 'literal': {'items': [1]}}
        original = copy.deepcopy(args)
        snapshot = results['s1'].to_dict()
        output = resolve_args(args=args, step_results=results)
        self.assertEqual(args, original)
        self.assertEqual(results['s1'].to_dict(), snapshot)
        output['from_result']['nested'][1]['key'] = 'changed'
        output['literal']['items'].append(2)
        self.assertEqual(args, original)
        self.assertEqual(results['s1'].to_dict(), snapshot)

    def test_plain_strings_and_result_data_not_reinterpreted(self):
        strings = ['s1.result.x', '{{s1.result.x}}', '$s1', 'text ${s1.result.x}']
        self.assertEqual(resolve_args(args={'strings': strings}, step_results={}), {'strings': strings})
        literal = {'$ref': 'missing.result.x'}
        self.assertEqual(resolve_args(args={'x': ref('s1.result.x')},
                                      step_results={'s1': source({'x': literal})}), {'x': literal})

    def test_input_types_and_modified_results(self):
        for results in ([], {'s1': {'ok': True}}, {1: source({})}):
            with self.subTest(results=results), self.assertRaises(BindingError):
                resolve_args(args={}, step_results=results)
        with self.assertRaises(BindingError):
            resolve_args(args=[], step_results={})
        result = source({'x': 1}); result.ok = 'true'
        with self.assertRaises(BindingError) as caught:
            resolve_args(args={'x': ref('s1.result.x')}, step_results={'s1': result})
        self.assertIsInstance(caught.exception.__cause__, ValueError)
        for value in (float('nan'), float('inf'), object()):
            with self.subTest(value=value), self.assertRaises(BindingError):
                resolve_args(args={'x': value}, step_results={})


if __name__ == '__main__':
    unittest.main()
