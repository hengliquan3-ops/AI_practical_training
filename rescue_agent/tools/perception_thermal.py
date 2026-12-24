"""工具 perception.thermal：热成像搜索生命体征（mode=simulated）。

模拟热成像载荷：按区域返回确定性热点列表；不访问真实载荷。
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "perception.thermal",
    "description": "模拟热成像搜索，返回热点网格、温度与置信度",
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
            "hotspots": {"type": "array"},
        },
        "required": ["area_id", "hotspots"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟热成像，不访问真实载荷", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}

_HOTSPOTS: Dict[str, List[Dict[str, Any]]] = {
    "area_a": [{"grid_id": "A3", "temp_c": 36.8, "confidence": 0.82}],
    "area_b": [],
    "area_c": [{"grid_id": "C1", "temp_c": 31.5, "confidence": 0.65}],
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    area_id = args["area_id"]
    return {"area_id": area_id, "hotspots": [dict(item) for item in _HOTSPOTS.get(area_id, [])]}
