"""
Caminhos padrão do MacroAutomacao e configuração do arquivo de log.

- `get_app_dir()`      → pasta do .exe (ou dos scripts .py)
- `get_resource_path()` → recursos (ícone, interface) na pasta do exe ou dentro do pacote PyInstaller
- `get_data_dir()`     → %LOCALAPPDATA%\\MacroAutomacao (gravações, preferências, logs — sempre gravável)
- `setup_logging()`    → log rotativo em %LOCALAPPDATA%\\MacroAutomacao\\logs\\macro.log
"""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

APP_NAME = "MacroAutomacao"
LOGGER_NAME = "macro"

log = logging.getLogger(LOGGER_NAME)


def get_app_dir() -> Path:
    """Retorna a pasta onde está o executável (.exe) ou o script Python."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_resource_path(relative: str) -> Path:
    """
    Procura primeiro na pasta do executável (permite trocar o ícone facilmente)
    e depois no pacote interno do PyInstaller (_MEIPASS).

    A interface (ui/) é o contrário: o .exe usa sempre a que veio dentro dele. Uma pasta
    ui/ de outra versão ao lado do .exe deixaria a tela quebrada.
    """
    ext_path = get_app_dir() / relative
    meipass = getattr(sys, "_MEIPASS", None)
    bundled = Path(meipass) / relative if meipass else None
    if bundled is not None and Path(relative).parts[:1] == ("ui",) and bundled.exists():
        return bundled
    if ext_path.exists():
        return ext_path
    if bundled is not None and bundled.exists():
        return bundled
    return ext_path


def get_data_dir() -> Path:
    """Pasta de dados do usuário (sempre gravável, mesmo com o exe em 'Arquivos de Programas')."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_logs_dir() -> Path:
    path = get_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configura (uma única vez) o log rotativo do programa: 3 arquivos de até 1 MB."""
    if getattr(setup_logging, "_done", False):
        return log
    setup_logging._done = True  # type: ignore[attr-defined]

    log.setLevel(level)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(threadName)s: %(message)s")
    try:
        fh = RotatingFileHandler(
            get_logs_dir() / "macro.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except Exception:
        pass

    # No modo script (.py com console) também mostra no terminal
    if sys.stderr is not None and not getattr(sys, "frozen", False):
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        log.addHandler(sh)

    def _excepthook(exc_type, exc, tb):
        log.critical("Erro não tratado", exc_info=(exc_type, exc, tb))

    sys.excepthook = _excepthook
    try:
        import threading

        def _thread_hook(args):  # type: ignore[no-untyped-def]
            log.critical(
                "Erro não tratado na thread %s",
                getattr(args.thread, "name", "?"),
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )

        threading.excepthook = _thread_hook
    except Exception:
        pass
    return log
