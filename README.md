# 无人化救援任务规划

本仓库的 `feat/c-planner` 分支包含 C 的 v1.0 Planner、离线测试和历史练习。用 Python 3.10 或更新版本即可复跑 C 的测试与旧原型。本次复核使用 Python 3.14.7。

## 从干净目录开始

在 PowerShell 克隆团队分支并进入仓库。

```powershell
git clone --branch feat/c-planner --single-branch https://github.com/hengliquan3-ops/AI_practical_training.git
Set-Location -LiteralPath 'AI_practical_training'
```

依次运行团队 v1.0 测试和 Day 3/4 回归。两组均使用 Python 标准库，模型回复由离线样例提供。C 分支在本次快照上发现 97 个团队测试，通过 86 项，依赖 PR #2 的 11 项会跳过。另有 48 项历史回归。

```powershell
python -B -m unittest discover -s rescue_agent/tests -p 'test_*.py'
python -B -m unittest discover -s tests/c_planner -p 'test_*.py'
```

## 复跑原型的失败与恢复

将原型复制到独立临时目录。脚本会把日志和结果写在脚本所在的目录，每次执行会重建本次日志。以下两个场景各用一个新目录，方便分别检查产物。

```powershell
foreach ($plannerScenario in @('success', 'failure')) {
    $plannerRunDir = Join-Path ([IO.Path]::GetTempPath()) ('rescue-demo-' + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $plannerRunDir | Out-Null
    $plannerDemo = Join-Path $plannerRunDir 'agent_loop_demo.py'
    Copy-Item -LiteralPath 'agent_loop_demo.py' -Destination $plannerDemo
    python -B -X utf8 $plannerDemo --scenario $plannerScenario
    Write-Output "$plannerScenario 日志目录 $plannerRunDir"
}
```

- `success` 模拟首次计算超时，重试后写入 `calc_result.txt`，内容为 `630`。
- `failure` 模拟连续超时，计算标为 `failed`，写入步骤标为 `skipped`。两种情况的过程都可在各自的 `agent_run.jsonl` 查看。

## 团队 v1.0 接入

C 的入口在 [planner.py](rescue_agent/planner.py)。`create_plan()` 通过 B 的动态提示词与模型适配器生成共享 `Plan`。独立校验用 `validate_plan_semantics()`。`replan()` 接收共享 `Plan` 与 `ToolResult`，只生成候选，版本和运行状态由 A 管理。

按[固定版本复跑说明](docs/notes/c-integration-20261229-versions.md)在单独目录接入队长 PR #2，可以验证 `run_agent()` 从 C 规划到 D 模拟执行的过程。组合快照预期通过 99 项团队测试和 48 项历史回归。联调用例仅替换 B 的模型网络请求，无需密钥。自动接纳重规划、跨版本恢复和真实模型质量仍待联验。

- [C 模块联调日报与验收结果](docs/notes/c-integration-20261229.md)
- [团队彩排讲稿](docs/demo_script.md)
- [Day 7 复核记录](docs/notes/c-day7.md)
- [重规划决策表](docs/decision_table.md)
- [Planner 坏例库](docs/bad_cases.md)

## 本地可视化演示

在仓库根目录运行：

```bash
python3 -B -m rescue_agent.dashboard
```

打开 [救援任务控制台](http://127.0.0.1:8765)。可选「发现目标」「无候选目标」和「超时恢复」三个场景，查看步骤依赖、工具调用、计划版本，以及可展开的事件详情。运行记录保存在 `outputs/dashboard/<run_id>/events.jsonl`。使用 `--port` 或 `--output-dir` 可修改端口或日志目录。

演示使用离线模型响应与 D 的模拟工具，无需密钥或前端构建。界面样式参考 GitHub 上 MIT 许可的 [Puppertino](https://github.com/codedgar/Puppertino)，页面和图形为本项目实现。

### 离线验收结果

三个场景均通过本地 HTTP 接口实际运行，并验证了历史日志的读取。

| 场景 | 工具调用 | 步骤结果 | 最终计划版本 |
| --- | ---: | --- | --- |
| 发现目标（`area_a`） | 2 次 | 搜索和复核均完成，复核收到 `target_001` | `v1` |
| 无候选目标（`area_c`） | 1 次 | 搜索完成，复核因条件不成立而跳过 | `v1` |
| 超时恢复（`area_a`） | 3 次 | 搜索只执行一次，复核首次超时，重规划后完成 | `v2` |

三个场景的最终任务状态均为 `done`。超时恢复场景在同一份 `events.jsonl` 中记录了 1 条 `replan` 事件。
