import argparse
import ast
import copy
import json
import operator
from pathlib import Path


RESULT_PATH = Path(__file__).with_name("calc_result.txt")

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
    """模拟计算工具：按场景返回超时或计算结果。"""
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


def run_agent_loop(plan, scenario):
    completed_results = {}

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
            print(f"步骤 {step['step_id']} 状态：{step['status']}（依赖未完成：{unmet_dependencies}）")
            continue

        if step["tool_id"] == "file.write":
            source_step_id = step["depends_on"][0]
            step["args"]["content"] = str(completed_results[source_step_id]["value"])

        print(f"步骤 {step['step_id']} 开始：{step['tool_id']}")
        max_retry = step["retry_policy"]["max_retry"]

        for attempt in range(max_retry + 1):
            tool_response = call_tool(step, scenario, attempt)
            print("工具返回：")
            print(json.dumps(tool_response, ensure_ascii=False, indent=2))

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
                    print(f"步骤 {dependent['step_id']} 最终状态：{dependent['status']}")
            break

    print("最终步骤状态：")
    for step in plan["steps"]:
        print(f"{step['step_id']}={step['status']}")

    final_answer = completed_results.get("s1", {}).get("value")
    if final_answer is not None:
        print(f"最终答案：{final_answer}")
    return final_answer


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="最小 Agent 主循环演示")
    parser.add_argument(
        "--scenario",
        choices=("success", "failure"),
        default="success",
        help="演示场景（默认：success）",
    )
    args = parser.parse_args()
    run_agent_loop(copy.deepcopy(PLAN), args.scenario)
