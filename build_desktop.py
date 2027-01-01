"""Build and smoke-test a desktop release without copying local runtime state."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def check_release(bundle: Path) -> None:
    private_names = {
        "threads_auto.json",
        "threads_auth.json",
        "threads_tiktok_auth.json",
        "licensing.db",
        "publish_status.json",
        ".env",
    }
    for entry in bundle.rglob("*"):
        name = entry.name.lower()
        if (
            name in private_names
            or "video_creation/data/" in entry.as_posix().lower()
            or (name.startswith("telegram_") and entry.suffix in {".log", ".json"})
        ):
            raise RuntimeError(f"Unexpected runtime data in release: {entry}")
    mac = bundle.suffix == ".app"
    base = bundle / "Contents/Frameworks" if mac else bundle / "_internal"
    suffix = ".exe" if sys.platform == "win32" else ""
    tools = base / "bin"
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join([str(tools), str(base), os.defpath])
    with tempfile.TemporaryDirectory() as temp:
        sample = Path(temp) / "sample.mp4"
        subprocess.run(
            [
                str(tools / ("ffmpeg" + suffix)),
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:s=180x320:d=0.3",
                "-c:v",
                "libx264",
                str(sample),
            ],
            check=True,
            env=env,
            timeout=30,
        )
        probe = subprocess.check_output(
            [
                str(tools / ("ffprobe" + suffix)),
                "-v",
                "error",
                "-show_streams",
                "-of",
                "json",
                str(sample),
            ],
            env=env,
            timeout=30,
        )
        if json.loads(probe)["streams"][0]["codec_name"] != "h264":
            raise RuntimeError("Bundled H.264 encoder test failed")


def package_mac(bundle: Path) -> Path:
    # File Provider can re-add FinderInfo on Desktop. Sign in a local temp directory.
    archive = bundle.with_suffix(".zip")
    with tempfile.TemporaryDirectory() as temp:
        staged = Path(temp) / bundle.name
        subprocess.run(["ditto", "--noextattr", "--norsrc", str(bundle), str(staged)], check=True)
        subprocess.run(
            ["codesign", "--force", "--deep", "--sign", "-", "--timestamp=none", str(staged)],
            check=True,
        )
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(staged)], check=True)
        check_release(staged)
        subprocess.run(
            ["ditto", "-c", "-k", "--keepParent", "--norsrc", str(staged), str(archive)], check=True
        )
    return archive


def main() -> None:
    root = Path(__file__).resolve().parent
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--distpath",
            "dist/release",
            "ThreadsVideoStudio.spec",
        ],
        cwd=root,
        check=True,
    )
    name = "ThreadsVideoStudio.app" if sys.platform == "darwin" else "ThreadsVideoStudio"
    bundle = root / "dist/release" / name
    if sys.platform == "darwin":
        print(package_mac(bundle))
    else:
        check_release(bundle)
    print("Desktop build verified: dist/release")


if __name__ == "__main__":
    main()
