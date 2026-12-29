"""用 D 的模拟搜索和复核工具演示 A 的计划执行。"""

import argparse
import json

from .agent_loop import run_plan
from .contracts import Condition, Plan, PlanStatus, PlanStep, ResultReference, RetryPolicy, StepStatus, ToolResult
from .tool_executor import execute_tool
from .tool_registry import get_tool_meta


def _execute_step(step: PlanStep) -> ToolResult:
    return ToolResult.from_dict(execute_tool(step.to_dict()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--area', default='area_a', help='模拟搜索区域（默认 area_a）')
    area = parser.parse_args().area

    target = ResultReference('s1.result.candidate_target_id')
    plan = Plan(
        plan_version='v1',
        objective=f'模拟搜索 {area}，发现候选目标时复核',
        status=PlanStatus.PENDING,
        steps=[
            PlanStep(
                step_id='s1', tool_id='rescue.search', args={'area_id': area},
                depends_on=[], condition=None, retry_policy=RetryPolicy(1, 10),
                status=StepStatus.PENDING,
            ),
            PlanStep(
                step_id='s2', tool_id='rescue.verify_target', args={'target_id': target.to_dict()},
                depends_on=['s1'], condition=Condition('not_null', target),
                retry_policy=RetryPolicy(1, 10), status=StepStatus.PENDING,
            ),
        ],
        replan_reason='',
    )
    result = run_plan(
        plan=plan, tool_meta=get_tool_meta(), execute_tool=_execute_step,
        output_dir='outputs',
    )
    print(f'最终状态：{result.status.value}')
    print('步骤状态：' + json.dumps(result.to_dict()['step_statuses'], ensure_ascii=False))
    print(f'日志路径：{result.log_path}')


if __name__ == '__main__':
    main()
