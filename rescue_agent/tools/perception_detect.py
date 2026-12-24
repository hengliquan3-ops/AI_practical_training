"""工具 perception.detect：图像目标检测（mode=simulated）。

模拟机载检测模型：按图片编号返回确定性检测框；可用 classes 过滤标签。
不访问真实相机或模型。
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

TOOL_META: Dict[str, Any] = {
    "tool_id": "perception.detect",
    "description": "模拟图像目标检测，返回标签、置信度与检测框；可用 classes 过滤",
    "mode": "simulated",
    "input_schema": {
        "type": "object",
        "properties": {
            "image_id": {"type": "string", "minLength": 1},
            "classes": {"type": "array"},
        },
        "required": ["image_id"],
        "additionalProperties": False,
    },
    "result_schema": {
        "type": "object",
        "properties": {
            "image_id": {"type": "string"},
            "detections": {"type": "array"},
        },
        "required": ["image_id", "detections"],
        "additionalProperties": False,
    },
    "side_effects": ["模拟检测，不访问真实相机或模型", "返回确定性模拟数据"],
    "timeout_mode": "unsupported",
}

_IMAGES: Dict[str, List[Dict[str, Any]]] = {
    "img_area_a_001": [
        {"label": "person", "confidence": 0.87, "bbox": [120, 80, 60, 140]},
    ],
    "img_area_b_001": [
        {"label": "vehicle", "confidence": 0.91, "bbox": [30, 40, 180, 90]},
    ],
    "img_area_c_001": [
        {"label": "person", "confidence": 0.41, "bbox": [200, 300, 40, 90]},
        {"label": "smoke", "confidence": 0.66, "bbox": [10, 20, 300, 200]},
    ],
}


def handle(args: Mapping[str, Any]) -> Dict[str, Any]:
    image_id = args["image_id"]
    classes = args.get("classes")

    detections = [dict(item) for item in _IMAGES.get(image_id, [])]
    if classes is not None:
        if not isinstance(classes, list) or any(not isinstance(item, str) for item in classes):
            raise ValueError("classes must be an array of strings")
        wanted = set(classes)
        detections = [item for item in detections if item["label"] in wanted]

    return {"image_id": image_id, "detections": detections}
