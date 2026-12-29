"""工具 mapping.build：建图与覆盖率（mode=simulated）。

模拟建图服务：按区域返回确定性地图编号与覆盖率；不访问真实建图服务。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "mapping.build",
    "description": "模拟建图，返回地图编号与覆盖率",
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
            "map_id": {"type": "string"},
            "coverage": {"type": "number", "minimum": 0},
        },
        "required": ["area_id", "map_id", "coverage"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟建图，不访问真实建图服务", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}

_COVERAGE: Dict[str, float] = {"area_a": 0.92, "area_b": 0.78, "area_c": 0.54}
_DEFAULT_COVERAGE = 0.5


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    area_id = args["area_id"]
    return {
        "area_id": area_id,
        "map_id": f"map_{area_id}",
        "coverage": _COVERAGE.get(area_id, _DEFAULT_COVERAGE),
    }
