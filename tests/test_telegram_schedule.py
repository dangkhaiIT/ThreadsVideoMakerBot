import json
from pathlib import Path

import pytest

from threads import telegram_bot


class Killed(BaseException):
    """Stands in for the process dying mid-render (OOM kill)."""


class FakeClient:
    def __init__(self, token):
        pass

    def get_me(self):
        return {"username": "bot"}

    def send_message(self, *args, **kwargs):
        pass


def test_interrupted_daily_build_is_not_rerun_on_restart(tmp_path: Path, monkeypatch):
    config = tmp_path / "cfg.json"
    config.write_text(
        json.dumps(
            {
                "telegram_bot_token": "t",
                "telegram_chat_id": "1",
                "telegram_public_mode": False,
                "telegram_auto_schedule": True,
                "telegram_schedule_time": "00:00",
            }
        )
    )
    state = tmp_path / "state.json"

    on_disk = {}

    def die(**kwargs):
        # An OOM kill runs no cleanup, so only what is on disk now survives.
        on_disk.update(json.loads(state.read_text()))
        raise Killed()

    monkeypatch.setattr(telegram_bot, "TelegramBotClient", FakeClient)
    monkeypatch.setattr(telegram_bot, "run_daily_channel_autobuild", die)

    with pytest.raises(Killed):
        telegram_bot.run_telegram_bot_loop(
            config_path=config, state_file=state, log_file=tmp_path / "bot.log"
        )

    assert not telegram_bot._should_run_daily_schedule(json.loads(config.read_text()), on_disk)
