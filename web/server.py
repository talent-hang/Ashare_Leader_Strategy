"""盘后复盘前端本地静态服务（零依赖，基于 Python 标准库 http.server）。

示例用法:
  python web/server.py              # 默认在 127.0.0.1:8765 启动并自动打开浏览器
  python web/server.py --no-open    # 仅启动服务不自动弹窗
"""

from __future__ import annotations

import argparse
import datetime as dt
import functools
import http.server
import json
import socketserver
import sys
import urllib.parse
import webbrowser
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.collectors.stock_klines import fetch_stock_kline_entry  # noqa: E402


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/stock_kline":
            qs = urllib.parse.parse_qs(parsed.query)
            code = (qs.get("code") or [""])[0].strip()
            date_str = (qs.get("date") or [""])[0].strip()
            if not code:
                self._send_json(400, {"error": "missing code"})
                return
            try:
                end_dt = dt.datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else None
                entry = fetch_stock_kline_entry(code, end_date=end_dt, use_cache=True)
                self._send_json(200, entry)
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})
            return
        super().do_GET()

    def _send_json(self, status: int, payload: object) -> None:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def main() -> int:
    parser = argparse.ArgumentParser(description="启动 A 股短线龙头战法盘后复盘网页看板")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()

    handler = functools.partial(QuietHandler, directory=str(PROJECT_ROOT))
    url = f"http://{args.host}:{args.port}/web/"

    with ThreadingHTTPServer((args.host, args.port), handler) as httpd:
        print(f"复盘前端服务已启动: {url} (按 Ctrl+C 退出)")
        if not args.no_open:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n服务已停止。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
