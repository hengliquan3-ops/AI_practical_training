import argparse
import ast
import copy
import json
import math
import operator
from datetime import datetime
from pathlib import Path


RESULT_PATH = Path(__file__).with_name("calc_result.txt")
LOG_PATH = Path(__file__).with_name("agent_run.jsonl")
TOOL_ALLOWLIST = frozenset({"calc.eval", "file.write"})

PLAN = {
    "plan_version": "v1",
    "objective": "计算 35*18 并写入文件",
    "steps": [
        {
            "step_id": "s1",
            "tool_id": "calc.eval",
            "args": {"expr": "35*18"},
            "depends_on": [],
            "retry_policy": {"max_retry": 1, "timeout_s": 3},
            "status": "pending",
        },
        {
            "step_id": "s2",
            "tool_id": "file.write",
            "args": {"path": str(RESULT_PATH), "content": ""},
            "depends_on": ["s1"],
            "retry_policy": {"max_retry": 1, "timeout_s": 3},
            "status": "pending",
        },
    ],
    "replan_reason": "",
}


_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

def _evaluate(node):
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        return _BINOPS[type(node.op)](_evaluate(node.left), _evaluate(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _evaluate(node.operand)
        return value if isinstance(node.op, ast.UAdd) else -value
    raise ValueError("Unsupported expression")


def calc_eval(step, scenario, attempt):
    """模拟计算工具：按场景返回 bad_args、超时或计算结果。"""
    if scenario == "bad_args":
        return {
            "step_id": step["step_id"],
            "tool_id": step["tool_id"],
            "ok": False,
            "result": None,
            "error_type": "bad_args",
            "error_msg": "Invalid arguments",
            "elapsed_ms": 12,
            "retryable": False,
        }

    if scenario == "failure" or attempt == 0:
        return {
            "step_id": step["step_id"],
            "tool_id": step["tool_id"],
            "ok": False,
            "result": None,
            "error_type": "timeout",
            "error_msg": "Tool execution timed out",
            "elapsed_ms": 3000,
            "retryable": True,
        }

    value = _evaluate(ast.parse(step["args"]["expr"], mode="eval"))
    return {
        "step_id": step["step_id"],
        "tool_id": step["tool_id"],
        "ok": True,
        "result": {"value": value},
        "error_type": None,
        "error_msg": None,
        "elapsed_ms": 12,
        "retryable": False,
    }


def file_write(step):
    """模拟 file.write，按 path 和 content 参数写入文件。"""
    path = Path(step["args"]["path"])
    content = step["args"]["content"]
    try:
        path.write_text(content, encoding="utf-8")
        return {
            "step_id": step["step_id"],
            "tool_id": step["tool_id"],
            "ok": True,
            "result": {"path": str(path), "bytes_written": len(content.encode("utf-8"))},
            "error_type": None,
            "error_msg": None,
            "elapsed_ms": 1,
            "retryable": False,
        }
    except OSError as exc:
        return {
            "step_id": step["step_id"],
            "tool_id": step["tool_id"],
            "ok": False,
            "result": None,
            "error_type": "io_error",
            "error_msg": str(exc),
            "elapsed_ms": 1,
            "retryable": False,
        }


def call_tool(step, scenario, attempt):
    if step["tool_id"] == "calc.eval":
        return calc_eval(step, scenario, attempt)
    if step["tool_id"] == "file.write":
        return file_write(step)
    raise ValueError(f"Unsupported tool: {step['tool_id']}")


def validate_plan(plan):
    """返回 (错误原因, 问题步骤索引)；索引为 None 表示计划级错误。"""
    if not isinstance(plan, dict):
        return "计划必须是对象", None
    for key, expected in (("plan_version", str), ("objective", str), ("steps", list)):
        if key not in plan or not isinstance(plan[key], expected):
            return f"计划字段 {key} 缺失或类型错误", None
    if "replan_reason" in plan and not isinstance(plan["replan_reason"], str):
        return "replan_reason 必须是字符串", None

    steps = plan["steps"]
    ids = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            return f"steps[{index}] 必须是对象", None
        if not isinstance(step.get("step_id"), str):
            return f"steps[{index}].step_id 缺失或不是字符串", None
        ids.append(step["step_id"])
    duplicates = sorted({step_id for step_id in ids if ids.count(step_id) > 1})
    if duplicates:
        return f"step_id 重复：{duplicates}；拒绝整份计划", None

    for index, step in enumerate(steps):
        prefix = f"步骤 {step['step_id']}"
        for key, expected in (("tool_id", str), ("args", dict),
                              ("depends_on", list), ("retry_policy", dict), ("status", str)):
            if key not in step or not isinstance(step[key], expected):
                return f"{prefix} 的 {key} 缺失或类型错误", index
        if step["status"] not in ("pending", "running", "done", "failed", "skipped"):
            return f"{prefix} 的 status 非法：{step['status']}", index
        policy = step["retry_policy"]
        retries = policy.get("max_retry")
        timeout = policy.get("timeout_s")
        if type(retries) is not int or retries < 0:
            return f"{prefix} 的 max_retry 必须是非负整数且不能是布尔值", index
        if (type(timeout) not in (int, float) or timeout <= 0
                or (isinstance(timeout, float) and not math.isfinite(timeout))):
            return f"{prefix} 的 timeout_s 必须是有限正数且不能是布尔值", index
        if step["tool_id"] not in TOOL_ALLOWLIST:
            return f"{prefix} 的 tool_id {step['tool_id']} 不在工具白名单中", index
        keys = ("expr",) if step["tool_id"] == "calc.eval" else ("path", "content")
        for key in keys:
            if not isinstance(step["args"].get(key), str):
                return f"{prefix} 的 args.{key} 缺失或不是字符串", index
        for dependency in step["depends_on"]:
            if not isinstance(dependency, str) or dependency not in ids:
                return f"{prefix} 引用了未知依赖：{dependency}", index

    # 拓扑剥离：仍有未处理节点即表示存在环，不受 Python 递归深度限制。
    remaining = {step["step_id"]: set(step["depends_on"]) for step in steps}
    while remaining:
        ready = {key for key, deps in remaining.items() if not deps}
        if not ready:
            return f"依赖关系存在环，涉及步骤：{sorted(remaining)}", None
        remaining = {key: deps - ready for key, deps in remaining.items() if key not in ready}
    return None, None


def skip_dependents(steps, failed_id, reasons):
    affected = {failed_id}
    while True:
        new_ids = {
            step["step_id"] for step in steps
            if isinstance(step, dict) and isinstance(step.get("step_id"), str)
            and isinstance(step.get("depends_on"), list)
            and any(isinstance(dep, str) and dep in affected for dep in step["depends_on"])
        }
        if new_ids <= affected:
            break
        affected.update(new_ids)
    for step in steps:
        if (isinstance(step, dict) and step.get("step_id") in affected - {failed_id}
                and step.get("status") not in ("running", "done", "failed", "skipped")):
            step["status"] = "skipped"
            reasons[step["step_id"]] = f"直接或间接依赖失败步骤 {failed_id}"
            print(f"步骤 {step['step_id']} 最终状态：skipped")


def json_safe(value):
    """无效计划中的非有限数值写为 null，保证拒绝日志仍是标准 JSON。"""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    return value


def write_log_event(plan_version, event, step_id=None, input_data=None, output=None,
                    decision=None, cost=None, reset=False):
    """按项目执行日志契约追加一条 JSONL 事件。"""
    entry = {
        "ts": datetime.now().astimezone().isoformat(timespec="milliseconds"),
        "event": event,
        "plan_version": plan_version,
        "step_id": step_id,
        "input": input_data,
        "output": output,
        "decision": decision,
        "cost": cost,
    }
    mode = "w" if reset else "a"
    with LOG_PATH.open(mode, encoding="utf-8") as log_file:
        log_file.write(json.dumps(json_safe(entry), ensure_ascii=False, allow_nan=False) + "\n")


def run_agent_loop(plan, scenario):
    completed_results = {}
    skipped_reasons = {}
    error, problem_index = validate_plan(plan)
    plan_version = plan.get("plan_version") if isinstance(plan, dict) else None
    if not isinstance(plan_version, str):
        plan_version = None

    write_log_event(
        plan_version,
        "plan",
        input_data=plan if isinstance(plan, dict) else None,
        decision=f"拒绝执行：{error}" if error else None,
        reset=True,
    )
    if error:
        print(f"计划校验失败：{error}")
        steps = plan.get("steps", []) if isinstance(plan, dict) else []
        if not isinstance(steps, list):
            steps = []
        if problem_index is not None:
            steps[problem_index]["status"] = "failed"
            skip_dependents(steps, steps[problem_index]["step_id"], skipped_reasons)
        else:
            for step in steps:
                if isinstance(step, dict) and step.get("status") not in ("running", "done", "failed", "skipped"):
                    step["status"] = "skipped"
                    if isinstance(step.get("step_id"), str):
                        skipped_reasons[step["step_id"]] = error
        statuses = {
            step["step_id"]: step.get("status") for step in steps
            if isinstance(step, dict) and isinstance(step.get("step_id"), str)
        }
        for step_id, status in statuses.items():
            print(f"{step_id}={status}")
        write_log_event(
            plan_version, "final",
            output={"answer": None, "step_statuses": statuses,
                    "skipped_reasons": skipped_reasons},
            decision=f"计划校验失败：{error}",
        )
        return None

    for step in plan["steps"]:
        if step["status"] != "pending":
            continue

        unmet_dependencies = [
            dependency
            for dependency in step["depends_on"]
            if not any(
                prior["step_id"] == dependency and prior["status"] == "done"
                for prior in plan["steps"]
            )
        ]
        if unmet_dependencies:
            step["status"] = "skipped"
            reason = f"未满足依赖：{unmet_dependencies}"
            skipped_reasons[step["step_id"]] = reason
            print(f"步骤 {step['step_id']} 状态：{step['status']}（{reason}）")
            continue

        if step["tool_id"] == "file.write":
            source_step_id = step["depends_on"][0]
            step["args"]["content"] = str(completed_results[source_step_id]["value"])

        print(f"步骤 {step['step_id']} 开始：{step['tool_id']}")
        max_retry = step["retry_policy"]["max_retry"]

        for attempt in range(max_retry + 1):
            call_input = {"tool_id": step["tool_id"], "args": step["args"]}
            write_log_event(
                plan_version,
                "call",
                step_id=step["step_id"],
                input_data=call_input,
            )

            tool_response = call_tool(step, scenario, attempt)
            print("工具返回：")
            print(json.dumps(tool_response, ensure_ascii=False, indent=2))

            if tool_response["ok"] is True:
                result_decision = None
            elif tool_response["retryable"] and attempt < max_retry:
                result_decision = "retry"
            elif tool_response["retryable"]:
                result_decision = "retry_limit_reached"
            else:
                result_decision = "do_not_retry"

            write_log_event(
                plan_version,
                "result",
                step_id=step["step_id"],
                input_data=call_input,
                output=tool_response,
                decision=result_decision,
                cost={"elapsed_ms": tool_response["elapsed_ms"]},
            )

            if tool_response["ok"] is True:
                step["status"] = "done"
                completed_results[step["step_id"]] = tool_response["result"]
                print(f"步骤 {step['step_id']} 最终状态：{step['status']}")
                break

            if not tool_response["retryable"] or attempt >= max_retry:
                step["status"] = "failed"
                print(f"步骤 {step['step_id']} 最终状态：{step['status']}")
                break

            print(f"步骤 {step['step_id']} 第一次失败，准备重试。")

        if step["status"] != "done":
            skip_dependents(plan["steps"], step["step_id"], skipped_reasons)
            break

    print("最终步骤状态：")
    step_statuses = {}
    for step in plan["steps"]:
        step_statuses[step["step_id"]] = step["status"]
        print(f"{step['step_id']}={step['status']}")

    final_answer = completed_results.get("s1", {}).get("value")
    if final_answer is not None:
        print(f"最终答案：{final_answer}")

    write_log_event(
        plan_version,
        "final",
        output={
            "answer": final_answer,
            "step_statuses": step_statuses,
            "skipped_reasons": skipped_reasons,
        },
    )
    return final_answer


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="最小 Agent 主循环演示")
    parser.add_argument(
        "--scenario",
        choices=("success", "failure", "bad_args", "not_found"),
        default="success",
        help="演示场景（默认：success）",
    )
    args = parser.parse_args()
    plan = copy.deepcopy(PLAN)
    if args.scenario == "not_found":
        plan["steps"][0]["tool_id"] = "calc.unknown"
    run_agent_loop(plan, args.scenario)
