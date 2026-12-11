"""执行前静态校验，不执行工具、求值引用或推进状态。

支持 input_schema 子集：type、properties、required、additionalProperties(bool)、
items(单 schema)、minLength、minimum；title/description 为说明字段。
拒绝其他关键字。根必须是 object 且显式 additionalProperties=false；
嵌套对象缺省 additionalProperties=true，遵循 JSON Schema 默认行为。
项目 Schema 扩展：minLength>=1 的字符串除长度外还必须 strip() 后非空。
引用对象暂缓真实值约束，仍检查路径、源步骤及直接依赖声明。
"""
from __future__ import annotations

import math

from .binding import _copy_json, _parse_reference
from .contracts import BindingError, Plan, PlanValidationError, ToolCatalog


_TYPES = {'object', 'array', 'string', 'integer', 'number', 'boolean', 'null'}
_KEYWORDS = {'type', 'properties', 'required', 'additionalProperties', 'items',
             'minLength', 'minimum', 'title', 'description'}


def _fail(path, reason):
    raise PlanValidationError(f'{path}: {reason}')


def _schema_types(schema):
    value = schema.get('type')
    return set(value) if isinstance(value, list) else ({value} if value else set())


def _check_schema(schema, path, *, root=False):
    if type(schema) is not dict:
        _fail(path, 'Schema 必须是对象，不支持布尔 Schema')
    for key in schema:
        if key not in _KEYWORDS:
            _fail(f'{path}.{key}', '不支持的 Schema 关键字')
    if 'type' in schema:
        value = schema['type']
        values = value if type(value) is list else [value]
        if (not values or any(type(v) is not str or v not in _TYPES for v in values)
                or len(values) != len(set(values))):
            _fail(f'{path}.type', '必须是受支持类型或不重复的非空类型列表')
    if root and (schema.get('type') != 'object' or schema.get('additionalProperties') is not False):
        _fail(path, '工具 input_schema 根必须声明 type=object、additionalProperties=false')
    for key in ('title', 'description'):
        if key in schema and type(schema[key]) is not str:
            _fail(f'{path}.{key}', '必须是字符串')
    if 'additionalProperties' in schema and type(schema['additionalProperties']) is not bool:
        _fail(f'{path}.additionalProperties', '只支持布尔值')
    if 'properties' in schema:
        if type(schema['properties']) is not dict:
            _fail(f'{path}.properties', '必须是对象')
        for key, child in schema['properties'].items():
            _check_schema(child, f'{path}.properties[{key!r}]')
    if 'required' in schema:
        required = schema['required']
        if (type(required) is not list or any(type(k) is not str for k in required)
                or len(required) != len(set(required))):
            _fail(f'{path}.required', '必须是不重复的字符串数组')
    if 'items' in schema:
        _check_schema(schema['items'], f'{path}.items')
    if 'minLength' in schema:
        length = schema['minLength']
        if type(length) is not int or length < 0:
            _fail(f'{path}.minLength', '必须是非负整数，拒绝 bool')
    if 'minimum' in schema:
        value = schema['minimum']
        if (type(value) not in (int, float)
                or (type(value) is float and not math.isfinite(value))):
            _fail(f'{path}.minimum', '必须是有限数，拒绝 bool')


def _matches(value, kind):
    return {
        'object': type(value) is dict,
        'array': type(value) is list,
        'string': type(value) is str,
        'integer': type(value) is int,
        'number': type(value) in (int, float),
        'boolean': type(value) is bool,
        'null': value is None,
    }[kind]


def _check_value(value, schema, path, *, allow_references=True):
    if allow_references and type(value) is dict and '$ref' in value:
        return  # 引用语法与依赖已独立检查，真实值留到执行期。
    kinds = _schema_types(schema)
    if kinds and not any(_matches(value, kind) for kind in kinds):
        _fail(path, f'字面值类型不符合 {sorted(kinds)}')
    if type(value) is dict:
        properties = schema.get('properties', {})
        for key in schema.get('required', []):
            if key not in value:
                _fail(f'{path}[{key!r}]', '缺少必填参数')
        for key, item in value.items():
            if key not in properties and schema.get('additionalProperties', True) is False:
                _fail(f'{path}[{key!r}]', '不允许契约外参数')
            _check_value(item, properties.get(key, {}), f'{path}[{key!r}]',
                         allow_references=allow_references)
    elif type(value) is list and 'items' in schema:
        for index, item in enumerate(value):
            _check_value(item, schema['items'], f'{path}[{index}]',
                         allow_references=allow_references)
    elif type(value) is str and 'minLength' in schema:
        minimum = schema['minLength']
        if len(value) < minimum:
            _fail(path, f'字符串长度小于 minLength={minimum}')
        if minimum >= 1 and not value.strip():
            _fail(path, '项目 minLength 扩展：字符串去空白后不能为空')
    elif type(value) in (int, float) and 'minimum' in schema:
        if value < schema['minimum']:
            _fail(path, f'数值小于 minimum={schema["minimum"]}')


def _check_references(value, path, step, steps):
    if type(value) is dict:
        if '$ref' in value:
            try:
                parts = _parse_reference(value, path)
            except BindingError as exc:
                raise PlanValidationError(str(exc)) from exc
            source = parts[0]
            if source not in steps:
                _fail(path, f'引用 {value["$ref"]!r} 的源步骤 {source!r} 不存在')
            if source not in step.depends_on:
                _fail(path, f'引用 {value["$ref"]!r} 的源步骤 {source!r} 未在 depends_on 声明')
        else:
            for key, child in value.items():
                _check_references(child, f'{path}[{key!r}]', step, steps)
    elif type(value) is list:
        for index, child in enumerate(value):
            _check_references(child, f'{path}[{index}]', step, steps)


def validate_plan(*, plan: Plan, tool_meta: dict) -> None:
    """合法返回 None；静态契约、图或参数错误抛 PlanValidationError。"""
    if not isinstance(plan, Plan):
        _fail('plan', '必须是 Plan 对象')
    try:
        snapshot = Plan.from_dict(plan.to_dict())
    except ValueError as exc:
        raise PlanValidationError(f'plan: {exc}') from exc
    try:
        catalog = ToolCatalog.from_dict(tool_meta)
    except ValueError as exc:
        raise PlanValidationError(f'tool_meta: {exc}') from exc

    tools = {}
    for index, tool in enumerate(catalog.tools):
        path = f'tool_meta.tools[{index}]({tool.tool_id})'
        if tool.tool_id in tools:
            _fail(f'{path}.tool_id', '重复工具 ID')
        tools[tool.tool_id] = tool
        _check_schema(tool.input_schema, f'{path}.input_schema', root=True)

    steps = {}
    positions = {}
    for index, step in enumerate(snapshot.steps):
        path = f'steps[{index}]({step.step_id})'
        if step.step_id in steps:
            _fail(f'{path}.step_id', '重复步骤 ID')
        steps[step.step_id] = step
        positions[step.step_id] = path
    for step in snapshot.steps:
        path = positions[step.step_id]
        if step.tool_id not in tools:
            _fail(f'{path}.tool_id', f'未知工具 {step.tool_id!r}')
        if len(step.depends_on) != len(set(step.depends_on)):
            _fail(f'{path}.depends_on', '重复依赖')
        for dependency in step.depends_on:
            if dependency == step.step_id:
                _fail(f'{path}.depends_on', '不允许自依赖')
            if dependency not in steps:
                _fail(f'{path}.depends_on', f'不存在的步骤 {dependency!r}')
        _check_references(step.args, f'{path}.args', step, steps)
        if step.condition is not None:
            _check_references(step.condition.to_dict(), f'{path}.condition', step, steps)
        _check_value(step.args, tools[step.tool_id].input_schema, f'{path}.args')

    remaining = {key: set(step.depends_on) for key, step in steps.items()}
    while remaining:
        ready = {key for key, dependencies in remaining.items() if not dependencies}
        if not ready:
            _fail('plan.steps.depends_on', f'循环依赖，未能拓扑消除的步骤：{sorted(remaining)}')
        remaining = {key: dependencies - ready for key, dependencies in remaining.items()
                     if key not in ready}


def validate_tool_args(*, args: dict, input_schema: dict) -> None:
    """校验解析后的真实 JSON 参数；其中的 $ref 只是数据，不暂缓类型检查。"""
    try:
        values = _copy_json(args, 'args')
        schema = _copy_json(input_schema, 'input_schema')
    except BindingError as exc:
        raise PlanValidationError(str(exc)) from exc
    if type(values) is not dict:
        _fail('args', '必须是对象')
    _check_schema(schema, 'input_schema', root=True)
    _check_value(values, schema, 'args', allow_references=False)
