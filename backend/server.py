import json
import mimetypes
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote
import api
import security

ROOT = (
    sys._MEIPASS
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
FRONTEND = os.path.join(ROOT, "frontend")


class OperationsHandler(BaseHTTPRequestHandler):
    server_version = "QZTOperations/1.0"
    sys_version = ""

    def log_message(self, format, *args):
        return

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def do_PATCH(self):
        self.handle_request()

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Allow", "GET, POST, PATCH, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def handle_request(self):
        try:
            path, query = api.parse_path(self.path)
            if not path.startswith("/api/"):
                self.serve_static(path)
                return
            token = self.read_token()
            self.token = token
            user = security.session(token)
            request_body = api.body(self) if self.command in ("POST", "PATCH") else {}
            result = api.dispatch(self, self.command, path, query, request_body, user)
            if result is None:
                api.respond(self, 404, {"error": "接口不存在"})
            else:
                api.respond(self, 200, {"data": result})
        except PermissionError as exc:
            api.respond(self, 401 if "登录" in str(exc) else 403, {"error": str(exc)})
        except ValueError as exc:
            api.respond(self, 400, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            api.respond(self, 500, {"error": "服务处理失败", "detail": str(exc)})

    def read_token(self):
        header = self.headers.get("Authorization", "")
        if header.startswith("Bearer "):
            return header[7:].strip()
        cookie = self.headers.get("Cookie", "")
        match = re.search(r"(?:^|;\s*)qzt_session=([^;]+)", cookie)
        return unquote(match.group(1)) if match else ""

    def serve_static(self, path):
        if path == "/":
            path = "/index.html"
        normalized = os.path.normpath(path.lstrip("/\\"))
        if normalized.startswith(".."):
            api.respond(self, 404, {"error": "文件不存在"})
            return
        target = os.path.abspath(os.path.join(FRONTEND, normalized))
        if not target.startswith(
            os.path.abspath(FRONTEND) + os.sep
        ) and target != os.path.join(FRONTEND, "index.html"):
            api.respond(self, 404, {"error": "文件不存在"})
            return
        if not os.path.isfile(target):
            api.respond(self, 404, {"error": "页面不存在"})
            return
        content_type = mimetypes.guess_type(target)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in (
            "application/javascript",
            "application/json",
        ):
            content_type += "; charset=utf-8"
        with open(target, "rb") as file:
            content = file.read()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def create_server(host="127.0.0.1", port=8766):
    server = LocalServer((host, port), OperationsHandler)
    return server
