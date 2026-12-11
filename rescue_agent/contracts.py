"""ABCD v1.0 共享契约。仅校验数据形状，不执行计划语义或工具逻辑。"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, fields
from datetime import datetime
from enum import Enum
from types import UnionType
from typing import Any, ClassVar, get_args, get_origin, get_type_hints


class PlanStatus(str, Enum):
    PENDING = 'pending'
    RUNNING = 'running'
    DONE = 'done'
    PARTIAL = 'partial'
    FAILED = 'failed'


class StepStatus(str, Enum):
    PENDING = 'pending'
    RUNNING = 'running'
    DONE = 'done'
    FAILED = 'failed'
    SKIPPED = 'skipped'


class ToolError(str, Enum):
    TIMEOUT = 'timeout'
    BAD_ARGS = 'bad_args'
    TOOL_ERROR = 'tool_error'
    NOT_FOUND = 'not_found'
    RATE_LIMIT = 'rate_limit'


class EventType(str, Enum):
    PLAN = 'plan'
    CALL = 'call'
    RESULT = 'result'
    REPLAN = 'replan'
    FINAL = 'final'


class ToolMode(str, Enum):
    REAL = 'real'
    SIMULATED = 'simulated'


class TimeoutMode(str, Enum):
    ENFORCED = 'enforced'
    UNSUPPORTED = 'unsupported'


class ModelOutputError(Exception):
    pass


class PlanningError(Exception):
    pass


class PlanValidationError(Exception):
    pass


class BindingError(Exception):
    pass


def _fail(path, reason):
    raise ValueError(f'{path}: {reason}')


def _json_copy(value, path):
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            _fail(path, '必须是有限数')
        return value
    if isinstance(value, ResultReference):
        return value.to_dict()
    if type(value) is list:
        return [_json_copy(v, f'{path}[{i}]') for i, v in enumerate(value)]
    if type(value) is dict:
        if any(type(k) is not str for k in value):
            _fail(path, 'JSON 对象键必须是字符串')
        return {k: _json_copy(v, f'{path}.{k}') for k, v in value.items()}
    _fail(path, '必须是 JSON 值')


def _decode(value, annotation, path):
    origin = get_origin(annotation)
    if origin is UnionType:
        for option in get_args(annotation):
            try:
                return _decode(value, option, path)
            except ValueError:
                pass
        _fail(path, f'不符合 {annotation}')
    if annotation is Any:
        return _json_copy(value, path)
    if annotation is type(None):
        if value is not None:
            _fail(path, '必须为 null')
        return None
    if origin is list:
        if type(value) is not list:
            _fail(path, '必须是数组')
        return [_decode(v, get_args(annotation)[0], f'{path}[{i}]') for i, v in enumerate(value)]
    if origin is dict:
        if type(value) is not dict or any(type(k) is not str for k in value):
            _fail(path, '必须是字符串键对象')
        return {k: _decode(v, get_args(annotation)[1], f'{path}.{k}') for k, v in value.items()}
    if isinstance(annotation, type) and issubclass(annotation, Contract):
        if isinstance(value, annotation):
            value = value.to_dict()
        return annotation._from_dict(value, path)
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        if type(value) is not str and type(value) is not annotation:
            _fail(path, '必须是枚举字符串')
        try:
            return annotation(value)
        except ValueError:
            _fail(path, f'非法枚举值 {value!r}')
    if type(value) is not annotation:
        _fail(path, f'必须是 {annotation.__name__}')
    if annotation is float and not math.isfinite(value):
        _fail(path, '必须是有限数')
    return value


def _encode(value):
    if isinstance(value, Contract):
        return value.to_dict()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, list):
        return [_encode(v) for v in value]
    if isinstance(value, dict):
        return {k: _encode(v) for k, v in value.items()}
    return value


@dataclass
class Contract:
    _aliases: ClassVar[dict[str, str]] = {}

    def __post_init__(self):
        hints = get_type_hints(type(self))
        for field in fields(self):
            path = f'{type(self).__name__}.{self._aliases.get(field.name, field.name)}'
            setattr(self, field.name, _decode(getattr(self, field.name), hints[field.name], path))
        self._validate(type(self).__name__)

    def _validate(self, path):
        pass

    @classmethod
    def _from_dict(cls, data, path):
        if type(data) is not dict:
            _fail(path, '必须是对象')
        names = {cls._aliases.get(f.name, f.name): f.name for f in fields(cls)}
        for key in data:
            if key not in names:
                _fail(f'{path}.{key}', '契约外字段')
        for key in names:
            if key not in data:
                _fail(f'{path}.{key}', '缺少必填字段')
        hints = get_type_hints(cls)
        values = {name: _decode(data[key], hints[name], f'{path}.{key}') for key, name in names.items()}
        try:
            obj = cls(**values)
        except ValueError as exc:
            message = str(exc)
            prefix = cls.__name__
            if message.startswith(prefix):
                raise ValueError(path + message[len(prefix):]) from exc
            raise
        obj._validate(path)
        return obj

    @classmethod
    def from_dict(cls, data):
        return cls._from_dict(data, cls.__name__)

    def to_dict(self):
        data = {self._aliases.get(f.name, f.name): _encode(getattr(self, f.name)) for f in fields(self)}
        # 重建校验修改后的对象，再独立拷贝输出。
        type(self).from_dict(data)
        return _json_copy(data, type(self).__name__)

    @classmethod
    def from_json(cls, text):
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    _fail(f'{cls.__name__}.{key}', 'JSON 重复键')
                result[key] = value
            return result
        def constant(value):
            _fail(cls.__name__, f'非法 JSON 数值 {value}')
        try:
            data = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
        except (json.JSONDecodeError, TypeError) as exc:
            _fail(cls.__name__, f'JSON 解析失败：{exc}')
        return cls.from_dict(data)

    def to_json(self):
        return json.dumps(self.to_dict(), ensure_ascii=False, allow_nan=False)


@dataclass
class ResultReference(Contract):
    ref: str
    _aliases: ClassVar[dict[str, str]] = {'ref': '$ref'}


@dataclass
class Condition(Contract):
    op: str
    value: ResultReference

    def _validate(self, path):
        if self.op != 'not_null':
            _fail(f'{path}.op', '只支持 not_null')


@dataclass
class RetryPolicy(Contract):
    max_retry: int
    timeout_s: int | float

    def _validate(self, path):
        if self.max_retry < 0:
            _fail(f'{path}.max_retry', '必须非负')
        if self.timeout_s <= 0:
            _fail(f'{path}.timeout_s', '必须为有限正数')


@dataclass
class PlanStep(Contract):
    step_id: str
    tool_id: str
    args: dict[str, Any]
    depends_on: list[str]
    condition: Condition | None
    retry_policy: RetryPolicy
    status: StepStatus

    def _validate(self, path):
        def check(value, location):
            if isinstance(value, dict):
                if '$ref' in value:
                    ResultReference._from_dict(value, location)
                else:
                    for key, item in value.items():
                        check(item, f'{location}.{key}')
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    check(item, f'{location}[{index}]')
        check(self.args, f'{path}.args')


@dataclass
class Plan(Contract):
    plan_version: str
    objective: str
    status: PlanStatus
    steps: list[PlanStep]
    replan_reason: str


@dataclass
class ToolMeta(Contract):
    tool_id: str
    description: str
    mode: ToolMode
    input_schema: dict[str, Any]
    result_schema: dict[str, Any]
    side_effects: list[str]
    timeout_mode: TimeoutMode


@dataclass
class ToolCatalog(Contract):
    schema_version: str
    tools: list[ToolMeta]


@dataclass
class ToolResult(Contract):
    step_id: str
    tool_id: str
    ok: bool
    result: dict[str, Any] | None
    error_type: ToolError | None
    error_msg: str | None
    elapsed_ms: int | float
    retryable: bool

    def _validate(self, path):
        if self.elapsed_ms < 0:
            _fail(f'{path}.elapsed_ms', '必须非负')
        if self.ok:
            if self.result is None:
                _fail(f'{path}.result', '成功时必须为对象')
            if self.error_type is not None or self.error_msg is not None:
                _fail(f'{path}.error_type/error_msg', '成功时错误字段必须为 null')
        else:
            if self.result is not None:
                _fail(f'{path}.result', '失败时必须为 null')
            if self.error_type is None or self.error_msg is None or not self.error_msg.strip():
                _fail(f'{path}.error_type/error_msg', '失败时必须有错误类型和非空说明')


@dataclass
class EventLog(Contract):
    ts: str
    event: EventType
    plan_version: str | None
    step_id: str | None
    input: dict[str, Any] | None
    output: dict[str, Any] | None
    decision: str | None
    cost: dict[str, Any] | None

    def _validate(self, path):
        if not re.fullmatch(
            r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?'
            r'(?:Z|[+-]\d{2}:\d{2})', self.ts
        ):
            _fail(f'{path}.ts', '必须是包含具体时间和时区的 ISO 时间戳')
        try:
            timestamp = datetime.fromisoformat(self.ts)
            if timestamp.utcoffset() is None:
                _fail(f'{path}.ts', '必须包含时区')
        except ValueError:
            _fail(f'{path}.ts', '必须是有效的带时区 ISO 时间戳')
        if self.event in (EventType.PLAN, EventType.FINAL) and self.step_id is not None:
            _fail(f'{path}.step_id', '非步骤级事件必须为 null')
        if self.event in (EventType.CALL, EventType.RESULT) and self.step_id is None:
            _fail(f'{path}.step_id', '步骤级事件必须有步骤 ID')
        if self.plan_version is None and (self.event not in (EventType.PLAN, EventType.FINAL) or not self.decision):
            _fail(f'{path}.plan_version', '仅版本无法识别的计划拒绝事件允许 null，并须说明原因')


@dataclass
class RunContext:
    run_id: str
    plan: Plan
    step_results: dict[str, ToolResult]
    step_call_counts: dict[str, int]
    replan_count: int
    total_tool_calls: int


@dataclass
class RunResult(Contract):
    run_id: str
    objective: str
    status: PlanStatus
    answer: str | None
    plan_version: str
    step_statuses: dict[str, StepStatus]
    unfinished_steps: list[str]
    log_path: str

    def _validate(self, path):
        if self.status not in (PlanStatus.DONE, PlanStatus.PARTIAL, PlanStatus.FAILED):
            _fail(f'{path}.status', '最终结果只允许 done、partial、failed')
