"""工具 payload.drop：提交投送任务（mode=simulated，异步设备的“提交”阶段）。

返回 status="submitted" 只表示任务已受理，不代表物资已投放。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "payload.drop",
    "description": "模拟向投放机构提交物资投送任务；submitted 仅表示已受理",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {
            "target_id": {"type": "string", "minLength": 1},
            "item": {"type": "string", "minLength": 1},
        },
        "required": ["target_id", "item"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "task_id": {"type": "string"},
            "status": {"type": "string"},
        },
        "required": ["task_id", "status"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟提交投送任务，不执行真实投放", "返回 submitted 仅表示受理"],
    "timeout_mode": "unsupported",
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    target_id = args["target_id"]
    item = args["item"]
    return {"task_id": f"drop-{target_id}-{item}", "status": "submitted"}
