# 无人化救援任务规划

本仓库的 `feat/c-planner` 分支包含 C 的 v1.0 Planner、离线测试和历史练习。用 Python 3.10 或更新版本即可复跑 C 的测试与旧原型。本次复核使用 Python 3.14.7。

## 从干净目录开始

在 PowerShell 克隆团队分支并进入仓库。

```powershell
git clone --branch feat/c-planner --single-branch https://github.com/hengliquan3-ops/AI_practical_training.git
Set-Location -LiteralPath 'AI_practical_training'
```

依次运行 v1.0 Planner 和 Day 3/4 回归。预期分别是 `Ran 22 tests`、`Ran 48 tests`，两组末尾均为 `OK`。测试使用预设模型回复、测试替身和工具清单样例，使用 Python 标准库即可运行。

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

C 的入口在 `rescue_agent/planner.py`，包括 `create_plan()`、`validate_plan_semantics()` 和 `replan()`。正式端到端运行依赖 A 的共享契约和主循环、B 的模型适配器，以及 D 的工具注册与执行器。联调说明和运行命令应随这些入口一起更新。

- [团队彩排讲稿](docs/demo_script.md)
- [Day 7 复核记录](docs/notes/c-day7.md)
- [重规划决策表](docs/decision_table.md)
- [Planner 坏例库](docs/bad_cases.md)
