"""结果引用与条件求值；不执行工具或修改运行状态。"""
from __future__ import annotations

import math

from .contracts import BindingError, Condition, ResultReference, ToolResult


def _error(position, reference, reason):
    raise BindingError(f'{position}: 引用 {reference!r}: {reason}')


def _check_results(step_results):
    if type(step_results) is not dict:
        raise BindingError('step_results: 必须是字典')
    for key, result in step_results.items():
        if type(key) is not str or not isinstance(result, ToolResult):
            raise BindingError(f'step_results[{key!r}]: 必须是字符串键和 ToolResult 值')


def _copy_json(value, position, reference=None):
    """复制 JSON 数据，不解释其中可能出现的引用文本或对象。"""
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if type(value) is list:
        return [_copy_json(item, f'{position}[{index}]', reference)
                for index, item in enumerate(value)]
    if type(value) is dict and all(type(key) is str for key in value):
        return {key: _copy_json(item, f'{position}[{key!r}]', reference)
                for key, item in value.items()}
    _error(position, reference, '必须是严格 JSON 值（字符串键、有限数值）')


def _parse_reference(value, position):
    """纯语法检查，返回字符串路径段；供执行期及计划校验共同使用。"""
    raw_ref = value.get('$ref') if isinstance(value, dict) else value
    try:
        ref = ResultReference.from_dict(value).ref
    except ValueError as exc:
        raise BindingError(f'{position}: 引用 {raw_ref!r}: {exc}') from exc
    parts = ref.split('.')
    if (len(parts) < 3 or parts[1] != 'result' or any(not part for part in parts)
            or '[' in ref or ']' in ref):
        _error(position, ref, '路径必须为 步骤ID.result.字段名[.字段名...]，不允许空段或方括号')
    return parts


def _resolve_reference(value, step_results, position):
    parts = _parse_reference(value, position)
    ref = value['$ref']
    # 每段仅作为字符串字典键；任何内容都不会作为 Python 表达式执行。
    source_id = parts[0]
    if source_id not in step_results:
        _error(position, ref, f'步骤 {source_id!r} 不存在')
    result = step_results[source_id]
    if result.step_id != source_id:
        _error(position, ref, f'ToolResult.step_id={result.step_id!r} 与 {source_id!r} 不一致')
    try:
        snapshot = result.to_dict()
    except ValueError as exc:
        raise BindingError(f'{position}: 引用 {ref!r}: 工具结果契约错误：{exc}') from exc
    if snapshot['ok'] is not True:
        _error(position, ref, '源步骤未成功（ok 不为 true）')
    current = snapshot['result']
    for key in parts[2:]:
        if type(current) is not dict:
            _error(position, ref, f'无法读取键 {key!r}：中间值不是字典，不支持数组索引或属性访问')
        if key not in current:
            _error(position, ref, f'路径缺少字段 {key!r}')
        current = current[key]
    return _copy_json(current, position, ref)


def resolve_args(*, args: dict, step_results: dict[str, ToolResult]) -> dict:
    """返回解析后的独立 JSON 参数对象；不存在的引用抛 BindingError。"""
    if type(args) is not dict:
        raise BindingError('args: 必须是字典')
    _check_results(step_results)

    def walk(value, position):
        if type(value) is dict:
            if '$ref' in value:
                return _resolve_reference(value, step_results, position)
            if any(type(key) is not str for key in value):
                _error(position, None, 'JSON 对象键必须是字符串')
            return {key: walk(item, f'{position}[{key!r}]') for key, item in value.items()}
        if type(value) is list:
            return [walk(item, f'{position}[{index}]') for index, item in enumerate(value)]
        return _copy_json(value, position)

    resolved = walk(args, 'args')
    if type(resolved) is not dict:
        _error('args', args.get('$ref'), '参数根对象解析后必须仍是字典')
    return resolved


def evaluate_condition(*, condition: dict | None,
                       step_results: dict[str, ToolResult]) -> bool:
    """仅支持 not_null；False 是正常分支，BindingError 是求值错误。"""
    if condition is None:
        return True
    _check_results(step_results)
    try:
        parsed = Condition.from_dict(condition)
    except ValueError as exc:
        raw_ref = condition.get('value') if isinstance(condition, dict) else condition
        raise BindingError(f'condition: 引用 {raw_ref!r}: {exc}') from exc
    value = _resolve_reference(parsed.value.to_dict(), step_results, 'condition.value')
    return value is not None
