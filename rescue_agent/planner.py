"""Initial planning, semantic validation and replan candidates for rescue_agent."""

from __future__ import annotations

from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
import json
from math import isfinite
import re
from typing import TYPE_CHECKING

from .contracts import PlanningError, PlanValidationError
from .planning_rules import PLAN_RULES, RECOVERY_BY_ERROR, REPLAN_RULES

if TYPE_CHECKING:
    from .contracts import Plan, PlanStep, ToolResult


_LEGACY_REFERENCE = re.compile(r"\{\{[^{}]*\}\}|\$\{[^{}]*\}|\$s[0-9]+\b")
_FIELD_PATH = re.compile(r"([^.\s]+)\.result\.([^.\s]+(?:\.[^.\s]+)*)")
_JSON_TYPES = {
    type(None): "null",
    bool: "boolean",
    int: "integer",
    float: "number",
    str: "string",
    list: "array",
    dict: "object",
}


def _request_plan(system_prompt: str, payload: dict) -> dict:
    from .model_adapter import request_json

    try:
        user_prompt = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise PlanningError("Planning inputs must be JSON serializable.") from exc
    candidate = request_json(system_prompt=system_prompt, user_prompt=user_prompt)
    if not isinstance(candidate, dict):
        raise PlanValidationError("The model must return a plan object.")
    return deepcopy(candidate)


def _tool_index(tool_meta: dict) -> dict:
    if not isinstance(tool_meta, dict) or not isinstance(tool_meta.get("tools"), list):
        raise PlanValidationError("Expected a versioned tool snapshot with a tools list.")
    schema_version = tool_meta.get("schema_version")
    if not isinstance(schema_version, str) or not schema_version.strip():
        raise PlanValidationError("Tool snapshot requires schema_version.")

    index = {}
    for entry in tool_meta["tools"]:
        tool_id = entry.get("tool_id") if isinstance(entry, dict) else None
        if not isinstance(tool_id, str) or not tool_id.strip() or tool_id in index:
            raise PlanValidationError("Tool snapshot contains an invalid or duplicate tool_id.")
        for schema_key in ("input_schema", "result_schema"):
            schema = entry.get(schema_key)
            if not isinstance(schema, dict) or not isinstance(schema.get("properties"), dict):
                raise PlanValidationError(f"{tool_id} requires {schema_key}.properties.")
        index[tool_id] = entry
    return index


def _index_steps(plan: dict) -> dict:
    steps = plan.get("steps") if isinstance(plan, dict) else None
    if not isinstance(steps, list) or not steps:
        raise PlanValidationError("Plan requires a nonempty steps list.")
    indexed = {}
    for step in steps:
        step_id = step.get("step_id") if isinstance(step, dict) else None
        if not isinstance(step_id, str) or not step_id.strip() or step_id in indexed:
            raise PlanValidationError("Plan contains an invalid or duplicate step_id.")
        indexed[step_id] = step
    return indexed


def _dependencies(steps: dict) -> dict:
    graph = {}
    for step_id, step in steps.items():
        dependencies = step.get("depends_on")
        if not isinstance(dependencies, list) or any(
            not isinstance(dependency, str) or dependency not in steps
            for dependency in dependencies
        ):
            raise PlanValidationError(f"{step_id}: depends_on must list existing step IDs.")
        if len(set(dependencies)) != len(dependencies):
            raise PlanValidationError(f"{step_id}: depends_on repeats a step ID.")
        graph[step_id] = dependencies
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as exc:
        raise PlanValidationError("Plan has a dependency cycle.") from exc
    return graph


def _schema_types(schema: dict) -> set[str]:
    declared = schema.get("type")
    if isinstance(declared, str):
        return {declared}
    if isinstance(declared, list):
        return set(declared)
    return set()


def _ref_schema(ref: object, dependencies: list[str], steps: dict, tools: dict, label: str):
    if not isinstance(ref, dict) or ref.keys() != {"$ref"} or not isinstance(ref["$ref"], str):
        raise PlanValidationError(f"{label}: expected a standalone $ref object.")
    path = _FIELD_PATH.fullmatch(ref["$ref"])
    if not path or path[1] not in dependencies:
        raise PlanValidationError(f"{label}: $ref must point to a step in depends_on.")

    schema = tools[steps[path[1]]["tool_id"]]["result_schema"]
    for field in path[2].split("."):
        schema = schema.get("properties", {}).get(field)
        if not isinstance(schema, dict):
            raise PlanValidationError(f"{label}: unknown result field in {ref['$ref']}.")
    return schema


def _check_value(value, schema: dict, dependencies, steps, tools, label, guarded_ref):
    expected = _schema_types(schema)
    if "number" in expected:
        expected.add("integer")
    if isinstance(value, dict) and "$ref" in value:
        source = _ref_schema(value, dependencies, steps, tools, label)
        possible_types = _schema_types(source)
        if value == guarded_ref:
            possible_types.discard("null")
        if possible_types and expected and not possible_types <= expected:
            raise PlanValidationError(f"{label}: $ref result type does not match the argument.")
        return

    actual = _JSON_TYPES.get(type(value))
    if actual is None or (expected and actual not in expected):
        raise PlanValidationError(f"{label}: argument type does not match input_schema.")
    if isinstance(value, float) and not isfinite(value):
        raise PlanValidationError(f"{label}: number must be finite.")
    if isinstance(value, str):
        if _LEGACY_REFERENCE.search(value):
            raise PlanValidationError(f"{label}: use a standalone $ref instead of interpolation.")
        if len(value.strip()) < schema.get("minLength", 0):
            raise PlanValidationError(f"{label}: string is too short.")
    if isinstance(value, dict):
        _check_args(value, schema, dependencies, steps, tools, label, guarded_ref)
    if isinstance(value, list):
        item_schema = schema.get("items", {})
        for index, item in enumerate(value):
            _check_value(item, item_schema, dependencies, steps, tools, f"{label}[{index}]", guarded_ref)


def _check_args(args, schema, dependencies, steps, tools, label, guarded_ref):
    if not isinstance(args, dict):
        raise PlanValidationError(f"{label}: args must be an object.")
    properties = schema.get("properties", {})
    missing = set(schema.get("required", ())) - args.keys()
    if missing:
        raise PlanValidationError(f"{label}: missing required arguments {sorted(missing)}.")
    extra_schema = schema.get("additionalProperties", True)
    for name, value in args.items():
        if name not in properties and extra_schema is False:
            raise PlanValidationError(f"{label}: unexpected argument {name}.")
        argument_schema = properties.get(name, extra_schema if isinstance(extra_schema, dict) else {})
        _check_value(value, argument_schema, dependencies, steps, tools,
                     f"{label}.{name}", guarded_ref)


def _check_retry_policy(step_id: str, policy: dict) -> None:
    if not isinstance(policy, dict) or policy.keys() != {"max_retry", "timeout_s"}:
        raise PlanValidationError(f"{step_id}: retry_policy must contain only max_retry and timeout_s.")
    retries = policy["max_retry"]
    if type(retries) is not int or retries < 0:
        raise PlanValidationError(f"{step_id}: max_retry must be a nonnegative integer.")
    timeout = policy["timeout_s"]
    if type(timeout) not in (int, float) or timeout <= 0 or (
        isinstance(timeout, float) and not isfinite(timeout)
    ):
        raise PlanValidationError(f"{step_id}: timeout_s must be a finite positive number.")


def validate_plan_semantics(*, plan: Plan, tool_meta: dict) -> None:
    """Check tool, argument, dependency, condition and reference semantics."""
    tools = _tool_index(tool_meta)
    steps = _index_steps(plan)
    dependencies = _dependencies(steps)
    for step_id, step in steps.items():
        tool_id = step.get("tool_id")
        if not isinstance(tool_id, str) or tool_id not in tools:
            raise PlanValidationError(f"{step_id}: unknown tool {tool_id!r}.")

    for step_id, step in steps.items():
        _check_retry_policy(step_id, step.get("retry_policy"))
        if "condition" not in step:
            raise PlanValidationError(f"{step_id}: condition is required; use null if absent.")
        condition = step["condition"]
        guarded_ref = None
        if condition is not None:
            if not isinstance(condition, dict) or condition.keys() != {"op", "value"} or (
                condition["op"] != "not_null"
            ):
                raise PlanValidationError(f"{step_id}: only the not_null condition is supported.")
            guarded_ref = condition["value"]
            _ref_schema(guarded_ref, dependencies[step_id], steps, tools, f"{step_id}.condition")
        _check_args(step.get("args"), tools[step["tool_id"]]["input_schema"],
                    dependencies[step_id], steps, tools, f"{step_id}.args", guarded_ref)


def create_plan(*, objective: str, tool_meta: dict) -> Plan:
    """Request a v1.0 plan and initialize runtime-owned fields for A."""
    if not isinstance(objective, str) or not objective.strip():
        raise PlanningError("Objective must be nonempty text.")
    if not _tool_index(tool_meta):
        raise PlanningError("No tools are available for planning.")

    plan = _request_plan(PLAN_RULES, {"objective": objective, "tool_meta": tool_meta})
    plan.update(plan_version="v1", objective=objective, status="pending", replan_reason="")
    for step in _index_steps(plan).values():
        step["status"] = "pending"
    validate_plan_semantics(plan=plan, tool_meta=tool_meta)
    return plan


def _reference_sources(value):
    # Argument validation already checked each reference path.
    if isinstance(value, dict):
        if "$ref" in value:
            yield _FIELD_PATH.fullmatch(value["$ref"])[1]
        else:
            for item in value.values():
                yield from _reference_sources(item)
    elif isinstance(value, list):
        for item in value:
            yield from _reference_sources(item)


def _is_completed(step: PlanStep, step_results: dict[str, ToolResult]) -> bool:
    return step["status"] == "done" or step_results.get(step["step_id"], {}).get("ok") is True


def _check_bad_args_repair(
    failed_step: str, original_steps: dict, updated_steps: list, step_results: dict[str, ToolResult]
) -> None:
    updated_by_id = {step["step_id"]: step for step in updated_steps}
    # Comparing JSON preserves the distinction between booleans and numbers.
    if json.dumps(updated_by_id, sort_keys=True) == json.dumps(original_steps, sort_keys=True):
        raise PlanValidationError("A bad_args replan must change the uncompleted work.")

    original = original_steps[failed_step]
    updated = updated_by_id[failed_step]
    if updated["tool_id"] != original["tool_id"]:
        return
    if json.dumps(updated["args"], sort_keys=True) != json.dumps(original["args"], sort_keys=True):
        return
    # Unchanged references can yield different parameters only if a source still has work to do.
    if all(_is_completed(updated_by_id[source], step_results)
           for source in _reference_sources(updated["args"])):
        raise PlanValidationError(f"{failed_step}: bad_args repair must change the failed arguments.")


def replan(
    *, plan: Plan, step_results: dict[str, ToolResult], failed_result: ToolResult, tool_meta: dict
) -> Plan:
    """Return a full candidate, retaining completed steps and existing IDs."""
    original_steps = _index_steps(plan)
    if not isinstance(failed_result, dict):
        raise PlanningError("Replanning requires a failed tool result.")
    failed_step = failed_result.get("step_id")
    error_type = failed_result.get("error_type")
    if failed_result.get("ok") is not False or not isinstance(failed_step, str) or (
        failed_step not in original_steps or not isinstance(error_type, str)
        or error_type not in RECOVERY_BY_ERROR
    ):
        raise PlanningError("Replanning requires a recognized failed result from this plan.")
    if not _tool_index(tool_meta):
        raise PlanningError("No tools are available for replanning.")

    candidate = _request_plan(f"{PLAN_RULES}\n\n{REPLAN_RULES}", {
        "objective": plan["objective"],
        "plan": plan,
        "step_results": step_results,
        "failed_result": failed_result,
        "tool_meta": tool_meta,
        "recovery_rule": RECOVERY_BY_ERROR[error_type],
    })
    proposed = _index_steps(candidate)
    if original_steps.keys() - proposed.keys():
        raise PlanValidationError("A replan must retain all existing step IDs.")
    reason = candidate.get("replan_reason")
    if not isinstance(reason, str) or not reason.strip():
        raise PlanValidationError("A replan must state its replan_reason.")

    updated_steps = []
    for step_id, step in proposed.items():
        if step_id in original_steps:
            original = original_steps[step_id]
            if _is_completed(original, step_results):
                step = deepcopy(original)
            else:
                step["status"] = original["status"]
        else:
            step["status"] = "pending"
        updated_steps.append(step)
    candidate.update(plan_version=plan["plan_version"], objective=plan["objective"],
                     status=plan["status"], steps=updated_steps)
    validate_plan_semantics(plan=candidate, tool_meta=tool_meta)
    if error_type == "bad_args":
        _check_bad_args_repair(failed_step, original_steps, updated_steps, step_results)
    return candidate
