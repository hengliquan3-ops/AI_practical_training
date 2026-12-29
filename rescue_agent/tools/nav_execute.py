"""工具 nav.execute：提交航线任务（mode=simulated，异步设备的“提交”阶段）。

明确：返回 status="submitted" 只表示任务已受理，不代表已经到达。
真实异步设备需另配查询工具（nav.status），本版不包含。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "nav.execute",
    "description": "模拟向飞控提交航线任务；submitted 仅表示已受理，不代表到达",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {"route_id": {"type": "string", "minLength": 1}},
        "required": ["route_id"],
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
    "side_effects": ["模拟提交航线任务，不执行真实飞行", "返回 submitted 仅表示受理"],
    "timeout_mode": "unsupported",
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    route_id = args["route_id"]
    return {"task_id": f"nav-{route_id}", "status": "submitted"}
