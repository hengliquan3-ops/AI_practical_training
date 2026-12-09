import ast
import json
import operator


PLAN = {
    "plan_version": "v1",
    "objective": "计算 35*18",
    "steps": [
        {
            "step_id": "s1",
            "tool_id": "calc.eval",
            "args": {"expr": "35*18"},
            "depends_on": [],
            "retry_policy": {"max_retry": 1, "timeout_s": 3},
            "status": "pending",
        }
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


def calc_eval(step):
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


def run_agent_loop(plan):
    for step in plan["steps"]:
        if step["status"] != "pending":
            continue
        if step["tool_id"] != "calc.eval":
            raise ValueError(f"Unsupported tool: {step['tool_id']}")

        tool_response = calc_eval(step)
        print("工具返回：")
        print(json.dumps(tool_response, ensure_ascii=False, indent=2))

        if tool_response["ok"] is True:
            step["status"] = "done"
            final_answer = tool_response["result"]["value"]
            print(f"步骤 {step['step_id']} 状态：{step['status']}")
            print(f"最终答案：{final_answer}")
            return final_answer

        step["status"] = "failed"
        print(f"步骤 {step['step_id']} 状态：{step['status']}")
        return None


if __name__ == "__main__":
    run_agent_loop(PLAN)
