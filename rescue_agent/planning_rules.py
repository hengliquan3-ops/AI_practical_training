"""C's planning rules for the team's v1.0 interface."""

PLAN_RULES = """根据用户目标和提供的工具元信息，生成一个 JSON 计划对象。
原样保留 objective，steps 中为每步写 step_id、tool_id、args、depends_on、
condition 和 retry_policy。只使用本次工具快照中的 tool_id，参数遵守 input_schema。
不得编造工具或添加 input_schema 不允许的参数。清单无法支持目标时，不用无关步骤
凑计划，不声称目标已完成。
depends_on 只记录步骤依赖。无业务条件时 condition 为 null；有条件时仅使用
{"op":"not_null","value":{"$ref":"s1.result.candidate_target_id"}} 这种结构。
参数引用只能使用独立对象 {"$ref":"s1.result.candidate_target_id"}。
引用的步骤必须出现在本步 depends_on，字段必须在该工具的 result_schema 中。
引用保持原类型。不得使用字符串插值、数组下标或编造格式化工具。
retry_policy 只包含非负整数 max_retry 和有限正数 timeout_s，退避由主循环决定。
状态与版本由 Planner 和主循环按运行阶段处理。只返回计划，不执行工具。"""

REPLAN_RULES = """返回完整的候选计划，保留原始目标和所有既有步骤 ID。
保留已完成步骤，不重复规划其操作。只修改未完成的步骤，新步骤用未使用的 ID。
保留条件、依赖和引用的含义；用 replan_reason 说明此次修正。
计划版本及运行状态由主循环在接受候选方案后更新。"""

RECOVERY_BY_ERROR = {
    "bad_args": "修正缺失、类型错误或无法绑定的参数，不使用原坏参数重试。",
    "not_found": "仅在工具快照中有等价能力时改用已注册的工具。",
    "timeout": "检查是否能调整未完成步骤的参数或选用等价工具，保留已完成成果。",
    "rate_limit": "优先保留已完成成果，只在存在适用能力时调整未完成步骤。",
    "tool_error": "根据错误说明修正未完成步骤，选择可用的等价工具或参数。",
}
