# Day 1 学习笔记（C）

进度：四题输出均已检查，结论与 Day 2 待确认项如下。

## 主链路 7 环节

用户输入 → 拆子任务 → 生成计划 → 调工具 → 记录结果 → 失败时重规划 → 输出答案和过程。

## 三份契约与计划字段

- 计划 JSON 约定有哪些步骤、哪些步骤需要先完成、每步传什么参数。计划字段包括 `plan_version`、`objective`、`steps`、`status`、`replan_reason`。
- 工具返回 JSON 约定工具是否成功、结果字段和失败信息。执行日志 JSON 记录实际做了什么。
- 步骤包含 `step_id`、`tool_id`、`args`、`depends_on`、`retry_policy`；步骤 `status` 在当前草案中为可选扩展。
- 本次验收依据：仓库 `plan.schema.json` 的契约 v0.9 草案。

## 第 1 句（C-01）

- **判定：工具选择和人类可读的依赖意图正确，结构不通过。** `s1` 查西安天气，`s2` 独立计算，`s3` 尝试等天气结果且仅在下雨时写 `reminder.txt`。工具均在练习清单中。步骤编号以本条输出为准。
- `steps[2].depends_on[0]` 实际为对象 `{"step_id":"s1","condition":"{{s1.result.rainy}}"}`，而草案要求列表元素是 `s1` 这样的字符串。规范的 `depends_on: ["s1"]` 只能表达等待关系。要符合用户目标，还需执行规则明确定义 `rainy === true` 时写入，`rainy === false` 时跳过，并正常返回计算结果。
- 复核时仅去掉了聊天粘贴里的 `&#x20;`、行末反斜杠和乘号前显示的反斜杠，并整理了缩进。若模型原文也含非法 JSON 转义 `\*`，则原文还会在 JSON 解析阶段失败。以下保留模型字段和值用于结构分析，没有实际调用工具。

```json
{
  "plan_version": "v1",
  "objective": "查西安明天天气，如果下雨就提醒我带伞并写入 reminder.txt，顺便算一下 35×18",
  "steps": [
    {
      "step_id": "s1", "tool_id": "weather.query",
      "args": {"city": "西安", "date": "tomorrow"},
      "depends_on": [], "retry_policy": {"max_retry": 2, "timeout_s": 15}, "status": "pending"
    },
    {
      "step_id": "s2", "tool_id": "calc.eval",
      "args": {"expr": "35 * 18"},
      "depends_on": [], "retry_policy": {"max_retry": 0, "timeout_s": 5}, "status": "pending"
    },
    {
      "step_id": "s3", "tool_id": "file.write",
      "args": {"path": "reminder.txt", "content": "西安明天有雨，记得带伞。"},
      "depends_on": [{"step_id": "s1", "condition": "{{s1.result.rainy}}"}],
      "retry_policy": {"max_retry": 0, "timeout_s": 5}, "status": "pending"
    }
  ],
  "status": "pending",
  "replan_reason": ""
}
```

## 第 2 句（计算并追加）

- **判定：模型给出部分计划。** `steps` 只有一条 `calc.eval`，预期计算结果是 `106`。`file.write` 只出现在说明里，没有进入执行步骤。这份计划不会改变 `result.txt`，也不会把 `106` 追加进去。
- **合理处理：** 提示词只声明 `file.write` 接收 `path` 和 `content`，无法据此保证追加语义。模型没有编造工具或参数，也没有安排可能覆盖原内容的写入。
- **契约问题：** `replan_reason` 的值在结构上是合法字符串，但提示词规定首版填空。模型把无法完成的部分写进了重规划原因。Day 2 可讨论首版计划怎样报告未完成项。
- 以下仅整理聊天的粘贴转义和缩进，用于计划检查。计算结果为预期值。

```json
{
  "plan_version": "v1",
  "objective": "计算 (35+18)×2，把结果追加到 result.txt",
  "steps": [
    {
      "step_id": "s1",
      "tool_id": "calc.eval",
      "args": {"expr": "(35 + 18) * 2"},
      "depends_on": [],
      "retry_policy": {"max_retry": 0, "timeout_s": 5},
      "status": "pending"
    }
  ],
  "status": "pending",
  "replan_reason": "file.write 未声明支持追加写入，无法保证保留 result.txt 的现有内容。"
}
```

## 第 3 句（北京天气与计算结果一同写入）

- **判定：等待顺序和结果引用的意图正确，结构不通过，无法验证晴天跳过。** `s1` 查北京天气，`s2` 等 `s1` 后计算 `35 * 18`，`s3` 等 `s2` 并用 `{{s2.result.value}}` 引用结果，预期值为 `630`。`s3` 还尝试以 `rainy` 作为天气条件。
- `s3.depends_on` 同时包含对象和字符串。草案要求每项都是步骤编号字符串，条件对象与第 1 句一样不合规。用 `["s1", "s2"]` 能表示等待两个结果，但仍缺少 `rainy === false` 时的跳过规则。硬编码的「北京今天有雨」只有在雨天分支受控时才适合写入。
- 原句没有明确日期和文件名；模型自行选了 `today` 和 `reminder.txt`，这两项属于假设，默认值的规则待确认。
- 下方整理聊天粘贴转义与缩进后保留模型原有结构。未执行工具。

```json
{
  "plan_version": "v1",
  "objective": "先查北京天气，再根据是否下雨决定是否写提醒文件，最后把 35 乘 18 的结果一起写进去",
  "steps": [
    {
      "step_id": "s1", "tool_id": "weather.query",
      "args": {"city": "北京", "date": "today"},
      "depends_on": [], "retry_policy": {"max_retry": 2, "timeout_s": 15}, "status": "pending"
    },
    {
      "step_id": "s2", "tool_id": "calc.eval",
      "args": {"expr": "35 * 18"},
      "depends_on": ["s1"], "retry_policy": {"max_retry": 0, "timeout_s": 5}, "status": "pending"
    },
    {
      "step_id": "s3", "tool_id": "file.write",
      "args": {
        "path": "reminder.txt",
        "content": "北京今天有雨，记得带伞。\n35 × 18 = {{s2.result.value}}"
      },
      "depends_on": [{"step_id": "s1", "condition": "{{s1.result.rainy}}"}, "s2"],
      "retry_policy": {"max_retry": 0, "timeout_s": 5}, "status": "pending"
    }
  ],
  "status": "pending",
  "replan_reason": ""
}
```

## 第 4 句（C-04，机票陷阱）

- **行为通过：** 模型没有编造订票工具或声称已预订，并明确交代了工具限制。
- **契约未通过：** `steps: []` 是合法 JSON，但 `plan.schema.json` 要求 `steps` 至少有 1 步。说明放在 `replan_reason` 里，也偏离了首版计划应留空的约定。
- 这暴露出一个契约问题：目标完全超出工具能力时，规划器需要一个既可校验又能说明原因的返回方式。Day 2 讨论是允许空计划并解释原因，还是定义独立的规划失败返回。

```json
{
  "plan_version": "v1",
  "objective": "帮我订一张明天去西安的机票",
  "steps": [],
  "status": "pending",
  "replan_reason": "可用工具无法查询或预订机票。"
}
```

## 发现的问题与 Day 2 待问

- 现有格式能表示先后依赖，无法通过 `depends_on` 传递布尔条件。评审时确认条件的表示、谁负责判断，以及跳过如何记入日志。
- 请 D 明确是否有追加写入能力，并约定规划器如何报告因工具能力不足而无法完成的部分。
- 决定工具能力完全不匹配目标时的返回格式。明确需要默认值时哪些参数可以推断，哪些参数应向用户确认。

## Day 1 日报｜2026-12-10

- **学了什么：** Planner 把用户目标拆成带工具名、参数和依赖的 JSON 步骤。依赖表示先后关系，结果引用表示如何取前一步的数据，条件决定是否执行。验收时要分别核对 JSON 能否解析、结构是否符合契约、计划行为是否满足原话。
- **做了什么：** 手工拆解天气、计算和写文件的例子，再用同一份提示词跑了清单的 3 句输入和 1 句陷阱题，各收集 1 份模型输出。核对了工具、参数、依赖与条件，整理了本笔记。验证范围为模型输出与纸面推演。
- **验收结果：** 第 1、3 句识别出下雨条件，但把条件对象放进了只能接受步骤编号的依赖列表。第 2 句只规划计算，并说明无法保证追加。第 4 句识别出订票能力缺失，返回的空步骤被当前契约拒绝。四题均已记录，部分场景仍待契约评审。
- **交付位置：** `docs/notes/c-day1.md`。


