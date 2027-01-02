"""Loopback-only Web and JSON fixtures, active only for the duration of an RF suite."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from robot.api.deco import keyword, library

PAGE = """<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<title>訂單明細</title>
<style>body{font:18px system-ui;background:#f4f7fa;color:#14293c}
main{max-width:520px;margin:12vh auto;padding:36px;background:white;border-radius:16px;border-top:6px solid #166758}
h1{font-size:28px;margin:12px 0 30px}p{display:flex;justify-content:space-between;border-top:1px solid #dce3e7;padding-top:18px}
small{color:#166758}b{font-variant-numeric:tabular-nums}</style>
<main><small>RF · 示範商店</small><h1>訂單明細</h1>
<p>訂單編號 <b id="order-id">0007</b></p>
<p>金額（TWD）<b id="amount">125</b></p></main></html>"""

# These sample API records are independent of both the rendered page and SQLite.
ORDERS = {"0007": 125, "0008": 320, "0009": 98}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.server.kind == "web" and self.path == "/":
            data, mime = PAGE.encode("utf-8"), "text/html; charset=utf-8"
        elif self.server.kind == "api" and self.path.startswith("/orders/") and self.path[8:] in ORDERS:
            order = self.path[8:]
            data = json.dumps({"id": order, "amount": ORDERS[order]}).encode()
            mime = "application/json"
        elif self.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@library(scope="SUITE")
class OrderDemo:
    def __init__(self):
        self.services = []

    @keyword
    def start_order_demo(self):
        try:
            for kind in ("web", "api"):
                server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
                server.kind = kind
                thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
                thread.start()
                self.services.append((server, thread))
            return [f"http://127.0.0.1:{s.server_port}" for s, _ in self.services]
        except Exception:
            self.stop_order_demo()
            raise

    @keyword
    def stop_order_demo(self):
        while self.services:
            server, thread = self.services.pop()
            server.shutdown()
            server.server_close()
            thread.join()
