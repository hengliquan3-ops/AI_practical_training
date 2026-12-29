"""工具 agent.status：设备状态查询（mode=simulated）。

模拟多机管理：按设备编号返回电池、链路与载荷状态；不访问真实设备。
未知设备返回 tool_error（不猜状态）。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "agent.status",
    "description": "模拟查询设备状态：电池电量、链路状态与载荷",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {"agent_id": {"type": "string", "minLength": 1}},
        "required": ["agent_id"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string"},
            "battery": {"type": "number", "minimum": 0},
            "link": {"type": "string"},
            "payload": {"type": "string"},
        },
        "required": ["agent_id", "battery", "link", "payload"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟状态查询，不访问真实设备", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}

# agent_id -> (battery, link, payload)
_AGENTS: Dict[str, tuple] = {
    "uav_01": (0.78, "ok", "camera"),
    "uav_02": (0.22, "degraded", "thermal"),
    "ugv_01": (0.64, "ok", "none"),
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    agent_id = args["agent_id"]
    known = _AGENTS.get(agent_id)
    if known is None:
        raise LookupError(f"agent not in simulated status table: {agent_id}")
    battery, link, payload = known
    return {"agent_id": agent_id, "battery": battery, "link": link, "payload": payload}
