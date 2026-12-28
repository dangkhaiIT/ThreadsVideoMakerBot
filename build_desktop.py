"""Build standalone Desktop App (.app on macOS, .exe on Windows) via PyInstaller."""
from __future__ import annotations

import platform
import subprocess
import sys
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parent
    sep = ";" if platform.system().lower() == "windows" else ":"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "ThreadsVideo",
        f"--add-data=threads{sep}threads",
        f"--add-data=utils{sep}utils",
        f"--add-data=video_creation{sep}video_creation",
        "desktop_app.py",
    ]
    print("Running:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(root))
    print("Done! Check dist/ThreadsVideo.app (macOS) or dist/ThreadsVideo/ThreadsVideo.exe (Windows).")


if __name__ == "__main__":
    main()
