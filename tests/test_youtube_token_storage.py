import json
from pathlib import Path

from threads import youtube_uploader as yt


def test_saved_token_is_encrypted_and_plain_files_still_load(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("YOUTUBE_TOKEN_KEY", raising=False)
    path = tmp_path / "youtube_token.json"
    token = {"refresh_token": "r-123"}

    path.write_text(json.dumps(token))
    assert yt._load_json(path) == token

    yt._save_json(path, token)
    assert "r-123" not in path.read_text()
    assert yt._load_json(path) == token
    assert (tmp_path / "youtube.key").stat().st_mode & 0o777 == 0o600
