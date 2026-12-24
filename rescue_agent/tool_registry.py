"""D 模块：工具注册表与元信息（ToolMeta）。

对应《无人化救援系统 ABCD 统一接口规范 v1.0》第 8、9、10 节。

- ``get_tool_meta()`` 返回 B/C/A 共用的工具快照；``schema_version`` 是契约版本。
- 执行器直接使用这里的 ``input_schema`` 校验 A 已解析的真实参数，保证
  “元信息”和“实际参数检查”同源，不会各写一套。
- 救援工具为 ``simulated``，必须显式标注；真实超时控制尚未实现，所有工具
  的 ``timeout_mode`` 均为 ``unsupported``（执行器只读取 timeout_s，不强制）。
- 工具实现约定用 ``ValueError`` 表示“参数问题”（执行器映射为 bad_args），
  其余异常由执行器兜底为 tool_error。
"""

from __future__ import annotations

import copy
import math
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

SCHEMA_VERSION = "1.0"

VALID_MODES: Tuple[str, ...] = ("real", "simulated")
VALID_TIMEOUT_MODES: Tuple[str, ...] = ("enforced", "unsupported")

REQUIRED_META_KEYS: Tuple[str, ...] = (
    "tool_id",
    "description",
    "mode",
    "input_schema",
    "result_schema",
    "side_effects",
    "timeout_mode",
)


# ---------------------------------------------------------------------------
# 元信息校验
# ---------------------------------------------------------------------------
def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _validate_schema(schema: Any, where: str) -> None:
    _require(isinstance(schema, Mapping), f"{where} 必须是对象")
    _require(schema.get("type") == "object", f"{where}.type 必须是 object")
    _require(isinstance(schema.get("properties"), Mapping), f"{where}.properties 必须是对象")
    required = schema.get("required")
    _require(isinstance(required, list) and all(isinstance(k, str) for k in required),
             f"{where}.required 必须是字符串数组")
    _require(schema.get("additionalProperties") is False,
             f"{where}.additionalProperties 必须是 false")
    for name, subschema in schema["properties"].items():
        _require(isinstance(name, str) and name, f"{where}.properties 的键必须是非空字符串")
        _require(isinstance(subschema, Mapping), f"{where}.properties.{name} 必须是对象")
        _require("type" in subschema, f"{where}.properties.{name} 缺少 type")


def validate_meta(meta: Mapping[str, Any]) -> None:
    """注册前校验元信息，避免不完整条目流入 B/C/A 的快照。"""
    _require(isinstance(meta, Mapping), "meta 必须是对象")
    missing = [key for key in REQUIRED_META_KEYS if key not in meta]
    _require(not missing, f"meta 缺少字段: {missing}")

    tool_id = meta["tool_id"]
    _require(isinstance(tool_id, str) and tool_id.strip(), "tool_id 必须是非空字符串")
    _require("." in tool_id, f"tool_id 必须采用“领域.动作”格式: {tool_id!r}")

    description = meta["description"]
    _require(isinstance(description, str) and description.strip(), "description 必须是非空字符串")
    _require(meta["mode"] in VALID_MODES, f"mode 只允许 {VALID_MODES}")
    _require(meta["timeout_mode"] in VALID_TIMEOUT_MODES, f"timeout_mode 只允许 {VALID_TIMEOUT_MODES}")

    effects = meta["side_effects"]
    _require(isinstance(effects, list) and all(isinstance(item, str) for item in effects),
             "side_effects 必须是字符串数组")

    _validate_schema(meta["input_schema"], "input_schema")
    _validate_schema(meta["result_schema"], "result_schema")


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------
TOOL_METAS: Dict[str, Dict[str, Any]] = {}
TOOL_HANDLERS: Dict[str, Callable[[Mapping[str, Any]], Dict[str, Any]]] = {}


def register_tool(
    meta: Mapping[str, Any],
    handler: Callable[[Mapping[str, Any]], Dict[str, Any]],
) -> None:
    """登记一个工具；重复 tool_id 直接报错，防止后注册覆盖先注册。"""
    validate_meta(meta)
    tool_id = meta["tool_id"]
    _require(tool_id not in TOOL_METAS, f"duplicate tool_id: {tool_id}")
    _require(callable(handler), f"handler 必须可调用: {tool_id}")
    TOOL_METAS[tool_id] = copy.deepcopy(dict(meta))
    TOOL_HANDLERS[tool_id] = handler


def get_tool_meta() -> Dict[str, Any]:
    """返回当前工具快照（深拷贝，调用方修改不会污染注册表）。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "tools": [copy.deepcopy(TOOL_METAS[key]) for key in TOOL_METAS],
    }


def get_tool_meta_by_id(tool_id: str) -> Optional[Dict[str, Any]]:
    """按 tool_id 取单条元信息（深拷贝），不存在返回 None。"""
    meta = TOOL_METAS.get(tool_id)
    return copy.deepcopy(meta) if meta is not None else None


def get_tool_handler(tool_id: str) -> Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]]:
    return TOOL_HANDLERS.get(tool_id)


def list_tool_ids() -> Tuple[str, ...]:
    return tuple(TOOL_METAS)


# ---------------------------------------------------------------------------
# JSON Schema 子集校验（执行器使用同一份实现）
# ---------------------------------------------------------------------------
def _type_ok(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        return True if isinstance(value, int) else math.isfinite(value)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "object":
        return isinstance(value, Mapping)
    if expected == "array":
        return isinstance(value, list)
    if expected == "null":
        return value is None
    return False


def validate_value(value: Any, schema: Mapping[str, Any], path: str = "args") -> None:
    """按元信息里的 JSON Schema 子集校验值；失败抛 ValueError。

    项目扩展：``minLength >= 1`` 的字符串同时要求“去空白后非空”，
    用于拒绝纯空白路径 / 区域编号（规范第 9 节明确要求补充去空白检查）。
    """
    if not isinstance(schema, Mapping):
        raise ValueError(f"{path} 的 schema 非法")

    declared = schema.get("type")
    if declared is not None:
        allowed: Sequence[str] = declared if isinstance(declared, list) else [declared]
        if not any(_type_ok(value, expected) for expected in allowed):
            raise ValueError(
                f"{path} 类型应为 {list(allowed)}，实际为 {type(value).__name__}"
            )

    if value is None:
        return

    if isinstance(value, str):
        min_length = schema.get("minLength")
        if min_length is not None and len(value) < min_length:
            raise ValueError(f"{path} 长度必须不少于 {min_length}")
        if min_length and not value.strip():
            raise ValueError(f"{path} 不得为空白字符串")
        return

    if isinstance(value, Mapping):
        properties = schema.get("properties") or {}
        for name in schema.get("required") or []:
            if name not in value:
                raise ValueError(f"{path} 缺少必填参数 {name}")
        if schema.get("additionalProperties") is False:
            extra = [key for key in value if key not in properties]
            if extra:
                raise ValueError(f"{path} 含未声明参数: {extra}")
        for name, subschema in properties.items():
            if name in value:
                validate_value(value[name], subschema, f"{path}.{name}")
        return

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = schema.get("minimum")
        if minimum is not None and value < minimum:
            raise ValueError(f"{path} 必须不小于 {minimum}")


# ---------------------------------------------------------------------------
# 首批工具（规范第 8 节）
# 救援工具为 simulated：不访问真实设备，返回确定性模拟数据。
# ---------------------------------------------------------------------------
# 支持两种启动方式：在 rescue_agent/ 下直接运行，或作为包导入（python -m rescue_agent...）。
try:  # pragma: no cover - 导入兼容
    from tools.calc_tools import calc_eval
    from tools.file_tools import file_write
    from tools.rescue_tools import rescue_search, rescue_verify_target
except ImportError:  # pragma: no cover
    from .tools.calc_tools import calc_eval
    from .tools.file_tools import file_write
    from .tools.rescue_tools import rescue_search, rescue_verify_target

_CALC_META: Dict[str, Any] = {
    "tool_id": "calc.eval",
    "description": "四则运算求值，支持 + - * /、括号和一元正负号；用于基础回归",
    "mode": "real",
    "input_schema": {
        "type": "object",
        "properties": {"expr": {"type": "string", "minLength": 1}},
        "required": ["expr"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {"value": {"type": "number"}},
        "required": ["value"],
        "additionalProperties": False,
    },
    "side_effects": [],
    "timeout_mode": "unsupported",
}

_FILE_META: Dict[str, Any] = {
    "tool_id": "file.write",
    "description": "UTF-8 覆盖写入文本文件；content 允许显式空字符串",
    "mode": "real",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "minLength": 1},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "bytes_written": {"type": "integer", "minimum": 0},
        },
        "required": ["path", "bytes_written"],
        "additionalProperties": False,
    },
    "side_effects": ["覆盖目标文件", "不自动创建父目录"],
    "timeout_mode": "unsupported",
}

_RESCUE_SEARCH_META: Dict[str, Any] = {
    "tool_id": "rescue.search",
    "description": "模拟无人机搜索指定区域，返回疑似目标编号；未发现目标时返回 null",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {"area_id": {"type": "string", "minLength": 1}},
        "required": ["area_id"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "area_id": {"type": "string"},
            "candidate_target_id": {"type": ["string", "null"]},
        },
        "required": ["area_id", "candidate_target_id"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟搜索，不访问真实设备", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}

_RESCUE_VERIFY_META: Dict[str, Any] = {
    "tool_id": "rescue.verify_target",
    "description": "模拟复核指定目标，返回是否确认；不访问真实设备",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {"target_id": {"type": "string", "minLength": 1}},
        "required": ["target_id"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "target_id": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["target_id", "confirmed"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟复核，不访问真实设备", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}

for _meta, _handler in (
    (_CALC_META, calc_eval),
    (_FILE_META, file_write),
    (_RESCUE_SEARCH_META, rescue_search),
    (_RESCUE_VERIFY_META, rescue_verify_target),
):
    register_tool(_meta, _handler)


# 扩展工具：每个工具一个文件，统一导出 TOOL_META 与 handle。
try:  # 支持两种启动方式：在 rescue_agent/ 下直接运行，或作为包导入
    from tools.extra_tools import EXTRA_TOOLS
except ImportError:  # pragma: no cover
    from .tools.extra_tools import EXTRA_TOOLS

for _extra_meta, _extra_handler in EXTRA_TOOLS:
    register_tool(_extra_meta, _extra_handler)
