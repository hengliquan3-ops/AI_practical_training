# Day 6｜Planner 坏例库

核查日期为 2026-12-11。仓库中的原型日志 `agent_run.jsonl` 含 1 条计划记录和 1 条最终记录。坏例 C-B01 来自该日志，C-B02 起是离线构造的回归输入。联调后可以在本表补充真实模型生成的错误计划摘要。

| 编号 | 来源 | 输入或错误输出摘要 | 类型 | 预期处理 |
| --- | --- | --- | --- | --- |
| C-B01 | 原型日志 | `s1` 选了 `calc.unknown`，`s2` 为 `file.write`。 | 假工具 | 白名单在调用前拒绝计划。日志只有 `plan` 和 `final`。 |
| C-B02 | 回归用例 | 订机票任务，模拟模型返回清单之外的 `travel.book_flight`。 | 假工具 | `create_plan()` 拒绝并抛出规划校验异常，由调用方说明能力限制。 |
| C-B03 | 回归用例 | 给 `rescue.search` 的合法 `area_id` 附加未声明的 `extra`。 | 假参数 | 使用工具快照中禁止额外字段的 `input_schema` 拒绝。 |
| C-B04 | 回归用例 | 搜索区域编号写成数字 `3`。 | 参数类型 | 区域编号需为字符串，校验拒绝。 |
| C-B05 | 回归用例 | 计划省略步骤的 `condition`。 | 计划字段 | 校验拒绝。无条件的步骤使用 `condition: null`。 |
| C-B06 | 回归用例 | 条件用 `eq` 对比结果。 | 条件语义 | v1.0 条件只支持 `not_null`，校验拒绝。 |
| C-B07 | 回归用例 | `depends_on` 指向不存在的 `s99`。 | 缺失依赖 | 校验报告步骤编号不存在。 |
| C-B08 | 回归用例 | `s1` 和 `s2` 互相依赖。 | 循环依赖 | 校验报告依赖成环。 |
| C-B09 | 回归用例 | 复核时引用 `s1.result.missing`。 | 假结果字段 | 字段未在来源工具的 `result_schema` 声明，校验拒绝。 |
| C-B10 | 回归用例 | `target_id` 写为 `{{s1.result.candidate_target_id}}`。 | 旧引用格式 | 校验拒绝，v1.0 使用独立的 `$ref` 对象。 |
| C-B11 | 回归用例 | 引用 `s1.result.candidates.0` 或 `s1.result.candidates[0]`。 | 不支持的引用 | v1.0 不支持数组索引，校验拒绝。 |
| C-B12 | 回归用例 | 在步骤 `retry_policy` 添加 `backoff_seconds`。 | 假策略字段 | Planner 只接受 `max_retry` 和 `timeout_s`。 |
| C-B13 | 回归用例 | `bad_args` 后只改旁支，原工具仍使用已完成搜索步骤的同一个 `$ref`。 | 原样重试 | 已完成结果保持不变，同一引用仍会产生原参数，候选计划被拒绝。 |

在仓库根目录运行离线用例。

```powershell
python -B -m unittest discover -s rescue_agent/tests -p 'test_*.py' -v
```

该测试集合使用模拟模型回复、共享异常类型的测试替身和工具快照样例。A 与 D 的完整执行、故障注入与演示三连跑，待正式模块就绪后补测。
