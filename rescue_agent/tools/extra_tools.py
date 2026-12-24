"""扩展工具加载器：每个工具一个文件，导出 TOOL_META 与 handle。

tool_registry 导入 EXTRA_TOOLS 并逐个注册；新增工具时在这里加一行。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, Tuple

from . import (
    agent_status,
    comm_relay,
    geo_locate,
    human_escalate,
    mapping_build,
    nav_execute,
    nav_plan,
    payload_drop,
    perception_audio,
    perception_detect,
    perception_thermal,
    rescue_report,
    scene_assess,
    task_assign,
    weather_query,
)

_MODULES = (
    rescue_report,
    geo_locate,
    weather_query,
    perception_detect,
    perception_thermal,
    perception_audio,
    scene_assess,
    mapping_build,
    nav_plan,
    nav_execute,
    payload_drop,
    comm_relay,
    agent_status,
    task_assign,
    human_escalate,
)

EXTRA_TOOLS: List[Tuple[Dict[str, Any], Callable[[Mapping[str, Any]], Dict[str, Any]]]] = [
    (module.TOOL_META, module.handle) for module in _MODULES
]
