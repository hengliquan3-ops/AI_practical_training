"""file.write：UTF-8 覆盖写入（mode=real）。

- 字节数 = len(content.encode("utf-8"))，二进制写入，不做换行转换。
- 不自动创建父目录；路径是目录、无权限等 OSError 由执行器映射为 tool_error。
- content 允许显式空字符串（写空文件）；path 的空白校验由执行器按 schema 完成。
"""

from __future__ import annotations

from typing import Any, Dict, Mapping


def file_write(args: Mapping[str, Any]) -> Dict[str, Any]:
    path = args["path"]
    content = args["content"]

    try:
        data = content.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"content 无法编码为 UTF-8: {exc}") from exc

    # 不捕获 OSError：交给执行器统一映射为 tool_error，并保留原始异常信息。
    with open(path, "wb") as handle:
        handle.write(data)

    return {"path": path, "bytes_written": len(data)}
