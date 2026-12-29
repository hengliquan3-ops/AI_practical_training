"""工具 weather.query：查询区域气象与可飞性（mode=simulated）。

模拟气象服务：按区域返回确定性风速、能见度与是否可飞。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "weather.query",
    "description": "模拟查询区域气象：风速、能见度与是否可飞",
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
            "wind_ms": {"type": "number", "minimum": 0},
            "visibility_km": {"type": "number", "minimum": 0},
            "flyable": {"type": "boolean"},
        },
        "required": ["wind_ms", "visibility_km", "flyable"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟气象查询，不调用真实气象服务", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}

# area_id -> (wind_ms, visibility_km, flyable)
_WEATHER: Dict[str, tuple] = {
    "area_a": (3.5, 10.0, True),
    "area_b": (8.2, 4.0, True),
    "area_c": (12.0, 1.5, False),
}
_DEFAULT = (5.0, 8.0, True)


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    area_id = args["area_id"]
    wind_ms, visibility_km, flyable = _WEATHER.get(area_id, _DEFAULT)
    return {"wind_ms": wind_ms, "visibility_km": visibility_km, "flyable": flyable}
