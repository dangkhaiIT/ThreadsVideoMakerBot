from pathlib import Path

import threads_gui
from threads import telegram_bot
from threads.music_agent import LIGHT_TOPIC_WORDS_RE


def test_find_link_matches_the_host_not_a_substring():
    find = telegram_bot._find_link
    hosts = telegram_bot.THREADS_HOSTS
    url = "https://www.threads.com/@a/post/b"
    assert find(f"/qc {url}", hosts) == url
    assert find("https://evil.example/threads.com/x", hosts) == ""
    assert find("https://notthreads.com/x", hosts) == ""
    assert find("https://www.tiktok.com/view/product/1", ("tiktok.com",), "/view/product/")


def test_result_video_must_be_directly_inside_results(tmp_path: Path, monkeypatch):
    results = tmp_path / "results"
    results.mkdir()
    (results / "ok.mp4").write_bytes(b"x")
    (tmp_path / "secret.mp4").write_bytes(b"x")
    (results / "link.mp4").symlink_to(tmp_path / "secret.mp4")
    monkeypatch.setattr(threads_gui, "RESULTS_DIR", results)

    assert threads_gui._resolve_result_video("ok.mp4") == (results / "ok.mp4").resolve()
    for name in ("", "..", "missing.mp4", "link.mp4"):
        assert threads_gui._resolve_result_video(name) is None


def test_emoticon_count_is_unchanged():
    assert LIGHT_TOPIC_WORDS_RE.findall("vui =))) ===) :))") == ["=)))", "=)", ":))"]
