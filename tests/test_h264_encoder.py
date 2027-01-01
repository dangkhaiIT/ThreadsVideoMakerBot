import subprocess

from utils import ffmpeg_utils


def test_nvenc_is_used_only_when_a_test_encode_succeeds(monkeypatch):
    monkeypatch.setattr(ffmpeg_utils.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(ffmpeg_utils.platform, "system", lambda: "Linux")
    for code, expected in ((1, "libx264"), (0, "h264_nvenc")):
        monkeypatch.setattr(
            ffmpeg_utils.subprocess,
            "run",
            lambda *a, **k: subprocess.CompletedProcess(a, code),
        )
        ffmpeg_utils.detect_h264_encoder.cache_clear()
        assert ffmpeg_utils.detect_h264_encoder() == expected
    ffmpeg_utils.detect_h264_encoder.cache_clear()
