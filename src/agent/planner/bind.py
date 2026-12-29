"""Resolve step argument placeholders from successful upstream results."""

import json
from copy import deepcopy

from .validate import _BINDING


class _BindingError(ValueError):
    """A placeholder could not be resolved safely."""


def _error(step_id, message: str) -> tuple[None, list[dict]]:
    issue = {"code": "bad_args", "message": message, "retryable": False}
    if isinstance(step_id, str):
        issue["step_id"] = step_id
    return None, [issue]


def _lookup(match, dependencies: set[str], results: dict, argument: str):
    reference = match[0][2:-2]
    step_id, _, field_path = reference.split(".", 2)
    if step_id not in dependencies:
        raise _BindingError(f"{argument}: {step_id!r} is not in depends_on.")
    if step_id not in results:
        raise _BindingError(f"{argument}: no completed result for {step_id!r}.")

    value = results[step_id]
    for field in field_path.split("."):
        if not isinstance(value, dict) or field not in value:
            raise _BindingError(f"{argument}: missing result field {reference!r}.")
        value = value[field]
    return value


def _resolve_text(text: str, dependencies: set[str], results: dict, argument: str):
    if "{{" in _BINDING.sub("", text):
        raise _BindingError(f"{argument}: invalid placeholder; expected {{{{s1.result.field}}}}.")

    if match := _BINDING.fullmatch(text):
        return deepcopy(_lookup(match, dependencies, results, argument))

    def as_text(match) -> str:
        value = _lookup(match, dependencies, results, argument)
        if isinstance(value, str):
            return value
        try:
            return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise _BindingError(f"{argument}: {match[0]} cannot be inserted as JSON text.") from exc

    return _BINDING.sub(as_text, text)


def _resolve_value(value, dependencies: set[str], results: dict, argument: str):
    if isinstance(value, str):
        return _resolve_text(value, dependencies, results, argument)
    if isinstance(value, dict):
        return {
            key: _resolve_value(item, dependencies, results, f"{argument}.{key}")
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _resolve_value(item, dependencies, results, f"{argument}[{index}]")
            for index, item in enumerate(value)
        ]
    return value


def resolve_args(step: dict, results: dict) -> tuple[dict | None, list[dict]]:
    """Return new args and no errors, or None and a bad_args violation.

    Results map step IDs to successful tool result objects, without the
    surrounding tool response. Dot-separated field paths traverse objects.
    A whole placeholder preserves the JSON value type; an embedded placeholder
    produces text. The caller checks the bound arguments against its tool schema.
    """
    step_id = step.get("step_id") if isinstance(step, dict) else None
    if not isinstance(step, dict) or not isinstance(step.get("args"), dict):
        return _error(step_id, "Step args must be an object.")
    if not isinstance(results, dict):
        return _error(step_id, "Completed results must be an object keyed by step ID.")

    dependencies = step.get("depends_on")
    if not isinstance(dependencies, list) or not all(
        isinstance(dependency, str) for dependency in dependencies
    ):
        return _error(step_id, "depends_on must be a list of step IDs.")

    try:
        return _resolve_value(step["args"], set(dependencies), results, "args"), []
    except _BindingError as exc:
        return _error(step_id, str(exc))
    except RecursionError:
        return _error(step_id, "Step args or a referenced result is nested too deeply.")
