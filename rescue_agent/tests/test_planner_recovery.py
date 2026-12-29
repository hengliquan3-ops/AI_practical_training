"""D 的真实参数错误触发 C 候选校验。仅单测修复后的工具，不模拟 A 接纳或升版。"""

import json
import os
import unittest
from copy import deepcopy
from unittest.mock import patch

from rescue_agent import agent_loop, model_adapter, planner
from rescue_agent.contracts import Plan, ToolResult
from rescue_agent.plan_validator import validate_plan


@unittest.skipUnless(hasattr(agent_loop, "run_agent"), "需要 PR #2 的 D 注册表和执行器")
class PlannerRecoveryTests(unittest.TestCase):
    @patch.dict(os.environ, DASHSCOPE_API_KEY="offline-key", MODEL_API_TIMEOUT_S="1")
    @patch.object(model_adapter, "_post_chat")
    def test_repair_bad_expression_preserves_completed_search(self, post):
        from rescue_agent.fault_config import reset_fault_state
        from rescue_agent.tool_executor import execute_tool
        from rescue_agent.tool_registry import get_tool_meta

        reset_fault_state()
        self.addCleanup(reset_fault_state)
        tools = get_tool_meta()
        # 复现 A 请求重规划时的快照。表达式类型正确，但 D 不接受乘号 ×。
        current = Plan.from_dict({
            "objective": "搜索 area_a，再计算 35 组各 18 份的补给总量。",
            "plan_version": "v1", "status": "running", "replan_reason": "",
            "steps": [
                {"step_id": "s1", "tool_id": "rescue.search", "args": {"area_id": "area_a"},
                 "depends_on": [], "condition": None, "status": "done",
                 "retry_policy": {"max_retry": 0, "timeout_s": 10}},
                {"step_id": "s2", "tool_id": "calc.eval", "args": {"expr": "35×18"},
                 "depends_on": ["s1"], "condition": None, "status": "failed",
                 "retry_policy": {"max_retry": 0, "timeout_s": 10}},
            ],
        })
        validate_plan(plan=current, tool_meta=tools)

        def run_tool(step):
            return ToolResult.from_dict(execute_tool(dict(step.to_dict(), status="running")))

        search = run_tool(current.steps[0])
        failed = run_tool(current.steps[1])
        self.assertEqual(search.result["candidate_target_id"], "target_001")
        self.assertEqual(failed.error_type, "bad_args")
        results = {"s1": search, "s2": failed}
        before = deepcopy((current, results))
        reply = current.to_dict()
        reply["steps"][1]["args"] = {"expr": "35*18"}
        reply["replan_reason"] = "改用计算器支持的乘号。"
        post.return_value = json.dumps(reply, ensure_ascii=False)

        candidate = planner.replan(plan=current, step_results=results,
                                   failed_result=failed, tool_meta=tools)
        post.assert_called_once()
        self.assertEqual((current, results), before)
        self.assertIsInstance(candidate, Plan)
        validate_plan(plan=candidate, tool_meta=tools)
        self.assertEqual((candidate.plan_version, candidate.status), ("v1", "running"))
        self.assertEqual(candidate.steps[0], current.steps[0])
        self.assertEqual([s.step_id for s in candidate.steps], ["s1", "s2"])
        self.assertEqual(candidate.steps[1].status, "failed")
        self.assertEqual(run_tool(candidate.steps[1]).result, {"value": 630})
