"""Read one JSON plan object from text."""

import json
import re


_OPENING_FENCE = re.compile(r"(`{3,}|~{3,})[ \t]*(?:json)?[ \t]*", re.IGNORECASE)


def _parse_error(message: str) -> tuple[None, dict[str, str]]:
    return None, {"code": "parse_error", "message": message}


def _reject_non_json_constant(literal: str) -> None:
    raise ValueError(f"{literal!r} is not a JSON number")


def parse_plan(text: str) -> tuple[dict | None, dict[str, str] | None]:
    """Return (plan, None) or (None, error) for JSON or one fenced block."""
    if not isinstance(text, str):
        return _parse_error("Plan input must be text.")

    payload = text.strip()
    first_line, _, rest = payload.partition("\n")
    opening = _OPENING_FENCE.fullmatch(first_line.rstrip("\r"))
    if opening:
        payload, _, last_line = rest.rpartition("\n")
        fence = opening.group(1)
        closing = last_line.strip()
        if len(closing) < len(fence) or closing != fence[0] * len(closing):
            return _parse_error("Expected one complete Markdown JSON code block.")

    if not payload.strip():
        return _parse_error("Plan JSON is empty.")

    try:
        plan = json.loads(payload, parse_constant=_reject_non_json_constant)
    except json.JSONDecodeError as exc:
        return _parse_error(
            f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        )
    except ValueError as exc:
        return _parse_error(f"Invalid JSON: {exc}")
    except RecursionError:
        return _parse_error("Plan JSON is nested too deeply.")

    if not isinstance(plan, dict):
        return _parse_error("Plan JSON must be an object.")

    return plan, None
