# Planner（任务分解与规划）· C 负责

## 三句话说明（任何模块根目录必留）

- **吃什么**：用户目标原文 `objective`、D 的 Tool Registry 白名单 `tools_meta`（id / 描述 / args schema）、已完成步骤结果 `results`、失败的工具返回 `failed_result`、重试计数 `counters`。
- **吐什么**：符合 `docs/contracts/plan.schema.json` 的计划 JSON（`v1`/`v2`…），或明确的 `Violation` 列表（拒绝该计划）；重规划时只改未完成子图、保留已完成步骤。
- **怎么判断它坏了**：① `pytest tests/c_planner` 有红；② 计划里出现白名单外 `tool_id`；③ 依赖图拓扑序错或成环；④ 重规划后 `plan_version` 没有 +1 或改动了 `done` 步骤；⑤ 绑定占位符解析失败却用默认值吞掉。

## 对外接口（A / D 只依赖这些）

```python
from agent.planner import generate_plan, replan, validate_plan, topo_order, resolve_args

generate_plan(objective: str, tools_meta: list, context: dict) -> tuple[dict | None, dict | None]
#   返回 (plan, None) 或 (None, error)；error 形如 {"code": "...", "message": "..."}

replan(plan: dict, failed_result: dict, results: dict, counters: dict) -> tuple[dict, dict]
#   返回 (plan_v2, decision)；plan_v2 保留 done 步骤，只改未完成子图，plan_version+1

validate_plan(plan: dict, tools_meta: list) -> list[dict]
#   返回 violations，空列表表示通过

topo_order(steps: list) -> list[str]
#   返回按依赖排序的 step_id 列表；有环抛 CycleError（由 validate_plan 先拦）

resolve_args(step: dict, results: dict) -> tuple[dict, list[dict]]
#   解析 {{s1.result.x}} 占位符；失败返回 (None, errors)，错误码 bad_args
```

## 目录职责边界

- 本目录 **C 唯一负责**，别人不直接改；接口变更走契约流程。
- 不写 LLM 客户端（B 的 `src/agent/llm/`），不写工具（D 的 `src/agent/tools/`、`executor.py`），不写主循环（A 的 `main_loop.py`、`logger.py`）。

## 每日固定质检（手册 §6.4）

- 维护 `docs/decision_table.md`，逐条审核 AI 生成的计划是否编造了工具或参数。
- 每天向站会报 **坏例新增数**，坏例登记在 `docs/bad_cases.md`。
