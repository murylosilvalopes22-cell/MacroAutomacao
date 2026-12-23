"""
Criador — ligação com o programa
================================
Guarda os macros desenhados, tira a foto da tela para marcar os olhos, mostra o que eles
estão vendo e roda o macro escondendo a janela (com a barrinha para parar).

Os macros ficam em %LOCALAPPDATA%\\MacroAutomacao\\criador, um arquivo por macro.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

import keyboard_input as kb
from app_paths import get_app_dir, get_data_dir, get_resource_path, log
from creator_engine import (
    MOUSE_KEYS, CreatorError, FlowRunner, Stopped, check_macro, normalize_eye, normalize_macro,
)
from creator_templates import TEMPLATES, fishing
from creator_vision import (
    AreaResolver, Found, Rect, color_mask, decode_image, encode_png, find, foreground_window_info, grab,
    virtual_screen, window_info,
)

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.FindWindowW.restype = ctypes.c_void_p
_user32.FindWindowW.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p)
_user32.SetWindowDisplayAffinity.argtypes = (ctypes.c_void_p, ctypes.c_uint32)

_user32.WindowFromPoint.restype = ctypes.c_void_p
_user32.WindowFromPoint.argtypes = (ctypes.wintypes.POINT,)
_user32.GetAncestor.restype = ctypes.c_void_p
_user32.GetAncestor.argtypes = (ctypes.c_void_p, ctypes.c_uint)
_user32.IsWindow.argtypes = (ctypes.c_void_p,)


def _window_at(x: int, y: int) -> int:
    """Janela principal que receberia um clique neste ponto."""
    hwnd = _user32.WindowFromPoint(ctypes.wintypes.POINT(int(x), int(y)))
    return int(_user32.GetAncestor(hwnd, 2) or 0) if hwnd else 0  # GA_ROOT


PRACTICE_TITLE = "Treino de pesca - MacroAutomacao"
PRACTICE_ID = "treino-de-pesca"

KEYEVENTF_SCANCODE = 0x0008
MOUSE_FLAGS = {"MOUSE_LEFT": (0x0002, 0x0004), "MOUSE_RIGHT": (0x0008, 0x0010), "MOUSE_MIDDLE": (0x0020, 0x0040)}


# ==================== TECLADO E MOUSE ====================
def _mouse_event(flags: int, dx: int = 0, dy: int = 0) -> None:
    inp = kb.INPUT(type=0)
    inp.mi = kb.MOUSEINPUT(dx=dx, dy=dy, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0)
    kb._send([inp])


def _key_event(vk: int, up: bool) -> bool:
    """Manda o código físico da tecla: muitos jogos ignoram o código comum."""
    inp = kb._key_input(vk, up)
    scan = inp.ki.wScan
    if scan and not (0x60 <= vk <= 0x6F) and vk not in (0x13, 0x2C):
        inp.ki = kb.KEYBDINPUT(wVk=0, wScan=scan, dwFlags=inp.ki.dwFlags | KEYEVENTF_SCANCODE, time=0, dwExtraInfo=0)
    return kb._send([inp])


class LiveIO:
    """A ponte do motor com o Windows de verdade."""

    MIN_LOOP = 0.007

    def __init__(self, owner: "Creator", stop: threading.Event) -> None:
        self.owner = owner
        self.stop = stop
        self.resolver = AreaResolver()
        self.held: List[str] = []
        self.own_esc = 0.0
        self._last_pace = 0.0
        self._home: Optional[Tuple[int, int, int]] = None  # janela do jogo e o lugar do mouse dentro dela

    # tempo
    def now(self) -> float:
        return time.perf_counter()

    def check(self) -> None:
        if self.stop.is_set():
            raise Stopped
        # Lê o teclado direto: funciona mesmo com o jogo em tela cheia. O ESC mandado pelo próprio macro não conta
        if "ESC" not in self.held and time.perf_counter() - self.own_esc > 0.3 and _user32.GetAsyncKeyState(0x1B) & 0x8000:
            self.stop.set()
            raise Stopped

    def sleep(self, secs: float) -> None:
        end = time.perf_counter() + secs
        while True:
            self.check()
            left = end - time.perf_counter()
            if left <= 0:
                return
            time.sleep(min(0.01, left))

    def pace(self) -> None:
        self.check()
        rest = self.MIN_LOOP - (time.perf_counter() - self._last_pace)
        if rest > 0:
            time.sleep(rest)
        self._last_pace = time.perf_counter()

    # tela
    def grab(self, rect: Rect) -> np.ndarray:
        return grab(rect)

    def resolve(self, area: Optional[Dict[str, Any]]) -> Rect:
        return self.resolver.rect(area)

    def resolve_point(self, point: Dict[str, Any]) -> Tuple[int, int]:
        return self.resolver.point(point)

    # teclas
    def _vks(self, key: str) -> List[int]:
        mods, main = kb._split_combo(key)
        vk, extra = kb._main_key_vk(main)
        names = [m for m in kb.MOD_ORDER if m in mods or m in extra]
        return [kb.MODIFIER_VK[m] for m in names if kb.MODIFIER_VK[m] != vk] + [vk]

    def key_down(self, key: str) -> None:
        self.check()
        if key in self.held:
            return
        self.held.append(key)
        if key in MOUSE_KEYS:
            try:
                self._mouse_back_home()
                self.owner.app.record_bar.dodge([self._cursor()])
            except BaseException:
                self.held.remove(key)
                raise
            _mouse_event(MOUSE_FLAGS[key][0])
            return
        for vk in self._vks(key):
            if not _key_event(vk, False):
                raise CreatorError(kb.BLOCKED_MSG)

    def key_up(self, key: str) -> None:
        if key not in self.held:
            return
        self.held.remove(key)
        if key == "ESC":
            self.own_esc = time.perf_counter()
        if key in MOUSE_KEYS:
            _mouse_event(MOUSE_FLAGS[key][1])
            return
        for vk in reversed(self._vks(key)):
            _key_event(vk, True)

    def release_all(self) -> None:
        """Nenhuma tecla pode ficar presa quando o macro termina, seja como for."""
        for key in list(self.held):
            try:
                self.key_up(key)
            except Exception as exc:
                log.warning("Falha ao soltar %s: %s", key, exc)

    def _set_home(self, x: int, y: int) -> None:
        root = _window_at(x, y)
        info = window_info(root) if root else None
        self._home = (root, x - info["x"], y - info["y"]) if info else None

    def _mouse_back_home(self) -> None:
        """
        Se alguém esbarrou no mouse, o clique cairia em outro programa. Volta para onde o macro
        tinha deixado o mouse; se outra janela cobriu o jogo, para em vez de clicar nela.
        """
        if self._home is None:
            return
        root, rx, ry = self._home
        if _window_at(*self._cursor()) == root or not _user32.IsWindow(root):
            return
        deadline = time.perf_counter() + 3.0
        while True:
            info = window_info(root)
            if info:
                x, y = info["x"] + rx, info["y"] + ry
                self.owner.app.record_bar.dodge([(x, y)])
                if _window_at(x, y) == root:
                    _user32.SetCursorPos(x, y)
                    time.sleep(0.01)
                    return
            if time.perf_counter() > deadline:
                raise CreatorError("Outra janela ficou na frente do jogo. O macro parou para não clicar nela.")
            self.sleep(0.05)

    @staticmethod
    def _cursor() -> Tuple[int, int]:
        pt = ctypes.wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)

    def click(self, x: int, y: int, button: str) -> None:
        self.check()
        if self.owner.app.record_bar.dodge([(x, y)]):
            self.sleep(0.03)
        _user32.SetCursorPos(int(x), int(y))
        _mouse_event(0x0001, 1, 0)  # um tremor de 1 px: alguns programas só notam o mouse assim
        _mouse_event(0x0001, -1, 0)
        self._set_home(int(x), int(y))
        self.sleep(0.03)
        if button == "move":
            return
        key = {"right": "MOUSE_RIGHT", "middle": "MOUSE_MIDDLE"}.get(button, "MOUSE_LEFT")
        for i in range(2 if button == "double" else 1):
            if i:
                self.sleep(0.06)
            self.key_down(key)
            try:
                self.sleep(0.04)
            finally:
                self.key_up(key)

    def text(self, text: str) -> None:
        ok, msg = kb.send_text(text, should_stop=self.stop.is_set)
        self.check()
        if not ok:
            raise CreatorError(msg)

    def notify(self, text: str, beep: bool) -> None:
        self.owner.app.record_bar.flash(text)
        self.owner.notices.append(text)
        if beep:
            _user32.MessageBeep(0x40)


# ==================== CONTROLADOR ====================
class Creator:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.dir = get_data_dir() / "criador"
        self.active = False          # a aba Criador está aberta: F9 roda o macro desenhado
        self.running = False
        self.photo_wait = False
        self.notices: List[str] = []
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._photo: Optional[Dict[str, Any]] = None
        self._test_img: Optional[np.ndarray] = None
        self._live = False
        self._resolver = AreaResolver()
        self._practice: Any = None
        self._thread: Optional[threading.Thread] = None

    @property
    def busy(self) -> bool:
        return self.running or self.photo_wait

    # ---------- arquivos ----------
    def _path(self, mid: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,40}", str(mid)):
            raise CreatorError("Macro inválido.")
        return self.dir / f"{mid}.json"

    def _read(self, path: Path) -> Dict[str, Any]:
        return normalize_macro(json.loads(path.read_text(encoding="utf-8")))

    def list(self) -> Dict[str, Any]:
        items = []
        for f in self.dir.glob("*.json"):
            try:
                m = self._read(f)
                items.append({"id": f.stem, "name": m["name"]})
            except Exception as exc:
                log.warning("Macro do Criador ignorado (%s): %s", f.name, exc)
        items.sort(key=lambda i: i["name"].lower())
        last = ""
        try:
            last = (self.dir / "ultimo.txt").read_text(encoding="utf-8").strip()
        except OSError:
            pass
        return {"items": items, "last": last if any(i["id"] == last for i in items) else ""}

    def load(self, mid: str) -> Dict[str, Any]:
        m = self._read(self._path(mid))
        m["id"] = mid
        self._remember(mid)
        return {"macro": m, "problems": check_macro(m)}

    def _remember(self, mid: str) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            (self.dir / "ultimo.txt").write_text(mid, encoding="utf-8")
        except OSError as exc:
            log.debug("Não foi possível lembrar o último macro: %s", exc)

    def save(self, macro: Dict[str, Any]) -> Dict[str, Any]:
        """Salva e devolve o que falta para o macro poder rodar."""
        m = normalize_macro(macro)
        for eye in m["eyes"]:
            self._shrink_snap(eye)
        with self._lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            path = self._path(m["id"])
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        return {"id": m["id"], "problems": check_macro(m)}

    @staticmethod
    def _shrink_snap(eye: Dict[str, Any]) -> None:
        """Foto de uma área enorme pesaria muito no arquivo: guarda comprimida."""
        if len(eye["snap_b64"]) < 1_500_000:
            return
        img = decode_image(eye["snap_b64"])
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88]) if img is not None else (False, None)
        import base64

        eye["snap_b64"] = base64.b64encode(buf.tobytes()).decode("ascii") if ok else ""

    def new(self, template: str) -> Dict[str, Any]:
        m = normalize_macro(TEMPLATES.get(template, TEMPLATES["blank"])())
        names = {i["name"] for i in self.list()["items"]}
        base, n = m["name"], 2
        while m["name"] in names:
            m["name"] = f"{base} {n}"
            n += 1
        self.save(m)
        return self.load(m["id"])

    def duplicate(self, mid: str) -> Dict[str, Any]:
        m = self._read(self._path(mid))
        m["id"], m["name"] = uuid.uuid4().hex[:12], f"{m['name'][:70]} (cópia)"
        self.save(m)
        return self.load(m["id"])

    def delete(self, mid: str) -> bool:
        trash = self.dir / "apagados"
        trash.mkdir(parents=True, exist_ok=True)
        self._path(mid).replace(trash / f"{mid}.json")
        return True

    def restore(self, mid: str) -> Dict[str, Any]:
        src = self.dir / "apagados" / self._path(mid).name
        src.replace(self._path(mid))
        return self.load(mid)

    def export_dialog(self, mid: str) -> None:
        import webview

        m = self._read(self._path(mid))
        kind = getattr(webview, "FileDialog", None)
        safe = re.sub(r'[\\/:*?"<>|]+', " ", m["name"]).strip() or "macro"
        res = self.app.window.create_file_dialog(
            kind.SAVE if kind else webview.SAVE_DIALOG, directory=str(get_app_dir()),
            save_filename=f"{safe}.criador.json", file_types=("Macro do Criador (*.json)",))
        target = res[0] if isinstance(res, (list, tuple)) and res else res
        if target:
            Path(str(target)).write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
            self.app._toast(f"Macro exportado: {Path(str(target)).name}", "ok")

    def import_dialog(self) -> Optional[Dict[str, Any]]:
        import webview

        kind = getattr(webview, "FileDialog", None)
        res = self.app.window.create_file_dialog(
            kind.OPEN if kind else webview.OPEN_DIALOG, directory=str(get_app_dir()), allow_multiple=False,
            file_types=("Macro do Criador (*.json)",))
        target = res[0] if isinstance(res, (list, tuple)) and res else res
        return self.import_file(str(target)) if target else None

    def import_file(self, path: str) -> Dict[str, Any]:
        try:
            m = normalize_macro(json.loads(Path(path).read_text(encoding="utf-8")))
        except (ValueError, OSError) as exc:
            raise CreatorError(str(exc) if isinstance(exc, CreatorError) else "Não foi possível ler este arquivo.")
        m["id"] = uuid.uuid4().hex[:12]
        self.save(m)
        return self.load(m["id"])

    # ---------- janela ----------
    def _hide(self) -> bool:
        from smart_macro import win32_minimize

        hwnd = self.app._find_own_hwnd()
        if not hwnd or _user32.IsIconic(ctypes.c_void_p(hwnd)):
            return False
        win32_minimize(hwnd)
        deadline = time.perf_counter() + 1.4
        time.sleep(0.35)
        while self.app._own_window_in_front() and time.perf_counter() < deadline:
            time.sleep(0.03)
        return True

    def _show(self) -> None:
        from smart_macro import win32_restore

        if getattr(self.app, "_is_closing", False):
            return
        hwnd = self.app._find_own_hwnd()
        if hwnd and _user32.IsIconic(ctypes.c_void_p(hwnd)):
            win32_restore(hwnd)

    def _refuse(self) -> Optional[str]:
        if not self.app.is_licensed:
            self.app._eval_js("window.openLicenseModal && window.openLicenseModal(true);")
            return "Ative a licença primeiro."
        if self.busy or self.app.is_playing or self.app.is_recording or self.app.is_processing_recording:
            return "Pare o que está rodando antes."
        return None

    # ---------- foto da tela ----------
    def photo_start(self) -> Dict[str, Any]:
        with self._lock:
            why = self._refuse()
            if why:
                return {"ok": False, "msg": why}
            self.photo_wait = True
        self.set_live(False)
        self.app.record_bar.show(0, self.app.hotkey_record, mode="photo")
        self.app.record_bar.set_detail("deixe na tela o que ele deve ver")
        threading.Thread(target=self._hide, daemon=True).start()
        return {"ok": True}

    def photo_take(self) -> None:
        with self._lock:
            if not self.photo_wait:
                return
            self.photo_wait = False
        ok = False
        try:
            ox, oy, w, h = virtual_screen()
            info = foreground_window_info()
            img = grab((ox, oy, w, h))
            self._photo = {"img": img, "x": ox, "y": oy, "win": info}
            ok = True
        except Exception as exc:
            log.exception("Falha ao fotografar a tela: %s", exc)
        self._photo_done(ok)

    def photo_cancel(self) -> None:
        with self._lock:
            if not self.photo_wait:
                return
            self.photo_wait = False
        self._photo_done(False)

    def _photo_done(self, ok: bool) -> None:
        self.app.record_bar.hide()
        self._show()
        self.app._eval_js(f"window.crPhotoReady && window.crPhotoReady({json.dumps(ok)});")

    def get_photo(self) -> Optional[Dict[str, Any]]:
        p = self._photo
        if p is None:
            return None
        img = p["img"]
        return {"b64": encode_png(img), "x": p["x"], "y": p["y"], "w": img.shape[1], "h": img.shape[0],
                "win": p["win"], "black": bool(img.std() < 2 and img.mean() < 8)}

    # ---------- testar um olho ----------
    def set_test_image(self, b64: str) -> bool:
        self._test_img = decode_image(b64)
        return self._test_img is not None

    @staticmethod
    def _describe(img: np.ndarray, eye: Dict[str, Any], f: Found) -> Dict[str, Any]:
        out = {"found": f.found, "left": f.left, "top": f.top, "w": f.w, "h": f.h, "fill": round(f.fill),
               "conf": round(f.conf), "area_w": f.area_w, "area_h": f.area_h, "mask": ""}
        if eye["kind"] == "color" and eye["colors"] and img.shape[0] * img.shape[1] <= 1_500_000:
            m = color_mask(img, eye["colors"], eye["tol"])
            rgba = np.zeros((*m.shape, 4), np.uint8)
            rgba[m > 0] = (255, 0, 255, 170)
            out["mask"] = encode_png(rgba)
        return out

    def eye_test(self, eye: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Procura na foto guardada (a da área do olho)."""
        img = self._test_img
        if img is None:
            return None
        e = normalize_eye(eye)
        return self._describe(img, e, find(img, e))

    def eye_live(self, eye: Dict[str, Any]) -> Dict[str, Any]:
        """Procura na tela agora. A nossa janela não aparece na captura enquanto isso."""
        e = normalize_eye(eye)
        rect = self._resolver.rect(e["area"])
        img = grab(rect)
        out = self._describe(img, e, find(img, e, rect[0], rect[1]))
        out["img"] = encode_png(img)
        return out

    def set_live(self, on: bool) -> None:
        if bool(on) == self._live:
            return
        self._live = bool(on)
        hwnd = self.app._find_own_hwnd()
        if hwnd:
            _user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), 0x11 if on else 0)

    # ---------- rodar ----------
    def run(self, macro: Dict[str, Any]) -> Dict[str, Any]:
        m = normalize_macro(macro)
        problems = check_macro(m)
        if problems:
            return {"ok": False, "problems": problems, "msg": problems[0]["msg"]}
        with self._lock:
            why = self._refuse()
            if why:
                return {"ok": False, "problems": [], "msg": why}
            self.running = True
            self._stop.clear()
            self.notices.clear()
        self.set_live(False)
        self._thread = threading.Thread(target=self._worker, args=(m,), daemon=True, name="Criador")
        self._thread.start()
        return {"ok": True, "problems": []}

    def _worker(self, m: Dict[str, Any]) -> None:
        bar = self.app.record_bar
        io = LiveIO(self, self._stop)
        result: Dict[str, Any] = {"reason": "error", "msg": "", "follows": []}
        hidden = False
        try:
            self.app._set_keep_awake(True)
            bar.show(0, self.app.hotkey_stop, mode="creator")
            bar.set_detail("começando…")
            hidden = self._hide()
            runner = FlowRunner(m, io, lambda _nid, text: bar.set_detail(text))
            result = runner.run()
        except CreatorError as exc:
            result["msg"] = str(exc)
        except Exception as exc:
            log.exception("Erro ao rodar o macro do Criador: %s", exc)
            result["msg"] = f"Erro inesperado: {exc}"
        finally:
            io.release_all()
            self.app._set_keep_awake(False)
            bar.hide()
            with self._lock:
                self.running = False
            if hidden:
                self._show()
            result["notices"] = self.notices[-5:]
            log.info("Criador: '%s' terminou (%s, %s blocos)", m["name"], result["reason"], result.get("blocks", 0))
            self.app._eval_js(f"window.crRunEnded && window.crRunEnded({json.dumps(result, ensure_ascii=False)});")

    def stop(self) -> None:
        self._stop.set()
        if self.photo_wait:
            self.photo_cancel()

    def shutdown(self) -> None:
        """Ao fechar o programa: para o macro e espera soltar as teclas."""
        self._stop.set()
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(0.5)
        if self._practice is not None:
            try:
                self._practice.destroy()
            except Exception:
                pass

    # ---------- treino de pesca ----------
    def open_practice(self) -> Dict[str, Any]:
        """Abre o joguinho e entrega o macro dele já pronto, com as áreas medidas na tela."""
        import webview

        if self._practice is None:
            html = get_resource_path("ui/pesca.html").read_text(encoding="utf-8")
            win = webview.create_window(PRACTICE_TITLE, html=html, width=440, height=590, resizable=False)
            ready = threading.Event()
            win.events.loaded += lambda *_a: ready.set()
            win.events.closed += lambda *_a: setattr(self, "_practice", None)
            self._practice = win
            if not ready.wait(10):
                raise CreatorError("O treino de pesca não abriu.")
        if self._path(PRACTICE_ID).exists():
            return self.load(PRACTICE_ID)  # mantém o que a pessoa mudou; as áreas acompanham a janela
        rects = json.loads(self._practice.evaluate_js("areas()"))
        hwnd = _user32.FindWindowW(None, PRACTICE_TITLE)
        info = window_info(hwnd) if hwnd else None
        if not info:
            raise CreatorError("O treino de pesca não abriu.")
        areas = {k: {"x": info["x"] + r["x"], "y": info["y"] + r["y"], "w": r["w"], "h": r["h"], "win": info}
                 for k, r in rects.items()}
        m = normalize_macro({**fishing("Treino de pesca", areas), "id": PRACTICE_ID})
        self.save(m)
        return self.load(PRACTICE_ID)

    def set_active(self, on: bool) -> None:
        self.active = bool(on)

    # ---------- ponte com a interface ----------
    def call(self, name: str, args: List[Any]) -> Dict[str, Any]:
        """Chamada vinda do JavaScript: {ok, data} ou {ok: false, error} com texto para a pessoa."""
        if name not in API_METHODS:
            return {"ok": False, "error": "Comando desconhecido."}
        try:
            return {"ok": True, "data": getattr(self, name)(*args)}
        except CreatorError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            log.exception("Criador: falha em %s: %s", name, exc)
            return {"ok": False, "error": f"Algo deu errado: {exc}"}


API_METHODS: Set[str] = {"list", "load", "save", "new", "duplicate", "delete", "restore", "export_dialog", "import_dialog",
            "photo_start", "get_photo", "set_test_image", "eye_test", "eye_live", "set_live", "run", "stop",
            "open_practice", "set_active"}
