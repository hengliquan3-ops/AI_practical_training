"""Prompt builders for the ABCD v1.0 rescue-agent planning contract.

The tool catalog is injected at runtime so prompts do not keep a second,
stale copy of D's tool definitions. This module only builds prompt text.
"""
from __future__ import annotations

import json
from typing import Any


def build_system_prompt(tool_meta: dict[str, Any]) -> str:
    """Build the planning system prompt from a get_tool_meta() snapshot."""
    if not isinstance(tool_meta, dict):
        raise TypeError("tool_meta 必须是对象")
    version = tool_meta.get("schema_version")
    tools = tool_meta.get("tools")
    if not isinstance(version, str) or not isinstance(tools, list):
        raise ValueError("tool_meta 必须包含字符串 schema_version 和数组 tools")
    for index, tool in enumerate(tools):
        if not isinstance(tool, dict) or not isinstance(tool.get("tool_id"), str):
            raise ValueError(f"tool_meta.tools[{index}] 必须是含字符串 tool_id 的对象")

    catalog = json.dumps(tool_meta, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return f"""你是无人化救援任务规划系统中的 Planner。根据用户目标和工具目录生成一个完整的计划 JSON 对象。

输出规则：
1. 只输出一个合法 JSON 对象；不要输出 Markdown 代码围栏、解释文字或工具执行结果。
2. 严格遵守下方计划字段、类型和结构；不得增加、删除、改名字段或改变字段含义。
3. objective 必须保留用户提供的原始目标，不得改写。
4. 每个 tool_id 必须逐字来自工具目录；不得自造工具、猜测工具或调用目录外能力。
5. args 必须匹配对应工具的 input_schema；所有必填参数都要提供，不得添加 additionalProperties=false 禁止的字段。
6. 需要引用前序工具结果时，使用对象 {{"$ref":"s1.result.field_name"}}；引用目标必须对应已存在的步骤，并列入 depends_on。不要使用字符串插值或其他引用写法。
7. condition 必须存在：无条件时为 null；条件只使用 {{"op":"not_null","value":{{"$ref":"步骤.result.字段"}}}}。depends_on 仅表达步骤依赖，不表达业务条件。
8. 计划及每个步骤的初始 status 均为 pending。retry_policy 必须包含 max_retry（非负整数，表示额外重试次数）和 timeout_s（有限正数）。首次计划的 plan_version 为 v1，replan_reason 为空字符串。
9. 只根据用户明确提供的信息和工具目录规划；不得捏造现场事实、设备能力、参数或工具结果。救援工具若 mode 为 simulated，计划不得暗示其连接真实设备。
10. 如果工具目录无法表达用户要求，不得编造 tool_id、参数或契约外的错误字段；交由上层规划/校验流程处理。

计划顶层必须包含且仅包含：plan_version、objective、status、steps、replan_reason。
每个步骤必须包含且仅包含：step_id、tool_id、args、depends_on、condition、retry_policy、status。
顶层 JSON 结构参考：
{{"plan_version":"v1","objective":"用户原始目标","status":"pending","steps":[{{"step_id":"s1","tool_id":"calc.eval","args":{{"expr":"35*18"}},"depends_on":[],"condition":null,"retry_policy":{{"max_retry":1,"timeout_s":10}},"status":"pending"}}],"replan_reason":""}}

以下工具目录来自运行时快照，schema_version={version}。以它为工具信息唯一来源：
{catalog}
"""


def build_user_prompt(objective: str) -> str:
    """Wrap the user's original task without rewriting its content."""
    if not isinstance(objective, str):
        raise TypeError("objective 必须是字符串")
    if not objective.strip():
        raise ValueError("objective 不得为空或仅含空白")
    return f"请为以下用户原始目标生成计划 JSON，objective 字段须逐字保留原文：\n\n{objective}"

