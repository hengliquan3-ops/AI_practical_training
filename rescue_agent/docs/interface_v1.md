# 无人化救援任务规划系统：四人统一接口规范 v1.0

## 1. 共同目标

输入自然语言救援任务，系统生成结构化计划，校验计划，按依赖和条件执行工具，根据执行结果重试或重规划，并输出最终结果及执行日志。

本组负责单智能体任务规划与执行编排。设备导航、目标检测、多设备协同分配等能力通过其他模块的工具接口接入。

统一使用 Python。代码命名采用小写加下划线；JSON 字段采用 snake_case；工具 ID 采用“领域.动作”。

## 2. 目录与文件负责人

```text
rescue_agent/
├── main.py                  A：命令行入口
├── contracts.py             A：共享数据结构及枚举
├── agent_loop.py            A：主循环、状态推进、重规划预算
├── plan_validator.py        A：计划结构、工具及依赖校验
├── binding.py               A：条件判断、结果引用解析
├── model_adapter.py         B：模型请求与 JSON 解析
├── prompts.py               B：提示词
├── planner.py               C：首次规划、语义校验、重规划
├── planning_rules.py        C：规划规则和重规划决策表
├── tool_registry.py         D：工具注册与元信息
├── tool_executor.py         D：统一工具执行入口
├── fault_config.py          D：故障配置和重置
├── event_logger.py          D：JSONL 写入及读取
├── tools/
│   ├── rescue_tools.py      D：救援工具或模拟适配
│   └── file_tools.py        D：文件工具
├── tests/                   各人提交本模块用例，A 集成
├── docs/
│   └── interface_v1.md      A：本规范及变更记录
└── outputs/                 运行结果和日志
```

每个文件由负责人主改。共享接口变更先由 A 记录，相关成员同步修改后再合并。

原有 `agent_loop_demo.py` 作为练习样例保留，正式模块逐步迁移到上述结构。

## 3. 数据对象统一命名

| 名称 | 含义 | 主要产出方 |
|---|---|---|
| `Plan` | 完整执行计划 | C |
| `PlanStep` | 计划中的单个步骤 | C |
| `ToolMeta` | 工具说明及输入输出结构 | D |
| `ToolResult` | 单次工具调用结果 | D |
| `EventLog` | 单条执行日志 | D 的日志函数写入，A 决定记录内容 |
| `RunContext` | 当前运行状态、结果与计数 | A |
| `RunResult` | 一次任务的最终结果 | A |

代码内使用这些名称；对外序列化后均为 JSON 对象。

`contracts.py` 是共享结构的唯一来源，不在各模块重复定义另一套结构。

## 4. 计划 JSON：Plan

以下字段作为统一契约：

```json
{
  "plan_version": "v1",
  "objective": "搜索 A 区域，发现疑似目标后进行复核",
  "status": "pending",
  "steps": [
    {
      "step_id": "s1",
      "tool_id": "rescue.search",
      "args": {
        "area_id": "area_a"
      },
      "depends_on": [],
      "condition": null,
      "retry_policy": {
        "max_retry": 1,
        "timeout_s": 10
      },
      "status": "pending"
    },
    {
      "step_id": "s2",
      "tool_id": "rescue.verify_target",
      "args": {
        "target_id": {
          "$ref": "s1.result.candidate_target_id"
        }
      },
      "depends_on": ["s1"],
      "condition": {
        "op": "not_null",
        "value": {
          "$ref": "s1.result.candidate_target_id"
        }
      },
      "retry_policy": {
        "max_retry": 1,
        "timeout_s": 10
      },
      "status": "pending"
    }
  ],
  "replan_reason": ""
}
```

字段约定：

- `objective` 保留用户原始目标。
- `plan_version` 首次为 `v1`，每次接受新计划递增。
- `step_id` 在同次运行中唯一；重规划保留原步骤 ID，新步骤使用未使用过的 ID。
- `condition` 必填；无条件时为 `null`。
- `depends_on` 只表达依赖，不表达业务条件。
- `max_retry` 表示额外重试次数。值为 1 时，最多调用两次。
- `max_retry` 必须为非负整数，`timeout_s` 必须为有限正数，均不接受布尔值。
- `replan_reason` 统一始终输出；首次为空字符串。

本版正式补充了计划级 `status`、步骤级 `condition` 和引用格式，旧演示迁移时由 A 更新校验，B、C 同步更新生成规则。

## 5. 状态及其负责人

计划级状态：

```text
pending → running → done / partial / failed
```

- `done`：目标完成，包括正常的条件分支跳过。
- `partial`：有可用成果，但仍存在未完成目标。
- `failed`：目标未达成。
- 条件不满足不等于故障，不能仅因出现 `skipped` 就判定失败。

步骤级状态：

```text
pending → running → done
                  → failed
pending → skipped
```

补充约定：

- C 首次交付计划时，计划和所有步骤初始化为 `pending`。
- A 是运行期间唯一的状态更新者。
- 工具重试期间，步骤保持 `running`。
- 条件不成立或依赖不可用时，由 A 标记 `skipped` 并记录原因。
- 受限重规划后，A 可以将批准重试的未完成步骤重新设为 `pending`。
- 已完成步骤的状态和结果必须保留。
- B 不推进状态，D 不修改计划。

## 6. 结果引用和条件

统一使用：

```json
{"$ref": "s1.result.candidate_target_id"}
```

禁止各模块另行采用 `{{...}}`、`$s1` 或“从 s1 派生”等格式。

规则：

1. 引用路径从 `ToolResult` 的字段读取。
2. 引用只能指向已成功完成的步骤。
3. 被引用步骤必须写入当前步骤的 `depends_on`。
4. 解析后保留原始类型，不默认转为字符串。
5. v1 不支持字符串内插值或数组索引。
6. 引用路径不存在时，停止该步执行，交给 A/C 处理；不得用空字符串代替。
7. 引用值为 `null` 与“路径不存在”是不同情况。

本版条件仅支持：

```json
{
  "op": "not_null",
  "value": {"$ref": "s1.result.candidate_target_id"}
}
```

条件求值顺序：

```text
检查依赖成功
→ 判断 condition
→ 条件为真时解析 args
→ 校验真实参数
→ 调用工具
```

若需要把数字结果写成文本，由 C 增加明确的格式化步骤，或使用已约定的报告工具，不由 A 偷偷转换。

## 7. 工具返回 JSON：ToolResult

```json
{
  "step_id": "s1",
  "tool_id": "rescue.search",
  "ok": true,
  "result": {
    "area_id": "area_a",
    "candidate_target_id": "target_001"
  },
  "error_type": null,
  "error_msg": null,
  "elapsed_ms": 18,
  "retryable": false
}
```

固定八个顶层字段：

```text
step_id
tool_id
ok
result
error_type
error_msg
elapsed_ms
retryable
```

- 成功：`ok=true`，`result` 为对象，错误字段为 `null`。
- 失败：`ok=false`，`result=null`，提供错误类型和说明。
- 不使用 `status` 代替 `ok`。
- 不把计算结果直接放成 `result=630`，应使用 `{"value":630}`。
- 所有结果必须通过严格 JSON 序列化，不允许 NaN、Infinity。

错误类型仅允许：

```text
timeout
bad_args
tool_error
not_found
rate_limit
```

`retryable=true` 只是工具建议，A 仍须检查错误类型、次数和运行预算。

## 8. 首批工具统一命名

| 工具 ID | 输入参数 | 成功 result | 副作用 |
|---|---|---|---|
| `calc.eval` | `expr: string` | `value: number` | 无；保留用于基础回归 |
| `file.write` | `path: string`、`content: string` | `path: string`、`bytes_written: integer` | UTF-8 覆盖写，不自动创建父目录 |
| `rescue.search` | `area_id: string` | `area_id: string`、`candidate_target_id: string或null` | 模拟搜索或提交搜索任务，必须标注 |
| `rescue.verify_target` | `target_id: string` | `target_id: string`、`confirmed: boolean` | 模拟复核或提交复核任务，必须标注 |

上表中的参数均为必填；`content` 允许显式空字符串，其他字符串不得为空白。

救援工具若连接异步真实设备，必须重新明确“任务提交成功”和“任务执行完成”的区别，不能把收到任务编号当作任务完成。

## 9. D 提供的工具元信息

统一函数：

```python
get_tool_meta() -> dict
```

返回结构示例：

```json
{
  "schema_version": "1.0",
  "tools": [
    {
      "tool_id": "file.write",
      "description": "UTF-8 覆盖写入文本文件",
      "mode": "real",
      "input_schema": {
        "type": "object",
        "properties": {
          "path": {"type": "string", "minLength": 1},
          "content": {"type": "string"}
        },
        "required": ["path", "content"],
        "additionalProperties": false
      },
      "result_schema": {
        "type": "object",
        "properties": {
          "path": {"type": "string"},
          "bytes_written": {"type": "integer", "minimum": 0}
        },
        "required": ["path", "bytes_written"],
        "additionalProperties": false
      },
      "side_effects": ["覆盖目标文件"],
      "timeout_mode": "unsupported"
    }
  ]
}
```

- `mode` 只允许 `real` 或 `simulated`。
- `timeout_mode` 只允许 `enforced` 或 `unsupported`。
- B、C、A 使用同一份运行快照，不各自手写工具清单。
- 每次任务启动时获取快照；工具契约变更时递增版本。
- `input_schema` 校验解析后的真实参数；A 另行检查引用对象是否合法。
- 元信息与工具实际参数检查必须一致。

## 10. 函数接口与责任

### B：模型调用

```python
request_json(
    *,
    system_prompt: str,
    user_prompt: str
) -> dict
```

- 成功返回解析后的 JSON 对象。
- 只负责模型请求、JSON 解析和有限格式修复。
- 不调用工具、不决定计划状态。
- C 的语义校验失败不由 B 无限重试。
- 模型调用总尝试次数初版设为最多 3 次，包括格式修复。

### C：规划

```python
create_plan(
    *,
    objective: str,
    tool_meta: dict
) -> Plan

validate_plan_semantics(
    *,
    plan: Plan,
    tool_meta: dict
) -> None

replan(
    *,
    plan: Plan,
    step_results: dict[str, ToolResult],
    failed_result: ToolResult,
    tool_meta: dict
) -> Plan
```

C 通过 B 的 `request_json()` 调模型，负责计划内容、依赖、条件及引用语义。

`replan()` 返回完整候选计划，保留原始目标及已完成步骤；A 校验通过后才接纳、更新版本和状态。

### D：工具执行

```python
get_tool_meta() -> dict

execute_tool(
    step: PlanStep
) -> ToolResult

configure_fault(
    *,
    step_id: str,
    mode: str
) -> None

reset_fault_state() -> None
```

故障模式统一为：

```text
once_timeout
always_timeout
bad_args
```

- 默认无故障。
- 重置时清除配置及计数。
- 先检查工具白名单，再注入故障。
- Executor 每次只执行一次，不内部重试。
- D 接收 A 已解析完的参数，不解释 `$ref` 或条件。
- `timeout_s` 由 D 的执行器读取；未实现真实控制时必须声明 `unsupported`。

### A：主循环

```python
run_agent(
    *,
    objective: str,
    output_dir: str
) -> RunResult

validate_plan(
    *,
    plan: Plan,
    tool_meta: dict
) -> None

resolve_args(
    *,
    args: dict,
    step_results: dict[str, ToolResult]
) -> dict

evaluate_condition(
    *,
    condition: dict | None,
    step_results: dict[str, ToolResult]
) -> bool
```

- `resolve_args()` 返回新的参数对象，不覆盖计划中的原始引用。
- A 创建“本次调用步骤副本”，把解析后的参数交给 D。
- A 负责重试、依赖推进、计划接纳和最终状态。

### D：日志函数，A 调用

```python
append_event(
    *,
    log_path: str,
    event: EventLog
) -> None

read_events(
    *,
    log_path: str
) -> list[EventLog]
```

## 11. 内部异常和重试边界

共享异常在 `contracts.py` 定义：

```text
ModelOutputError
PlanningError
PlanValidationError
BindingError
```

B/C 的异常不冒充 `ToolResult`。A 捕获后记录原因并有界结束。

初版预算：

- B 单次 `request_json()`：总尝试最多 3 次。
- A 单步骤执行：遵守 `max_retry`。
- 同一步骤跨计划最多调用 5 次，不因重规划清零。
- 每次运行最多接受 2 次重规划。
- 每次运行累计工具调用最多 30 次。

`bad_args` 不使用原参数反复重试，由 A 请求 C 修正；所有恢复仍受全局预算限制。

## 12. 日志 JSON：EventLog

固定八个字段：

```json
{
  "ts": "2026-12-11T14:00:00+08:00",
  "event": "result",
  "plan_version": "v1",
  "step_id": "s1",
  "input": null,
  "output": null,
  "decision": null,
  "cost": null
}
```

事件仅允许：

```text
plan / call / result / replan / final
```

- `plan`、`final` 的 `step_id` 为 `null`；`call`、`result` 必须填写步骤 ID；`replan` 可以填写触发步骤 ID 或 `null`。
- 每次实际尝试产生一组 `call`、`result`。
- 执行前拒绝使用 `plan`、`final`，不伪造工具调用。
- `call.input` 记录实际解析后的参数。
- `result.output` 记录完整 `ToolResult`。
- 跳过原因、重试原因写入 `decision` 或 `final.output`。
- `cost` 为 `null`，或记录 tokens/calls；工具耗时已在 `ToolResult.elapsed_ms`，不重复改变 cost 的含义。
- 模型记录只保存摘要，不写密钥或全量敏感提示词。
- 每次运行独立目录：`outputs/<run_id>/events.jsonl`。

## 13. A 的内部上下文与最终结果

`RunContext` 至少维护：

```text
run_id
plan
step_results
step_call_counts
replan_count
total_tool_calls
```

`step_results` 保存各步骤最近一次工具结果；完整尝试历史保存在日志。计数跨重规划保留。

`RunResult` 示例：

```json
{
  "run_id": "run_001",
  "objective": "搜索 A 区域，发现疑似目标后进行复核",
  "status": "done",
  "answer": "已搜索 A 区域，并完成疑似目标复核。",
  "plan_version": "v1",
  "step_statuses": {
    "s1": "done",
    "s2": "done"
  },
  "unfinished_steps": [],
  "log_path": "outputs/run_001/events.jsonl"
}
```

最终结论必须依据工具结果；不得把“未发现目标”说成“确认区域安全”，也不得把模拟设备执行说成真实执行。

## 14. 合并顺序与验收

1. **A 发布 contracts.py 和本规范。**
2. **D 交付工具元信息、Executor 和故障接口。**
3. **A 用手写救援计划接 D，验证执行、依赖、条件与引用。**
4. **B 提供稳定 JSON 能力，C 接 B 生成并校验计划。**
5. **A 接 C，跑自然语言到工具执行的完整链路。**
6. **A/C 接重规划，D 注入故障验证恢复。**

共同验收至少覆盖：

- 搜索发现目标，复核成功。
- 搜索无目标，条件不成立，复核正常跳过。
- 搜索首次超时，重试后成功。
- 搜索持续失败，复核因依赖失败跳过。
- 参数引用保持类型；缺失路径被拒绝。
- 重规划保留已完成结果，不重复执行成功步骤。
- 未知工具、无效参数和循环依赖在执行前被拒绝。
- 模拟/真实能力及超时限制明确展示。

## 15. 变更规则

共享字段、工具 ID、函数签名及引用格式不得私自修改。

提出人写明“改什么、原因、影响哪些模块”，A 汇总确认并更新规范版本，B/C/D 同步后再合并。`schema_version` 表示契约版本，`plan_version` 表示同次任务的计划修订次数，二者不得混用。
## 16. A 确认的共享契约细则（2026-12-11）

本节明确 v1.0 数据结构歧义，不改变既有字段或业务函数接口。

1. `RunResult.answer` 为 `str | None`，没有可用答案时输出 `null`。
2. `ToolResult.elapsed_ms` 为非负有限的 `int | float`，拒绝 bool、NaN、Infinity。
3. `EventLog.plan_version` 为 `str | None`；仅无法识别被拒绝计划版本时允许 null，正常执行须使用实际版本。契约层限制 null 仅用于带 decision 的 plan/final，实际拒绝语义由 A 保证。
4. `cost` 为 JSON 对象或 null，本轮不定义其内部字段。
5. 完整工具清单 Python 类型命名为 `ToolCatalog`，字段为 `schema_version`、`tools`。`get_tool_meta()` 仍返回 dict，可通过 `ToolCatalog.from_dict()` 转换。
6. 共享结构校验失败统一抛 `ValueError`，信息含字段路径及原因。业务模块按职责转为共享异常。
7. `RunResult.status` 仅接受终态 done、partial、failed；`Plan.status` 仍接受五种计划状态。
8. 字典导入和导出均深复制可变 JSON 内容，不修改输入，不共享嵌套 args/result。导出时重新校验可变对象。
9. JSON 文本拒绝重复键；字典导入不追溯 Python 已覆盖的键。
10. 对外结构的字段均必填（包括可为 null 的字段），拒绝额外字段；开放 JSON 对象（args、result、schema、日志负载等）保留其内容。严格 JSON 数值规则适用于所有嵌套内容。

共享结构使用标准库 dataclass，枚举使用 str/Enum。统一从 `rescue_agent.contracts` 导入。对外结构提供 `from_dict`、`to_dict`、`from_json`、`to_json`。`ResultReference.ref` 序列化为 `$ref`；args 内引用也可直接以规范字典传入。RunContext 仅为内部上下文。

契约层仅检查引用的对象结构，不检查引用可用性、依赖环、工具白名单、工具 JSON Schema 或状态转换；这些检查由后续模块负责。

## 17. EventLog 边界修订（2026-12-11）

- `replan.step_id` 允许具体步骤 ID 或 null，以记录触发重规划的步骤；不代表本轮实现重规划。
- `ts` 必须包含日期、具体时间和显式时区。采用 `YYYY-MM-DDTHH:MM[:SS[.fraction]]` 加 `Z` 或 `±HH:MM`；拒绝仅日期、无时区和无效日期时间。保留输入字符串，不自动修改时区。

## 18. 手写计划主循环接入（2026-12-11）

本轮新增独立验收接口，不替代后续 C 接入后的 run_agent：

```python
run_plan(
    *,
    plan: Plan,
    tool_meta: dict,
    execute_tool: Callable[[PlanStep], ToolResult],
    output_dir: str,
) -> RunResult

validate_tool_args(*, args: dict, input_schema: dict) -> None
```

- run_plan 仅接受非空、计划及全部步骤均 pending 的手写计划；不自动重置，不提供断点恢复。
- 不修改输入。每次调用使用含真实参数的独立步骤副本；原计划保留引用。工具返回经过契约复验、ID 匹配和复制后保存。
- validate_tool_args 复用静态 Schema 子集，但不暂缓 `$ref` 形状数据的校验；解析出来的 `$ref` 是普通数据，不再次求值。
- input_schema 根必须显式 additionalProperties=false；嵌套按其声明（缺省 true）。项目扩展：minLength>=1 除检查长度外要求去空白后非空，不按工具 ID 写死。
- 按依赖扫描 pending 步骤，支持乱序计划。正常条件跳过与故障跳过分别传播；独立步骤继续。没有进展时标记残留步骤 skipped 并记录原因。
- 仅 timeout/rate_limit 且 retryable=true 可重试；遵守 max_retry、单步累计 5 次、全任务 30 次。每次实际调用（含异常）计数；重试期间 running。预算阻止调用时不写 call/result。
- 实际调用后的异常、非 ToolResult、契约错误或 ID 不匹配：result.output=null，decision 记录原因，该步失败且不重试；不伪造 ToolResult。
- 正常 ToolResult.ok=true 视为本轮成功成果。只有正常条件跳过及其传播不影响 done；有故障但有成功成果为 partial；有故障且无成功成果为 failed。正常跳过不列入 unfinished_steps。
- answer 仅为确定性的执行统计，不表述救援目标已实际达成。final.output 包含 RunResult 字段及 step_reasons；后者仅为开放日志负载，不增加共享结构字段。
- 每次运行在 output_dir/<run_id>/events.jsonl 写独立日志，逐条经 EventLog 校验；私有写入函数待接 D 日志模块时替换。无 replan，cost=null。
- 拒绝时使用 plan/final，零工具调用。原计划不可安全序列化时 input=null，并记录字段原因；不把 NaN 或非法对象原样写入日志。
- objective 或 plan_version 无法取得合法非空白字符串时，记录拒绝和 final 后抛 PlanValidationError，不构造虚假的 RunResult 目标或版本。无法识别版本时日志版本为 null，并填写 decision。其他拒绝返回 failed 的 RunResult（可识别步骤报告 skipped，表示未执行）。
- 同步执行器可能永不返回：本模块仅保证调度和调用次数有界，不保证运行时间；真实超时由 D 负责。本轮无模型、Planner、重规划或真实设备接入。模拟清单与执行器仅在测试中。

## 19. 规划入口与 D 执行

`run_agent(*, objective: str, output_dir: str) -> RunResult` 每次获取一次 D 的工具清单。C 的 `create_plan` 接收原始目标和该快照，A 以同一快照校验计划与执行参数。首版计划须保留原始目标，版本为 `v1`，包含至少一个步骤，且计划和全部步骤均为 `pending`。通过后，A 复用 `run_plan` 的执行流程，以步骤字典调用 D 并将返回值转换为 `ToolResult`。

一次运行只分配一个运行 ID，日志位于 `output_dir/<run_id>/events.jsonl`。C 抛出 `ModelOutputError` 或 `PlanningError` 时，A 写入 `plan → final` 后重新抛出原异常。两条日志的 `plan_version` 均为 `null`，`decision` 使用固定的错误类别摘要，`final.output.status` 为 `failed`。A 在此路径调用 C 一次，工具调用数为零。

C 尚未接入时，验收通过替换内部规划入口提供计划或异常。执行路径使用已接入的 D 工具模块。

## 20. 模拟复核超时恢复

- `run_agent()` 在模拟 `rescue.verify_target` 返回可重试的 `timeout`、普通重试已结束且直接依赖中的搜索已成功时，可以调用 `planner.replan()`。`run_plan()` 仍执行调用方提供的固定计划。
- A 将计划、最近步骤结果、当前失败结果和同一工具清单交给 C。候选必须保留各步骤 ID、状态及计划标识。首轮仅允许修改失败复核的重试策略，其原工具、参数引用、条件和依赖必须保留。
- 接纳后 A 将失败复核设回 `pending` 并递增计划版本，继续使用同一个运行上下文、已保存的搜索结果和日志文件。其他步骤状态不变。
- 每次运行最多请求两次重规划，拒绝也占用次数。单步最多五次、全局最多三十次工具调用的约束跨版本累积。
- `replan` 事件使用触发失败的版本和步骤 ID。接纳时在 `output` 记录新版本及恢复步骤，拒绝时在 `decision` 记录异常类别。后续工具事件使用接纳后的版本。
