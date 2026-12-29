"""工具 rescue.report：把发现写入报告文件（mode=real，确定性模板）。

不调用模型；内容由固定模板生成，便于回归测试。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "rescue.report",
    "description": "生成救援报告文件（确定性模板，不调用模型）",
    "mode": "real",
    "input_schema": {
        "type": "object",
        "properties": {
            "area_id": {"type": "string", "minLength": 1},
            "findings": {"type": "string"},
            "path": {"type": "string", "minLength": 1},
        },
        "required": ["area_id", "findings", "path"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "bytes_written": {"type": "integer", "minimum": 0},
        },
        "required": ["path", "bytes_written"],
        "additionalProperties": False,
    },
    "side_effects": ["覆盖目标报告文件", "自动创建父目录"],
    "timeout_mode": "unsupported",
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    area_id = args["area_id"]
    findings = args["findings"]
    path = args["path"]

    text = f"# 救援报告\n\n- 区域：{area_id}\n- 发现：{findings}\n"
    data = text.encode("utf-8")

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as out:
        out.write(data)

    return {"path": path, "bytes_written": len(data)}
