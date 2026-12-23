"""
Agendamento do início da repetição
==================================
Começa a repetição sozinho num horário (uma vez ou todos os dias). Enquanto houver
um agendamento, o computador não entra em descanso e a tela não desliga — se a tela
bloquear, os botões não aparecem e a automação não funcionaria.
"""

from __future__ import annotations

import ctypes
import datetime as dt
import threading
import time
from typing import Any, Callable, Dict, Optional

from app_paths import log

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

# Se o computador estava desligado/em descanso e passou mais que isso da hora, não inicia
MAX_LATE_SECONDS = 10 * 60


def parse_hhmm(text: str) -> Optional[tuple]:
    try:
        parts = str(text or "").strip().split(":")
        h, m = int(parts[0]), int(parts[1])
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except Exception:
        pass
    return None


def next_occurrence(hhmm: str, after: Optional[float] = None) -> Optional[float]:
    hm = parse_hhmm(hhmm)
    if hm is None:
        return None
    now = dt.datetime.fromtimestamp(after if after is not None else time.time())
    cand = now.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
    if cand.timestamp() <= now.timestamp() + 1:
        cand = cand + dt.timedelta(days=1)
    return cand.timestamp()


def describe(ts: float) -> str:
    """'hoje às 14:30' / 'amanhã às 08:00' / 'qua 06/11 às 08:00'."""
    when = dt.datetime.fromtimestamp(ts)
    today = dt.date.today()
    hm = when.strftime("%H:%M")
    if when.date() == today:
        return f"hoje às {hm}"
    if when.date() == today + dt.timedelta(days=1):
        return f"amanhã às {hm}"
    return f"{when.strftime('%d/%m')} às {hm}"


class RunScheduler:
    def __init__(
        self,
        on_fire: Callable[[], None],
        on_change: Callable[[], None],
        notify: Callable[[str, str], None],
    ) -> None:
        self._on_fire = on_fire
        self._on_change = on_change
        self._notify = notify
        self.enabled = False
        self.time_str = "08:00"
        self.daily = False
        self.next_ts: Optional[float] = None
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._awake_requested = False

    # ---------- configuração ----------
    def configure(self, time_str: str, daily: bool) -> Optional[float]:
        nxt = next_occurrence(time_str)
        if nxt is None:
            return None
        with self._lock:
            self.time_str = time_str.strip()
            self.daily = bool(daily)
            self.next_ts = nxt
            self.enabled = True
        self._start()
        self._wake.set()
        return nxt

    def cancel(self) -> None:
        with self._lock:
            self.enabled = False
            self.next_ts = None
        self._wake.set()

    def to_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "enabled": self.enabled,
                "time": self.time_str,
                "daily": self.daily,
                "next_ts": int(self.next_ts * 1000) if (self.enabled and self.next_ts) else None,
                "next_label": describe(self.next_ts) if (self.enabled and self.next_ts) else "",
            }

    def to_prefs(self) -> Dict[str, Any]:
        with self._lock:
            return {"enabled": self.enabled, "time": self.time_str, "daily": self.daily, "next_ts": self.next_ts}

    def load_prefs(self, data: Any) -> None:
        if not isinstance(data, dict):
            return
        t = str(data.get("time", "08:00"))
        if parse_hhmm(t) is None:
            return
        with self._lock:
            self.time_str = t
            self.daily = bool(data.get("daily", False))
            self.enabled = False
            self.next_ts = None
            if data.get("enabled"):
                if self.daily:
                    self.next_ts = next_occurrence(t)
                    self.enabled = self.next_ts is not None
                else:
                    saved = data.get("next_ts")
                    if isinstance(saved, (int, float)) and saved > time.time():
                        self.next_ts = float(saved)
                        self.enabled = True
        if self.enabled:
            self._start()

    # ---------- execução ----------
    def _start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="Agendamento", daemon=True)
            self._thread.start()

    def _keep_awake(self, on: bool) -> None:
        if on == self._awake_requested:
            return
        try:
            flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if on else 0)
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
            self._awake_requested = on
        except Exception:
            pass

    def _loop(self) -> None:
        while True:
            with self._lock:
                enabled, next_ts, daily, time_str = self.enabled, self.next_ts, self.daily, self.time_str
            if not enabled or next_ts is None:
                self._keep_awake(False)
                self._wake.wait()
                self._wake.clear()
                continue

            self._keep_awake(True)
            now = time.time()
            if now < next_ts:
                self._wake.wait(timeout=min(1.0, next_ts - now))
                self._wake.clear()
                continue

            late = now - next_ts
            label = time.strftime("%H:%M", time.localtime(next_ts))
            with self._lock:
                if self.next_ts != next_ts or not self.enabled:
                    continue  # mudou enquanto isso
                if daily:
                    self.next_ts = next_occurrence(time_str, after=max(now, next_ts))
                else:
                    self.enabled = False
                    self.next_ts = None
            if late > MAX_LATE_SECONDS:
                self._notify(
                    f"O agendamento das {label} não rodou: o computador estava desligado ou em descanso.",
                    "warn",
                )
            else:
                try:
                    log.info("Agendamento das %s disparado.", label)
                    self._on_fire()
                except Exception as exc:
                    log.exception("Falha ao iniciar repetição agendada: %s", exc)
            try:
                self._on_change()
            except Exception:
                pass
