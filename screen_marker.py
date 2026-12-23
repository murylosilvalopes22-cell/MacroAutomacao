"""
Moldura na tela (Modo ensaio)
=============================
Desenha uma moldura colorida por cima de qualquer programa, mostrando onde o
MacroAutomacao clicaria — sem clicar. É uma janela do Windows sempre no topo,
"atravessável" pelo mouse, que não rouba o foco e (no Windows 10 2004+) não aparece
nas capturas de tela usadas para reconhecer os botões.
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Dict, Optional

from app_paths import log

# Bibliotecas próprias: os argtypes definidos aqui não afetam o resto do programa
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


_user32.RegisterClassExW.argtypes = (ctypes.POINTER(WNDCLASSEXW),)
_user32.RegisterClassExW.restype = wintypes.ATOM
_user32.CreateWindowExW.argtypes = (
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
)
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.SetLayeredWindowAttributes.argtypes = (wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD)
_user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
_user32.SetWindowPos.argtypes = (
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
)
_user32.SetWindowPos.restype = wintypes.BOOL
_user32.SetWindowRgn.argtypes = (wintypes.HWND, wintypes.HRGN, wintypes.BOOL)
_user32.SetWindowRgn.restype = ctypes.c_int
_user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
_user32.ShowWindow.restype = wintypes.BOOL
_user32.InvalidateRect.argtypes = (wintypes.HWND, ctypes.c_void_p, wintypes.BOOL)
_user32.InvalidateRect.restype = wintypes.BOOL
_user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
_user32.GetMessageW.restype = wintypes.BOOL
_user32.TranslateMessage.argtypes = (ctypes.POINTER(wintypes.MSG),)
_user32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
_user32.DispatchMessageW.restype = ctypes.c_ssize_t
_user32.SetWindowDisplayAffinity.argtypes = (wintypes.HWND, wintypes.DWORD)
_user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
_gdi32.CreateSolidBrush.argtypes = (wintypes.COLORREF,)
_gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
_gdi32.CreateRectRgn.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
_gdi32.CreateRectRgn.restype = wintypes.HRGN
_gdi32.CombineRgn.argtypes = (wintypes.HRGN, wintypes.HRGN, wintypes.HRGN, ctypes.c_int)
_gdi32.CombineRgn.restype = ctypes.c_int
_gdi32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
_gdi32.DeleteObject.restype = wintypes.BOOL
_kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
_kernel32.GetModuleHandleW.restype = wintypes.HMODULE

WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
LWA_ALPHA = 0x2
SW_HIDE = 0
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
HWND_TOPMOST = wintypes.HWND(-1)
RGN_OR = 2
RGN_DIFF = 4
WDA_EXCLUDEFROMCAPTURE = 0x11

# Cores das molduras (R, G, B)
COLORS = {
    "found": (34, 197, 94),     # verde: clicaria aqui
    "missing": (245, 158, 11),  # amarelo: botão não está na tela agora
    "drag": (59, 130, 246),     # azul: fim do arrasto
}


def _rgb(r: int, g: int, b: int) -> int:
    return r | (g << 8) | (b << 16)


class ScreenMarker:
    """Moldura sempre no topo. Todos os métodos são seguros: se algo falhar, apenas não mostra."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._hwnds: Dict[str, int] = {}
        self._ok = False
        self._lock = threading.Lock()

    def _ensure_started(self) -> bool:
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="ScreenMarker", daemon=True)
                self._thread.start()
        self._ready.wait(3.0)
        return self._ok

    def _run(self) -> None:
        try:
            hinst = _kernel32.GetModuleHandleW(None)
            wndproc = ctypes.cast(_user32.DefWindowProcW, ctypes.c_void_p).value
            ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            for key, (r, g, b) in COLORS.items():
                cls_name = f"MacroAutomacaoMarker_{key}"
                wc = WNDCLASSEXW()
                wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
                wc.lpfnWndProc = wndproc
                wc.hInstance = hinst
                wc.hbrBackground = _gdi32.CreateSolidBrush(_rgb(r, g, b))
                wc.lpszClassName = cls_name
                _user32.RegisterClassExW(ctypes.byref(wc))
                hwnd = _user32.CreateWindowExW(
                    ex_style, cls_name, "MacroAutomacao", WS_POPUP, 0, 0, 10, 10, None, None, hinst, None
                )
                if not hwnd:
                    raise OSError(f"CreateWindowExW falhou ({ctypes.get_last_error()})")
                _user32.SetLayeredWindowAttributes(hwnd, 0, 235, LWA_ALPHA)
                try:
                    # Some das capturas de tela (assim a moldura nunca atrapalha o reconhecimento)
                    _user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
                except Exception:
                    pass
                self._hwnds[key] = hwnd
            self._ok = True
        except Exception as exc:
            log.warning("Moldura do modo ensaio indisponível: %s", exc)
            self._ok = False
        finally:
            self._ready.set()

        if not self._ok:
            return
        msg = wintypes.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))

    @staticmethod
    def _frame_region(w: int, h: int, t: int) -> int:
        outer = _gdi32.CreateRectRgn(0, 0, w, h)
        inner = _gdi32.CreateRectRgn(t, t, w - t, h - t)
        _gdi32.CombineRgn(outer, outer, inner, RGN_DIFF)
        _gdi32.DeleteObject(inner)
        # Mira no centro (ponto do clique)
        cx, cy = w // 2, h // 2
        for rect in ((cx - 1, cy - 8, cx + 2, cy + 9), (cx - 8, cy - 1, cx + 9, cy + 2)):
            part = _gdi32.CreateRectRgn(*rect)
            _gdi32.CombineRgn(outer, outer, part, RGN_OR)
            _gdi32.DeleteObject(part)
        return outer

    def show(self, cx: int, cy: int, w: int, h: int, kind: str = "found") -> None:
        """Mostra a moldura centralizada no ponto (cx, cy), com o tamanho do botão."""
        try:
            if not self._ensure_started():
                return
            hwnd = self._hwnds.get(kind) or self._hwnds.get("found")
            for k, other in self._hwnds.items():
                if other != hwnd:
                    _user32.ShowWindow(other, SW_HIDE)
            pad, thick = 7, 4
            fw = max(24, int(w) + 2 * pad)
            fh = max(24, int(h) + 2 * pad)
            left = int(cx) - fw // 2
            top = int(cy) - fh // 2
            rgn = self._frame_region(fw, fh, thick)
            _user32.SetWindowPos(hwnd, HWND_TOPMOST, left, top, fw, fh, SWP_NOACTIVATE | SWP_SHOWWINDOW)
            _user32.SetWindowRgn(hwnd, rgn, True)  # o Windows passa a ser dono da região
            _user32.InvalidateRect(hwnd, None, True)
        except Exception as exc:
            log.debug("Falha ao mostrar moldura: %s", exc)

    def hide(self) -> None:
        try:
            for hwnd in self._hwnds.values():
                _user32.ShowWindow(hwnd, SW_HIDE)
        except Exception:
            pass
