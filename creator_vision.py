"""
Criador — os "olhos"
====================
Um olho é uma coisa que o macro procura dentro de um pedaço da tela:

- por COR: acha a mancha com aquela(s) cor(es) — barras, marcadores, vida...
- por IMAGEM: acha um desenho recortado da própria tela — ícones, o "!" da pesca...

O resultado diz se achou, onde está, o tamanho e quanto da área está preenchido.

As áreas podem ficar presas a uma janela: se o jogo mudar de lugar, a área vai junto.
"""

from __future__ import annotations

import base64
import ctypes
import os
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

import cv2
import numpy as np

from app_paths import log
from vision_engine import get_thread_mss

Rect = Tuple[int, int, int, int]  # x, y, largura, altura (coordenadas da tela)

# ==================== JANELAS ====================
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.EnumWindows.argtypes = (_WNDENUMPROC, wintypes.LPARAM)
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_user32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
_user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_user32.IsWindowVisible.argtypes = (wintypes.HWND,)
_user32.IsIconic.argtypes = (wintypes.HWND,)
_user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))


def _window_exe(hwnd: int) -> str:
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = _kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        _kernel32.CloseHandle(h)
    return ""


def window_info(hwnd: int) -> Optional[Dict[str, Any]]:
    """Identidade da janela e onde o conteúdo dela começa na tela."""
    if not hwnd:
        return None
    title = ctypes.create_unicode_buffer(512)
    cls = ctypes.create_unicode_buffer(256)
    _user32.GetWindowTextW(hwnd, title, 512)
    _user32.GetClassNameW(hwnd, cls, 256)
    pt = wintypes.POINT(0, 0)
    if not _user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    size = wintypes.RECT()
    _user32.GetClientRect(hwnd, ctypes.byref(size))
    return {"exe": _window_exe(hwnd), "cls": cls.value, "title": title.value, "x": int(pt.x), "y": int(pt.y),
            "w": int(size.right), "h": int(size.bottom)}


def foreground_window_info() -> Optional[Dict[str, Any]]:
    hwnd = _user32.GetForegroundWindow()
    info = window_info(hwnd) if hwnd else None
    # Área de trabalho e barra de tarefas não são um programa para acompanhar
    if info and info["cls"] in ("Progman", "WorkerW", "Shell_TrayWnd"):
        return None
    return info


def find_window(win: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Acha a janela guardada: mesmo programa; se houver várias, a de mesmo título."""
    best: List[Any] = [0, None]

    def visit(hwnd: int, _lp: int) -> bool:
        if not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
            return True
        title = ctypes.create_unicode_buffer(512)
        cls = ctypes.create_unicode_buffer(256)
        _user32.GetClassNameW(hwnd, cls, 256)
        _user32.GetWindowTextW(hwnd, title, 512)
        same_title = bool(title.value) and title.value == win.get("title")
        same_cls = cls.value == win.get("cls")
        if not (same_title or same_cls):
            return True
        score = (4 if same_title else 0) + (1 if same_cls else 0)
        if _window_exe(hwnd) == win.get("exe"):
            score += 2
        if score >= 3 and score > best[0]:
            best[0], best[1] = score, window_info(hwnd)
        return True

    _user32.EnumWindows(_WNDENUMPROC(visit), 0)
    return best[1]


class AreaResolver:
    """Converte uma área guardada na posição atual dela (acompanha a janela)."""

    REFRESH = 0.5

    def __init__(self) -> None:
        self._cache: Dict[Tuple[str, str, str], Tuple[float, Optional[Dict[str, Any]]]] = {}

    def offset(self, win: Optional[Dict[str, Any]]) -> Tuple[int, int]:
        if not win:
            return 0, 0
        key = (str(win.get("exe")), str(win.get("cls")), str(win.get("title")))
        now = time.perf_counter()
        hit = self._cache.get(key)
        if hit is None or now - hit[0] > self.REFRESH:
            try:
                cur = find_window(win)
            except Exception as exc:
                log.debug("Falha ao procurar a janela do olho: %s", exc)
                cur = None
            hit = (now, cur)
            self._cache[key] = hit
        cur = hit[1]
        if cur is None:
            return 0, 0
        return cur["x"] - int(win.get("x", 0)), cur["y"] - int(win.get("y", 0))

    def rect(self, area: Optional[Dict[str, Any]]) -> Rect:
        if not area:
            return virtual_screen()
        dx, dy = self.offset(area.get("win"))
        return int(area["x"]) + dx, int(area["y"]) + dy, int(area["w"]), int(area["h"])

    def point(self, point: Dict[str, Any]) -> Tuple[int, int]:
        dx, dy = self.offset(point.get("win"))
        return int(point["x"]) + dx, int(point["y"]) + dy


# ==================== CAPTURA ====================
def virtual_screen() -> Rect:
    m = get_thread_mss().monitors[0]
    return m["left"], m["top"], m["width"], m["height"]


def grab(rect: Rect) -> np.ndarray:
    """Foto do pedaço da tela em BGR. O que cair fora da tela sai preto."""
    x, y, w, h = rect
    vx, vy, vw, vh = virtual_screen()
    x1, y1 = max(x, vx), max(y, vy)
    x2, y2 = min(x + w, vx + vw), min(y + h, vy + vh)
    if x2 <= x1 or y2 <= y1:
        return np.zeros((max(1, h), max(1, w), 3), np.uint8)
    shot = get_thread_mss().grab({"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1})
    img = np.frombuffer(shot.bgra, np.uint8).reshape(shot.height, shot.width, 4)[:, :, :3]
    if (x1, y1, x2 - x1, y2 - y1) == (x, y, w, h):
        return np.ascontiguousarray(img)
    out = np.zeros((h, w, 3), np.uint8)
    out[y1 - y:y2 - y, x1 - x:x2 - x] = img
    return out


def group_rects(rects: Dict[str, Rect]) -> List[Tuple[Rect, List[str]]]:
    """
    Junta áreas próximas em uma captura só: a barra e o peixe precisam ser vistos no
    MESMO instante, e uma captura é mais rápida que duas.
    """
    groups: List[Tuple[Rect, List[str]]] = []
    for key, (x, y, w, h) in rects.items():
        for i, ((gx, gy, gw, gh), keys) in enumerate(groups):
            ux, uy = min(x, gx), min(y, gy)
            uw, uh = max(x + w, gx + gw) - ux, max(y + h, gy + gh) - uy
            if uw * uh <= 1.6 * (w * h + gw * gh):
                groups[i] = ((ux, uy, uw, uh), keys + [key])
                break
        else:
            groups.append(((x, y, w, h), [key]))
    return groups


# ==================== IMAGENS EM TEXTO (base64) ====================
def decode_image(b64: str) -> Optional[np.ndarray]:
    if not b64:
        return None
    try:
        data = base64.b64decode(b64.split(",", 1)[-1])
        return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def encode_png(img: np.ndarray) -> str:
    ok, buf = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    return base64.b64encode(buf.tobytes()).decode("ascii") if ok else ""


# ==================== PROCURAR ====================
@dataclass
class Found:
    """O que o olho viu. Posições dentro da área procurada, em pixels."""

    found: bool = False
    x: float = 0.0      # centro
    y: float = 0.0
    left: float = 0.0
    top: float = 0.0
    w: float = 0.0
    h: float = 0.0
    fill: float = 0.0   # quanto da área está preenchido (0 a 100)
    conf: float = 0.0   # semelhança (0 a 100), só para imagem
    area_w: int = 1
    area_h: int = 1
    ox: int = 0         # canto da área na tela
    oy: int = 0

    @property
    def screen_x(self) -> int:
        return int(round(self.ox + self.x))

    @property
    def screen_y(self) -> int:
        return int(round(self.oy + self.y))


def hex_to_bgr(value: str) -> Tuple[int, int, int]:
    v = str(value).lstrip("#")
    return int(v[4:6], 16), int(v[2:4], 16), int(v[0:2], 16)


def color_mask(img: np.ndarray, colors: Iterable[str], tol: float) -> np.ndarray:
    span = max(1, int(round(255 * float(tol) / 100)))
    mask = np.zeros(img.shape[:2], np.uint8)
    for c in colors:
        b, g, r = hex_to_bgr(c)
        lo = np.array([max(0, b - span), max(0, g - span), max(0, r - span)], np.uint8)
        hi = np.array([min(255, b + span), min(255, g + span), min(255, r + span)], np.uint8)
        mask |= cv2.inRange(img, lo, hi)
    return mask


def _find_color(img: np.ndarray, eye: Dict[str, Any]) -> Found:
    h, w = img.shape[:2]
    res = Found(area_w=w, area_h=h)
    if not eye.get("colors"):
        return res
    mask = color_mask(img, eye["colors"], eye["tol"])
    # Preenchimento medido no sentido mais comprido (barras de vida, energia, progresso)
    along = (mask > 0).mean(axis=0 if w >= h else 1)
    res.fill = float((along >= 0.3).mean() * 100)
    count, _labels, stats, _c = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if count <= 1:
        return res
    boxes = stats[1:]
    areas = boxes[:, cv2.CC_STAT_AREA]
    biggest = int(areas.max())
    if biggest < int(eye["min_size"]):
        return res
    if eye["pieces"] == "join":
        # Um ícone na frente corta a barra em pedaços: junta todos os que têm tamanho relevante
        boxes = boxes[areas >= max(int(eye["min_size"]), biggest * 0.12)]
    else:
        boxes = boxes[areas == biggest][:1]
    left = int(boxes[:, cv2.CC_STAT_LEFT].min())
    top = int(boxes[:, cv2.CC_STAT_TOP].min())
    right = int((boxes[:, cv2.CC_STAT_LEFT] + boxes[:, cv2.CC_STAT_WIDTH]).max())
    bottom = int((boxes[:, cv2.CC_STAT_TOP] + boxes[:, cv2.CC_STAT_HEIGHT]).max())
    res.found = True
    res.left, res.top, res.w, res.h = left, top, right - left, bottom - top
    res.x, res.y = left + res.w / 2, top + res.h / 2
    res.conf = 100.0
    return res


_TEMPLATES: Dict[str, Optional[np.ndarray]] = {}


def _template(b64: str) -> Optional[np.ndarray]:
    if b64 not in _TEMPLATES:
        if len(_TEMPLATES) > 64:
            _TEMPLATES.clear()
        _TEMPLATES[b64] = decode_image(b64)
    return _TEMPLATES[b64]


def _match(img: np.ndarray, tpl: np.ndarray) -> Tuple[float, int, int]:
    if float(tpl.std()) < 4.0:  # desenho de uma cor só: a comparação por contraste não funciona
        r = 1.0 - cv2.matchTemplate(img, tpl, cv2.TM_SQDIFF_NORMED)
    else:
        r = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    r = np.nan_to_num(r, nan=0.0, posinf=0.0, neginf=0.0)
    _mn, mx, _ml, loc = cv2.minMaxLoc(r)
    return float(mx), int(loc[0]), int(loc[1])


def _find_image(img: np.ndarray, eye: Dict[str, Any]) -> Found:
    h, w = img.shape[:2]
    res = Found(area_w=w, area_h=h)
    tpl = _template(eye.get("image_b64", ""))
    if tpl is None:
        return res
    th, tw = tpl.shape[:2]
    if th > h or tw > w:
        return res
    if h * w > 400_000 and min(th, tw) >= 20:
        # Área grande: acha o lugar provável na metade do tamanho e confere de perto
        small = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        small_t = cv2.resize(tpl, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        _c, sx, sy = _match(small, small_t)
        x0, y0 = max(0, sx * 2 - 6), max(0, sy * 2 - 6)
        conf, lx, ly = _match(img[y0:y0 + th + 12, x0:x0 + tw + 12], tpl)
        lx, ly = lx + x0, ly + y0
    else:
        conf, lx, ly = _match(img, tpl)
    res.conf = max(0.0, conf * 100)
    res.left, res.top, res.w, res.h = lx, ly, tw, th
    res.x, res.y = lx + tw / 2, ly + th / 2
    res.found = res.conf >= float(eye["min_conf"])
    return res


def find(img: np.ndarray, eye: Dict[str, Any], ox: int = 0, oy: int = 0) -> Found:
    res = _find_image(img, eye) if eye["kind"] == "image" else _find_color(img, eye)
    res.ox, res.oy = ox, oy
    return res
