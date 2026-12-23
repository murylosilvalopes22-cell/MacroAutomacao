"""
Uma cópia de cada vez
=====================
Com o programa aberto duas vezes, as duas cópias respondem aos mesmos atalhos (F8/F9)
e clicam juntas — e a atualização não consegue trocar o .exe enquanto a outra estiver aberta.

A primeira cópia segura uma "trava" do Windows (mutex), que some sozinha quando o programa
fecha, mesmo que ele trave ou seja encerrado à força. A segunda cópia percebe a trava,
traz a janela da primeira para a frente e se fecha.

A trava vale por pasta de dados: é a mesma gravação e as mesmas preferências que
as duas cópias estariam disputando.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import time
from ctypes import wintypes
from pathlib import Path
from typing import List, Optional, Tuple

from app_paths import log
from record_bar import BAR_CLASS_NAME, MSG_ALREADY_OPEN

# Bibliotecas próprias: os argtypes definidos aqui não afetam o resto do programa
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32 = ctypes.WinDLL("user32", use_last_error=True)

_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsIconic.argtypes = [wintypes.HWND]
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

ERROR_ALREADY_EXISTS = 183
WM_SYSCOMMAND = 0x0112
SC_RESTORE = 0xF120
WINDOW_TITLE_PREFIX = "MacroAutomacao v"


class SingleInstance:
    def __init__(self, data_dir: Path) -> None:
        key = hashlib.sha256(os.path.normcase(str(data_dir.resolve())).encode("utf-8")).hexdigest()[:16]
        self._name = f"Local\\MacroAutomacao_{key}"
        self._pid_file = data_dir / "aberto.pid"
        self._handle: Optional[int] = None

    def _try_acquire(self) -> bool:
        ctypes.set_last_error(0)
        handle = _kernel32.CreateMutexW(None, False, self._name)
        err = ctypes.get_last_error()
        if not handle:
            log.warning("Não foi possível criar a trava de cópia única (erro %s)", err)
            return True  # na dúvida, abre: melhor que impedir a pessoa de usar o programa
        if err == ERROR_ALREADY_EXISTS:
            _kernel32.CloseHandle(handle)
            return False
        self._handle = handle  # fica aberta até o processo terminar
        try:
            self._pid_file.write_text(str(os.getpid()), encoding="ascii")
        except OSError as exc:
            log.debug("Não foi possível anotar o número do processo: %s", exc)
        return True

    def acquire_or_show_other(self, wait_s: float = 6.0) -> bool:
        """
        True  = esta é a única cópia, pode abrir.
        False = já havia outra; a janela dela foi trazida para a frente.
        """
        if self._try_acquire():
            return True
        # A outra pode estar terminando de abrir (ainda sem janela) ou de fechar (a trava some)
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            if self._show_other():
                return False
            time.sleep(0.2)
            if self._try_acquire():
                return True
        log.warning("Outra cópia está aberta, mas a janela dela não foi encontrada.")
        return False

    def _other_windows(self) -> List[Tuple[int, str, str]]:
        try:
            pid = int(self._pid_file.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            return []
        found: List[Tuple[int, str, str]] = []

        def _cb(hwnd, _lparam):
            wpid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
            if wpid.value == pid and _user32.IsWindowVisible(hwnd):
                title, cls = ctypes.create_unicode_buffer(128), ctypes.create_unicode_buffer(128)
                _user32.GetWindowTextW(hwnd, title, 128)
                _user32.GetClassNameW(hwnd, cls, 128)
                found.append((hwnd, title.value, cls.value))
            return True

        _user32.EnumWindows(_WNDENUMPROC(_cb), 0)
        return found

    def _show_other(self) -> bool:
        windows = self._other_windows()
        # Gravando ou repetindo: trazer a janela para a frente atrapalharia. Só avisa na barrinha.
        for hwnd, _title, cls in windows:
            if cls == BAR_CLASS_NAME:
                _user32.PostMessageW(hwnd, MSG_ALREADY_OPEN, 0, 0)
                return True
        for hwnd, title, _cls in windows:
            if title.startswith(WINDOW_TITLE_PREFIX):
                if _user32.IsIconic(hwnd):
                    # (não usar ShowWindow aqui: o conteúdo da janela pode voltar em branco)
                    _user32.PostMessageW(hwnd, WM_SYSCOMMAND, SC_RESTORE, 0)
                    time.sleep(0.3)
                _user32.SetForegroundWindow(hwnd)
                return True
        return False
