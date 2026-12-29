"""Loopback-only dashboard for the offline rescue demonstration."""

import argparse
import json
import os
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from . import agent_loop, fault_config, model_adapter
from .contracts import EventLog

_WEB = Path(__file__).with_name("web")
_STATIC = {"/": ("index.html", "text/html"), "/app.css": ("app.css", "text/css"),
           "/app.js": ("app.js", "text/javascript")}
_SCENARIOS = {"target": "area_a", "empty": "area_c", "recover": "area_a"}
_RUN_ID = re.compile(r"run_[0-9a-f]{32}")


def _demo_plan(area, recovering):
    ref = {"$ref": "s1.result.candidate_target_id"}
    return {
        "objective": f"搜索 {area}，发现候选目标后复核",
        "steps": [
            {"step_id": "s1", "tool_id": "rescue.search", "args": {"area_id": area},
             "depends_on": [], "condition": None,
             "retry_policy": {"max_retry": 1, "timeout_s": 10}},
            {"step_id": "s2", "tool_id": "rescue.verify_target", "args": {"target_id": ref},
             "depends_on": ["s1"], "condition": {"op": "not_null", "value": ref},
             "retry_policy": {"max_retry": 0 if recovering else 1, "timeout_s": 10}},
        ],
    }


def _run_demo(scenario, output):
    recovering = scenario == "recover"
    plan = _demo_plan(_SCENARIOS[scenario], recovering)
    responses = [json.dumps(plan, ensure_ascii=False)]
    if recovering:
        responses.append(json.dumps({**plan, "replan_reason": "恢复模拟复核"}, ensure_ascii=False))
    fault_config.reset_fault_state()
    try:
        if recovering:
            fault_config.configure_fault(step_id="s2", mode="once_timeout")
        # Only replace model transport. The single-threaded HTTP server isolates fault state.
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "offline-demo", "MODEL_API_TIMEOUT_S": "10"}):
            with patch.object(model_adapter, "_post_chat", side_effect=responses):
                result = agent_loop.run_agent(objective=plan["objective"], output_dir=str(output))
        return result.run_id
    finally:
        fault_config.reset_fault_state()


def _read_run(output, run_id):
    path = output / run_id / "events.jsonl"
    if not _RUN_ID.fullmatch(run_id) or path.resolve() != path or not path.is_file():
        raise FileNotFoundError
    events = [EventLog.from_json(line).to_dict() for line in path.read_text(encoding="utf-8").splitlines()]
    if not events or events[-1]["event"] != "final":
        raise ValueError("Missing final event")
    return {"id": run_id, "events": events}


class DashboardHandler(BaseHTTPRequestHandler):
    def _local_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _send(self, status, mime, body):
        self.send_response(status)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, body):
        self._send(status, "application/json", json.dumps(body, ensure_ascii=False).encode())

    def do_GET(self):
        if not self._local_host():
            self._json(403, {"error": "仅支持本地访问"})
            return
        output = self.server.output_dir
        if self.path in _STATIC:
            name, mime = _STATIC[self.path]
            self._send(200, mime, (_WEB / name).read_bytes())
        elif self.path == "/api/runs":
            history = []
            for path in sorted(output.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                if len(history) == 30:
                    break
                try:
                    run = _read_run(output, path.name)
                except (FileNotFoundError, ValueError, UnicodeError):
                    continue
                first, final = run["events"][0], run["events"][-1]
                history.append({"id": path.name, "ts": first["ts"],
                                "objective": (first["input"] or {}).get("objective"),
                                "status": (final["output"] or {}).get("status")})
            self._json(200, history)
        elif self.path.startswith("/api/runs/"):
            try:
                run = _read_run(output, self.path.removeprefix("/api/runs/"))
            except (FileNotFoundError, ValueError, UnicodeError):
                self._json(404, {"error": "找不到完整的运行记录"})
            else:
                self._json(200, run)
        else:
            self._json(404, {"error": "页面不存在"})

    def do_POST(self):
        origin = self.headers.get("Origin")
        if (not self._local_host()
                or (origin and origin != "http://" + self.headers["Host"])):
            self._json(403, {"error": "仅支持本地访问"})
            return
        if self.path != "/api/runs":
            self._json(404, {"error": "接口不存在"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 512 or self.headers.get_content_type() != "application/json":
                raise ValueError
            payload = json.loads(self.rfile.read(length))
            scenario = payload.get("scenario") if isinstance(payload, dict) else None
            if not isinstance(scenario, str) or scenario not in _SCENARIOS:
                raise ValueError
        except (ValueError, UnicodeError):
            self._json(400, {"error": "请选择有效的演示场景"})
            return
        try:
            run_id = _run_demo(scenario, self.server.output_dir)
            self._json(201, _read_run(self.server.output_dir, run_id))
        except Exception:
            self.log_error("offline demonstration failed")
            self._json(500, {"error": "演示执行失败，请查看服务端输出"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/dashboard"))
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with HTTPServer(("127.0.0.1", args.port), DashboardHandler) as server:
        server.output_dir = output
        print(f"救援任务控制台 http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
