"""D 模块：故障配置与重置（规范第 10 节 D 部分）。

故障模式仅三种：``once_timeout``、``always_timeout``、``bad_args``。

- 默认无故障；配置与工具参数（args）完全解耦，只按 step_id 匹配。
- ``once_timeout`` 命中一次后销毁，计数 +1；``always_timeout`` 每次命中都保留。
- ``bad_args`` 表示“模拟工具拒绝参数”，用于验证 A/C 的换参数或重规划分支。
- ``reset_fault_state()`` 清除全部配置与计数，各用例互不影响。
- 仅由 ``tool_executor.execute_tool`` 在工具白名单校验通过之后调用
  ``consume_fault``，未知工具永远不会消费故障配置。
"""

from __future__ import annotations

import threading
from typing import Dict, Optional

MODE_ONCE_TIMEOUT = "once_timeout"
MODE_ALWAYS_TIMEOUT = "always_timeout"
MODE_BAD_ARGS = "bad_args"

FAULT_MODES = (MODE_ONCE_TIMEOUT, MODE_ALWAYS_TIMEOUT, MODE_BAD_ARGS)

_lock = threading.RLock()
_modes: Dict[str, str] = {}
_counts: Dict[str, int] = {}


def _require_step_id(step_id: object) -> str:
    if not isinstance(step_id, str) or not step_id.strip():
        raise ValueError("step_id must be a non-empty string")
    return step_id


def configure_fault(*, step_id: str, mode: str) -> None:
    """为指定 step_id 配置故障模式。

    Args:
        step_id: 计划中的步骤标识，例如 "s1"。
        mode:    once_timeout / always_timeout / bad_args。

    Raises:
        ValueError: step_id 非法或 mode 不在允许集合内。
    """
    _require_step_id(step_id)
    if mode not in FAULT_MODES:
        raise ValueError(f"mode must be one of {FAULT_MODES}, got {mode!r}")
    with _lock:
        _modes[step_id] = mode


def reset_fault_state() -> None:
    """清除全部故障配置与计数（幂等）。"""
    with _lock:
        _modes.clear()
        _counts.clear()


def clear_faults() -> None:
    """reset_fault_state() 的同义接口，便于阅读。"""
    reset_fault_state()


def get_fault_mode(step_id: str) -> Optional[str]:
    with _lock:
        return _modes.get(step_id)


def get_fault_count(step_id: str) -> int:
    """该 step_id 已被注入故障的次数；重置后为 0。"""
    with _lock:
        return _counts.get(step_id, 0)


def snapshot() -> Dict[str, object]:
    """返回 {"modes": {...}, "counts": {...}} 快照，便于演示与排错。"""
    with _lock:
        return {"modes": dict(_modes), "counts": dict(_counts)}


def consume_fault(step_id: str) -> Optional[str]:
    """判定本次调用是否注入故障；命中返回模式名，否则 None。

    仅供 tool_executor 在“工具白名单校验通过之后”调用。
    """
    if not isinstance(step_id, str) or not step_id:
        return None
    with _lock:
        mode = _modes.get(step_id)
        if mode is None:
            return None
        _counts[step_id] = _counts.get(step_id, 0) + 1
        if mode == MODE_ONCE_TIMEOUT:
            del _modes[step_id]
        return mode
