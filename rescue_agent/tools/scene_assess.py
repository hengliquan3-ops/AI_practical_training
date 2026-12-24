"""工具 scene.assess：灾害场景研判（mode=simulated）。

模拟多模态场景理解：按场景编号返回风险列表与是否可进入；不访问真实模型。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Tuple

TOOL_META: Dict[str, Any] = {
    "tool_id": "scene.assess",
    "description": "模拟场景研判，返回风险列表与是否可进入",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {"scene_id": {"type": "string", "minLength": 1}},
        "required": ["scene_id"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "scene_id": {"type": "string"},
            "risks": {"type": "array"},
            "accessible": {"type": "boolean"},
        },
        "required": ["scene_id", "risks", "accessible"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟研判，不调用真实多模态模型", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}

# scene_id -> (risks, accessible)
_SCENES: Dict[str, Tuple[list, bool]] = {
    "scene_a": (["smoke", "structural_damage"], False),
    "scene_b": (["debris"], True),
    "scene_c": (["smoke", "fire"], False),
}
_DEFAULT: Tuple[list, bool] = ([], True)


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    scene_id = args["scene_id"]
    risks, accessible = _SCENES.get(scene_id, _DEFAULT)
    return {"scene_id": scene_id, "risks": list(risks), "accessible": accessible}
