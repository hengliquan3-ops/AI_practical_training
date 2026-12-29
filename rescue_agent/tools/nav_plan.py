"""工具 nav.plan：路径规划（mode=simulated）。

模拟航线规划：按起点、终点与约束返回确定性航线编号、预计时间与风险等级。
不访问真实飞控或地图服务；风险等级为固定规则，不代表真实评估。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "nav.plan",
    "description": "模拟路径规划，返回航线编号、预计时间与风险等级",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {
            "start": {"type": "string", "minLength": 1},
            "goal": {"type": "string", "minLength": 1},
            "constraints": {"type": "array"},
        },
        "required": ["start", "goal"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "route_id": {"type": "string"},
            "eta_s": {"type": "integer", "minimum": 0},
            "risk": {"type": "string"},
        },
        "required": ["route_id", "eta_s", "risk"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟规划，不访问真实飞控或地图服务", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    start = args["start"]
    goal = args["goal"]
    constraints = args.get("constraints") or []
    if not isinstance(constraints, list) or any(not isinstance(item, str) for item in constraints):
        raise ValueError("constraints must be an array of strings")

    if "no_fly" in constraints:
        risk = "high"
    elif constraints:
        risk = "medium"
    else:
        risk = "low"

    return {
        "route_id": f"route_{start}_{goal}",
        "eta_s": 120,
        "risk": risk,
    }
