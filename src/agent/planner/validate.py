"""Check a parsed plan against the v0.9 draft before scheduling it."""

import re
from math import isfinite

from .topo import CycleError, topo_order


_PLAN_FIELDS = {"plan_version", "objective", "steps", "status"}
_STEP_FIELDS = {"step_id", "tool_id", "args", "depends_on", "retry_policy"}
_STATUSES = {"pending", "running", "done", "failed", "skipped"}
_VERSION = re.compile(r"v[0-9]+")
_STEP_ID = re.compile(r"s[0-9]+")
_TOOL_ID = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+")
_BINDING = re.compile(r"\{\{(s[0-9]+)\.result\.[^{}\s.]+(?:\.[^{}\s.]+)*\}\}")
_JSON_TYPES = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
    "null": (type(None),),
}


def _violation(code: str, message: str, step_id: str | None = None) -> dict:
    issue = {"code": code, "message": message}
    if step_id is not None:
        issue["step_id"] = step_id
    return issue


def _field_problem(value, required, optional=frozenset()) -> str | None:
    if not isinstance(value, dict):
        return "must be an object"
    if missing := required - value.keys():
        return f"missing fields: {sorted(missing)}"
    if extra := value.keys() - required - optional:
        return f"unexpected fields: {sorted(extra, key=str)}"
    return None


def _matches(pattern, value) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _valid_status(value) -> bool:
    return isinstance(value, str) and value in _STATUSES


def _step_problem(step) -> str | None:
    if problem := _field_problem(step, _STEP_FIELDS, {"status"}):
        return problem
    if not _matches(_STEP_ID, step["step_id"]):
        return "step_id must use the form 's1'"
    if not _matches(_TOOL_ID, step["tool_id"]):
        return "tool_id must be a dotted name such as 'calc.eval'"
    if not isinstance(step["args"], dict) or not all(
        isinstance(key, str) for key in step["args"]
    ):
        return "args must be an object with string keys"
    dependencies = step["depends_on"]
    if not isinstance(dependencies, list) or not all(
        _matches(_STEP_ID, dependency) for dependency in dependencies
    ):
        return "depends_on must be a list of step IDs"
    if len(dependencies) != len(set(dependencies)):
        return "depends_on must not repeat a step ID"
    policy = step["retry_policy"]
    if problem := _field_problem(policy, {"max_retry", "timeout_s"}):
        return f"retry_policy {problem}"
    retries = policy["max_retry"]
    timeout = policy["timeout_s"]
    if type(retries) is not int or not 0 <= retries <= 5:
        return "retry_policy.max_retry must be an integer from 0 to 5"
    if type(timeout) not in (int, float) or not 0 < timeout <= 60:
        return "retry_policy.timeout_s must be greater than 0 and at most 60"
    if "status" in step and not _valid_status(step["status"]):
        return "status is not a supported step status"
    return None


def _tool_index(tools_meta: list) -> tuple[dict, str | None]:
    """Index the provisional metadata: id and args_schema.properties.type."""
    if not isinstance(tools_meta, list):
        return {}, "tools_meta must be a list"
    index = {}
    for entry in tools_meta:
        tool_id = entry.get("id") if isinstance(entry, dict) else None
        if not _matches(_TOOL_ID, tool_id) or tool_id in index:
            return {}, f"Invalid or duplicate tool metadata id: {tool_id!r}."
        schema = entry.get("args_schema")
        properties = schema.get("properties") if isinstance(schema, dict) else None
        if not isinstance(properties, dict):
            return {}, f"Tool {tool_id!r} lacks args_schema.properties."
        types = {}
        for name, declaration in properties.items():
            allowed = declaration.get("type") if isinstance(declaration, dict) else None
            if isinstance(allowed, str):
                allowed = [allowed]
            if not isinstance(name, str) or not isinstance(allowed, list) or not allowed:
                return {}, f"Tool {tool_id!r} has invalid metadata for argument {name!r}."
            if any(not isinstance(kind, str) or kind not in _JSON_TYPES for kind in allowed):
                return {}, f"Tool {tool_id!r} has unsupported types for argument {name!r}."
            types[name] = tuple(t for kind in allowed for t in _JSON_TYPES[kind])
        index[tool_id] = types
    return index, None


def _argument_problems(args: dict, expected: dict):
    # v0.9 requires every declared key and rejects undeclared keys.
    for key in sorted(expected.keys() - args.keys()):
        yield f"Missing argument {key!r}."
    for key in sorted(args.keys() - expected.keys()):
        yield f"Unexpected argument {key!r}."
    for key in sorted(args.keys() & expected.keys()):
        value = args[key]
        if _matches(_BINDING, value):
            # The type of a whole placeholder is checked after it is resolved.
            continue
        if type(value) not in expected[key] or (type(value) is float and not isfinite(value)):
            yield f"Argument {key!r} has an invalid type or value."


def _binding_problems(args: dict, dependencies: list[str]):
    stack = list(args.values())
    referenced = set()
    while stack:
        value = stack.pop()
        if isinstance(value, str):
            referenced.update(match[1] for match in _BINDING.finditer(value))
            remainder = _BINDING.sub("", value)
            if "{{" in remainder:
                yield "Invalid parameter placeholder; expected {{s1.result.field}}."
        elif isinstance(value, dict):
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    for step_id in sorted(referenced - set(dependencies)):
        yield f"Parameter placeholder references {step_id!r} outside depends_on."


def validate_plan(plan: dict, tools_meta: list) -> list[dict]:
    """Return contract violations; an empty list means the plan can be scheduled.

    The tool metadata is supplied by the caller. This revision checks its
    declared argument keys and JSON value types; runtime binding checks the
    values that become available only after previous steps have executed.
    """
    if problem := _field_problem(plan, _PLAN_FIELDS, {"replan_reason"}):
        return [_violation("schema_error", f"Plan {problem}.")]

    issues = []
    if not _matches(_VERSION, plan["plan_version"]):
        issues.append(_violation("schema_error", "plan_version must use the form 'v1'."))
    if not isinstance(plan["objective"], str) or not plan["objective"]:
        issues.append(_violation("schema_error", "objective must be nonempty text."))
    if not _valid_status(plan["status"]):
        issues.append(_violation("schema_error", "Invalid plan status."))
    if "replan_reason" in plan and not isinstance(plan["replan_reason"], str):
        issues.append(_violation("schema_error", "replan_reason must be text."))

    steps = plan["steps"]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
        issues.append(_violation("schema_error", "steps must contain 1 to 8 items."))
        return issues

    step_ids = set()
    for index, step in enumerate(steps):
        if problem := _step_problem(step):
            step_id = step.get("step_id") if isinstance(step, dict) else None
            issues.append(_violation(
                "schema_error", f"steps[{index}]: {problem}.",
                step_id if _matches(_STEP_ID, step_id) else None,
            ))
            continue
        step_id = step["step_id"]
        if step_id in step_ids:
            issues.append(_violation("schema_error", f"Duplicate step_id {step_id!r}.", step_id))
        step_ids.add(step_id)

    if issues:
        return issues
    tool_index, metadata_error = _tool_index(tools_meta)
    if metadata_error:
        return [_violation("schema_error", metadata_error)]

    missing_dependency = False
    for step in steps:
        step_id = step["step_id"]
        tool_id = step["tool_id"]
        if tool_id not in tool_index:
            issues.append(_violation("not_found", f"Unknown tool {tool_id!r}.", step_id))
        else:
            issues.extend(
                _violation("bad_args", problem, step_id)
                for problem in _argument_problems(step["args"], tool_index[tool_id])
            )
        for dependency in step["depends_on"]:
            if dependency not in step_ids:
                issues.append(_violation("dep_error", f"Unknown dependency {dependency!r}.", step_id))
                missing_dependency = True
        issues.extend(
            _violation("binding_error", problem, step_id)
            for problem in _binding_problems(step["args"], step["depends_on"])
        )

    if not missing_dependency:
        try:
            topo_order(steps)
        except CycleError as exc:
            issues.append(_violation("cycle_error", str(exc)))

    return issues
