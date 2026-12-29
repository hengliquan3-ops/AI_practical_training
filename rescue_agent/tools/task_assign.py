"""工具 task.assign：多机任务分配（mode=simulated）。

模拟协同调度：按任务顺序轮流分配给设备（round-robin）；不向真实设备下发。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "task.assign",
    "description": "模拟多机任务分配，按任务顺序轮流分配设备",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {
            "tasks": {"type": "array"},
            "agents": {"type": "array"},
        },
        "required": ["tasks", "agents"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {"assignments": {"type": "array"}},
        "required": ["assignments"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟任务分配，不向真实设备下发", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    tasks = args["tasks"]
    agents = args["agents"]
    if not isinstance(tasks, list) or not isinstance(agents, list):
        raise ValueError("tasks and agents must be arrays")
    if not tasks or not agents:
        raise ValueError("tasks and agents must be non-empty arrays")
    if any(not isinstance(item, str) or not item.strip() for item in tasks):
        raise ValueError("tasks must contain non-empty strings")
    if any(not isinstance(item, str) or not item.strip() for item in agents):
        raise ValueError("agents must contain non-empty strings")

    assignments = [
        {"task": task, "agent": agents[index % len(agents)]}
        for index, task in enumerate(tasks)
    ]
    return {"assignments": assignments}
