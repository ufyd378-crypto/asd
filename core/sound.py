"""
Простые звуковые сигналы. Проигрываются в отдельном потоке чтобы не
блокировать UI.

play_purchase() — звук успешной покупки (короткий мажорный аккорд)
play_error()    — звук ошибки (короткий низкий бип)
"""
from __future__ import annotations

import threading
from typing import Optional

# Включено по умолчанию, юзер может выключить через настройки
_enabled: bool = True


def set_enabled(value: bool):
    global _enabled
    _enabled = bool(value)


def is_enabled() -> bool:
    return _enabled


def _beep(freq: int, dur_ms: int):
    try:
        import winsound
        winsound.Beep(int(freq), int(dur_ms))
    except Exception:
        pass


def _play_async(seq: list[tuple[int, int]]):
    if not _enabled:
        return
    def _run():
        for freq, dur in seq:
            _beep(freq, dur)
    threading.Thread(target=_run, daemon=True).start()


def play_purchase():
    """Короткий приятный мажорный кадавр — C5 → E5 → G5."""
    _play_async([(523, 60), (659, 60), (784, 90)])


def play_error():
    """Короткий низкий тон."""
    _play_async([(220, 150)])


def play_session_stop():
    """Звук авто-стопа сессии (например при достижении лимита)."""
    _play_async([(784, 80), (659, 80), (523, 120)])
