import argparse
import ast
import copy
import json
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
        log_file.write(json.dumps(entry, ensure_ascii=False) + "\n")


def run_agent_loop(plan, scenario):
    completed_results = {}
    skipped_reasons = {}
    plan_version = plan["plan_version"]

    write_log_event(
        plan_version,
        "plan",
        input_data=plan,
        reset=True,
    )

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
            if step["tool_id"] not in TOOL_ALLOWLIST:
                rejection_reason = (
                    f"拒绝执行：tool_id {step['tool_id']} 不在工具白名单中"
                )
                write_log_event(
                    plan_version,
                    "call",
                    step_id=step["step_id"],
                    input_data=call_input,
                    decision=rejection_reason,
                )
                print(rejection_reason)
                step["status"] = "failed"
                print(f"步骤 {step['step_id']} 最终状态：{step['status']}")
                break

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
            for dependent in plan["steps"]:
                if dependent["status"] == "pending" and step["step_id"] in dependent["depends_on"]:
                    dependent["status"] = "skipped"
                    reason = f"依赖步骤 {step['step_id']} 状态为 {step['status']}"
                    skipped_reasons[dependent["step_id"]] = reason
                    print(f"步骤 {dependent['step_id']} 最终状态：{dependent['status']}")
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
