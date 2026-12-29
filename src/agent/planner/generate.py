"""Generate and validate an initial plan through the caller's model adapter."""

import json

from .parse import parse_plan
from .prompt import build_plan_prompt
from .validate import _tool_index, validate_plan


def _request_plan(call_model, prompt: str) -> tuple[dict | None, dict | None]:
    try:
        text = call_model(prompt)
    except Exception as exc:
        return None, {
            "code": "model_error",
            "message": f"The model adapter failed ({type(exc).__name__}).",
        }
    return parse_plan(text)


def generate_plan(
    objective: str, tools_meta: list, context: dict
) -> tuple[dict | None, dict | None]:
    """Return a validated initial plan or a structured error.

    The caller supplies context["call_model"], a function that takes a prompt
    and returns the model's text. The adapter owns output-format retries.
    This function allows one regeneration for plan validation errors.
    """
    if not isinstance(objective, str) or not objective.strip():
        return None, {"code": "schema_error", "message": "Objective must be nonempty text."}

    _, metadata_error = _tool_index(tools_meta)
    if metadata_error:
        return None, {"code": "schema_error", "message": metadata_error}

    call_model = context.get("call_model")
    if not callable(call_model):
        return None, {"code": "model_error", "message": "No model adapter was supplied."}

    try:
        initial_prompt = build_plan_prompt(objective, tools_meta)
    except (TypeError, ValueError):
        return None, {"code": "schema_error", "message": "Tool metadata must be JSON data."}

    prompt = initial_prompt
    for attempt in range(2):
        plan, error = _request_plan(call_model, prompt)
        if error is not None:
            return None, error

        violations = validate_plan(plan, tools_meta)
        if not violations:
            if plan["objective"] != objective:
                violations.append({"code": "schema_error", "message": "Keep the original objective."})
            if plan["plan_version"] != "v1" or plan["status"] != "pending":
                violations.append({
                    "code": "schema_error",
                    "message": "An initial plan requires plan_version v1 and status pending.",
                })
            for step in plan["steps"]:
                if step.get("status", "pending") != "pending":
                    violations.append({
                        "code": "schema_error",
                        "step_id": step["step_id"],
                        "message": "Initial step status must be pending when present.",
                    })
        if not violations:
            return plan, None

        if attempt == 0:
            feedback = json.dumps(violations, ensure_ascii=False)
            prompt = (
                f"{initial_prompt}\n\n上一次计划未通过校验。根据下面的问题重新生成一份完整计划，"
                f"只输出一个 JSON 对象。\n{feedback}"
            )

    return None, {
        "code": "plan_validation_error",
        "message": "The regenerated plan still failed validation.",
        "violations": violations,
    }
