from __future__ import annotations

import hashlib
import os
import platform
import shutil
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

from threads.app_update import APP_VERSION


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


def _prepare_runtime_dirs() -> tuple[Path, Path]:
    """Return (bundle_dir, data_dir) supporting both source and PyInstaller frozen runs."""
    is_frozen = bool(getattr(sys, "frozen", False))
    bundle_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    if not is_frozen:
        return bundle_dir, bundle_dir

    data_dir = Path(os.environ.get("THREADS_DATA_DIR") or (Path.home() / "ThreadsVideoStudio"))
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "results" / "threads").mkdir(parents=True, exist_ok=True)
    (data_dir / "video_creation" / "data").mkdir(parents=True, exist_ok=True)
    os.environ["THREADS_DATA_DIR"] = str(data_dir)
    # Keep generated media outside the signed bundle, including on Windows.
    assets = data_dir / "assets"
    if assets.is_symlink() and not assets.exists():
        assets.unlink()
    if assets.is_symlink() and assets.resolve() == (bundle_dir / "assets").resolve():
        assets.unlink()
    assets.mkdir(exist_ok=True)
    fonts = bundle_dir / "fonts"
    if fonts.is_dir() and not (data_dir / "fonts").exists():
        shutil.copytree(fonts, data_dir / "fonts", dirs_exist_ok=True)
    return bundle_dir, data_dir


def main() -> None:
    bundle_dir, root_dir = _prepare_runtime_dirs()
    tools = [bundle_dir / "bin"]
    if sys.platform == "darwin":
        tools.extend([Path("/opt/homebrew/bin"), Path("/usr/local/bin")])
    os.environ["PATH"] = os.pathsep.join(
        [*(str(path) for path in tools if path.is_dir()), os.environ.get("PATH", "")]
    )
    os.chdir(root_dir)
    for p in (str(bundle_dir), str(root_dir)):
        if p not in sys.path:
            sys.path.insert(0, p)

    if len(sys.argv) > 1 and sys.argv[1] == "--worker-threads-maker":
        sys.argv = [sys.argv[0], *sys.argv[2:]]
        from threads_maker import run_threads_pipeline

        run_threads_pipeline()
        return

    os.environ.setdefault("THREADS_NO_BROWSER", "1")
    os.environ.setdefault("THREADS_ENFORCE_LICENSE", "1")
    hw_id = get_hardware_device_id()

    port = 4500
    server = None
    if not _is_existing_app_running(port):
        from threads_gui import AUTO_CONFIG_PATH as _AUTO_CFG_PATH
        from threads_gui import TG_BOT as _TG_BOT
        from threads_gui import ThreadingHTTPServer as _Srv
        from threads_gui import ThreadsGUIHandler
        from threads_gui import load_runtime_config as _load_rt_cfg

        port = _pick_free_port(4500)
        server = _Srv(("127.0.0.1", port), ThreadsGUIHandler)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            cfg = _load_rt_cfg(_AUTO_CFG_PATH)
            if (
                str(cfg.get("telegram_bot_token", "")).strip()
                and str(cfg.get("telegram_chat_id", "")).strip()
                and cfg.get("telegram_auto_schedule")
            ):
                _TG_BOT.start()
        except Exception:
            pass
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

    icon_path = bundle_dir / "assets" / "app_icon.png"
    if platform.system().lower() == "darwin" and icon_path.is_file():
        try:
            from AppKit import NSApplication, NSImage  # type: ignore

            app_img = NSImage.alloc().initWithContentsOfFile_(str(icon_path))
            if app_img is not None:
                NSApplication.sharedApplication().setApplicationIconImage_(app_img)
        except Exception:
            pass

    webview.create_window(
        f"Threads Video v{APP_VERSION}",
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
