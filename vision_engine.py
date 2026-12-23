"""
Motor de Visão Computacional Ultra-Rápido:
- Captura regional via MSS (< 3ms por verificação, sem travar o PC).
- Pós-processamento após a gravação: calcula Contorno Completo + Máscara das Letras + OCR + Cores
  SOMENTE depois que o usuário termina de gravar (zero lag durante a gravação!).
- Verificação combinada (Contorno + Letras + Cor) com o mouse já posicionado sobre o botão
  (seguindo a trajetória gravada do mouse para ativar qualquer efeito de hover azul naturalmente).
"""

from __future__ import annotations

import base64
import ctypes
import difflib
import io
import math
import threading
import unicodedata
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import cv2
import mss
import numpy as np
from PIL import Image, ImageDraw, ImageGrab


def enable_dpi_awareness() -> None:
    """Garante coordenadas 1:1 reais no Windows mesmo com escala de 125%/150%."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


enable_dpi_awareness()

_OCR_ENGINE = None
_OCR_INIT_TRIED = False
_OCR_LOCK = threading.Lock()
_THREAD_LOCAL = threading.local()


def get_thread_mss():
    """Retorna uma instância de `mss` reutilizável por thread (muito mais rápido que recriar a cada frame)."""
    sct = getattr(_THREAD_LOCAL, "sct", None)
    if sct is None:
        sct = mss.mss()
        _THREAD_LOCAL.sct = sct
    return sct


def get_ocr_engine():
    global _OCR_ENGINE, _OCR_INIT_TRIED
    with _OCR_LOCK:
        if not _OCR_INIT_TRIED:
            _OCR_INIT_TRIED = True
            try:
                from rapidocr_onnxruntime import RapidOCR

                _OCR_ENGINE = RapidOCR()
            except Exception:
                _OCR_ENGINE = None
        return _OCR_ENGINE


def normalize_text(text: str) -> str:
    if not text:
        return ""
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_str = "".join(c for c in nfkd if not unicodedata.combining(c))
    cleaned = "".join(ch for ch in ascii_str.upper() if ch.isalnum() or ch == " ")
    return " ".join(cleaned.split())


def rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    r, g, b = [max(0, min(255, int(v))) for v in rgb]
    return f"#{r:02X}{g:02X}{b:02X}"


def pil_to_b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def b64_to_pil(b64_str: str) -> Image.Image:
    raw = base64.b64decode(b64_str)
    return Image.open(io.BytesIO(raw)).convert("RGB")


def pil_to_bgr(img: Image.Image) -> np.ndarray:
    rgb = np.array(img.convert("RGB"), dtype=np.uint8)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def extract_contour_and_letters_arr(img_pil: Image.Image) -> np.ndarray:
    """
    Extrai o CONTORNO COMPLETO DO BOTÃO + LETRAS internas usando operadores 100% locais
    (invariantes ao tamanho do recorte da imagem e à cor de fundo do botão).
    """
    rgb = np.array(img_pil.convert("RGB"), dtype=np.uint8)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    gray_blur = cv2.GaussianBlur(gray, (3, 3), 0)

    # Operadores Sobel 3x3 estritamente locais (mesmo resultado em recorte 96x56 ou 260x180!)
    gx = cv2.Sobel(gray_blur, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_blur, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.clip(cv2.magnitude(gx, gy) * 0.70, 0, 255).astype(np.uint8)

    # Limiar local fixo para limpar fundo liso e destacar contorno + letras
    _, thresh = cv2.threshold(mag, 26, 255, cv2.THRESH_TOZERO)
    return thresh


def extract_letters_edge_pil(img_pil: Image.Image) -> Image.Image:
    """Gera imagem RGB para exibir na interface o contorno + letras que o programa enxerga."""
    edge = extract_contour_and_letters_arr(img_pil)
    colored = np.zeros((edge.shape[0], edge.shape[1], 3), dtype=np.uint8)
    colored[:, :, 0] = (edge * 0.2).astype(np.uint8)
    colored[:, :, 1] = edge
    colored[:, :, 2] = edge
    return Image.fromarray(colored, mode="RGB")


def read_button_letters_ocr(img_pil: Image.Image) -> str:
    """
    Lê as letras escritas no botão via RapidOCR.
    IMPORTANTE: Chamado APENAS no pós-processamento após terminar a gravação (ou quando solicitado),
    nunca durante o clique ao vivo nem no loop rápido de reprodução!
    """
    ocr = get_ocr_engine()
    if ocr is None:
        return ""

    try:
        w, h = img_pil.size
        upscaled = img_pil.resize((max(64, w * 3), max(42, h * 3)), Image.Resampling.BICUBIC)
        padded = Image.new("RGB", (upscaled.width + 24, upscaled.height + 24), upscaled.getpixel((0, 0)))
        padded.paste(upscaled, (12, 12))

        arr = cv2.cvtColor(np.array(padded), cv2.COLOR_RGB2BGR)
        result, _ = ocr(arr)
        if result:
            texts = [str(line[1]).strip() for line in result if len(line) >= 2 and str(line[1]).strip()]
            joined = " ".join(texts).strip()
            if joined:
                return joined

        gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(4, 4)).apply(gray)
        result2, _ = ocr(cv2.cvtColor(clahe, cv2.COLOR_GRAY2BGR))
        if result2:
            texts2 = [str(line[1]).strip() for line in result2 if len(line) >= 2 and str(line[1]).strip()]
            return " ".join(texts2).strip()
    except Exception:
        pass
    return ""


def color_distance(c1: Tuple[int, int, int], c2: Tuple[int, int, int]) -> float:
    """Distância perceptual ponderada (redmean) entre duas cores RGB (0 a ~255)."""
    r1, g1, b1 = [float(x) for x in c1]
    r2, g2, b2 = [float(x) for x in c2]
    rmean = (r1 + r2) / 2.0
    dr = r1 - r2
    dg = g1 - g2
    db = b1 - b2
    weight_r = 2.0 + rmean / 256.0
    weight_g = 4.0
    weight_b = 2.0 + (255.0 - rmean) / 256.0
    return math.sqrt(weight_r * dr * dr + weight_g * dg * dg + weight_b * db * db) / 3.0


AFTER_PREV_CLICK_MODES = ("auto", "change", "off")


@dataclass
class RawRecordedClick:
    """
    Dados brutos ultraleves salvos instantaneamente durante a gravação (zero lag!).
    O processamento de contorno, letras (OCR) e miniaturas é feito DEPOIS de parar a gravação.
    """
    step_id: int
    x: int
    y: int
    button: str
    delay_before: float
    crop_img: Image.Image
    crop_left: int
    crop_top: int
    template_w: int
    template_h: int
    mouse_path: List[Tuple[float, int, int]]  # Lista de (dt, x, y) da trajetória do mouse até o clique
    is_long_click: bool = False
    hold_duration: float = 0.0
    end_x: int = 0
    end_y: int = 0
    drag_path: List[Tuple[float, int, int]] = field(default_factory=list)
    end_crop_img: Optional[Image.Image] = None
    end_crop_left: int = 0
    end_crop_top: int = 0
    long_click_mode: str = "start_and_end"  # "start_and_end", "ignore_verification", "start_only"


@dataclass
class StepAction:
    """Representa um passo gravado completo com trajetória do mouse, clique longo/arrastar, contorno, letras e cores."""
    id: int
    name: str
    x: int
    y: int
    button: str = "left"          # "left", "right", "middle", "double"
    delay_before: float = 0.4     # Tempo base antes do passo (segundos)

    # Trajetória gravada do mouse até chegar no botão: [(dt, x, y), ...]
    mouse_path: List[Tuple[float, int, int]] = field(default_factory=list)
    replay_mouse_path: bool = True  # Move o mouse pelo caminho gravado até ficar em cima do botão antes de verificar

    # Clique Longo / Seleção de Pastas / Arrastar (Drag & Hold)
    is_long_click: bool = False
    hold_duration: float = 0.0
    end_x: int = 0
    end_y: int = 0
    drag_path: List[Tuple[float, int, int]] = field(default_factory=list)
    long_click_mode: str = "start_and_end"  # "start_and_end", "ignore_verification", "start_only"
    end_pixel_rgb: Tuple[int, int, int] = (0, 0, 0)
    end_pixel_hex: str = "#000000"
    end_template_b64: str = ""

    # Cores gravadas do botão (com o mouse já posicionado no clique)
    pixel_rgb: Tuple[int, int, int] = (0, 0, 0)
    pixel_hex: str = "#000000"
    patch_rgb: Tuple[int, int, int] = (0, 0, 0)
    patch_hex: str = "#000000"

    # Letras e Contorno do botão
    button_text: str = ""
    letters_map_b64: str = ""
    use_letters_mode: bool = True

    # Recortes de imagem em PNG Base64
    template_b64: str = ""
    context_b64: str = ""
    template_w: int = 96
    template_h: int = 56
    click_offset_x: int = 48
    click_offset_y: int = 28

    # Configurações de precisão e segurança por passo
    min_confidence: float = 74.0  # Certeza mínima combinada (Contorno + Letras + Imagem)
    color_tolerance: float = 45.0 # Tolerância de cor RGB
    search_mode: str = "region"   # "region", "fullscreen", "exact"
    search_margin: int = 90       # Margem enxuta (±90px) para verificação instantânea (< 3ms)
    wait_mode: str = "wait_until_appear"
    timeout_seconds: float = 15.0
    # Se este clique for pulado, não digita os passos de teclado que vêm logo depois
    # (sem o clique, o cursor pode estar em outro campo)
    skip_keys_after_skip: bool = True

    # Espera fixa: quando o usuário define a espera à mão, ela vale em qualquer velocidade
    delay_locked: bool = False
    # Proteção contra clicar de novo no botão do passo anterior (botões parecidos em sequência):
    # "auto"   = não clica se a tela ainda mostra o botão do passo anterior
    # "change" = só clica depois que a área do clique anterior mudar (botões idênticos)
    # "off"    = desligado
    after_prev_click: str = "auto"

    # Passo de teclado (kind="keys"): digita um texto ou aperta uma tecla/atalho
    kind: str = "click"           # "click" ou "keys"
    key_mode: str = "combo"       # "text" (digitar texto) ou "combo" (tecla ou atalho)
    key_text: str = ""
    key_combo: str = ""           # formato padrão: "CTRL+S", "ENTER", "SHIFT+TAB"
    key_repeat: int = 1

    # Cache em memória para não precisar decodificar Base64 durante a reprodução rápida!
    _cached_template_bgr: Optional[np.ndarray] = field(default=None, repr=False, compare=False)
    _cached_template_edges: Optional[np.ndarray] = field(default=None, repr=False, compare=False)
    _cached_end_template_bgr: Optional[np.ndarray] = field(default=None, repr=False, compare=False)
    _cached_end_template_edges: Optional[np.ndarray] = field(default=None, repr=False, compare=False)

    # Estado em tempo de execução
    last_status: str = field(default="Pronto", compare=False)
    last_match_score: float = field(default=0.0, compare=False)
    last_letters_score: float = field(default=0.0, compare=False)
    last_color_score: float = field(default=0.0, compare=False)
    last_live_b64: str = field(default="", compare=False)
    last_live_hex: str = field(default="", compare=False)
    last_fail_id: str = field(default="", compare=False)  # foto da última falha deste passo

    @property
    def is_keys(self) -> bool:
        return self.kind == "keys"

    def ensure_runtime_cache(self) -> Tuple[np.ndarray, np.ndarray]:
        """Mantém as matrizes OpenCV em cache na RAM para que a verificação leve < 2ms na reprodução."""
        if self._cached_template_bgr is None or self._cached_template_edges is None:
            pil_img = b64_to_pil(self.template_b64)
            self._cached_template_bgr = pil_to_bgr(pil_img)
            self._cached_template_edges = extract_contour_and_letters_arr(pil_img)
        return self._cached_template_bgr, self._cached_template_edges

    def ensure_end_runtime_cache(self) -> Optional[Tuple[np.ndarray, np.ndarray]]:
        if not self.end_template_b64:
            return None
        if self._cached_end_template_bgr is None or self._cached_end_template_edges is None:
            pil_img = b64_to_pil(self.end_template_b64)
            self._cached_end_template_bgr = pil_to_bgr(pil_img)
            self._cached_end_template_edges = extract_contour_and_letters_arr(pil_img)
        return self._cached_end_template_bgr, self._cached_end_template_edges

    def invalidate_cache(self) -> None:
        self._cached_template_bgr = None
        self._cached_template_edges = None
        self._cached_end_template_bgr = None
        self._cached_end_template_edges = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "x": self.x,
            "y": self.y,
            "button": self.button,
            "delay_before": round(float(self.delay_before), 3),
            "mouse_path": [[round(float(dt), 4), int(px), int(py)] for dt, px, py in self.mouse_path],
            "replay_mouse_path": bool(self.replay_mouse_path),
            "is_long_click": bool(self.is_long_click),
            "hold_duration": round(float(self.hold_duration), 3),
            "end_x": int(self.end_x if self.end_x else self.x),
            "end_y": int(self.end_y if self.end_y else self.y),
            "drag_path": [[round(float(dt), 4), int(px), int(py)] for dt, px, py in self.drag_path],
            "long_click_mode": str(self.long_click_mode),
            "end_pixel_rgb": list(self.end_pixel_rgb),
            "end_pixel_hex": self.end_pixel_hex,
            "end_template_b64": self.end_template_b64,
            "pixel_rgb": list(self.pixel_rgb),
            "pixel_hex": self.pixel_hex,
            "patch_rgb": list(self.patch_rgb),
            "patch_hex": self.patch_hex,
            "button_text": self.button_text,
            "letters_map_b64": self.letters_map_b64,
            "use_letters_mode": bool(self.use_letters_mode),
            "template_b64": self.template_b64,
            "context_b64": self.context_b64,
            "template_w": self.template_w,
            "template_h": self.template_h,
            "click_offset_x": self.click_offset_x,
            "click_offset_y": self.click_offset_y,
            "min_confidence": float(self.min_confidence),
            "color_tolerance": float(self.color_tolerance),
            "search_mode": self.search_mode,
            "search_margin": int(self.search_margin),
            "wait_mode": self.wait_mode,
            "timeout_seconds": float(self.timeout_seconds),
            "skip_keys_after_skip": bool(self.skip_keys_after_skip),
            "delay_locked": bool(self.delay_locked),
            "after_prev_click": str(self.after_prev_click),
            "kind": str(self.kind),
            "key_mode": str(self.key_mode),
            "key_text": str(self.key_text),
            "key_combo": str(self.key_combo),
            "key_repeat": int(self.key_repeat),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "StepAction":
        tpl_b64 = str(data.get("template_b64", ""))
        letters_b64 = str(data.get("letters_map_b64", ""))
        if tpl_b64 and not letters_b64:
            try:
                letters_b64 = pil_to_b64(extract_letters_edge_pil(b64_to_pil(tpl_b64)))
            except Exception:
                letters_b64 = ""

        raw_path = data.get("mouse_path", [])
        parsed_path = [(float(item[0]), int(item[1]), int(item[2])) for item in raw_path if len(item) == 3]

        raw_drag = data.get("drag_path", [])
        parsed_drag = [(float(item[0]), int(item[1]), int(item[2])) for item in raw_drag if len(item) == 3]

        x_val = int(data.get("x", 0))
        y_val = int(data.get("y", 0))

        return cls(
            id=int(data.get("id", 1)),
            name=str(data.get("name", "Clique")),
            x=x_val,
            y=y_val,
            button=str(data.get("button", "left")),
            delay_before=float(data.get("delay_before", 0.4)),
            mouse_path=parsed_path,
            replay_mouse_path=bool(data.get("replay_mouse_path", True)),
            is_long_click=bool(data.get("is_long_click", False)),
            hold_duration=float(data.get("hold_duration", 0.0)),
            end_x=int(data.get("end_x", x_val)),
            end_y=int(data.get("end_y", y_val)),
            drag_path=parsed_drag,
            long_click_mode=str(data.get("long_click_mode", "start_and_end")),
            end_pixel_rgb=tuple(data.get("end_pixel_rgb", [0, 0, 0])),
            end_pixel_hex=str(data.get("end_pixel_hex", "#000000")),
            end_template_b64=str(data.get("end_template_b64", "")),
            pixel_rgb=tuple(data.get("pixel_rgb", [0, 0, 0])),
            pixel_hex=str(data.get("pixel_hex", "#000000")),
            patch_rgb=tuple(data.get("patch_rgb", [0, 0, 0])),
            patch_hex=str(data.get("patch_hex", "#000000")),
            button_text=str(data.get("button_text", "")),
            letters_map_b64=letters_b64,
            use_letters_mode=bool(data.get("use_letters_mode", True)),
            template_b64=tpl_b64,
            context_b64=str(data.get("context_b64", "")),
            template_w=int(data.get("template_w", 96)),
            template_h=int(data.get("template_h", 56)),
            click_offset_x=int(data.get("click_offset_x", 48)),
            click_offset_y=int(data.get("click_offset_y", 28)),
            min_confidence=float(data.get("min_confidence", 74.0)),
            color_tolerance=float(data.get("color_tolerance", 45.0)),
            search_mode=str(data.get("search_mode", "region")),
            search_margin=int(data.get("search_margin", 90)),
            wait_mode=str(data.get("wait_mode", "wait_until_appear")),
            timeout_seconds=float(data.get("timeout_seconds", 15.0)),
            skip_keys_after_skip=bool(data.get("skip_keys_after_skip", True)),
            delay_locked=bool(data.get("delay_locked", False)),
            after_prev_click=(
                str(data.get("after_prev_click", "auto"))
                if str(data.get("after_prev_click", "auto")) in AFTER_PREV_CLICK_MODES
                else "auto"
            ),
            kind="keys" if str(data.get("kind", "click")) == "keys" else "click",
            key_mode="text" if str(data.get("key_mode", "combo")) == "text" else "combo",
            key_text=str(data.get("key_text", "")),
            key_combo=str(data.get("key_combo", "")),
            key_repeat=max(1, min(500, int(data.get("key_repeat", 1) or 1))),
        )


@dataclass
class VerificationResult:
    matched: bool
    target_x: int
    target_y: int
    template_score: float       # 0..100 (pontuação combinada de imagem + contorno + letras)
    letters_score: float        # 0..100 (pontuação do contorno + letras)
    color_score: float          # 0..100
    color_diff: float           # Distância RGB
    current_rgb: Tuple[int, int, int]
    current_hex: str
    live_crop_b64: str
    detected_text: str
    reason: str
    blocked_by_prev: bool = False  # True quando a tela ainda mostra o botão do passo anterior


@dataclass
class PrevClick:
    """Último clique feito na reprodução: usado para não confundir o próximo botão com ele."""
    step: StepAction
    x: int
    y: int
    snap_gray: Optional[np.ndarray] = None  # Área ao redor do clique, capturada logo ANTES de clicar
    snap_left: int = 0
    snap_top: int = 0


PREV_SNAP_W, PREV_SNAP_H = 260, 200


def templates_look_identical(a: StepAction, b: StepAction) -> bool:
    """Dois passos gravados sobre o MESMO botão (ex.: clicar 3x no '+') têm recortes quase iguais."""
    ta, _ = a.ensure_runtime_cache()
    tb, _ = b.ensure_runtime_cache()
    if ta.shape != tb.shape:
        return False
    return float(np.mean(cv2.absdiff(ta, tb))) < 4.0


def _similarity_in_crop(crop_bgr: np.ndarray, tpl_bgr: np.ndarray) -> float:
    if crop_bgr.shape[0] < tpl_bgr.shape[0] or crop_bgr.shape[1] < tpl_bgr.shape[1]:
        return 0.0
    cc = np.nan_to_num(cv2.matchTemplate(crop_bgr, tpl_bgr, cv2.TM_CCOEFF_NORMED), nan=0.0, posinf=0.0, neginf=0.0)
    sq = np.nan_to_num(cv2.matchTemplate(crop_bgr, tpl_bgr, cv2.TM_SQDIFF_NORMED), nan=1.0, posinf=1.0, neginf=1.0)
    combined = 0.55 * np.clip(cc, 0.0, 1.0) + 0.45 * (1.0 - np.clip(sq, 0.0, 1.0))
    return float(combined.max())



class ScreenVisionEngine:
    """Motor rápido de captura regional, pós-processamento de gravação e verificação de passos."""

    def grab_region(self, left: int, top: int, width: int, height: int) -> Tuple[Image.Image, int, int]:
        """
        Captura APENAS um retângulo específico da tela (leva ~1.5 a 3ms via MSS!).
        Muito mais leve que capturar o monitor inteiro de 1920x1080.
        """
        try:
            sct = get_thread_mss()
            mon = sct.monitors[0]
            ml, mt = int(mon["left"]), int(mon["top"])
            mr, mb = ml + int(mon["width"]), mt + int(mon["height"])

            x1 = max(ml, min(mr - 16, int(left)))
            y1 = max(mt, min(mb - 16, int(top)))
            x2 = max(x1 + 16, min(mr, int(left + width)))
            y2 = max(y1 + 16, min(mb, int(top + height)))

            bbox = {"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1}
            shot = sct.grab(bbox)
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            return img, x1, y1
        except Exception:
            img, l_off, t_off = self.grab_full_screen()
            rx1 = max(0, left - l_off)
            ry1 = max(0, top - t_off)
            rx2 = min(img.width, rx1 + width)
            ry2 = min(img.height, ry1 + height)
            return img.crop((rx1, ry1, rx2, ry2)), left, top

    def grab_full_screen(self) -> Tuple[Image.Image, int, int]:
        try:
            sct = get_thread_mss()
            mon = sct.monitors[0]
            shot = sct.grab(mon)
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            return img, int(mon["left"]), int(mon["top"])
        except Exception:
            try:
                img = ImageGrab.grab(all_screens=True).convert("RGB")
                left_off = int(ctypes.windll.user32.GetSystemMetrics(76))
                top_off = int(ctypes.windll.user32.GetSystemMetrics(77))
                return img, left_off, top_off
            except Exception:
                img = ImageGrab.grab().convert("RGB")
                return img, 0, 0

    def grab_fast_click_crop(self, x: int, y: int) -> Tuple[Image.Image, int, int]:
        """
        Captura instantaneamente (< 2ms) apenas uma janela 260x180 ao redor do clique.
        Não faz OCR nem contornos durante a gravação para NUNCA travar o mouse/PC!
        """
        w, h = 260, 180
        return self.grab_region(x - w // 2, y - h // 2, w, h)

    def build_step_from_raw(self, raw: RawRecordedClick, run_ocr: bool = True) -> StepAction:
        """
        Executado SOMENTE DEPOIS que a gravação termina!
        Processa o recorte bruto para gerar:
        - Template do botão (início) e Template do fim (se for clique longo / seleção de pastas)
        - Mapa de Contorno + Letras
        - Leitura OCR das letras do botão
        - Cores (ponto exato + corpo 19x19)
        - Imagem de contexto com o rastro do movimento do mouse e a mira do clique/arrasto
        """
        end_pre = (
            (raw.end_crop_img, raw.end_crop_left, raw.end_crop_top)
            if raw.end_crop_img is not None
            else None
        )
        return self.capture_step_from_screen(
            step_id=raw.step_id,
            x=raw.x,
            y=raw.y,
            button=raw.button,
            delay_before=raw.delay_before,
            template_w=raw.template_w,
            template_h=raw.template_h,
            pre_captured_screen=(raw.crop_img, raw.crop_left, raw.crop_top),
            mouse_path=raw.mouse_path,
            run_ocr=run_ocr,
            is_long_click=raw.is_long_click,
            hold_duration=raw.hold_duration,
            end_x=raw.end_x if raw.end_x else raw.x,
            end_y=raw.end_y if raw.end_y else raw.y,
            drag_path=raw.drag_path,
            end_pre_captured=end_pre,
            long_click_mode=raw.long_click_mode,
        )

    def capture_step_from_screen(
        self,
        step_id: int,
        x: int,
        y: int,
        button: str = "left",
        delay_before: float = 0.4,
        template_w: int = 96,
        template_h: int = 56,
        pre_captured_screen: Optional[Tuple[Image.Image, int, int]] = None,
        mouse_path: Optional[List[Tuple[float, int, int]]] = None,
        run_ocr: bool = True,
        is_long_click: bool = False,
        hold_duration: float = 0.0,
        end_x: Optional[int] = None,
        end_y: Optional[int] = None,
        drag_path: Optional[List[Tuple[float, int, int]]] = None,
        end_pre_captured: Optional[Tuple[Image.Image, int, int]] = None,
        long_click_mode: str = "start_and_end",
    ) -> StepAction:
        if pre_captured_screen is not None:
            screen_img, left_off, top_off = pre_captured_screen
        else:
            screen_img, left_off, top_off = self.grab_fast_click_crop(x, y)

        sw, sh = screen_img.size
        rel_x = max(0, min(sw - 1, x - left_off))
        rel_y = max(0, min(sh - 1, y - top_off))

        # 1. Cor exata e cor média do corpo do botão (19x19)
        pixel_rgb = screen_img.getpixel((rel_x, rel_y))
        pixel_hex = rgb_to_hex(pixel_rgb)

        px1 = max(0, rel_x - 9)
        py1 = max(0, rel_y - 9)
        px2 = min(sw, rel_x + 10)
        py2 = min(sh, rel_y + 10)
        patch_arr = np.array(screen_img.crop((px1, py1, px2, py2)), dtype=np.float32)
        mean_rgb = tuple(int(round(v)) for v in patch_arr.mean(axis=(0, 1)))
        patch_hex = rgb_to_hex(mean_rgb)

        # 2. Recorte limpo do botão (template)
        half_w = template_w // 2
        half_h = template_h // 2
        tx1 = max(0, rel_x - half_w)
        ty1 = max(0, rel_y - half_h)
        tx2 = min(sw, tx1 + template_w)
        ty2 = min(sh, ty1 + template_h)
        if tx2 - tx1 < template_w:
            tx1 = max(0, tx2 - template_w)
        if ty2 - ty1 < template_h:
            ty1 = max(0, ty2 - template_h)

        template_img = screen_img.crop((tx1, ty1, tx2, ty2))
        click_offset_x = rel_x - tx1
        click_offset_y = rel_y - ty1

        # 3. Extrai Mapa de Contorno + Letras e Texto OCR (pós-gravação)
        letters_pil = extract_letters_edge_pil(template_img)
        letters_map_b64 = pil_to_b64(letters_pil)
        detected_text = read_button_letters_ocr(template_img) if run_ocr else ""

        # 3b. Se for clique longo / seleção de pastas (drag), processa também o recorte final!
        final_x = int(end_x if end_x is not None else x)
        final_y = int(end_y if end_y is not None else y)
        end_pixel_rgb: Tuple[int, int, int] = pixel_rgb
        end_pixel_hex: str = pixel_hex
        end_template_b64: str = ""

        if is_long_click and end_pre_captured is not None:
            try:
                end_img, e_left, e_top = end_pre_captured
                esw, esh = end_img.size
                erel_x = max(0, min(esw - 1, final_x - e_left))
                erel_y = max(0, min(esh - 1, final_y - e_top))
                end_pixel_rgb = end_img.getpixel((erel_x, erel_y))
                end_pixel_hex = rgb_to_hex(end_pixel_rgb)

                etx1 = max(0, erel_x - half_w)
                ety1 = max(0, erel_y - half_h)
                etx2 = min(esw, etx1 + template_w)
                ety2 = min(esh, ety1 + template_h)
                if etx2 - etx1 < template_w:
                    etx1 = max(0, etx2 - template_w)
                if ety2 - ety1 < template_h:
                    ety1 = max(0, ety2 - template_h)
                end_tpl_img = end_img.crop((etx1, ety1, etx2, ety2))
                end_template_b64 = pil_to_b64(end_tpl_img)
            except Exception:
                pass

        # 4. Imagem de contexto (220x140) com rastro do mouse, caixa do botão e mira
        ctx_w, ctx_h = min(220, sw), min(140, sh)
        cx1 = max(0, rel_x - ctx_w // 2)
        cy1 = max(0, rel_y - ctx_h // 2)
        cx2 = min(sw, cx1 + ctx_w)
        cy2 = min(sh, cy1 + ctx_h)
        if cx2 - cx1 < ctx_w:
            cx1 = max(0, cx2 - ctx_w)
        if cy2 - cy1 < ctx_h:
            cy1 = max(0, cy2 - ctx_h)

        context_img = screen_img.crop((cx1, cy1, cx2, cy2)).copy()
        draw = ImageDraw.Draw(context_img)

        # Desenha o rastro da trajetória do mouse (em amarelo/laranja) chegando até o botão
        if mouse_path and len(mouse_path) >= 2:
            trail_pts = []
            for _, mpx, mpy in mouse_path[-25:]:
                lx = mpx - left_off - cx1
                ly = mpy - top_off - cy1
                trail_pts.append((lx, ly))
            if len(trail_pts) >= 2:
                draw.line(trail_pts, fill="#FACC15", width=2)

        # Se for arrasto/seleção, desenha o vetor de arrasto em verde-esmeralda
        if is_long_click and drag_path and len(drag_path) >= 2:
            drag_pts = []
            for _, dpx, dpy in drag_path[:30]:
                lx = dpx - left_off - cx1
                ly = dpy - top_off - cy1
                drag_pts.append((lx, ly))
            if len(drag_pts) >= 2:
                draw.line(drag_pts, fill="#10B981", width=3)

        # Caixa do botão
        box_x1 = tx1 - cx1
        box_y1 = ty1 - cy1
        box_x2 = tx2 - cx1 - 1
        box_y2 = ty2 - cy1 - 1
        draw.rectangle([box_x1, box_y1, box_x2, box_y2], outline="#00E5FF", width=2)

        # Mira no clique
        mx = rel_x - cx1
        my = rel_y - cy1
        r = 7
        draw.ellipse([mx - r, my - r, mx + r, my + r], outline="#FF1744", width=2)
        draw.line([mx - 12, my, mx + 12, my], fill="#FF1744", width=2)
        draw.line([mx, my - 12, mx, my + 12], fill="#FF1744", width=2)

        drag_dist = math.hypot(final_x - x, final_y - y)
        if is_long_click and drag_dist >= 12:
            label_title = f"Seleção / Arrastar #{step_id} ({hold_duration:.2f}s)"
        elif is_long_click:
            label_title = f"Clique Longo #{step_id} ({hold_duration:.2f}s)"
        else:
            label_title = f"Botão '{detected_text}'" if detected_text else f"Botão #{step_id} ({pixel_hex})"

        step = StepAction(
            id=step_id,
            name=label_title,
            x=x,
            y=y,
            button=button,
            delay_before=round(max(0.05, delay_before), 3),
            mouse_path=list(mouse_path) if mouse_path else [],
            replay_mouse_path=True,
            is_long_click=bool(is_long_click),
            hold_duration=round(max(0.0, float(hold_duration)), 3),
            end_x=final_x,
            end_y=final_y,
            drag_path=list(drag_path) if drag_path else [],
            long_click_mode=long_click_mode,
            end_pixel_rgb=end_pixel_rgb,
            end_pixel_hex=end_pixel_hex,
            end_template_b64=end_template_b64,
            pixel_rgb=pixel_rgb,
            pixel_hex=pixel_hex,
            patch_rgb=mean_rgb,
            patch_hex=patch_hex,
            button_text=detected_text,
            letters_map_b64=letters_map_b64,
            use_letters_mode=True,
            template_b64=pil_to_b64(template_img),
            context_b64=pil_to_b64(context_img),
            template_w=template_img.width,
            template_h=template_img.height,
            click_offset_x=click_offset_x,
            click_offset_y=click_offset_y,
        )
        step.ensure_runtime_cache()
        return step

    def verify_step_on_screen(
        self,
        step: StepAction,
        pre_captured_screen: Optional[Tuple[Image.Image, int, int]] = None,
        encode_live_crop: bool = True,
        run_live_ocr_check: bool = False,
        prev: Optional[PrevClick] = None,
    ) -> VerificationResult:
        """
        Verificação ultra-rápida (~2 a 4ms na reprodução!):
        Usa:
        1) Posição onde o mouse foi colocado + região ao redor
        2) Todo o CONTORNO + LETRAS (`extract_contour_and_letters_arr`)
        3) Aparência visual (`template_bgr`)
        4) Cor exata e cor do corpo do botão (`pixel_rgb` e `patch_rgb`)
        """
        tw, th = step.template_w, step.template_h
        template_bgr, template_edges = step.ensure_runtime_cache()

        try:
            if pre_captured_screen is not None:
                screen_img, left_off, top_off = pre_captured_screen
            elif step.search_mode == "fullscreen":
                screen_img, left_off, top_off = self.grab_full_screen()
            elif step.search_mode == "exact":
                req_left = step.x - step.click_offset_x
                req_top = step.y - step.click_offset_y
                screen_img, left_off, top_off = self.grab_region(req_left, req_top, tw, th)
            else:
                # Captura APENAS a região ao redor do botão (muito mais rápido: ~2ms!)
                margin = max(16, int(step.search_margin))
                req_left = step.x - step.click_offset_x - margin
                req_top = step.y - step.click_offset_y - margin
                req_w = tw + 2 * margin
                req_h = th + 2 * margin
                screen_img, left_off, top_off = self.grab_region(req_left, req_top, req_w, req_h)
        except Exception as exc:
            return VerificationResult(
                matched=False,
                target_x=step.x,
                target_y=step.y,
                template_score=0.0,
                letters_score=0.0,
                color_score=0.0,
                color_diff=255.0,
                current_rgb=(0, 0, 0),
                current_hex="#000000",
                live_crop_b64="",
                detected_text="",
                reason=f"⏳ Aguardando acesso à tela ({exc})...",
            )

        sw, sh = screen_img.size
        rel_x = max(0, min(sw - 1, step.x - left_off))
        rel_y = max(0, min(sh - 1, step.y - top_off))

        # Se pre_captured_screen foi passado (ex.: tela cheia em testes), recorta a região de busca
        if pre_captured_screen is not None and step.search_mode != "fullscreen":
            margin = 0 if step.search_mode == "exact" else max(16, int(step.search_margin))
            sx1 = max(0, rel_x - step.click_offset_x - margin)
            sy1 = max(0, rel_y - step.click_offset_y - margin)
            sx2 = min(sw, rel_x - step.click_offset_x + tw + margin)
            sy2 = min(sh, rel_y - step.click_offset_y + th + margin)
            search_crop = screen_img.crop((sx1, sy1, sx2, max(sy1 + th, sy2)))
        else:
            sx1, sy1 = 0, 0
            search_crop = screen_img

        search_bgr = pil_to_bgr(search_crop)
        search_edges = extract_contour_and_letters_arr(search_crop)

        orig_top_left_x = max(0, rel_x - step.click_offset_x)
        orig_top_left_y = max(0, rel_y - step.click_offset_y)

        if search_bgr.shape[0] < th or search_bgr.shape[1] < tw:
            found_top_left_x = orig_top_left_x
            found_top_left_y = orig_top_left_y
            visual_score = 0.0
            letters_score = 0.0
        else:
            # 1) Comparação Visual (Estrutura + Cores do botão)
            res_ccoeff = np.nan_to_num(
                cv2.matchTemplate(search_bgr, template_bgr, cv2.TM_CCOEFF_NORMED),
                nan=0.0, posinf=0.0, neginf=0.0,
            )
            res_sqdiff = np.nan_to_num(
                cv2.matchTemplate(search_bgr, template_bgr, cv2.TM_SQDIFF_NORMED),
                nan=1.0, posinf=1.0, neginf=1.0,
            )
            color_tpl_map = 0.55 * np.clip(res_ccoeff, 0.0, 1.0) + 0.45 * (1.0 - np.clip(res_sqdiff, 0.0, 1.0))

            # 2) Comparação por CONTORNO + LETRAS (usando miolo [2:-2, 2:-2] sem efeito de borda do filtro)
            inner_tpl_edges = template_edges[2:-2, 2:-2]
            inner_srch_edges = search_edges[2:-2, 2:-2]
            has_edges = float(np.mean(inner_tpl_edges > 26)) > 0.008
            if has_edges and inner_tpl_edges.size > 0 and inner_srch_edges.shape[0] >= inner_tpl_edges.shape[0]:
                res_edges = np.nan_to_num(
                    cv2.matchTemplate(inner_srch_edges, inner_tpl_edges, cv2.TM_CCOEFF_NORMED),
                    nan=0.0, posinf=0.0, neginf=0.0,
                )
                edges_map = np.clip(res_edges, 0.0, 1.0)
            else:
                edges_map = color_tpl_map

            # Combina Contorno/Letras + Aparência do Botão
            if step.use_letters_mode and has_edges:
                contour_letters_map = 0.68 * edges_map + 0.32 * np.clip(res_ccoeff, 0.0, 1.0)
                combined_map = np.maximum(color_tpl_map, contour_letters_map)
            else:
                combined_map = color_tpl_map

            # Prefere o candidato mais PERTO da posição gravada: um botão vizinho parecido
            # só vence se for claramente melhor (penalidade leve pela distância).
            map_h, map_w = combined_map.shape[:2]
            expected_local_x = orig_top_left_x - sx1
            expected_local_y = orig_top_left_y - sy1
            if map_h * map_w > 1:
                if step.search_mode == "fullscreen":
                    norm = 400.0
                else:
                    norm = float(max(30, int(step.search_margin)))
                dx2 = ((np.arange(map_w, dtype=np.float32) - expected_local_x) / norm) ** 2
                dy2 = ((np.arange(map_h, dtype=np.float32) - expected_local_y) / norm) ** 2
                dist2 = np.minimum(dy2[:, None] + dx2[None, :], 4.0)
                adjusted = combined_map.astype(np.float32) - 0.10 * dist2
                _, _, _, best_loc = cv2.minMaxLoc(adjusted)
                best_local_x, best_local_y = int(best_loc[0]), int(best_loc[1])
            else:
                best_local_x, best_local_y = 0, 0

            visual_score = round(float(combined_map[best_local_y, best_local_x]) * 100.0, 1)
            letters_score = round(float(edges_map[best_local_y, best_local_x]) * 100.0, 1)
            found_top_left_x = sx1 + best_local_x
            found_top_left_y = sy1 + best_local_y

        cand_rel_x = max(0, min(sw - 1, found_top_left_x + step.click_offset_x))
        cand_rel_y = max(0, min(sh - 1, found_top_left_y + step.click_offset_y))
        cand_global_x = cand_rel_x + left_off
        cand_global_y = cand_rel_y + top_off

        # Extrai cor atual no ponto candidato e na região 19x19 do botão
        cur_pixel_rgb = screen_img.getpixel((cand_rel_x, cand_rel_y))
        cur_pixel_hex = rgb_to_hex(cur_pixel_rgb)

        px1 = max(0, cand_rel_x - 9)
        py1 = max(0, cand_rel_y - 9)
        px2 = min(sw, cand_rel_x + 10)
        py2 = min(sh, cand_rel_y + 10)
        cur_patch_arr = np.array(screen_img.crop((px1, py1, px2, py2)), dtype=np.float32)
        cur_patch_rgb = tuple(int(round(v)) for v in cur_patch_arr.mean(axis=(0, 1)))

        dist_exact = color_distance(step.pixel_rgb, cur_pixel_rgb)
        dist_patch = color_distance(step.patch_rgb, cur_patch_rgb)
        best_color_diff = round(max(min(dist_exact, dist_patch), 0.72 * dist_patch), 1)
        color_score = round(max(0.0, 100.0 - (best_color_diff / 255.0) * 100.0), 1)

        lx1 = max(0, min(sw - tw, found_top_left_x))
        ly1 = max(0, min(sh - th, found_top_left_y))
        live_crop_img = screen_img.crop((lx1, ly1, lx1 + tw, ly1 + th))
        live_crop_b64 = pil_to_b64(live_crop_img) if encode_live_crop else ""

        # Verificação extra opcional de OCR (usada em testes/diagnóstico ou quando necessário)
        detected_live_text = ""
        ocr_text_matched = False
        ocr_text_mismatch = False
        expected_norm = normalize_text(step.button_text)

        if step.use_letters_mode and expected_norm and (run_live_ocr_check or pre_captured_screen is not None):
            detected_live_text = read_button_letters_ocr(live_crop_img)
            live_norm = normalize_text(detected_live_text)
            if live_norm:
                ratio = difflib.SequenceMatcher(None, expected_norm, live_norm).ratio()
                if expected_norm in live_norm or live_norm in expected_norm or ratio >= 0.75:
                    ocr_text_matched = True
                    visual_score = max(visual_score, round(ratio * 100.0, 1))
                    letters_score = max(letters_score, round(ratio * 100.0, 1))
                else:
                    ocr_text_mismatch = True

        shape_ok = ((visual_score >= step.min_confidence) or ocr_text_matched) and not ocr_text_mismatch
        color_ok = best_color_diff <= step.color_tolerance

        # Como o mouse já foi movido para cima do botão antes desta verificação,
        # se tanto o Contorno+Letras quanto a Cor baterem (ou se o Contorno+Letras estiverem muito fortes >= min_confidence),
        # confirma o passo!
        letters_strong_match = (
            step.use_letters_mode
            and not ocr_text_mismatch
            and (ocr_text_matched or (letters_score >= step.min_confidence and visual_score >= step.min_confidence))
        )

        matched = bool(shape_ok and (color_ok or letters_strong_match))

        # Proteção: o próximo botão é parecido com o anterior e a tela ainda não mudou?
        guard_reason = ""
        if matched and prev is not None and prev.step is not step:
            guard_reason = self._check_prev_click_guard(
                step, prev, screen_img, left_off, top_off, cand_rel_x, cand_rel_y
            )
            if guard_reason:
                matched = False

        if guard_reason:
            reason = guard_reason
        elif matched:
            if color_ok:
                reason = (
                    f"✅ Confirmado! Contorno/Letras: {letters_score:.0f}% | Visão: {visual_score:.0f}% | "
                    f"Cor OK ({cur_pixel_hex}, dif={best_color_diff:.0f})"
                )
            else:
                reason = (
                    f"✅ Confirmado pelo Contorno/Letras ({letters_score:.0f}% | Visão {visual_score:.0f}%) "
                    f"[Cor: {cur_pixel_hex}]"
                )
        elif ocr_text_mismatch:
            reason = (
                f"⏳ Letras diferentes no botão! Esperado '{step.button_text}', "
                f"mas na tela está '{detected_live_text}'"
            )
        elif not shape_ok and not color_ok:
            reason = (
                f"⏳ Aguardando tela/botão aparecer "
                f"(Contorno/Letras: {letters_score:.0f}% < {step.min_confidence:.0f}% | "
                f"Cor {cur_pixel_hex} != {step.pixel_hex})"
            )
        elif not shape_ok:
            reason = (
                f"⏳ Contorno/Letras do botão não encontrados "
                f"(Atual: {visual_score:.0f}%, mínimo: {step.min_confidence:.0f}%)"
            )
        else:
            reason = (
                f"⏳ Cor do botão diferente ({cur_pixel_hex} != {step.pixel_hex}, dif={best_color_diff:.0f}) "
                f"e Contorno/Letras em {letters_score:.0f}%"
            )

        return VerificationResult(
            matched=matched,
            target_x=cand_global_x,
            target_y=cand_global_y,
            template_score=visual_score,
            letters_score=letters_score,
            color_score=color_score,
            color_diff=best_color_diff,
            current_rgb=cur_pixel_rgb,
            current_hex=cur_pixel_hex,
            live_crop_b64=live_crop_b64,
            detected_text=detected_live_text,
            reason=reason,
            blocked_by_prev=bool(guard_reason),
        )

    def grab_prev_click_snapshot(self, step: StepAction, x: int, y: int) -> PrevClick:
        """Captura a área ao redor do clique (antes de clicar) para saber depois se a tela mudou."""
        snap_gray = None
        snap_left, snap_top = 0, 0
        try:
            img, snap_left, snap_top = self.grab_region(
                x - PREV_SNAP_W // 2, y - PREV_SNAP_H // 2, PREV_SNAP_W, PREV_SNAP_H
            )
            snap_gray = cv2.cvtColor(np.array(img, dtype=np.uint8), cv2.COLOR_RGB2GRAY)
        except Exception:
            snap_gray = None
        return PrevClick(step=step, x=int(x), y=int(y), snap_gray=snap_gray, snap_left=snap_left, snap_top=snap_top)

    def _prev_area_changed(self, prev: PrevClick) -> Optional[bool]:
        """True/False se a área do clique anterior mudou; None se não for possível saber."""
        if prev.snap_gray is None:
            return None
        h, w = prev.snap_gray.shape[:2]
        try:
            img, left, top = self.grab_region(prev.snap_left, prev.snap_top, w, h)
        except Exception:
            return None
        if left != prev.snap_left or top != prev.snap_top or img.size != (w, h):
            return None
        cur = cv2.cvtColor(np.array(img, dtype=np.uint8), cv2.COLOR_RGB2GRAY)
        diff = cv2.absdiff(cur, prev.snap_gray)
        # Ignora mudanças pequenas (contorno de foco, brilho do botão pressionado):
        # exige pelo menos 3% da área realmente diferente.
        return float(np.mean(diff > 14)) >= 0.03

    def _check_prev_click_guard(
        self,
        step: StepAction,
        prev: PrevClick,
        screen_img: Image.Image,
        left_off: int,
        top_off: int,
        cand_rel_x: int,
        cand_rel_y: int,
    ) -> str:
        """Retorna o motivo do bloqueio ou "" se pode clicar."""
        mode = step.after_prev_click if step.after_prev_click in AFTER_PREV_CLICK_MODES else "auto"
        if mode == "off":
            return ""

        if mode == "change":
            changed = self._prev_area_changed(prev)
            if changed is False:
                return "⏳ Aguardando a tela mudar depois do clique anterior..."
            return ""

        # Modo automático: só vale quando o candidato está no mesmo lugar do clique anterior
        cand_gx = cand_rel_x + left_off
        cand_gy = cand_rel_y + top_off
        reach_x = max(step.template_w, prev.step.template_w) * 0.6
        reach_y = max(step.template_h, prev.step.template_h) * 0.6
        if abs(cand_gx - prev.x) > reach_x or abs(cand_gy - prev.y) > reach_y:
            return ""

        # Mesmo botão clicado de novo (ex.: '+' várias vezes): não há como diferenciar.
        if templates_look_identical(prev.step, step):
            return ""

        # 1) Aparência: o que está na tela se parece mais com o botão ANTERIOR ou com o deste passo?
        try:
            prev_tpl, _ = prev.step.ensure_runtime_cache()
            cur_tpl, _ = step.ensure_runtime_cache()
            pad = 14
            half_w = max(prev_tpl.shape[1], cur_tpl.shape[1]) // 2 + pad
            half_h = max(prev_tpl.shape[0], cur_tpl.shape[0]) // 2 + pad
            sw, sh = screen_img.size
            box = (
                max(0, cand_rel_x - half_w),
                max(0, cand_rel_y - half_h),
                min(sw, cand_rel_x + half_w),
                min(sh, cand_rel_y + half_h),
            )
            crop_bgr = pil_to_bgr(screen_img.crop(box))
            sim_prev = _similarity_in_crop(crop_bgr, prev_tpl)
            sim_cur = _similarity_in_crop(crop_bgr, cur_tpl)
            if sim_prev >= 0.86 and sim_prev > sim_cur + 0.02:
                return (
                    f"⏳ A tela ainda mostra o botão do passo anterior "
                    f"(parece {sim_prev * 100:.0f}% com ele e {sim_cur * 100:.0f}% com este). Aguardando mudar..."
                )
        except Exception:
            pass
        # (Sem OCR aqui: leva ~1s por leitura e travaria a repetição. A comparação
        # acima já diferencia botões com letras diferentes.)
        return ""

    def verify_step_end_on_screen(self, step: StepAction) -> Tuple[bool, str]:
        """
        Verifica apenas o ponto FINAL do Clique Longo / Seleção (end_x, end_y),
        sem precisar verificar frame a frame durante o arrasto!
        """
        ex = int(step.end_x if step.end_x else step.x)
        ey = int(step.end_y if step.end_y else step.y)
        end_cache = step.ensure_end_runtime_cache()
        if end_cache is None:
            return True, f"Fim ({ex}, {ey}) confirmado"

        end_bgr, end_edges = end_cache
        tw, th = step.template_w, step.template_h
        try:
            margin = max(24, int(step.search_margin))
            req_left = ex - tw // 2 - margin
            req_top = ey - th // 2 - margin
            screen_img, left_off, top_off = self.grab_region(req_left, req_top, tw + 2 * margin, th + 2 * margin)
            search_bgr = pil_to_bgr(screen_img)
            if search_bgr.shape[0] < th or search_bgr.shape[1] < tw:
                return True, f"Fim ({ex}, {ey}) confirmado"

            res_ccoeff = np.nan_to_num(
                cv2.matchTemplate(search_bgr, end_bgr, cv2.TM_CCOEFF_NORMED),
                nan=0.0, posinf=0.0, neginf=0.0,
            )
            _, max_val, _, _ = cv2.minMaxLoc(res_ccoeff)
            score = round(float(max(0.0, max_val)) * 100.0, 1)

            rel_x = max(0, min(screen_img.width - 1, ex - left_off))
            rel_y = max(0, min(screen_img.height - 1, ey - top_off))
            cur_rgb = screen_img.getpixel((rel_x, rel_y))
            c_diff = color_distance(step.end_pixel_rgb, cur_rgb)

            # Em seleção de pastas do Windows, o retângulo azul translúcido pode alterar levemente o brilho;
            # por isso usamos limiar flexível para confirmar o final sem travar a seleção.
            min_end_conf = max(35.0, step.min_confidence - 20.0)
            ok = (score >= min_end_conf) or (c_diff <= step.color_tolerance + 30.0)
            return ok, f"Fim ({ex}, {ey}) [{score:.0f}% | Cor {rgb_to_hex(cur_rgb)}]"
        except Exception:
            return True, f"Fim ({ex}, {ey}) confirmado"

