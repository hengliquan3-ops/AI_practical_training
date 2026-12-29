"""C owns the initial Plan, semantic checks and candidate repairs, never execution."""

from __future__ import annotations

from copy import deepcopy
import json
import re

from . import model_adapter, prompts
from .binding import resolve_args
from .contracts import (
    BindingError, ModelOutputError, Plan, PlanningError, PlanValidationError,
    ToolCatalog, ToolResult,
)
from .plan_validator import validate_plan
from .planning_rules import PLAN_RULES, RECOVERY_BY_ERROR, REPLAN_RULES


_LEGACY_REFERENCE = re.compile(r"\{\{[^{}]*\}\}|\$\{[^{}]*\}|\$s[0-9]+\b")


def _system_prompt(tool_meta: dict) -> str:
    """Give B the one runtime catalog that A supplied, without a second user copy."""
    try:
        catalog = ToolCatalog.from_dict(tool_meta)
        if not catalog.schema_version.strip() or not catalog.tools:
            raise PlanningError("No tools or schema version available for planning.")
        ids = [tool.tool_id for tool in catalog.tools]
        if len(set(ids)) != len(ids) or any(not name.strip() for name in ids):
            raise PlanningError("Invalid or duplicate tool ID.")
        for tool in catalog.tools:
            for schema in (tool.input_schema, tool.result_schema):
                if not isinstance(schema.get("properties"), dict):
                    raise PlanningError("Tool schemas must declare properties.")
        return prompts.build_system_prompt(tool_meta) + "\n\n" + PLAN_RULES
    except (ValueError, TypeError, RecursionError) as exc:
        raise PlanningError("Expected a versioned tool snapshot.") from exc


def _request_plan(system_prompt: str, user_prompt: str) -> dict:
    try:
        candidate = model_adapter.request_json(system_prompt=system_prompt, user_prompt=user_prompt)
    except ModelOutputError:
        raise
    except model_adapter.ModelOutputError:
        # B currently has its own exception class. Never expose the HTTP body to A.
        raise ModelOutputError("Model request or output processing failed.") from None
    except (ValueError, RecursionError):
        raise ModelOutputError("Invalid model configuration or response.") from None
    if not isinstance(candidate, dict):
        raise ModelOutputError("Expected one JSON object.")
    return deepcopy(candidate)


def _index_steps(plan: dict) -> dict[str, dict]:
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        raise PlanValidationError("Plan requires a nonempty steps list.")
    indexed = {}
    for step in steps:
        key = step.get("step_id") if isinstance(step, dict) else None
        if not isinstance(key, str) or not key.strip() or key in indexed:
            raise PlanValidationError("Plan contains an invalid or duplicate step_id.")
        indexed[key] = step
    return indexed


def _result_field(reference: str, outputs: dict) -> dict:
    # A's validator has already checked the path syntax and direct dependency.
    source, _, *fields = reference.split(".")
    schema = outputs[source]
    for field in fields:
        properties = schema.get("properties")
        schema = properties.get(field) if isinstance(properties, dict) else None
        if not isinstance(schema, dict):
            raise PlanValidationError(f"Unknown result field in {reference}.")
    return schema


def _types(schema: dict) -> set[str]:
    declared = schema.get("type")
    if isinstance(declared, str):
        return {declared}
    if isinstance(declared, list) and all(isinstance(item, str) for item in declared):
        return set(declared)
    return set()


def _check_references(value, schema: dict, outputs: dict, guard: str | None) -> None:
    if isinstance(value, dict) and "$ref" in value:
        ref = value["$ref"]
        possible = _types(_result_field(ref, outputs))
        expected = _types(schema)
        if "number" in expected:
            expected.add("integer")
        if ref == guard:
            possible.discard("null")
        if expected and not possible <= expected:
            raise PlanValidationError(f"{ref}: result type does not match the argument.")
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_references(item, schema.get("properties", {}).get(key, {}), outputs, guard)
    elif isinstance(value, list):
        for item in value:
            _check_references(item, schema.get("items", {}), outputs, guard)
    elif isinstance(value, str):
        # A quoted copy of a guard's path would be passed to D as a literal ID.
        text = value.strip()
        if _LEGACY_REFERENCE.search(value) or (guard and text == guard):
            raise PlanValidationError("Use a standalone $ref instead of interpolation.")
        if guard and text.startswith("{") and '"$ref"' in text:
            try:
                quoted = json.loads(text)
            except ValueError:
                return
            if quoted == {"$ref": guard}:
                raise PlanValidationError("A $ref object cannot be encoded as a string.")


def validate_plan_semantics(*, plan: Plan, tool_meta: dict) -> None:
    """Share A's graph/schema checks, then verify source fields and nullable bindings."""
    validate_plan(plan=plan, tool_meta=tool_meta)
    data = plan.to_dict()
    steps = _index_steps(data)
    tools = {tool["tool_id"]: tool for tool in tool_meta["tools"]}
    outputs = {key: tools[step["tool_id"]]["result_schema"] for key, step in steps.items()}
    for step in steps.values():
        condition = step["condition"]
        guard = condition["value"]["$ref"] if condition else None
        if guard is not None:
            _result_field(guard, outputs)
        schema = tools[step["tool_id"]]["input_schema"]
        _check_references(step["args"], schema, outputs, guard)


def _validated_plan(data: dict, tool_meta: dict) -> Plan:
    try:
        plan = Plan.from_dict(data)
        validate_plan_semantics(plan=plan, tool_meta=tool_meta)
    except (ValueError, RecursionError) as exc:
        raise PlanValidationError("Invalid plan structure.") from exc
    return plan


def create_plan(*, objective: str, tool_meta: dict) -> Plan:
    """Build the shared v1 object. A logs PlanningError and ModelOutputError."""
    if not isinstance(objective, str) or not objective.strip():
        raise PlanningError("Objective must be nonempty text.")
    try:
        data = _request_plan(_system_prompt(tool_meta), prompts.build_user_prompt(objective))
        data.update(plan_version="v1", objective=objective, status="pending", replan_reason="")
        for step in _index_steps(data).values():
            step["status"] = "pending"
        return _validated_plan(data, tool_meta)
    except (PlanValidationError, RecursionError) as exc:
        raise PlanningError("Invalid initial plan.") from exc


def _sources(value):
    if isinstance(value, dict):
        if "$ref" in value:
            yield value["$ref"].split(".", 1)[0]
        else:
            for item in value.values():
                yield from _sources(item)
    elif isinstance(value, list):
        for item in value:
            yield from _sources(item)


def _same(left, right) -> bool:
    # Python treats True and 1 as equal. They are different tool arguments.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _same_call(old, new, original, updated, results, completed):
    if old["tool_id"] != new["tool_id"]:
        return False
    try:
        before = resolve_args(args=old["args"], step_results=results)
        after = resolve_args(args=new["args"], step_results=results)
    except BindingError:
        # Compare unresolved references only when their upstream work is unchanged.
        if not _same(old["args"], new["args"]):
            return False
        pending = list(_sources(new["args"]))
        seen = set()
        while pending:
            key = pending.pop()
            if key in completed or key in seen:
                continue
            seen.add(key)
            if key not in original or original[key]["tool_id"] != updated[key]["tool_id"]:
                return False
            if not _same(original[key]["args"], updated[key]["args"]):
                return False
            pending.extend(_sources(updated[key]["args"]))
        return True
    return _same(before, after)


def _check_replays(original, updated, results, completed, failure):
    """Reject known replays even if the model gives the call a fresh step ID."""
    failed_id = failure["step_id"]
    for key, step in updated.items():
        if key in completed:
            continue
        # Keep unrelated, already scheduled operations intact.
        if key != failed_id and key in original and _same(step, original[key]):
            continue
        if failure["error_type"] == "bad_args" and _same_call(
            original[failed_id], step, original, updated, results, completed
        ):
            raise PlanValidationError(f"{key}: bad_args repair must change the failed arguments.")
        for source in completed:
            if _same_call(original[source], step, original, updated, results, completed):
                raise PlanValidationError(f"{key}: would repeat completed step {source}.")


def _result_snapshot(key, result, steps):
    if not isinstance(result, ToolResult) or key not in steps or (
        result.step_id != key or result.tool_id != steps[key]["tool_id"]
    ):
        raise PlanningError("Result does not match the plan step and tool.")
    return result.to_dict()


def replan(
    *, plan: Plan, step_results: dict[str, ToolResult], failed_result: ToolResult, tool_meta: dict
) -> Plan:
    """Return a complete candidate. A owns admission, version and status changes."""
    if (not isinstance(plan, Plan) or not isinstance(failed_result, ToolResult)
            or not isinstance(step_results, dict)):
        raise PlanningError("Expected a Plan and shared ToolResult objects.")
    try:
        current = plan.to_dict()
        original = _index_steps(current)
        failed_id = failed_result.step_id
        failure = _result_snapshot(failed_id, failed_result, original)
        history = {key: _result_snapshot(key, result, original) for key, result in step_results.items()}
    except (ValueError, RecursionError) as exc:
        raise PlanningError("Invalid replanning context.") from exc
    completed = {key for key, step in original.items()
                 if step["status"] == "done" or history.get(key, {}).get("ok")}
    if failure["ok"] or failed_id in completed or history.get(failed_id, failure) != failure:
        raise PlanningError("Expected the latest failure of an unfinished step.")
    system_prompt = _system_prompt(tool_meta) + "\n\n" + REPLAN_RULES
    user_prompt = json.dumps({
        "objective": current["objective"], "plan": current, "step_results": history,
        "failed_result": failure, "recovery_rule": RECOVERY_BY_ERROR[failure["error_type"]],
    }, ensure_ascii=False, allow_nan=False)
    candidate = _request_plan(system_prompt, user_prompt)
    proposed = _index_steps(candidate)
    if original.keys() - proposed.keys():
        raise PlanValidationError("A replan must retain all existing step IDs.")
    reason = candidate.get("replan_reason")
    if not isinstance(reason, str) or not reason.strip():
        raise PlanValidationError("A replan must state its replan_reason.")

    for key, step in proposed.items():
        if key in completed:
            proposed[key] = original[key]
        else:
            step["status"] = original[key]["status"] if key in original else "pending"
    candidate.update(plan_version=current["plan_version"], objective=current["objective"],
                     status=current["status"], steps=list(proposed.values()))
    result = _validated_plan(candidate, tool_meta)
    _check_replays(original, proposed, step_results, completed, failure)
    return result
