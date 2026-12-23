"""
Passos de teclado do MacroAutomacao
===================================
- Digita textos (qualquer letra/acento, independente do layout do teclado) e aperta
  teclas/atalhos (Enter, Tab, Ctrl+S, Alt+Tab...) usando o SendInput nativo do Windows.
- Converte atalhos escritos à mão ("ctrl + s") para o formato padrão ("CTRL+S") e para
  exibição ("Ctrl+S").
- Ajuda a gravação: junta acentos de teclas "mortas" (´ + a = á) e dá nome às teclas.

Teclas enviadas por este módulo chegam ao gancho de teclado marcadas como "injetadas";
o programa as ignora para não confundi-las com os atalhos de Gravar/Repetir/Parar.
"""

from __future__ import annotations

import ctypes
import time
import unicodedata
from ctypes import wintypes
from typing import Callable, List, Optional, Tuple

# ==================== ESTRUTURAS DO SendInput ====================
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

# Biblioteca própria: definir argtypes aqui não afeta o restante do programa
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_SendInput = _user32.SendInput
_SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
_SendInput.restype = wintypes.UINT
_MapVirtualKeyW = _user32.MapVirtualKeyW
_MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
_MapVirtualKeyW.restype = wintypes.UINT
_VkKeyScanW = _user32.VkKeyScanW
_VkKeyScanW.argtypes = (wintypes.WCHAR,)
_VkKeyScanW.restype = ctypes.c_short

# ==================== NOMES DAS TECLAS ====================
MODIFIER_VK = {"CTRL": 0x11, "ALT": 0x12, "SHIFT": 0x10, "WIN": 0x5B}
MOD_ORDER = ("CTRL", "ALT", "SHIFT", "WIN")

NAMED_KEYS = {
    "ENTER": 0x0D, "TAB": 0x09, "ESC": 0x1B, "SPACE": 0x20, "BACKSPACE": 0x08,
    "DELETE": 0x2E, "INSERT": 0x2D, "HOME": 0x24, "END": 0x23,
    "PAGE_UP": 0x21, "PAGE_DOWN": 0x22,
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
    "CAPS_LOCK": 0x14, "NUM_LOCK": 0x90, "SCROLL_LOCK": 0x91, "PAUSE": 0x13,
    "PRINT_SCREEN": 0x2C, "MENU": 0x5D,
    "MULTIPLY": 0x6A, "ADD": 0x6B, "SUBTRACT": 0x6D, "DECIMAL": 0x6E, "DIVIDE": 0x6F,
    "VOLUME_MUTE": 0xAD, "VOLUME_DOWN": 0xAE, "VOLUME_UP": 0xAF,
    "MEDIA_NEXT": 0xB0, "MEDIA_PREVIOUS": 0xB1, "MEDIA_STOP": 0xB2, "MEDIA_PLAY_PAUSE": 0xB3,
}
for _i in range(1, 25):
    NAMED_KEYS[f"F{_i}"] = 0x6F + _i
for _i in range(10):
    NAMED_KEYS[f"NUMPAD{_i}"] = 0x60 + _i

VK_TO_NAME = {vk: name for name, vk in NAMED_KEYS.items()}

ALIASES = {
    "ESCAPE": "ESC", "RETURN": "ENTER", "DEL": "DELETE", "INS": "INSERT",
    "PGUP": "PAGE_UP", "PAGEUP": "PAGE_UP", "PGDN": "PAGE_DOWN", "PAGEDOWN": "PAGE_DOWN",
    "ESPACO": "SPACE", "BARRA_DE_ESPACO": "SPACE", "BACK": "BACKSPACE", "APAGAR": "BACKSPACE",
    "CIMA": "UP", "BAIXO": "DOWN", "ESQUERDA": "LEFT", "DIREITA": "RIGHT",
    "SETA_CIMA": "UP", "SETA_BAIXO": "DOWN", "SETA_ESQUERDA": "LEFT", "SETA_DIREITA": "RIGHT",
    "ARROWUP": "UP", "ARROWDOWN": "DOWN", "ARROWLEFT": "LEFT", "ARROWRIGHT": "RIGHT",
    "PRTSC": "PRINT_SCREEN", "PRINTSCREEN": "PRINT_SCREEN", "APPS": "MENU",
    "CONTROL": "CTRL", "CONTROLE": "CTRL", "CTL": "CTRL", "WINDOWS": "WIN", "CMD": "WIN",
    "SUPER": "WIN", "META": "WIN", "CAPSLOCK": "CAPS_LOCK", "NUMLOCK": "NUM_LOCK",
    "PLUS": "+", "MAIS": "+", "INICIO": "HOME", "FIM": "END",
    "SETACIMA": "UP", "SETABAIXO": "DOWN", "SETAESQUERDA": "LEFT", "SETADIREITA": "RIGHT",
    "BARRADEESPACO": "SPACE", "SCROLLLOCK": "SCROLL_LOCK", "PAUSA": "PAUSE",
}

DISPLAY = {
    "CTRL": "Ctrl", "ALT": "Alt", "SHIFT": "Shift", "WIN": "Win",
    "ENTER": "Enter", "TAB": "Tab", "ESC": "Esc", "SPACE": "Espaço", "BACKSPACE": "Backspace",
    "DELETE": "Delete", "INSERT": "Insert", "HOME": "Home", "END": "End",
    "PAGE_UP": "Page Up", "PAGE_DOWN": "Page Down",
    "UP": "↑", "DOWN": "↓", "LEFT": "←", "RIGHT": "→",
    "CAPS_LOCK": "Caps Lock", "NUM_LOCK": "Num Lock", "SCROLL_LOCK": "Scroll Lock", "PAUSE": "Pause",
    "PRINT_SCREEN": "Print Screen", "MENU": "Menu",
    "MULTIPLY": "Num Vezes", "ADD": "Num Mais", "SUBTRACT": "Num Menos", "DECIMAL": "Num Vírgula",
    "DIVIDE": "Num Barra",
    "VOLUME_MUTE": "Mudo", "VOLUME_DOWN": "Baixar volume", "VOLUME_UP": "Aumentar volume",
    "MEDIA_NEXT": "Próxima faixa", "MEDIA_PREVIOUS": "Faixa anterior",
    "MEDIA_STOP": "Parar mídia", "MEDIA_PLAY_PAUSE": "Play/Pause",
}


def _fold(text: str) -> str:
    """Maiúsculas sem acentos e sem espaços ("Página Abaixo" -> "PAGINAABAIXO")."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper().replace(" ", "")


# O texto mostrado na tela ("Page Down", "Num 5", "Espaço"...) também é aceito de volta
DISPLAY_ALIASES = {_fold(v): k for k, v in DISPLAY.items() if _fold(v)}
DISPLAY_ALIASES.update({f"NUM{i}": f"NUMPAD{i}" for i in range(10)})
SYMBOL_ALIASES = {"↑": "UP", "↓": "DOWN", "←": "LEFT", "→": "RIGHT"}

# Teclas que o Windows marca como "estendidas" (setas, Insert/Delete, Home/End...)
EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E,
    0x5B, 0x5C, 0x5D, 0x6F, 0x90, 0xA3, 0xA5,
    0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3,
}

MODIFIER_KEY_VKS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}


class ComboError(ValueError):
    """Atalho escrito de forma que o programa não entende."""


def _canon_token(token: str) -> str:
    t = token.strip()
    if not t:
        raise ComboError("Atalho vazio")
    if t in SYMBOL_ALIASES:
        return SYMBOL_ALIASES[t]
    if len(t) == 1:
        return t.upper()
    up = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().upper().replace(" ", "_")
    up = ALIASES.get(up, up)
    up = DISPLAY_ALIASES.get(up.replace("_", ""), up) if up not in NAMED_KEYS and up not in MODIFIER_VK else up
    if up in MODIFIER_VK or up in NAMED_KEYS:
        return up
    if len(up) == 1:
        return up
    if up.startswith("VK_"):
        try:
            int(up[3:], 16)
            return up
        except ValueError:
            pass
    raise ComboError(f"Tecla desconhecida: {token.strip()}")


def normalize_combo(text: str) -> str:
    """'ctrl + s' -> 'CTRL+S';  'Shift+Tab' -> 'SHIFT+TAB';  'ctrl++' -> 'CTRL++'."""
    compact = "".join(str(text or "").split())
    if not compact:
        raise ComboError("Atalho vazio")
    # A própria tecla "+" (ex.: "+" ou "Ctrl++")
    plus_main = compact == "+" or compact.endswith("++")
    body = "" if compact == "+" else (compact[:-2] if compact.endswith("++") else compact)
    tokens: List[str] = [_canon_token(p) for p in body.split("+") if p]
    if plus_main:
        tokens.append("+")
    if not tokens:
        raise ComboError("Atalho vazio")

    mods = [m for m in MOD_ORDER if m in tokens]
    mains = [t for t in tokens if t not in MODIFIER_VK]
    if len(mains) > 1:
        raise ComboError("Use só uma tecla principal por atalho (ex.: Ctrl+S)")
    if not mains:
        # Só modificadores (ex.: "WIN" sozinho abre o Iniciar): a última vira a tecla principal
        main = mods.pop()
        return "+".join(mods + [main])
    return "+".join(mods + [mains[0]])


def display_combo(combo: str) -> str:
    """'CTRL+SHIFT+S' -> 'Ctrl+Shift+S'."""
    if not combo:
        return ""
    if combo == "+":
        return "+"
    parts = combo.split("+")
    if combo.endswith("++"):
        parts = combo[:-2].split("+") + ["+"]
    out = []
    for p in parts:
        if not p:
            continue
        if p in DISPLAY:
            out.append(DISPLAY[p])
        elif p.startswith("NUMPAD"):
            out.append(f"Num {p[6:]}")
        else:
            out.append(p)
    return "+".join(out)


def _split_combo(combo: str) -> Tuple[List[str], str]:
    if combo == "+":
        return [], "+"
    if combo.endswith("++"):
        mods = [p for p in combo[:-2].split("+") if p]
        return mods, "+"
    parts = combo.split("+")
    return parts[:-1], parts[-1]


def _main_key_vk(name: str) -> Tuple[int, List[str]]:
    """Retorna (vk, modificadores_extras) para a tecla principal."""
    if name in NAMED_KEYS:
        return NAMED_KEYS[name], []
    if name in MODIFIER_VK:
        return MODIFIER_VK[name], []
    if name.startswith("VK_"):
        return int(name[3:], 16), []
    if len(name) == 1:
        ch = name
        if "A" <= ch <= "Z" or "0" <= ch <= "9":
            return ord(ch), []
        res = int(_VkKeyScanW(ch.lower() if ch.isalpha() else ch))
        if res == -1:
            res = int(_VkKeyScanW(ch))
        if res == -1:
            raise ComboError(f"Esta tecla não existe no teclado atual: {ch}")
        vk = res & 0xFF
        shift_state = (res >> 8) & 0xFF
        extra = []
        if shift_state & 1:
            extra.append("SHIFT")
        if shift_state & 2:
            extra.append("CTRL")
        if shift_state & 4:
            extra.append("ALT")
        return vk, extra
    raise ComboError(f"Tecla desconhecida: {name}")


def _key_input(vk: int, up: bool) -> INPUT:
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    scan = int(_MapVirtualKeyW(vk, 0)) & 0xFFFF
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def _unicode_input(code_unit: int, up: bool) -> INPUT:
    flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def _send(inputs: List[INPUT]) -> bool:
    if not inputs:
        return True
    arr = (INPUT * len(inputs))(*inputs)
    sent = int(_SendInput(len(inputs), arr, ctypes.sizeof(INPUT)))
    return sent == len(inputs)


BLOCKED_MSG = (
    "O Windows bloqueou as teclas. Se o programa de destino estiver aberto como "
    "administrador, abra o MacroAutomacao como administrador também."
)


def send_combo(
    combo: str,
    repeat: int = 1,
    gap: float = 0.06,
    should_stop: Optional[Callable[[], bool]] = None,
) -> Tuple[bool, str]:
    """Aperta um atalho (ex.: 'CTRL+S') `repeat` vezes."""
    canon = normalize_combo(combo)
    mods, main = _split_combo(canon)
    main_vk, extra = _main_key_vk(main)
    all_mods = [m for m in MOD_ORDER if m in mods or m in extra]
    mod_vks = [MODIFIER_VK[m] for m in all_mods if MODIFIER_VK[m] != main_vk]

    for i in range(max(1, int(repeat))):
        if should_stop and should_stop():
            return False, "Interrompido"
        seq = [_key_input(v, False) for v in mod_vks]
        seq.append(_key_input(main_vk, False))
        seq.append(_key_input(main_vk, True))
        seq.extend(_key_input(v, True) for v in reversed(mod_vks))
        if not _send(seq):
            return False, BLOCKED_MSG
        if i < repeat - 1:
            time.sleep(max(0.0, gap))
    return True, f"Apertado {display_combo(canon)}" + (f" ×{repeat}" if repeat > 1 else "")


def send_text(
    text: str,
    char_delay: float = 0.008,
    should_stop: Optional[Callable[[], bool]] = None,
) -> Tuple[bool, str]:
    """Digita o texto letra por letra (Unicode: funciona com acentos em qualquer layout)."""
    s = str(text or "")
    i = 0
    n = len(s)
    while i < n:
        if should_stop and should_stop():
            return False, "Interrompido"
        ch = s[i]
        if ch == "\r":
            if i + 1 < n and s[i + 1] == "\n":
                i += 1
            ch = "\n"
        if ch == "\n":
            ok = _send([_key_input(0x0D, False), _key_input(0x0D, True)])
        elif ch == "\t":
            ok = _send([_key_input(0x09, False), _key_input(0x09, True)])
        else:
            units = ch.encode("utf-16-le")
            seq: List[INPUT] = []
            for j in range(0, len(units), 2):
                cu = units[j] | (units[j + 1] << 8)
                seq.append(_unicode_input(cu, False))
                seq.append(_unicode_input(cu, True))
            ok = _send(seq)
        if not ok:
            return False, BLOCKED_MSG
        i += 1
        if char_delay > 0:
            time.sleep(char_delay)
    return True, f'Digitado "{short_text(s)}"'


def short_text(text: str, limit: int = 28) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[: limit - 1] + "…"


def key_step_title(mode: str, text: str, combo: str, repeat: int = 1) -> str:
    """Nome automático de um passo de teclado."""
    if mode == "text":
        return f'Digitar "{short_text(text)}"' if text else "Digitar texto"
    disp = display_combo(combo) if combo else "tecla"
    return f"Apertar {disp}" + (f" ×{repeat}" if repeat and repeat > 1 else "")


# ==================== AJUDA PARA A GRAVAÇÃO ====================
DEAD_TO_COMBINING = {
    "´": "́", "'": "́", "`": "̀", "^": "̂", "ˆ": "̂",
    "~": "̃", "˜": "̃", "¨": "̈", '"': "̈", "¸": "̧",
}


def compose_dead_key(dead: str, ch: str) -> str:
    """Junta o acento de uma tecla 'morta' com a letra seguinte (´ + a = á)."""
    if ch == " ":
        return dead
    if dead in ("´", "'") and ch in ("c", "C"):
        return "ç" if ch == "c" else "Ç"
    comb = DEAD_TO_COMBINING.get(dead)
    # O Windows só junta o acento com vogais (e ñ); com outras letras sai "´k"
    if comb and ch in "aeiouyAEIOUYnN":
        composed = unicodedata.normalize("NFC", ch + comb)
        if len(composed) == 1:
            return composed
    return dead + ch


def combo_main_name(vk: int, char: Optional[str]) -> Optional[str]:
    """Nome da tecla principal de um atalho gravado (a partir do código da tecla)."""
    if vk in MODIFIER_KEY_VKS:
        return None
    if vk in VK_TO_NAME:
        return VK_TO_NAME[vk]
    if 0x41 <= vk <= 0x5A or 0x30 <= vk <= 0x39:
        return chr(vk)
    if char and len(char) == 1 and char.isprintable() and char != "+":
        return char.upper()
    return f"VK_{vk:02X}"


NUMPAD_CHARS = {0x6A: "*", 0x6B: "+", 0x6D: "-", 0x6F: "/"}
