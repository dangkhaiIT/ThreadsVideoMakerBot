"""Sandboxed Codex CLI runner triggered by /code from the whitelisted Telegram owner."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_REPO = "dangkhaiIT/ThreadsVideoMakerBot"


def check_codex_readiness() -> Dict[str, Any]:
    missing: List[str] = []
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        missing.append("OPENAI_API_KEY")
    if not os.environ.get("GITHUB_TOKEN", "").strip():
        missing.append("GITHUB_TOKEN")
    codex_bin = shutil.which("codex")
    return {
        "ok": (not missing) and bool(codex_bin),
        "missing_env": missing,
        "codex_installed": bool(codex_bin),
        "codex_bin": codex_bin or "",
    }


def _slugify(text: str, max_len: int = 28) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug[:max_len].strip("-") or "task"


def format_readiness_error(status: Dict[str, Any]) -> str:
    lines = ["🧑‍💻 <b>Codex Agent (/code) chưa sẵn sàng</b>"]
    if status.get("missing_env"):
        lines.append(
            "• Thiếu biến môi trường trên Railway: "
            + ", ".join(f"<code>{k}</code>" for k in status["missing_env"])
        )
    if not status.get("codex_installed"):
        lines.append("• Chưa tìm thấy CLI <code>codex</code> trong container.")
    lines.append(
        "\n<i>Vào Railway → Variables, tự dán 2 biến trên (KHÔNG gửi qua chat) rồi gửi lại <code>/code &lt;yêu cầu&gt;</code>!</i>"
    )
    return "\n".join(lines)


def run_codex_task(
    prompt: str,
    repo: str = "",
    timeout_sec: int = 300,
) -> Dict[str, Any]:
    """Run Codex CLI on a fresh git branch, execute unit tests, and return a concise summary."""
    clean_prompt = " ".join((prompt or "").split()).strip()
    if not clean_prompt:
        return {"ok": False, "error": "Thiếu yêu cầu sau lệnh /code."}

    status = check_codex_readiness()
    if not status["ok"]:
        return {"ok": False, "error": format_readiness_error(status), "html": True}

    repo_slug = (repo or os.environ.get("GITHUB_REPO") or DEFAULT_REPO).strip()
    gh_token = os.environ["GITHUB_TOKEN"].strip()
    data_dir = os.environ.get("THREADS_DATA_DIR", "").strip()
    work_root = (Path(data_dir) if data_dir else Path("/tmp")) / "codex_workspace"
    work_root.mkdir(parents=True, exist_ok=True)
    repo_dir = work_root / repo_slug.split("/")[-1]
    remote_url = f"https://x-access-token:{gh_token}@github.com/{repo_slug}.git"

    def _run(cmd: List[str], cwd: Path, timeout: int = 60) -> subprocess.CompletedProcess[str]:
        return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)

    try:
        if not (repo_dir / ".git").is_dir():
            r = _run(
                ["git", "clone", "--depth", "1", remote_url, str(repo_dir)], work_root, timeout=120
            )
            if r.returncode != 0:
                return {
                    "ok": False,
                    "error": f"Không clone được repo {repo_slug} (kiểm tra GITHUB_TOKEN).",
                }
        else:
            _run(["git", "remote", "set-url", "origin", remote_url], repo_dir)
            _run(["git", "fetch", "origin", "master", "--depth", "1"], repo_dir, timeout=60)
            _run(["git", "checkout", "-B", "master", "origin/master"], repo_dir)

        branch = f"codex/{time.strftime('%Y%m%d-%H%M')}-{_slugify(clean_prompt)}"
        _run(["git", "checkout", "-b", branch], repo_dir)

        codex_res = _run(
            [status["codex_bin"], "exec", "--full-auto", clean_prompt],
            repo_dir,
            timeout=timeout_sec,
        )
        diff_stat = _run(["git", "diff", "--stat"], repo_dir).stdout.strip()
        untracked = _run(
            ["git", "ls-files", "--others", "--exclude-standard"], repo_dir
        ).stdout.strip()
        if not diff_stat and not untracked:
            return {
                "ok": False,
                "error": f"Codex chạy xong nhưng không có thay đổi file nào (exit={codex_res.returncode}).",
            }

        test_res = _run(
            ["python3", "-m", "unittest", "discover", "-s", "tests"], repo_dir, timeout=120
        )
        _run(["git", "add", "-A"], repo_dir)
        _run(["git", "config", "user.name", "Toolmmo Codex Bot"], repo_dir)
        _run(["git", "config", "user.email", "codex-bot@toolmmo.local"], repo_dir)
        commit_msg = f"codex: {clean_prompt[:64]}"
        _run(["git", "commit", "-m", commit_msg], repo_dir)
        push_res = _run(["git", "push", "origin", branch], repo_dir, timeout=60)

        return {
            "ok": True,
            "repo": repo_slug,
            "branch": branch,
            "pushed": push_res.returncode == 0,
            "tests_passed": test_res.returncode == 0,
            "diff_stat": (diff_stat or untracked)[:1000],
            "test_tail": (test_res.stdout + "\n" + test_res.stderr)[-500:].strip(),
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Codex chạy quá thời gian giới hạn (timeout)."}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:220]}
