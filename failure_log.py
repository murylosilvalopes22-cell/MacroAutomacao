"""
Fotos de falhas
===============
Quando um passo é pulado, a repetição para porque um botão não apareceu, ou um passo
fica esperando tempo demais, o MacroAutomacao tira uma foto da tela inteira e marca
onde o botão era esperado. As fotos ficam em %LOCALAPPDATA%\\MacroAutomacao\\fotos_falhas
(as 50 mais recentes).
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image, ImageDraw, ImageFont

from app_paths import log

MAX_ENTRIES = 50
THUMB_W = 360

KIND_LABELS = {
    "skipped": "Passo pulado",
    "stopped": "Repetição parada",
    "slow": "Esperando há muito tempo",
}


_SYMBOLS_RE = re.compile("[⌀-⏿☀-➿\U0001f300-\U0001faff️]")


def clean_text(text: str) -> str:
    """Tira emojis (a fonte da foto não tem esses desenhos) e espaços repetidos."""
    return " ".join(_SYMBOLS_RE.sub("", str(text or "")).split())


def _font(size: int) -> ImageFont.ImageFont:
    for name in ("segoeuib.ttf", "segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return ImageFont.load_default()


class FailureLog:
    def __init__(self, base_dir: Path) -> None:
        self.dir = base_dir / "fotos_falhas"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.dir / "historico.json"
        self._lock = threading.Lock()
        self.entries: List[Dict[str, Any]] = self._load()

    # ---------- índice ----------
    def _load(self) -> List[Dict[str, Any]]:
        try:
            if self.index_file.exists():
                data = json.loads(self.index_file.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return [e for e in data if (self.dir / str(e.get("file", ""))).exists()]
        except Exception as exc:
            log.warning("Histórico de falhas ilegível: %s", exc)
        return []

    def _save(self) -> None:
        tmp = self.index_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.entries, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.index_file)

    def _remove_files(self, entry: Dict[str, Any]) -> None:
        for key in ("file", "thumb"):
            try:
                p = self.dir / str(entry.get(key, ""))
                if p.is_file():
                    p.unlink()
            except Exception:
                pass

    # ---------- foto ----------
    def add(
        self,
        screen_img: Image.Image,
        left_off: int,
        top_off: int,
        step: Any,
        step_index: int,
        kind: str,
        reason: str,
        expected_img: Optional[Image.Image] = None,
    ) -> Dict[str, Any]:
        reason = clean_text(reason)
        ts = time.time()
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(ts)) + f"_{int((ts % 1) * 1000):03d}"
        fid = f"{stamp}_p{step_index + 1}"
        img = screen_img.convert("RGB").copy()
        self._annotate(img, left_off, top_off, step, step_index, kind, reason, ts, expected_img)

        file_name = f"{fid}.jpg"
        thumb_name = f"{fid}_mini.jpg"
        img.save(self.dir / file_name, "JPEG", quality=82, optimize=True)
        thumb = img.copy()
        thumb.thumbnail((THUMB_W, THUMB_W * 2))
        thumb.save(self.dir / thumb_name, "JPEG", quality=72)

        entry = {
            "id": fid,
            "file": file_name,
            "thumb": thumb_name,
            "time": ts,
            "step_index": int(step_index),
            "step_name": str(getattr(step, "name", "")),
            "kind": kind,
            "kind_label": KIND_LABELS.get(kind, kind),
            "reason": reason,
        }
        with self._lock:
            self.entries.insert(0, entry)
            while len(self.entries) > MAX_ENTRIES:
                self._remove_files(self.entries.pop())
            try:
                self._save()
            except Exception as exc:
                log.warning("Falha ao salvar histórico de fotos: %s", exc)
        return entry

    def _annotate(
        self,
        img: Image.Image,
        left_off: int,
        top_off: int,
        step: Any,
        step_index: int,
        kind: str,
        reason: str,
        ts: float,
        expected_img: Optional[Image.Image],
    ) -> None:
        d = ImageDraw.Draw(img)
        W, H = img.size
        red = (239, 68, 68)

        # Onde o botão era esperado
        tw = int(getattr(step, "template_w", 96) or 96)
        th = int(getattr(step, "template_h", 56) or 56)
        x1 = int(step.x - getattr(step, "click_offset_x", tw // 2) - left_off)
        y1 = int(step.y - getattr(step, "click_offset_y", th // 2) - top_off)
        cx, cy = int(step.x - left_off), int(step.y - top_off)
        for k in range(3):
            d.rectangle([x1 - 4 - k, y1 - 4 - k, x1 + tw + 3 + k, y1 + th + 3 + k], outline=red)
        d.rectangle([x1 - 8, y1 - 8, x1 + tw + 7, y1 + th + 7], outline=(255, 255, 255))
        d.line([cx - 14, cy, cx + 14, cy], fill=red, width=2)
        d.line([cx, cy - 14, cx, cy + 14], fill=red, width=2)
        tag_font = _font(15)
        tag = f"Passo {step_index + 1}: esperado aqui"
        tb = d.textbbox((0, 0), tag, font=tag_font)
        tag_w, tag_h = tb[2] - tb[0] + 12, tb[3] - tb[1] + 8
        tx = max(0, min(W - tag_w, x1 - 8))
        ty = y1 - 12 - tag_h if y1 - 12 - tag_h >= 0 else y1 + th + 12
        d.rectangle([tx, ty, tx + tag_w, ty + tag_h], fill=red)
        d.text((tx + 6, ty + 3 - tb[1]), tag, fill=(255, 255, 255), font=tag_font)

        # Painel com o resumo (canto superior esquerdo do monitor principal)
        title_font, body_font = _font(17), _font(14)
        lines = [
            (f"{KIND_LABELS.get(kind, kind)} — Passo {step_index + 1}", title_font, (255, 255, 255)),
            (clean_text(getattr(step, "name", ""))[:70], body_font, (226, 232, 240)),
            (reason[:110], body_font, (252, 165, 165)),
            (time.strftime("%d/%m/%Y %H:%M:%S", time.localtime(ts)), body_font, (148, 163, 184)),
        ]
        px, py = -left_off + 12, -top_off + 12
        px, py = max(0, min(W - 200, px)), max(0, min(H - 120, py))
        text_w = max(d.textbbox((0, 0), t, font=f)[2] for t, f, _ in lines)
        exp = None
        if expected_img is not None:
            try:
                exp = expected_img.convert("RGB").resize(
                    (expected_img.width * 2, expected_img.height * 2), Image.Resampling.NEAREST
                )
            except Exception:
                exp = None
        panel_w = 24 + text_w + ((exp.width + 22) if exp is not None else 0)
        panel_h = max(22 + 26 * len(lines), (exp.height + 40) if exp is not None else 0)
        overlay = Image.new("RGBA", (panel_w, panel_h), (15, 23, 42, 225))
        img.paste(overlay, (px, py), overlay)
        yy = py + 10
        for text, font, color in lines:
            d.text((px + 12, yy), text, fill=color, font=font)
            yy += 26
        if exp is not None:
            ex = px + 24 + text_w
            d.text((ex, py + 8), "Botão esperado", fill=(203, 213, 225), font=_font(12))
            img.paste(exp, (ex, py + 28))
            d.rectangle([ex - 1, py + 27, ex + exp.width, py + 28 + exp.height], outline=red)

    # ---------- consulta ----------
    def with_thumb(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        e = dict(entry)
        try:
            e["thumb_b64"] = base64.b64encode((self.dir / e["thumb"]).read_bytes()).decode("ascii")
        except Exception:
            e["thumb_b64"] = ""
        return e

    def list_entries(self) -> List[Dict[str, Any]]:
        with self._lock:
            items = [dict(e) for e in self.entries]
        return [self.with_thumb(e) for e in items]

    def get_image_b64(self, fid: str) -> str:
        with self._lock:
            entry = next((e for e in self.entries if e.get("id") == fid), None)
        if not entry:
            return ""
        try:
            return base64.b64encode((self.dir / entry["file"]).read_bytes()).decode("ascii")
        except Exception:
            return ""

    def clear(self) -> None:
        with self._lock:
            for e in self.entries:
                self._remove_files(e)
            self.entries = []
            try:
                self._save()
            except Exception:
                pass

    def count(self) -> int:
        with self._lock:
            return len(self.entries)

    def times(self) -> List[float]:
        with self._lock:
            return [float(e.get("time", 0)) for e in self.entries]
