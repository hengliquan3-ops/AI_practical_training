# Day 3 GitHub 固定版本链接

归档日期为 2026-12-11。以下代码和测试链接固定到 Day 3 验收通过后推送的提交 `c766113`，可用同一版复跑 36 个测试。

- **Day 3 代码与测试** · [固定提交 `c766113`](https://github.com/hengliquan3-ops/AI_practical_training/commit/c766113fdaa4e32fe482588804a75a0f0c4fe224)
- **Day 3 日报与验收记录** · [固定版日报 `b7b1639`](https://github.com/hengliquan3-ops/AI_practical_training/blob/b7b1639a082aced51ce0b64bccb523e0a8f8e3d9/docs/notes/c-day3.md)
- **采用的契约基线** · [验收提交中的计划 JSON 契约草案](https://github.com/hengliquan3-ops/AI_practical_training/blob/c766113fdaa4e32fe482588804a75a0f0c4fe224/docs/contracts/planner-contract.md)

| 模块 | 固定版代码 | 固定版测试 |
| --- | --- | --- |
| 解析 | [`parse.py`](https://github.com/hengliquan3-ops/AI_practical_training/blob/c766113fdaa4e32fe482588804a75a0f0c4fe224/src/agent/planner/parse.py) | [`test_parse.py`](https://github.com/hengliquan3-ops/AI_practical_training/blob/c766113fdaa4e32fe482588804a75a0f0c4fe224/tests/c_planner/test_parse.py) |
| 校验 | [`validate.py`](https://github.com/hengliquan3-ops/AI_practical_training/blob/c766113fdaa4e32fe482588804a75a0f0c4fe224/src/agent/planner/validate.py) | [`test_validate.py`](https://github.com/hengliquan3-ops/AI_practical_training/blob/c766113fdaa4e32fe482588804a75a0f0c4fe224/tests/c_planner/test_validate.py) |
| 排序 | [`topo.py`](https://github.com/hengliquan3-ops/AI_practical_training/blob/c766113fdaa4e32fe482588804a75a0f0c4fe224/src/agent/planner/topo.py) | [`test_topo.py`](https://github.com/hengliquan3-ops/AI_practical_training/blob/c766113fdaa4e32fe482588804a75a0f0c4fe224/tests/c_planner/test_topo.py) |
| 参数绑定 | [`bind.py`](https://github.com/hengliquan3-ops/AI_practical_training/blob/c766113fdaa4e32fe482588804a75a0f0c4fe224/src/agent/planner/bind.py) | [`test_bind.py`](https://github.com/hengliquan3-ops/AI_practical_training/blob/c766113fdaa4e32fe482588804a75a0f0c4fe224/tests/c_planner/test_bind.py) |

固定计划四模块联测入口为 `test_bind.py` 中的 `test_parse_validate_sort_and_bind_a_fixed_plan`。

组内审阅入口随分支更新。 [PR #1](https://github.com/hengliquan3-ops/AI_practical_training/pull/1)
