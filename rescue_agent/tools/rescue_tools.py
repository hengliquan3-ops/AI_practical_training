"""救援工具模拟实现（mode=simulated）。

明确标注：本文件不访问真实设备、不提交真实任务，返回确定性模拟数据，
用于打通“搜索 → 条件 → 复核”链路。接入真实异步设备时，必须重新区分
“任务提交成功”和“任务执行完成”，不能把收到任务编号当作任务完成。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

SIMULATED_NOTE = "simulated: 不访问真实设备，返回确定性模拟数据"

# 区域 → 疑似目标；未列出的区域视为“未发现目标”。
AREA_TARGETS: Dict[str, str] = {
    "area_a": "target_001",
    "area_b": "target_002",
}

# 目标 → 复核结论；未列出的目标按“未确认”处理。
TARGET_VERDICTS: Dict[str, bool] = {
    "target_001": True,
    "target_002": True,
    "target_003": False,
}


def rescue_search(args: Mapping[str, Any]) -> Dict[str, Any]:
    """模拟搜索：返回 {"area_id", "candidate_target_id"}，无目标时为 null。"""
    area_id = args["area_id"]
    candidate: Optional[str] = AREA_TARGETS.get(area_id)
    return {"area_id": area_id, "candidate_target_id": candidate}


def rescue_verify_target(args: Mapping[str, Any]) -> Dict[str, Any]:
    """模拟复核：返回 {"target_id", "confirmed"}。"""
    target_id = args["target_id"]
    return {"target_id": target_id, "confirmed": bool(TARGET_VERDICTS.get(target_id, False))}
