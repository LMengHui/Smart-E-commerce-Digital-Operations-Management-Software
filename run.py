import argparse
import ctypes
import os
import sys
import threading
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from server import create_server
from storage import initialize


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--browser-only", action="store_true")
    args = parser.parse_args()
    try:
        initialize()
        server = None
        last_error = None
        for port in range(args.port, min(args.port + 30, 65536)):
            try:
                server = create_server(args.host, port)
                break
            except OSError as exc:
                last_error = exc
        if server is None:
            raise OSError("无法在指定端口及后续 29 个端口启动服务") from last_error
        address = "http://%s:%s" % (args.host, server.server_port)
        print("企政通智能电商数字化运营管理软件 V1.0")
        print("本地服务已启动：" + address)
        print("默认登录：admin / 123456")
        if getattr(sys, "frozen", False):
            if args.browser_only:
                webbrowser.open(address)
                server.serve_forever()
            else:
                run_app_window(server, address)
        else:
            if not args.no_browser:
                webbrowser.open(address)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("服务已停止")
            finally:
                server.server_close()
    except Exception as exc:
        if getattr(sys, "frozen", False):
            ctypes.windll.user32.MessageBoxW(
                0,
                "应用启动失败：%s" % exc,
                "企政通智能电商数字化运营管理软件",
                0x10,
            )
        else:
            raise


def run_app_window(server, address):
    try:
        import webview
    except ImportError as exc:
        raise RuntimeError("内置应用窗口组件缺失，请重新打包应用。") from exc

    service_thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.4}, daemon=True
    )
    service_thread.start()
    try:
        export_api = ExportApi()
        window = webview.create_window(
            "企政通智能电商数字化运营管理软件",
            address,
            width=1280,
            height=860,
            min_size=(980, 680),
            background_color="#f4f6f7",
            text_select=True,
            js_api=export_api,
        )
        export_api.window = window

        def stop_service():
            server.shutdown()
            server.server_close()

        window.events.closed += stop_service
        webview.start(gui="edgechromium", debug=False)
    except Exception as exc:
        server.shutdown()
        server.server_close()
        raise RuntimeError(
            "无法启动内置应用窗口，请安装 Microsoft Edge WebView2 运行时，"
            "或使用 --browser-only 改用系统浏览器。详情：%s" % exc
        ) from exc


class ExportApi:
    def __init__(self):
        self.window = None

    def save_csv(self, filename, content):
        import webview

        selected = self.window.create_file_dialog(
            webview.FileDialog.SAVE,
            save_filename=os.path.basename(filename),
            file_types=("CSV 文件 (*.csv)",),
        )
        if not selected:
            return ""
        path = selected[0] if isinstance(selected, (tuple, list)) else selected
        with open(path, "w", encoding="utf-8", newline="") as output:
            output.write(content)
        return path


if __name__ == "__main__":
    main()
