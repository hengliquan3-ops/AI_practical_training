# C 模块联调固定版本 | 2026-12-29

| 内容 | 固定链接 |
| --- | --- |
| C 代码与测试 | [`2c19310`](https://github.com/hengliquan3-ops/AI_practical_training/commit/2c1931034e03cdc2dd01ef138631a65f15ede571) · [规划器](https://github.com/hengliquan3-ops/AI_practical_training/blob/2c1931034e03cdc2dd01ef138631a65f15ede571/rescue_agent/planner.py) · [规划规则](https://github.com/hengliquan3-ops/AI_practical_training/blob/2c1931034e03cdc2dd01ef138631a65f15ede571/rescue_agent/planning_rules.py) |
| C 的测试 | [单元测试](https://github.com/hengliquan3-ops/AI_practical_training/blob/2c1931034e03cdc2dd01ef138631a65f15ede571/rescue_agent/tests/test_planner.py) · [10 个主循环场景](https://github.com/hengliquan3-ops/AI_practical_training/blob/2c1931034e03cdc2dd01ef138631a65f15ede571/rescue_agent/tests/test_planner_integration.py) · [D 与 C 的候选修复实验](https://github.com/hengliquan3-ops/AI_practical_training/blob/2c1931034e03cdc2dd01ef138631a65f15ede571/rescue_agent/tests/test_planner_recovery.py) |
| A、B 的主分支基线 | [`69137b3`](https://github.com/hengliquan3-ops/AI_practical_training/tree/69137b366375dd5b1e9b57f3c562cca79362f518/rescue_agent) |
| A/D 的集成快照 | [`0437e2b`](https://github.com/hengliquan3-ops/AI_practical_training/tree/0437e2b6da56fefaa49ddcc44b09456640e161c1/rescue_agent) · [接口规范第 19 节](https://github.com/hengliquan3-ops/AI_practical_training/blob/0437e2b6da56fefaa49ddcc44b09456640e161c1/rescue_agent/docs/interface_v1.md#L599-L606) |
| 评审入口，会随提交更新 | [C 的 PR #1](https://github.com/hengliquan3-ops/AI_practical_training/pull/1) · [队长的 PR #2](https://github.com/hengliquan3-ops/AI_practical_training/pull/2) |

## 用独立副本复跑

在装有 Git 和 Python 3.10 以上版本的 PowerShell 中运行。下面只在新建的临时目录组合两个固定快照，不向团队分支推送。测试使用离线模型回复。

```powershell
$checkDir = Join-Path ([IO.Path]::GetTempPath()) ('planner-check-' + [guid]::NewGuid())
git clone --no-checkout https://github.com/hengliquan3-ops/AI_practical_training.git $checkDir
if ($LASTEXITCODE -ne 0) { throw '克隆失败' }
Push-Location -LiteralPath $checkDir
try {
    git switch --detach 2c1931034e03cdc2dd01ef138631a65f15ede571
    if ($LASTEXITCODE -ne 0) { throw '没有取得 C 快照' }
    git fetch --no-tags origin 0437e2b6da56fefaa49ddcc44b09456640e161c1
    if ($LASTEXITCODE -ne 0) { throw '没有取得 PR #2 快照' }
    git -c user.name=Offline -c user.email=offline@example.invalid merge --no-commit --no-ff FETCH_HEAD
    if ($LASTEXITCODE -ne 0) { throw '未能组合两个快照' }
    python -B -X utf8 -m unittest discover -s rescue_agent/tests
    if ($LASTEXITCODE -ne 0) { throw '团队测试失败' }
    python -B -X utf8 -m unittest discover -s tests/c_planner
    if ($LASTEXITCODE -ne 0) { throw '历史回归失败' }
} finally {
    Pop-Location
}
```

预期分别出现 `Ran 99 tests` 和 `Ran 48 tests`，两组均为 `OK`，没有跳过项。只运行 C 分支时，依赖队长 PR #2 的 11 项会跳过。
