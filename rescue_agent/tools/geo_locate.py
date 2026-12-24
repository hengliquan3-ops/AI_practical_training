"""工具 geo.locate：把目标落到网格与经纬度（mode=simulated）。

模拟定位服务：按目标编号返回确定性坐标，不访问真实定位设备。
未知目标返回 tool_error（不猜坐标）。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "geo.locate",
    "description": "模拟目标定位，返回网格编号、经纬度与精度；未知目标报错",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {"target_id": {"type": "string", "minLength": 1}},
        "required": ["target_id"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "grid_id": {"type": "string"},
            "lat": {"type": "number"},
            "lon": {"type": "number"},
            "accuracy_m": {"type": "number", "minimum": 0},
        },
        "required": ["grid_id", "lat", "lon", "accuracy_m"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟定位，不访问真实定位设备", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}

_TARGETS: Dict[str, Dict[str, Any]] = {
    "target_001": {"grid_id": "A3", "lat": 34.2583, "lon": 108.9286, "accuracy_m": 5.0},
    "target_002": {"grid_id": "B2", "lat": 34.2601, "lon": 108.9312, "accuracy_m": 8.0},
    "target_003": {"grid_id": "C1", "lat": 34.2567, "lon": 108.9255, "accuracy_m": 12.5},
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    target_id = args["target_id"]
    located = _TARGETS.get(target_id)
    if located is None:
        raise LookupError(f"target not in simulated location table: {target_id}")
    return dict(located)
