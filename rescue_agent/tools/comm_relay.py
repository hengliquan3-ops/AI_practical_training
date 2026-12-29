"""工具 comm.relay：部署通信中继（mode=simulated，异步设备的“提交”阶段）。

返回 status="submitted" 只表示任务已受理，不代表中继已建立。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "comm.relay",
    "description": "模拟提交通信中继部署任务；submitted 仅表示已受理",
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
            "task_id": {"type": "string"},
            "status": {"type": "string"},
        },
        "required": ["task_id", "status"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟提交中继任务，不执行真实通信部署", "返回 submitted 仅表示受理"],
    "timeout_mode": "unsupported",
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    area_id = args["area_id"]
    return {"task_id": f"relay-{area_id}", "status": "submitted"}
