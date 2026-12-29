"""工具 perception.audio：声音事件检测（mode=simulated）。

模拟麦克风阵列：按区域返回确定性声音事件（呼救、敲击等）；不访问真实设备。
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "perception.audio",
    "description": "模拟声音事件检测，返回事件类型与置信度",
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
            "events": {"type": "array"},
        },
        "required": ["area_id", "events"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟声音检测，不访问真实麦克风阵列", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}

_EVENTS: Dict[str, List[Dict[str, Any]]] = {
    "area_a": [],
    "area_b": [{"type": "call_for_help", "confidence": 0.74}],
    "area_c": [{"type": "knocking", "confidence": 0.58}],
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    area_id = args["area_id"]
    return {"area_id": area_id, "events": [dict(item) for item in _EVENTS.get(area_id, [])]}
