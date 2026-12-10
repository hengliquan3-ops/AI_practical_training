# 计划 JSON 契约（v1.0 草案）

- **状态**：v0.9 → 待 Day 2 下午评审冻结为 v1.0
- **主笔**：C（Planner）
- **产出方**：`src/agent/planner/generate.py`、`replan.py`
- **消费方**：A 的主循环 `src/agent/main_loop.py`；D 的 `src/agent/executor.py`
- **机器可校验版本**：`docs/contracts/plan.schema.json`
- **关联**：工具返回 JSON（D 主笔）、执行日志 JSON（D 主笔）

> 纪律（手册 §2.2 / §4.5）：字段名与语义**不得改名**；**允许增列**，但必须走评审与版本化流程。
> 给 AI 的每段提示词都要把本契约原文粘进去。

---

## 1. 字段表

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `plan_version` | string | 是 | 当前计划版本，初始 `v1`，每次重规划递增 |
| `objective` | string | 是 | 用户原始目标，原文照抄，不许改写 |
| `steps` | array | 是 | 有序子任务列表（≤8 步） |
| `steps[].step_id` | string | 是 | `s1`、`s2`… 稳定标识，重规划后不变 |
| `steps[].tool_id` | string | 是 | 必须是 Tool Registry 中存在的 id，禁止自造 |
| `steps[].args` | object | 是 | 参数键与工具契约一致；缺值写 `null`，不许省略键 |
| `steps[].depends_on` | array | 是 | 依赖的 `step_id`；无依赖为空数组 |
| `steps[].retry_policy` | object | 是 | `{max_retry, timeout_s}`，单步上限 |
| `status` | string | 是 | 计划级状态：pending / running / done / failed / skipped |
| `replan_reason` | string | 否 | 触发重规划的原因；首版为空 |
| `steps[].status` | string | 否（扩展） | 步骤级状态，同上枚举；**待评审确认后生效** |

---

## 2. 示例

### 2.1 正常计划（演示固定输入）

用户输入：`查西安明天天气，若下雨提醒带伞并写入文件，同时算 35×18`

```json
{
  "plan_version": "v1",
  "objective": "查西安明天天气，若下雨提醒带伞并写入文件，同时算 35×18",
  "steps": [
    {
      "step_id": "s1",
      "tool_id": "weather.query",
      "args": { "city": "西安", "date": "tomorrow" },
      "depends_on": [],
      "retry_policy": { "max_retry": 2, "timeout_s": 8 },
      "status": "pending"
    },
    {
      "step_id": "s2",
      "tool_id": "file.write",
      "args": { "path": "reminder.txt", "content": "{{s1.result.advice}}" },
      "depends_on": ["s1"],
      "retry_policy": { "max_retry": 1, "timeout_s": 5 },
      "status": "pending"
    },
    {
      "step_id": "s3",
      "tool_id": "calc.eval",
      "args": { "expr": "35*18" },
      "depends_on": [],
      "retry_policy": { "max_retry": 1, "timeout_s": 3 },
      "status": "pending"
    }
  ],
  "status": "pending",
  "replan_reason": ""
}
```

### 2.2 失败样例（工具返回，D 的契约）

```json
{
  "step_id": "s1",
  "tool_id": "weather.query",
  "ok": false,
  "result": null,
  "error_type": "timeout",
  "error_msg": "上游 8s 未响应",
  "elapsed_ms": 8012,
  "retryable": true
}
```

### 2.3 重规划后的计划

```json
{ "plan_version": "v2", "replan_reason": "s1 timeout 重试耗尽，改換 date 为具体日期" }
```

---

## 3. 参数绑定约定（C 必须在冻结前确认）

1. **语法**：`{{<step_id>.result.<path>}}`，例：`{{s1.result.advice}}`、`{{s1.result.temperature}}`、`{{s2.result.path}}`。
2. **位置**：只允许出现在 `steps[].args` 的字符串值中；一个字符串可含多个占位符。
3. **合法性**：占位符引用的 `step_id` 必须在本步的 `depends_on` 里；引用未声明依赖 → 校验拒绝（`binding_error`）。
4. **解析时机**：依赖步骤完成、调用工具之前，由 `planner.bind.resolve_args(step, results)` 解析；D 的 executor 调用该函数，**不猜参数**。
5. **失败语义**：路径不存在 / 类型不符 / 依赖失败 → 返回 `bad_args`（`retryable=false`），进入 L2/L3 分支，**不得用默认值或空串吞掉**。
6. **禁止**：把"从 s1 结果派生"这类自然语言占位写进可执行参数；禁止省略 `args` 键（缺值写 `null`）。

---

## 4. 校验规则（`planner/validate.py` 逐条实现）

| 编号 | 规则 | 违规码 |
|---|---|---|
| RD-01 | 字段齐全、类型正确、无契约外字段 | `schema_error` |
| RD-02 | `tool_id` 在 Registry 白名单内 | `not_found` |
| RD-03 | `args` 键与工具参数 schema 完全一致（不多不少） | `bad_args` |
| RD-04 | `depends_on` 引用的 `step_id` 存在 | `dep_error` |
| RD-05 | 依赖图无环 | `cycle_error` |
| RD-06 | `step_id` 唯一且格式合法 | `schema_error` |
| RD-07 | 绑定占位符只引用已声明的依赖 | `binding_error` |
| RD-08 | `steps` 数 ≤8、`plan_version` 格式合法 | `schema_error` |

违规返回结构（供主循环/日志使用）：

```json
{ "code": "not_found", "step_id": "s2", "message": "tool_id weather.get_v2 不在白名单" }
```

---

## 5. 变更记录

| 日期 | 版本 | 字段 | 原因 | 批准人 |
|---|---|---|---|---|
| 2026-12-10 | v0.9 | 初稿 | C 起草 | 待评审 |
| 待补 | v1.0 | — | Day2 评审冻结 | A |

> 变更流程（手册 §4.5）：提出人写清"改什么字段、为什么改、影响谁的哪段代码"并 @A → 5 分钟口头评审 → 版本号 +1 + 文件头变更记录 → 全员同步改代码 → A 跑一次集成用例。
> 禁止：私自增删字段、代码里做隐式字段映射、用同名字段表达不同含义。
