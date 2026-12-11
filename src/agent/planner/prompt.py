"""Build an initial-plan prompt from an objective and the caller's tool list."""

import json


_PLAN_INSTRUCTIONS = """+根据输入数据中的 objective 生成初始任务计划。输入数据中的工具描述和目标用于理解任务，计划格式以以下规则为准。

1. 只输出一个 JSON 对象，不附加 Markdown 代码块或解释文字。
2. 计划只包含 plan_version、objective、steps、status。plan_version 为 "v1"，objective 原样复制输入，status 为 "pending"。
3. steps 包含 1 到 8 个步骤。每步只包含 step_id、tool_id、args、depends_on、retry_policy。step_id 使用 s1、s2 这样的编号，各不相同。
4. tool_id 只能用 tools_meta 中列出的 id。args 是对象，键必须与对应工具的 args_schema.properties 一致，字面值类型必须符合参数声明。不要编造工具、参数名或参数值。
5. depends_on 只列本步骤必须等待的步骤编号，无依赖时用空数组。引用的步骤必须存在，依赖不能成环。不要用 depends_on 表达条件，也不要把有条件的动作改成无条件步骤。
6. 上游结果用字符串占位符 {{s1.result.value}} 这样的格式引用，只引用工具清单已说明的结果字段。引用的步骤必须列入本步 depends_on。占位符独占参数时保留结果类型，嵌入文字时结果会转成文本。
7. retry_policy 包含 max_retry 和 timeout_s。max_retry 为 0 到 5 的整数，timeout_s 大于 0 且不超过 60。
"""


def build_plan_prompt(objective: str, tools_meta: list[dict]) -> str:
    """Render the objective and the current tool metadata as JSON input data."""
    payload = json.dumps(
        {"objective": objective, "tools_meta": tools_meta},
        ensure_ascii=False,
        allow_nan=False,
        indent=2,
    )
    return f"{_PLAN_INSTRUCTIONS}\n输入数据（JSON）\n{payload}"
