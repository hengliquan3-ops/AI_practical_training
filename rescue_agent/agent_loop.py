"""规划入口与手写计划共享的执行循环。

同步执行器可能永不返回。本模块仅保证调度和调用次数有界，不保证运行时间。
"""
from __future__ import annotations

import copy
import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .binding import evaluate_condition, resolve_args
from .contracts import (
    BindingError, EventLog, ModelOutputError, Plan, PlanningError, PlanStatus,
    PlanStep, PlanValidationError,
    RunContext, RunResult, StepStatus, ToolCatalog, ToolError, ToolResult,
)
from .plan_validator import validate_plan, validate_tool_args
from .tool_executor import execute_tool as _execute_tool
from .tool_registry import get_tool_meta


_STEP_CALL_LIMIT = 5
_TOTAL_CALL_LIMIT = 30
_REPLAN_LIMIT = 2


def _append_event(log_path, *, event, version, step_id=None, input=None,
                  output=None, decision=None):
    entry = EventLog(
        ts=datetime.now().astimezone().isoformat(), event=event,
        plan_version=version, step_id=step_id, input=input, output=output,
        decision=decision, cost=None,
    )
    with log_path.open('a', encoding='utf-8') as stream:
        stream.write(entry.to_json() + '\n')


def _reject(plan, log_path, run_id, reason, snapshot):
    version = getattr(plan, 'plan_version', None)
    objective = getattr(plan, 'objective', None)
    version = version if type(version) is str and version.strip() else None
    objective = objective if type(objective) is str and objective.strip() else None
    _append_event(log_path, event='plan', version=version, input=snapshot,
                  decision=f'拒绝执行：{reason}')
    statuses = {}
    steps = getattr(plan, 'steps', None)
    if type(steps) is list:
        for step in steps:
            step_id = getattr(step, 'step_id', None)
            if type(step_id) is str:
                statuses[step_id] = StepStatus.SKIPPED
    if version is None or objective is None:
        _append_event(log_path, event='final', version=version,
                      output={'status': 'failed', 'answer': None,
                              'step_statuses': {k: v.value for k, v in statuses.items()},
                              'unfinished_steps': list(statuses)}, decision=reason)
        raise PlanValidationError(reason)
    result = RunResult(run_id, objective, PlanStatus.FAILED, '计划校验失败，未调用工具。',
                       version, statuses, list(statuses), str(log_path))
    _append_event(log_path, event='final', version=version,
                  output=result.to_dict(), decision=reason)
    return result


def _new_run(output_dir: str) -> tuple[str, Path]:
    run_id = f'run_{uuid4().hex}'
    directory = Path(output_dir) / run_id
    directory.mkdir(parents=True, exist_ok=False)
    return run_id, directory / 'events.jsonl'


def _create_plan(*, objective: str, tool_meta: dict) -> Plan:
    """延迟加载 C；测试可替换此入口。"""
    try:
        from .planner import create_plan
    except ModuleNotFoundError as exc:
        if exc.name != f'{__package__}.planner':
            raise
        raise PlanningError('C 的 planner 模块尚未接入') from exc
    return create_plan(objective=objective, tool_meta=tool_meta)


def _execute_step_with_d(step: PlanStep) -> ToolResult:
    return ToolResult.from_dict(_execute_tool(step.to_dict()))


def run_agent(*, objective: str, output_dir: str) -> RunResult:
    """通过 C 获取首版计划，并用同一工具清单执行。"""
    run_id, log_path = _new_run(output_dir)
    tool_meta = get_tool_meta()
    try:
        plan = _create_plan(objective=objective, tool_meta=tool_meta)
    except (ModelOutputError, PlanningError) as exc:
        # 异常正文可能包含模型响应、请求详情或凭据。
        reason = ('ModelOutputError：模型输出无法形成有效计划'
                  if isinstance(exc, ModelOutputError)
                  else 'PlanningError：规划器未能生成计划')
        _append_event(log_path, event='plan', version=None, decision=reason)
        _append_event(log_path, event='final', version=None, output={'status': 'failed'},
                      decision=reason)
        raise

    return _run_plan(plan=plan, tool_meta=tool_meta, execute_tool=_execute_step_with_d,
                     run_id=run_id, log_path=log_path, expected_objective=objective,
                     enable_replan=True)


def run_plan(*, plan: Plan, tool_meta: dict,
             execute_tool: Callable[[PlanStep], ToolResult], output_dir: str) -> RunResult:
    """执行全 pending、非空手写计划。输入与执行器返回对象均不原地修改。"""
    run_id, log_path = _new_run(output_dir)
    return _run_plan(plan=plan, tool_meta=tool_meta, execute_tool=execute_tool,
                     run_id=run_id, log_path=log_path)


def _accept_recovery(current: Plan, candidate: Plan, failed_id: str, tool_meta: dict) -> Plan:
    if not isinstance(candidate, Plan):
        raise PlanValidationError('重规划候选必须为 Plan')
    recovered = Plan.from_dict(candidate.to_dict())
    validate_plan(plan=recovered, tool_meta=tool_meta)
    if (recovered.objective != current.objective
            or recovered.plan_version != current.plan_version
            or recovered.status != current.status
            or not recovered.replan_reason.strip()):
        raise PlanValidationError('重规划候选修改了计划标识或缺少原因')
    original = {step.step_id: step for step in current.steps}
    updated = {step.step_id: step for step in recovered.steps}
    if updated.keys() != original.keys():
        raise PlanValidationError('本轮恢复要求保留原步骤 ID')
    for step_id, step in updated.items():
        before = original[step_id].to_dict()
        after = step.to_dict()
        if step_id == failed_id:
            # 首轮恢复只允许重试同一个模拟复核，保留绑定、条件和依赖。
            after['retry_policy'] = before['retry_policy']
        if json.dumps(before, sort_keys=True) != json.dumps(after, sort_keys=True):
            raise PlanValidationError('候选修改了本轮恢复范围之外的字段')
    updated[failed_id].status = StepStatus.PENDING
    recovered.plan_version = f'v{int(current.plan_version[1:]) + 1}'
    return recovered


def _run_plan(*, plan: Plan, tool_meta: dict, execute_tool: Callable[[PlanStep], ToolResult],
              run_id: str, log_path: Path, expected_objective: str | None = None,
              enable_replan: bool = False) -> RunResult:
    snapshot = None
    try:
        if not isinstance(plan, Plan):
            raise PlanValidationError('plan: 必须是 Plan')
        # to_dict 校验并复制；失败时不将非法内容放入日志。
        snapshot = plan.to_dict()
        if expected_objective is not None:
            if plan.objective != expected_objective:
                raise PlanValidationError('plan.objective: 必须与原始目标一致')
            if plan.plan_version != 'v1':
                raise PlanValidationError('plan.plan_version: 首版计划必须为 v1')
        validate_plan(plan=plan, tool_meta=tool_meta)
        if not plan.objective.strip():
            raise PlanValidationError('plan.objective: 不得为空白')
        if not plan.plan_version.strip():
            raise PlanValidationError('plan.plan_version: 不得为空白')
        if plan.status != PlanStatus.PENDING:
            raise PlanValidationError('plan.status: 本轮仅接受 pending，不支持恢复执行')
        if not plan.steps:
            raise PlanValidationError('plan.steps: 不允许空计划')
        for index, step in enumerate(plan.steps):
            if step.status != StepStatus.PENDING:
                raise PlanValidationError(f'plan.steps[{index}]({step.step_id}).status: 本轮仅接受 pending')
        if not callable(execute_tool):
            raise PlanValidationError('execute_tool: 必须可调用')
    except (PlanValidationError, ValueError, TypeError, AttributeError, RecursionError) as exc:
        return _reject(plan, log_path, run_id, str(exc), snapshot)

    internal_plan = Plan.from_dict(snapshot)
    tools = {tool.tool_id: tool for tool in ToolCatalog.from_dict(tool_meta).tools}
    context = RunContext(run_id, internal_plan, {}, {}, 0, 0)
    reasons = {}
    normal_skips = set()
    _append_event(log_path, event='plan', version=internal_plan.plan_version, input=snapshot)
    internal_plan.status = PlanStatus.RUNNING
    steps = {step.step_id: step for step in internal_plan.steps}

    def fail(step, reason):
        step.status = StepStatus.FAILED
        reasons[step.step_id] = reason

    def execute_step(step, args):
        # 保存真实参数快照，每次尝试重新构造副本，隔离执行器修改。
        for attempt in range(step.retry_policy.max_retry + 1):
            count = context.step_call_counts.get(step.step_id, 0)
            if count >= _STEP_CALL_LIMIT or context.total_tool_calls >= _TOTAL_CALL_LIMIT:
                fail(step, '调用预算耗尽：单步最多 5 次，全任务最多 30 次')
                return
            call_step = copy.deepcopy(step)
            # 参数已按真实 schema 校验；不得再把结果中的 $ref 当计划引用。
            call_step.args = copy.deepcopy(args)
            expected_step, expected_tool = step.step_id, step.tool_id
            _append_event(log_path, event='call', version=internal_plan.plan_version,
                          step_id=expected_step, input=args)
            context.step_call_counts[expected_step] = count + 1
            context.total_tool_calls += 1
            try:
                raw_result = execute_tool(call_step)
                if not isinstance(raw_result, ToolResult):
                    raise ValueError('执行器必须返回 ToolResult')
                result = ToolResult.from_dict(raw_result.to_dict())
                if result.step_id != expected_step or result.tool_id != expected_tool:
                    raise ValueError('ToolResult.step_id/tool_id 与本次调用不一致')
            except Exception as exc:
                reason = f'执行器异常或返回契约错误：{type(exc).__name__}: {exc}'
                fail(step, reason)
                _append_event(log_path, event='result', version=internal_plan.plan_version,
                              step_id=expected_step, output=None, decision=reason)
                return
            context.step_results[expected_step] = result
            retry = (not result.ok and result.error_type in (ToolError.TIMEOUT, ToolError.RATE_LIMIT)
                     and result.retryable and attempt < step.retry_policy.max_retry
                     and context.step_call_counts[expected_step] < _STEP_CALL_LIMIT
                     and context.total_tool_calls < _TOTAL_CALL_LIMIT)
            if result.ok:
                step.status = StepStatus.DONE
                decision = '成功，步骤 done'
            elif retry:
                decision = '可重试 timeout/rate_limit，保持 running 并使用原参数重试'
            else:
                reason = f'{result.error_type.value}: {result.error_msg}；不可重试或重试/调用预算耗尽'
                fail(step, reason)
                decision = reason
            _append_event(log_path, event='result', version=internal_plan.plan_version,
                          step_id=expected_step, output=result.to_dict(), decision=decision)
            if not retry:
                return result if not result.ok else None

    def try_recovery(step, failure):
        if (not enable_replan or failure is None
                or step.tool_id != 'rescue.verify_target'
                or tools[step.tool_id].mode != 'simulated'
                or failure.error_type != ToolError.TIMEOUT or not failure.retryable
                or not any(steps[key].tool_id == 'rescue.search'
                           and steps[key].status == StepStatus.DONE for key in step.depends_on)
                or context.replan_count >= _REPLAN_LIMIT
                or context.step_call_counts[step.step_id] >= _STEP_CALL_LIMIT
                or context.total_tool_calls >= _TOTAL_CALL_LIMIT):
            return None

        from .planner import replan

        context.replan_count += 1
        version = internal_plan.plan_version
        try:
            candidate = replan(
                plan=copy.deepcopy(internal_plan),
                step_results=copy.deepcopy(context.step_results),
                failed_result=copy.deepcopy(failure),
                tool_meta=tool_meta,
            )
            recovered = _accept_recovery(internal_plan, candidate, step.step_id, tool_meta)
        except (ModelOutputError, PlanningError, PlanValidationError, ValueError) as exc:
            # 不把模型正文或凭据带进日志。
            _append_event(log_path, event='replan', version=version, step_id=step.step_id,
                          decision=f'重规划未接纳：{type(exc).__name__}')
            return None

        _append_event(log_path, event='replan', version=version, step_id=step.step_id,
                      output={'accepted_plan_version': recovered.plan_version,
                              'resumed_step_ids': [step.step_id]},
                      decision='接纳模拟复核恢复，保留已完成步骤和结果')
        reasons.pop(step.step_id, None)
        return recovered

    while any(step.status == StepStatus.PENDING for step in internal_plan.steps):
        progress = False
        # 先传播所有终止依赖；等全部依赖终止后再区分正常分支/故障分支。
        for step in internal_plan.steps:
            if step.status != StepStatus.PENDING:
                continue
            dependencies = [steps[key] for key in step.depends_on]
            if any(dep.status in (StepStatus.PENDING, StepStatus.RUNNING) for dep in dependencies):
                continue
            unavailable = [dep for dep in dependencies if dep.status != StepStatus.DONE]
            if unavailable:
                step.status = StepStatus.SKIPPED
                normal = all(dep.step_id in normal_skips for dep in unavailable)
                if normal:
                    normal_skips.add(step.step_id)
                reasons[step.step_id] = ('正常条件分支传播' if normal else '故障依赖不可用') + ': ' + ', '.join(dep.step_id for dep in unavailable)
                progress = True
                continue
            progress = True
            try:
                condition = step.condition.to_dict() if step.condition is not None else None
                if not evaluate_condition(condition=condition, step_results=context.step_results):
                    step.status = StepStatus.SKIPPED
                    normal_skips.add(step.step_id)
                    reasons[step.step_id] = 'condition 不成立，正常分支跳过'
                    continue
                args = resolve_args(args=step.args, step_results=context.step_results)
                validate_tool_args(args=args, input_schema=tools[step.tool_id].input_schema)
            except (BindingError, PlanValidationError, ValueError) as exc:
                step.status = StepStatus.RUNNING
                fail(step, f'条件/引用/真实参数校验失败：{exc}')
                continue
            step.status = StepStatus.RUNNING
            failure = execute_step(step, args)
            recovered = try_recovery(step, failure)
            if recovered is not None:
                internal_plan = recovered
                context.plan = recovered
                steps = {item.step_id: item for item in recovered.steps}
                break  # 用新计划重新挑选可执行步骤。
        if not progress:
            for step in internal_plan.steps:
                if step.status == StepStatus.PENDING:
                    step.status = StepStatus.SKIPPED
                    reasons[step.step_id] = '无法推进：无就绪步骤且依赖不可用'
            break

    unfinished = [step.step_id for step in internal_plan.steps
                  if step.status != StepStatus.DONE and step.step_id not in normal_skips]
    successes = sum(step.status == StepStatus.DONE for step in internal_plan.steps)
    status = PlanStatus.DONE if not unfinished else (PlanStatus.PARTIAL if successes else PlanStatus.FAILED)
    internal_plan.status = status
    failed = sum(step.status == StepStatus.FAILED for step in internal_plan.steps)
    skipped = sum(step.status == StepStatus.SKIPPED for step in internal_plan.steps)
    answer = f'执行摘要：成功 {successes} 步，失败 {failed} 步，跳过 {skipped} 步；工具调用 {context.total_tool_calls} 次。'
    result = RunResult(run_id, internal_plan.objective, status, answer,
                       internal_plan.plan_version, {key: step.status for key, step in steps.items()},
                       unfinished, str(log_path))
    final_output = result.to_dict()
    final_output['step_reasons'] = reasons
    _append_event(log_path, event='final', version=internal_plan.plan_version, output=final_output)
    return result
