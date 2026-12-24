"""D 模块：统一工具执行入口（规范第 7、10 节）。

``execute_tool(step) -> ToolResult``

行为约定：
- 固定八字段：step_id / tool_id / ok / result / error_type / error_msg /
  elapsed_ms / retryable；错误类型仅 timeout / bad_args / tool_error /
  not_found / rate_limit。
- 执行顺序：step 结构 → 工具白名单 → 故障注入 → 参数校验 → 执行 → 结果校验。
- 先白名单后故障：未知工具永远返回 not_found，不会被故障配置“劫持”。
- 每次只执行一次，不内部重试；重试与重规划由 A 负责。
- D 接收 A 已解析的参数，不解释 ``$ref`` 或条件；参数里仍含 ``$ref`` 时
  直接 bad_args，提示 A 先 resolve_args，避免把引用对象当真实参数执行。
- ``retry_policy.timeout_s`` 会被读取，但真实超时控制尚未实现
  （``TIMEOUT_ENFORCEMENT = "unsupported"``），不得把执行后耗时称为真实超时。
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any, Callable, Dict, List, Optional, Tuple

try:  # 支持在 rescue_agent/ 下直接运行，也支持作为包导入
    from fault_config import (
        MODE_BAD_ARGS,
        MODE_ONCE_TIMEOUT,
        MODE_ALWAYS_TIMEOUT,
        consume_fault,
    )
    from tool_registry import get_tool_handler, get_tool_meta_by_id, validate_value
except ImportError:  # pragma: no cover
    from .fault_config import (
        MODE_BAD_ARGS,
        MODE_ONCE_TIMEOUT,
        MODE_ALWAYS_TIMEOUT,
        consume_fault,
    )
    from .tool_registry import get_tool_handler, get_tool_meta_by_id, validate_value

CONTRACT_FIELDS: Tuple[str, ...] = (
    "step_id",
    "tool_id",
    "ok",
    "result",
    "error_type",
    "error_msg",
    "elapsed_ms",
    "retryable",
)

ERROR_TYPES = frozenset({"timeout", "bad_args", "tool_error", "not_found", "rate_limit"})

STEP_ID_FALLBACK = "unknown"
TOOL_ID_FALLBACK = ""

# 规范第 9 节：timeout_mode 只允许 enforced / unsupported。
TIMEOUT_ENFORCEMENT = "unsupported"


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000))


def _packet(
    step_id: str,
    tool_id: str,
    ok: bool,
    result: Any = None,
    error_type: Optional[str] = None,
    error_msg: Optional[str] = None,
    retryable: bool = False,
    started: Optional[float] = None,
) -> Dict[str, Any]:
    if error_type is not None and error_type not in ERROR_TYPES:
        raise AssertionError(f"illegal error_type: {error_type!r}")
    return {
        "step_id": step_id,
        "tool_id": tool_id,
        "ok": bool(ok),
        "result": result,
        "error_type": error_type,
        "error_msg": error_msg,
        "elapsed_ms": _elapsed_ms(started) if started is not None else 0,
        "retryable": bool(retryable),
    }


def _fail(
    step_id: str,
    tool_id: str,
    error_type: str,
    error_msg: str,
    retryable: bool = False,
    started: Optional[float] = None,
) -> Dict[str, Any]:
    return _packet(step_id, tool_id, False, None, error_type, error_msg, retryable, started)


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _find_unresolved_ref(value: Any, path: str = "args") -> Optional[str]:
    """递归查找未解析的引用对象，例如 {"$ref": "s1.result.x"}。"""
    if isinstance(value, Mapping):
        if "$ref" in value:
            return path
        for key, item in value.items():
            found = _find_unresolved_ref(item, f"{path}.{key}")
            if found is not None:
                return found
        return None
    if isinstance(value, list):
        for index, item in enumerate(value):
            found = _find_unresolved_ref(item, f"{path}[{index}]")
            if found is not None:
                return found
    return None


def _read_timeout_s(step: Mapping[str, Any]) -> Optional[float]:
    """读取 retry_policy.timeout_s（仅用于声明/记录，当前不强制执行）。"""
    policy = step.get("retry_policy")
    if not isinstance(policy, Mapping):
        return None
    value = policy.get("timeout_s")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _validate_args(tool_id: str, args: Mapping[str, Any]) -> Optional[str]:
    """按注册表中的 input_schema 校验真实参数；返回错误说明或 None。"""
    meta = get_tool_meta_by_id(tool_id)
    if meta is None:  # 理论上不可达：白名单已通过
        return f"tool meta missing for {tool_id}"
    try:
        validate_value(args, meta["input_schema"], "args")
    except ValueError as exc:
        return str(exc)
    return None


def _validate_result(tool_id: str, result: Mapping[str, Any]) -> Optional[str]:
    """按注册表中的 result_schema 校验工具返回；返回错误说明或 None。"""
    meta = get_tool_meta_by_id(tool_id)
    if meta is None:
        return f"tool meta missing for {tool_id}"
    try:
        validate_value(result, meta["result_schema"], "result")
    except ValueError as exc:
        return str(exc)
    return None


def execute_tool(step: Mapping[str, Any]) -> Dict[str, Any]:
    """执行一次工具调用，返回八字段 ToolResult；任何情况下不抛异常。"""
    started = time.perf_counter()

    if not isinstance(step, Mapping):
        return _fail("", "", "bad_args", "step must be an object", started=started)

    raw_step_id = step.get("step_id")
    raw_tool_id = step.get("tool_id")

    if not isinstance(raw_step_id, str) or not raw_step_id.strip():
        return _fail("", _text(raw_tool_id), "bad_args",
                     "step.step_id is required and must be a non-empty string", started=started)
    if not isinstance(raw_tool_id, str) or not raw_tool_id.strip():
        return _fail(raw_step_id, "", "bad_args",
                     "step.tool_id is required and must be a non-empty string", started=started)

    step_id, tool_id = raw_step_id, raw_tool_id

    # 1) 工具白名单：先于故障注入，未知工具不得消费故障配置。
    handler = get_tool_handler(tool_id)
    if handler is None:
        return _fail(step_id, tool_id, "not_found", f"tool not found: {tool_id}", started=started)

    # 2) 故障注入（按 step_id，与 args 无关）。
    fault_mode = consume_fault(step_id)
    if fault_mode == MODE_ONCE_TIMEOUT or fault_mode == MODE_ALWAYS_TIMEOUT:
        return _packet(step_id, tool_id, False, None, "timeout",
                       f"simulated timeout (mode={fault_mode})", True, started=started)
    if fault_mode == MODE_BAD_ARGS:
        return _fail(step_id, tool_id, "bad_args",
                     "simulated bad_args fault (mode=bad_args)", started=started)

    # 3) 参数必须是对象，且不能残留 $ref。
    args = step.get("args")
    if not isinstance(args, Mapping):
        return _fail(step_id, tool_id, "bad_args",
                     "step.args must be an object (A must resolve refs before calling)",
                     started=started)
    ref_path = _find_unresolved_ref(args)
    if ref_path is not None:
        return _fail(step_id, tool_id, "bad_args",
                     f"{ref_path} still contains $ref; A must resolve_args() before calling",
                     started=started)

    # 4) 按元信息中的 input_schema 校验真实参数。
    arg_error = _validate_args(tool_id, args)
    if arg_error is not None:
        return _fail(step_id, tool_id, "bad_args", arg_error, started=started)

    # 5) 执行（工具用 ValueError 表示参数问题，其余异常为 tool_error）。
    try:
        raw_result = handler(args)
    except ValueError as exc:
        return _fail(step_id, tool_id, "bad_args", f"invalid arguments: {exc}", started=started)
    except Exception as exc:  # 文件系统错误等
        return _fail(step_id, tool_id, "tool_error",
                     f"{type(exc).__name__}: {exc}", started=started)

    if not isinstance(raw_result, Mapping):
        return _fail(step_id, tool_id, "tool_error",
                     f"tool returned non-object: {type(raw_result).__name__}", started=started)

    # 6) 结果必须符合 result_schema，防止工具悄悄改结构。
    result_error = _validate_result(tool_id, raw_result)
    if result_error is not None:
        return _fail(step_id, tool_id, "tool_error",
                     f"tool result violates result_schema: {result_error}", started=started)

    return _packet(step_id, tool_id, True, dict(raw_result), started=started)


if __name__ == "__main__":
    import json

    demo = {
        "step_id": "s1",
        "tool_id": "rescue.search",
        "args": {"area_id": "area_a"},
        "depends_on": [],
        "condition": None,
        "retry_policy": {"max_retry": 1, "timeout_s": 10},
        "status": "pending",
    }
    print("timeout_enforcement:", TIMEOUT_ENFORCEMENT)
    print(json.dumps(execute_tool(demo), ensure_ascii=False, allow_nan=False))
