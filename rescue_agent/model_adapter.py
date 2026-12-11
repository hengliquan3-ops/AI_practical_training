"""DashScope model adapter for the shared rescue-agent contract.

This module performs a chat-completions request, parses the model's complete
response as one JSON object, and makes bounded format-repair attempts.
It does not validate planning semantics, call tools, or update plan status.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

DEFAULT_ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
DEFAULT_MODEL = "qwen-flash"
MAX_ATTEMPTS = 3


class ModelOutputError(RuntimeError):
    """Raised when the model does not produce a valid JSON object in time."""


def _post_chat(
    *,
    system_prompt: str,
    user_prompt: str,
    api_key: str,
    model: str,
    endpoint: str,
    timeout_s: float,
) -> str:
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        # Do not include request headers or credentials in diagnostics.
        detail = exc.read().decode("utf-8", errors="replace")
        raise ModelOutputError(f"模型 API 返回 HTTP {exc.code}: {detail}") from None
    except urllib.error.URLError as exc:
        raise ModelOutputError(f"无法连接模型 API: {exc.reason}") from None
    except TimeoutError:
        raise ModelOutputError(f"模型 API 请求超时（{timeout_s:g} 秒）") from None

    try:
        response_data = json.loads(body)
        content = response_data["choices"][0]["message"]["content"]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        raise ModelOutputError("模型 API 响应不符合 Chat Completions 格式") from exc
    if not isinstance(content, str):
        raise ModelOutputError("模型响应 content 不是文本")
    return content


def request_json(*, system_prompt: str, user_prompt: str) -> dict[str, Any]:
    """Request one JSON object from the model with at most three total attempts.

    The first attempt uses the supplied prompts. If its content is not a JSON
    object, up to two repair attempts are made with the invalid content and a
    concise correction instruction. Semantic plan validation belongs to C;
    tool execution and status transitions belong to D and A respectively.

    Configuration:
        DASHSCOPE_API_KEY: required API key; never logged or embedded here.
        DASHSCOPE_BASE_URL: optional API base URL without the final path.
        DASHSCOPE_MODEL: optional model name (defaults to qwen-flash).
        MODEL_API_TIMEOUT_S: optional per-request timeout (defaults to 30).
    """
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise ModelOutputError("未设置 DASHSCOPE_API_KEY 环境变量")
    if not isinstance(system_prompt, str) or not isinstance(user_prompt, str):
        raise TypeError("system_prompt 和 user_prompt 必须是字符串")

    model = os.getenv("DASHSCOPE_MODEL", DEFAULT_MODEL)
    base_url = os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/")
    endpoint = base_url + "/chat/completions"
    try:
        timeout_s = float(os.getenv("MODEL_API_TIMEOUT_S", "30"))
    except ValueError as exc:
        raise ValueError("MODEL_API_TIMEOUT_S 必须是数字") from exc
    if timeout_s <= 0:
        raise ValueError("MODEL_API_TIMEOUT_S 必须大于 0")

    current_user_prompt = user_prompt
    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        raw_content = _post_chat(
            system_prompt=system_prompt,
            user_prompt=current_user_prompt,
            api_key=api_key,
            model=model,
            endpoint=endpoint,
            timeout_s=timeout_s,
        )
        try:
            parsed = json.loads(raw_content)
        except json.JSONDecodeError as exc:
            last_error = exc
            if attempt == MAX_ATTEMPTS:
                break
            current_user_prompt = (
                f"{user_prompt}\n\n上一次输出不是合法 JSON（解析错误位置：{exc.pos}）。"
                "请重新完成原任务，只输出一个合法 JSON 对象；不要输出 Markdown 或解释文字。"
            )
            continue

        if not isinstance(parsed, dict):
            last_error = ValueError("顶层 JSON 必须是对象")
            if attempt == MAX_ATTEMPTS:
                break
            current_user_prompt = (
                f"{user_prompt}\n\n上一次输出的顶层不是 JSON 对象。"
                "请重新完成原任务，只输出一个 JSON 对象，不要输出其他文字。"
            )
            continue
        return parsed

    reason = f"模型输出在 {MAX_ATTEMPTS} 次尝试后仍不是 JSON 对象"
    if isinstance(last_error, json.JSONDecodeError):
        reason += f"（{last_error.msg}，位置 {last_error.pos}）"
    elif last_error:
        reason += f"（{last_error}）"
    raise ModelOutputError(reason) from last_error

