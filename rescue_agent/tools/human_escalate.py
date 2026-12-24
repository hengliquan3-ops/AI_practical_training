"""工具 human.escalate：转人工、生成工单（mode=simulated）。

模拟指挥中心派单：返回工单号；不发送真实通知。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "human.escalate",
    "description": "模拟转人工并生成工单；不发送真实通知",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {
            "target_id": {"type": "string", "minLength": 1},
            "reason": {"type": "string", "minLength": 1},
        },
        "required": ["target_id", "reason"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "ticket_id": {"type": "string"},
            "status": {"type": "string"},
        },
        "required": ["ticket_id", "status"],
        "additionalProperties": False,
    },
    "side_effects": ["生成模拟工单", "不发送真实通知"],
    "timeout_mode": "unsupported",
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    target_id = args["target_id"]
    return {"ticket_id": f"ticket-{target_id}", "status": "open"}
