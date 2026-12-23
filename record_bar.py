"""
Barrinha "Gravando"
===================
Enquanto grava, a janela do MacroAutomacao fica escondida (para não ficar na frente
do programa que a pessoa está usando). Esta barrinha fica no topo da tela e mostra:

    ● GRAVANDO   5 passos                [ ■ Parar (F8) ]

Ao repetir e ao ensaiar ela também aparece, com o andamento:

    ● REPETINDO   passo 3 de 8 · volta 2     [ ■ Parar (ESC) ]

- O botão "Parar" termina a gravação/repetição com o mouse (sem precisar saber o atalho).
- Na repetição ela sai sozinha da frente quando o programa vai clicar onde ela está.
- O resto da barrinha serve para arrastá-la, caso esteja na frente de algo.
- Não rouba o foco (o que for digitado continua indo para o programa da pessoa).
- Não aparece nas capturas de tela usadas para reconhecer os botões (Windows 10 2004+).
- Pode piscar em amarelo com um aviso (ex.: clique na janela do programa não gravado).

É uma janela nativa do Windows (não um segundo WebView): abre na hora e é leve.
Todos os métodos públicos são seguros: se algo falhar, a barrinha apenas não aparece.
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Callable, Iterable, List, Optional, Tuple

from app_paths import log

# Bibliotecas próprias: os argtypes definidos aqui não afetam o resto do programa
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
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


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wintypes.HDC),
        ("fErase", wintypes.BOOL),
        ("rcPaint", wintypes.RECT),
        ("fRestore", wintypes.BOOL),
        ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("hwndTrack", wintypes.HWND),
        ("dwHoverTime", wintypes.DWORD),
    ]


def _sig(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype = restype
    fn.argtypes = argtypes
    return fn


_sig(_user32, "RegisterClassExW", wintypes.ATOM, ctypes.POINTER(WNDCLASSEXW))
_sig(_user32, "CreateWindowExW", wintypes.HWND, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
     wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
_sig(_user32, "DefWindowProcW", LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_sig(_user32, "SetLayeredWindowAttributes", wintypes.BOOL, wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD)
_sig(_user32, "SetWindowPos", wintypes.BOOL, wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
     ctypes.c_int, ctypes.c_int, wintypes.UINT)
_sig(_user32, "SetWindowRgn", ctypes.c_int, wintypes.HWND, wintypes.HRGN, wintypes.BOOL)
_sig(_user32, "ShowWindow", wintypes.BOOL, wintypes.HWND, ctypes.c_int)
_sig(_user32, "IsWindowVisible", wintypes.BOOL, wintypes.HWND)
_sig(_user32, "GetWindowRect", wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_sig(_user32, "GetClientRect", wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_sig(_user32, "InvalidateRect", wintypes.BOOL, wintypes.HWND, ctypes.c_void_p, wintypes.BOOL)
_sig(_user32, "BeginPaint", wintypes.HDC, wintypes.HWND, ctypes.POINTER(PAINTSTRUCT))
_sig(_user32, "EndPaint", wintypes.BOOL, wintypes.HWND, ctypes.POINTER(PAINTSTRUCT))
_sig(_user32, "FillRect", ctypes.c_int, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH)
_sig(_user32, "DrawTextW", ctypes.c_int, wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int,
     ctypes.POINTER(wintypes.RECT), wintypes.UINT)
_sig(_user32, "SetTimer", ctypes.c_size_t, wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p)
_sig(_user32, "KillTimer", wintypes.BOOL, wintypes.HWND, ctypes.c_size_t)
_sig(_user32, "PostMessageW", wintypes.BOOL, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_sig(_user32, "LoadCursorW", wintypes.HANDLE, wintypes.HINSTANCE, ctypes.c_void_p)
_sig(_user32, "SetCursor", wintypes.HANDLE, wintypes.HANDLE)
_sig(_user32, "TrackMouseEvent", wintypes.BOOL, ctypes.POINTER(TRACKMOUSEEVENT))
_sig(_user32, "SystemParametersInfoW", wintypes.BOOL, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT)
_sig(_user32, "SetWindowDisplayAffinity", wintypes.BOOL, wintypes.HWND, wintypes.DWORD)
_sig(_user32, "GetMessageW", wintypes.BOOL, ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
_sig(_user32, "TranslateMessage", wintypes.BOOL, ctypes.POINTER(wintypes.MSG))
_sig(_user32, "DispatchMessageW", LRESULT, ctypes.POINTER(wintypes.MSG))

_sig(_gdi32, "CreateCompatibleDC", wintypes.HDC, wintypes.HDC)
_sig(_gdi32, "CreateCompatibleBitmap", wintypes.HBITMAP, wintypes.HDC, ctypes.c_int, ctypes.c_int)
_sig(_gdi32, "SelectObject", wintypes.HGDIOBJ, wintypes.HDC, wintypes.HGDIOBJ)
_sig(_gdi32, "DeleteObject", wintypes.BOOL, wintypes.HGDIOBJ)
_sig(_gdi32, "DeleteDC", wintypes.BOOL, wintypes.HDC)
_sig(_gdi32, "BitBlt", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD)
_sig(_gdi32, "SetBkMode", ctypes.c_int, wintypes.HDC, ctypes.c_int)
_sig(_gdi32, "SetTextColor", wintypes.COLORREF, wintypes.HDC, wintypes.COLORREF)
_sig(_gdi32, "CreateFontW", wintypes.HFONT, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
     wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR)
_sig(_gdi32, "CreateSolidBrush", wintypes.HBRUSH, wintypes.COLORREF)
_sig(_gdi32, "CreatePen", wintypes.HPEN, ctypes.c_int, ctypes.c_int, wintypes.COLORREF)
_sig(_gdi32, "GetStockObject", wintypes.HGDIOBJ, ctypes.c_int)
_sig(_gdi32, "Ellipse", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
_sig(_gdi32, "RoundRect", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     ctypes.c_int, ctypes.c_int)
_sig(_gdi32, "CreateRoundRectRgn", wintypes.HRGN, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     ctypes.c_int, ctypes.c_int)
_sig(_kernel32, "GetModuleHandleW", wintypes.HMODULE, wintypes.LPCWSTR)

# Constantes do Windows
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
LWA_ALPHA = 0x2
SW_HIDE = 0
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
HWND_TOPMOST = wintypes.HWND(-1)
WDA_EXCLUDEFROMCAPTURE = 0x11
SPI_GETWORKAREA = 0x0030

WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_SETCURSOR = 0x0020
WM_MOUSEACTIVATE = 0x0021
WM_NCHITTEST = 0x0084
WM_TIMER = 0x0113
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_EXITSIZEMOVE = 0x0232
WM_MOUSELEAVE = 0x02A3
WM_APP = 0x8000
MSG_SHOW = WM_APP + 1
MSG_HIDE = WM_APP + 2
MSG_FLASH = WM_APP + 3
MSG_ALREADY_OPEN = WM_APP + 4  # enviada por uma segunda cópia do programa ao tentar abrir

BAR_CLASS_NAME = "MacroAutomacaoRecordBar"
ALREADY_OPEN_MSG = "O MacroAutomacao já está aberto"

HTCLIENT = 1
HTCAPTION = 2
MA_NOACTIVATE = 3
TME_LEAVE = 0x00000002
IDC_HAND = 32649
IDC_SIZEALL = 32646
TRANSPARENT = 1
NULL_PEN = 8
NULL_BRUSH = 5
SRCCOPY = 0x00CC0020
DT_LEFT = 0x0
DT_CENTER = 0x1
DT_VCENTER = 0x4
DT_SINGLELINE = 0x20
DT_NOPREFIX = 0x800
DT_END_ELLIPSIS = 0x8000
FW_SEMIBOLD = 600
FW_BOLD = 700
CLEARTYPE_QUALITY = 5

TIMER_BLINK = 1     # pisca a bolinha vermelha e mantém a barrinha por cima de tudo
TIMER_FLASH = 2     # tempo do aviso amarelo

BLINK_MS = 600
FLASH_MS = 3500


def _rgb(r: int, g: int, b: int) -> int:
    return r | (g << 8) | (b << 16)


# Cores
C_BG = _rgb(24, 24, 27)
C_BORDER = _rgb(239, 68, 68)
C_TITLE = _rgb(255, 255, 255)
C_MUTED = _rgb(180, 180, 188)
C_DOT_ON = _rgb(239, 68, 68)
C_DOT_OFF = _rgb(110, 30, 30)
C_BTN = _rgb(220, 38, 38)
C_BTN_HOVER = _rgb(248, 80, 80)
C_FLASH_BG = _rgb(245, 158, 11)
C_FLASH_BORDER = _rgb(180, 83, 9)
C_FLASH_TEXT = _rgb(28, 25, 23)


# Aparência por modo: título, contorno, bolinha acesa e bolinha apagada
MODES = {
    "record": ("GRAVANDO", C_BORDER, C_DOT_ON, C_DOT_OFF),
    "play": ("REPETINDO", _rgb(34, 197, 94), _rgb(34, 197, 94), _rgb(20, 83, 45)),
    "rehearsal": ("ENSAIANDO", _rgb(56, 189, 248), _rgb(56, 189, 248), _rgb(12, 74, 110)),
    "creator": ("MACRO", _rgb(167, 139, 250), _rgb(167, 139, 250), _rgb(76, 29, 149)),
    "photo": ("FOTO", _rgb(245, 158, 11), _rgb(245, 158, 11), _rgb(120, 53, 15)),
}


def steps_label(count: int) -> str:
    if count <= 0:
        return "nenhum passo ainda"
    if count == 1:
        return "1 passo"
    return f"{count} passos"


def _signed_xy(lparam: int) -> Tuple[int, int]:
    lp = int(lparam)
    x = ctypes.c_short(lp & 0xFFFF).value
    y = ctypes.c_short((lp >> 16) & 0xFFFF).value
    return x, y


class RecordBar:
    """Barrinha flutuante "Gravando" com botão Parar."""

    def __init__(self, on_stop: Callable[[], None]) -> None:
        self._on_stop = on_stop
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._ok = False
        self.hwnd: int = 0
        self._wndproc = WNDPROC(self._proc)  # precisa ficar vivo enquanto a janela existir

        # Estado desenhado
        self._mode = "record"
        self._count = 0
        self._detail = ""
        self._hotkey = "F8"
        self._flash_text = ""
        self._dot_on = True
        self._hover = False
        self._pressed = False
        self._tracking = False
        self._visible = False
        self._pos: Optional[Tuple[int, int]] = None  # posição escolhida arrastando (nesta sessão)

        # Tamanhos (ajustados à escala do Windows ao iniciar)
        self._scale = 1.0
        self._w = 520
        self._h = 44
        self._fonts: dict = {}

    # ------------------------------------------------------------------ início
    def _ensure_started(self) -> bool:
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="RecordBar", daemon=True)
                self._thread.start()
        self._ready.wait(3.0)
        return self._ok

    def _px(self, v: float) -> int:
        return max(1, int(round(v * self._scale)))

    def _run(self) -> None:
        try:
            try:
                dpi = int(ctypes.windll.user32.GetDpiForSystem())
            except Exception:
                dpi = 96
            self._scale = max(1.0, dpi / 96.0)
            self._w = self._px(520)
            self._h = self._px(44)
            self._fonts = {
                "title": _gdi32.CreateFontW(-self._px(14), 0, 0, 0, FW_BOLD, 0, 0, 0, 1, 0, 0,
                                            CLEARTYPE_QUALITY, 0, "Segoe UI"),
                "text": _gdi32.CreateFontW(-self._px(13), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0,
                                           CLEARTYPE_QUALITY, 0, "Segoe UI"),
                "btn": _gdi32.CreateFontW(-self._px(13), 0, 0, 0, FW_SEMIBOLD, 0, 0, 0, 1, 0, 0,
                                          CLEARTYPE_QUALITY, 0, "Segoe UI"),
            }

            hinst = _kernel32.GetModuleHandleW(None)
            cls_name = BAR_CLASS_NAME
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = self._wndproc
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            _user32.RegisterClassExW(ctypes.byref(wc))
            ex_style = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            hwnd = _user32.CreateWindowExW(
                ex_style, cls_name, "MacroAutomacao - Gravando", WS_POPUP,
                0, 0, self._w, self._h, None, None, hinst, None,
            )
            if not hwnd:
                raise OSError(f"CreateWindowExW falhou ({ctypes.get_last_error()})")
            self.hwnd = int(hwnd)
            _user32.SetLayeredWindowAttributes(hwnd, 0, 248, LWA_ALPHA)
            radius = self._px(14)
            _user32.SetWindowRgn(hwnd, _gdi32.CreateRoundRectRgn(0, 0, self._w + 1, self._h + 1, radius, radius), False)
            try:
                # Some das capturas de tela: nunca entra na foto dos botões gravados
                _user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
            except Exception:
                pass
            self._ok = True
        except Exception as exc:
            log.warning("Barrinha de gravação indisponível: %s", exc)
            self._ok = False
        finally:
            self._ready.set()

        if not self._ok:
            return
        msg = wintypes.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))

    # ------------------------------------------------------------------ API pública
    def show(self, count: int = 0, hotkey: str = "F8", mode: str = "record") -> None:
        try:
            self._mode = mode if mode in MODES else "record"
            self._detail = ""
            self._count = int(count)
            self._hotkey = str(hotkey or "F8")
            self._flash_text = ""
            self._pressed = False
            if self._ensure_started():
                self._visible = True
                _user32.PostMessageW(self.hwnd, MSG_SHOW, 0, 0)
        except Exception as exc:
            log.debug("Falha ao mostrar barrinha de gravação: %s", exc)

    def hide(self) -> None:
        try:
            self._visible = False
            if self._ok and self.hwnd:
                _user32.PostMessageW(self.hwnd, MSG_HIDE, 0, 0)
        except Exception:
            pass

    def set_count(self, count: int) -> None:
        try:
            if int(count) == self._count:
                return
            self._count = int(count)
            if self._ok and self.hwnd:
                _user32.InvalidateRect(self.hwnd, None, False)
        except Exception:
            pass

    def set_detail(self, text: str) -> None:
        """Texto do andamento na repetição/ensaio (ex.: "passo 3 de 8 · volta 2")."""
        try:
            if text == self._detail:
                return
            self._detail = str(text)
            if self._ok and self.hwnd:
                _user32.InvalidateRect(self.hwnd, None, False)
        except Exception:
            pass

    def dodge(self, points: Iterable[Tuple[int, int]], pad_x: int = 12, pad_y: int = 12) -> bool:
        """
        Tira a barrinha da frente se ela cobrir algum dos pontos onde o programa vai clicar.
        (Ela não aparece nas capturas: sem isto, o clique cairia nela e não no botão.)
        Retorna True se precisou mudar de lugar.
        """
        try:
            if not self.visible:
                return False
            pts = [(int(x), int(y)) for x, y in points]
            r = wintypes.RECT()
            if not _user32.GetWindowRect(self.hwnd, ctypes.byref(r)):
                return False

            def free(left: int, top: int) -> bool:
                return not any(
                    left - pad_x <= x < left + self._w + pad_x and top - pad_y <= y < top + self._h + pad_y
                    for x, y in pts
                )

            if free(r.left, r.top):
                return False
            for x, y in self._parking_spots():
                if free(x, y):
                    _user32.SetWindowPos(
                        self.hwnd, HWND_TOPMOST, x, y, 0, 0, SWP_NOACTIVATE | SWP_NOSIZE
                    )
                    return True
            # Nenhum canto livre (arrasto pela tela toda): some até a próxima vez
            self.hide()
            return True
        except Exception as exc:
            log.debug("Falha ao desviar a barrinha: %s", exc)
            return False

    def flash(self, text: str) -> None:
        """Mostra um aviso amarelo por alguns segundos (só enquanto a barrinha está visível)."""
        try:
            if not (self._ok and self.hwnd and self._visible):
                return
            self._flash_text = str(text)
            _user32.PostMessageW(self.hwnd, MSG_FLASH, 0, 0)
        except Exception:
            pass

    @property
    def visible(self) -> bool:
        return bool(self._visible and self._ok and self.hwnd and _user32.IsWindowVisible(self.hwnd))

    @property
    def flash_text(self) -> str:
        return self._flash_text

    def contains(self, x: int, y: int) -> bool:
        """True se o ponto (coordenadas da tela) está em cima da barrinha visível."""
        try:
            if not self.visible:
                return False
            r = wintypes.RECT()
            if _user32.GetWindowRect(self.hwnd, ctypes.byref(r)):
                return r.left <= x < r.right and r.top <= y < r.bottom
        except Exception:
            pass
        return False

    def stop_button_center(self) -> Optional[Tuple[int, int]]:
        """Centro do botão Parar na tela (usado nos testes)."""
        try:
            r = wintypes.RECT()
            if not _user32.GetWindowRect(self.hwnd, ctypes.byref(r)):
                return None
            bl, bt, br, bb = self._button_rect()
            return r.left + (bl + br) // 2, r.top + (bt + bb) // 2
        except Exception:
            return None

    # ------------------------------------------------------------------ desenho
    def _button_rect(self) -> Tuple[int, int, int, int]:
        m = self._px(6)
        bw = self._px(132)
        return self._w - m - bw, m, self._w - m, self._h - m

    def _in_button(self, x: int, y: int) -> bool:
        l, t, r, b = self._button_rect()
        return l <= x < r and t <= y < b

    @staticmethod
    def _work_area() -> wintypes.RECT:
        wa = wintypes.RECT()
        if not _user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(wa), 0):
            wa.left, wa.top, wa.right, wa.bottom = 0, 0, 1280, 720
        return wa

    def _default_pos(self) -> Tuple[int, int]:
        wa = self._work_area()
        x = wa.left + ((wa.right - wa.left) - self._w) // 2
        return x, wa.top + self._px(10)

    def _parking_spots(self) -> List[Tuple[int, int]]:
        """Lugares para onde a barrinha pode desviar, do preferido ao último."""
        wa = self._work_area()
        gap = self._px(10)
        mid = wa.left + ((wa.right - wa.left) - self._w) // 2
        left, right = wa.left + gap, wa.right - self._w - gap
        top, bottom = wa.top + gap, wa.bottom - self._h - gap
        spots = [(mid, top), (mid, bottom), (right, bottom), (left, bottom), (right, top), (left, top)]
        return ([self._pos] if self._pos else []) + spots

    def _text(self, hdc, text: str, rect: Tuple[int, int, int, int], font: str, color: int, flags: int) -> int:
        """Escreve o texto e devolve a largura usada."""
        _gdi32.SelectObject(hdc, self._fonts[font])
        _gdi32.SetTextColor(hdc, color)
        r = wintypes.RECT(*rect)
        calc = wintypes.RECT(*rect)
        _user32.DrawTextW(hdc, text, -1, ctypes.byref(calc), DT_SINGLELINE | DT_NOPREFIX | 0x400)  # DT_CALCRECT
        _user32.DrawTextW(hdc, text, -1, ctypes.byref(r), flags | DT_SINGLELINE | DT_VCENTER | DT_NOPREFIX | DT_END_ELLIPSIS)
        return calc.right - calc.left

    def _paint(self, hwnd) -> None:
        ps = PAINTSTRUCT()
        hdc = _user32.BeginPaint(hwnd, ctypes.byref(ps))
        w, h = self._w, self._h
        mem = _gdi32.CreateCompatibleDC(hdc)
        bmp = _gdi32.CreateCompatibleBitmap(hdc, w, h)
        old_bmp = _gdi32.SelectObject(mem, bmp)
        objs = []
        try:
            flashing = bool(self._flash_text)
            bg = C_FLASH_BG if flashing else C_BG
            title, mode_border, dot_on, dot_off = MODES[self._mode]
            border = C_FLASH_BORDER if flashing else mode_border

            brush = _gdi32.CreateSolidBrush(bg); objs.append(brush)
            _user32.FillRect(mem, ctypes.byref(wintypes.RECT(0, 0, w, h)), brush)

            # Contorno
            pen = _gdi32.CreatePen(0, self._px(2), border); objs.append(pen)
            _gdi32.SelectObject(mem, pen)
            _gdi32.SelectObject(mem, _gdi32.GetStockObject(NULL_BRUSH))
            radius = self._px(14)
            _gdi32.RoundRect(mem, 1, 1, w - 1, h - 1, radius, radius)

            _gdi32.SetBkMode(mem, TRANSPARENT)
            left = self._px(16)
            bl, bt, br, bb = self._button_rect()
            text_right = bl - self._px(10)

            if flashing:
                self._text(mem, "⚠  " + self._flash_text, (left, 0, text_right, h), "btn", C_FLASH_TEXT, DT_LEFT)
            else:
                # Bolinha piscando
                d = self._px(11)
                cy = h // 2
                dot = _gdi32.CreateSolidBrush(dot_on if self._dot_on else dot_off); objs.append(dot)
                _gdi32.SelectObject(mem, _gdi32.GetStockObject(NULL_PEN))
                _gdi32.SelectObject(mem, dot)
                _gdi32.Ellipse(mem, left, cy - d // 2, left + d, cy - d // 2 + d)
                x = left + d + self._px(9)
                used = self._text(mem, title, (x, 0, text_right, h), "title", C_TITLE, DT_LEFT)
                x += used + self._px(12)
                info = steps_label(self._count) if self._mode == "record" else self._detail
                self._text(mem, info, (x, 0, text_right, h), "text", C_MUTED, DT_LEFT)

            # Botão Parar
            btn = _gdi32.CreateSolidBrush(C_BTN_HOVER if self._hover else C_BTN); objs.append(btn)
            _gdi32.SelectObject(mem, _gdi32.GetStockObject(NULL_PEN))
            _gdi32.SelectObject(mem, btn)
            br_r = self._px(10)
            _gdi32.RoundRect(mem, bl, bt, br, bb, br_r, br_r)
            label = "Fotografar" if self._mode == "photo" else "■  Parar"
            self._text(mem, f"{label}  ({self._hotkey})", (bl, bt, br, bb), "btn", C_TITLE, DT_CENTER)

            _gdi32.BitBlt(hdc, 0, 0, w, h, mem, 0, 0, SRCCOPY)
        finally:
            _gdi32.SelectObject(mem, old_bmp)
            for o in objs:
                _gdi32.DeleteObject(o)
            _gdi32.DeleteObject(bmp)
            _gdi32.DeleteDC(mem)
            _user32.EndPaint(hwnd, ctypes.byref(ps))

    def _bring_to_top(self, hwnd, show: bool = False) -> None:
        flags = SWP_NOACTIVATE | SWP_NOSIZE | SWP_NOMOVE
        if show:
            flags |= SWP_SHOWWINDOW
        _user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)

    # ------------------------------------------------------------------ mensagens
    def _proc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_PAINT:
                self._paint(hwnd)
                return 0
            if msg == WM_ERASEBKGND:
                return 1
            if msg == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE
            if msg == WM_NCHITTEST:
                sx, sy = _signed_xy(lparam)
                r = wintypes.RECT()
                _user32.GetWindowRect(hwnd, ctypes.byref(r))
                return HTCLIENT if self._in_button(sx - r.left, sy - r.top) else HTCAPTION
            if msg == WM_SETCURSOR:
                ht = int(lparam) & 0xFFFF
                cursor = IDC_HAND if ht == HTCLIENT else IDC_SIZEALL
                _user32.SetCursor(_user32.LoadCursorW(None, ctypes.c_void_p(cursor)))
                return 1
            if msg == WM_MOUSEMOVE:
                if not self._tracking:
                    tme = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), TME_LEAVE, hwnd, 0)
                    self._tracking = bool(_user32.TrackMouseEvent(ctypes.byref(tme)))
                if not self._hover:
                    self._hover = True
                    _user32.InvalidateRect(hwnd, None, False)
                return 0
            if msg == WM_MOUSELEAVE:
                self._tracking = False
                self._pressed = False
                if self._hover:
                    self._hover = False
                    _user32.InvalidateRect(hwnd, None, False)
                return 0
            if msg == WM_LBUTTONDOWN:
                self._pressed = True
                return 0
            if msg == WM_LBUTTONUP:
                x, y = _signed_xy(lparam)
                if self._pressed and self._in_button(x, y):
                    self._pressed = False
                    # Fora desta thread: parar a gravação esconde a barrinha (mensagem para cá)
                    threading.Thread(target=self._fire_stop, name="RecordBarStop", daemon=True).start()
                self._pressed = False
                return 0
            if msg == WM_EXITSIZEMOVE:
                r = wintypes.RECT()
                if _user32.GetWindowRect(hwnd, ctypes.byref(r)):
                    self._pos = (r.left, r.top)
                return 0
            if msg == WM_TIMER:
                if wparam == TIMER_BLINK:
                    self._dot_on = not self._dot_on
                    if not self._flash_text:
                        _user32.InvalidateRect(hwnd, None, False)
                    # Outros programas "sempre no topo" podem cobrir a barrinha: volta para cima
                    self._bring_to_top(hwnd)
                elif wparam == TIMER_FLASH:
                    _user32.KillTimer(hwnd, TIMER_FLASH)
                    self._flash_text = ""
                    _user32.InvalidateRect(hwnd, None, False)
                return 0
            if msg == MSG_SHOW:
                x, y = self._pos or self._default_pos()
                self._hover = False
                self._dot_on = True
                _user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, self._w, self._h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
                _user32.InvalidateRect(hwnd, None, False)
                _user32.SetTimer(hwnd, TIMER_BLINK, BLINK_MS, None)
                return 0
            if msg == MSG_HIDE:
                _user32.KillTimer(hwnd, TIMER_BLINK)
                _user32.KillTimer(hwnd, TIMER_FLASH)
                self._flash_text = ""
                self._hover = False
                _user32.ShowWindow(hwnd, SW_HIDE)
                return 0
            if msg == MSG_ALREADY_OPEN:
                self.flash(ALREADY_OPEN_MSG)
                return 0
            if msg == MSG_FLASH:
                if self._visible:
                    _user32.SetTimer(hwnd, TIMER_FLASH, FLASH_MS, None)
                    _user32.InvalidateRect(hwnd, None, False)
                return 0
        except Exception as exc:
            log.debug("Barrinha de gravação: erro na mensagem %s: %s", msg, exc)
        return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _fire_stop(self) -> None:
        try:
            self._on_stop()
        except Exception as exc:
            log.warning("Falha ao parar pela barrinha: %s", exc)
