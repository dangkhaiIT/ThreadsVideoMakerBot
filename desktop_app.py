from __future__ import annotations

import hashlib
import os
import platform
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path


def get_hardware_device_id() -> str:
    """Return a stable hardware-bound device ID on macOS and Windows."""
    sys_name = platform.system().lower()
    raw = ""
    try:
        if sys_name == "darwin":
            out = subprocess.check_output(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            for line in out.splitlines():
                if "IOPlatformUUID" in line and "=" in line:
                    raw = line.split("=", 1)[1].strip().strip('"')
                    break
        elif sys_name == "windows":
            import winreg  # type: ignore

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
            ) as k:
                val, _ = winreg.QueryValueEx(k, "MachineGuid")
                raw = str(val).strip()
    except Exception:
        raw = ""

    if not raw:
        raw = f"{sys_name}:{platform.node()}:{uuid.getnode()}"

    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    prefix = "mac" if sys_name == "darwin" else ("win" if sys_name == "windows" else "desk")
    return f"{prefix}_{digest}"


def _is_existing_app_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1.2) as r:
            return r.status == 200
    except Exception:
        return False


def _pick_free_port(preferred: int = 4500) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> None:
    root_dir = Path(__file__).resolve().parent
    os.chdir(root_dir)
    if str(root_dir) not in sys.path:
        sys.path.insert(0, str(root_dir))

    os.environ.setdefault("THREADS_NO_BROWSER", "1")
    os.environ.setdefault("THREADS_ENFORCE_LICENSE", "1")
    hw_id = get_hardware_device_id()

    port = 4500
    server = None
    if not _is_existing_app_running(port):
        from threads_gui import ThreadingHTTPServer as _Srv, ThreadsGUIHandler

        port = _pick_free_port(4500)
        server = _Srv(("127.0.0.1", port), ThreadsGUIHandler)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        time.sleep(0.35)

    app_url = f"http://127.0.0.1:{port}/app?hw_id={urllib.parse.quote(hw_id)}"

    try:
        import webview  # type: ignore
    except ImportError:
        import webbrowser

        print("Không tìm thấy pywebview; mở tạm bằng trình duyệt mặc định:", app_url)
        webbrowser.open(app_url)
        if server is not None:
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                server.shutdown()
        return

    icon_path = root_dir / "assets" / "app_icon.png"
    if platform.system().lower() == "darwin" and icon_path.is_file():
        try:
            from AppKit import NSApplication, NSImage  # type: ignore

            app_img = NSImage.alloc().initWithContentsOfFile_(str(icon_path))
            if app_img is not None:
                NSApplication.sharedApplication().setApplicationIconImage_(app_img)
        except Exception:
            pass

    webview.create_window(
        "Threads Video v1.0.0",
        app_url,
        width=1360,
        height=860,
        min_size=(1060, 720),
    )
    try:
        webview.start()
    finally:
        if server is not None:
            server.shutdown()


if __name__ == "__main__":
    main()
