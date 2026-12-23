"""
MacroAutomacao (SmartMacro Vision) — Gravador e Repetidor Ultra-Rápido
====================================================================
Interface Desktop Moderna: HTML5 + CSS3 + JS (Motor Nativo WebView2)
Arquitetura Resiliente: Zero Lag na Gravação + Fila Assíncrona de Atalhos + Auto-Updater Verificado
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import hashlib
import json
import math
import os
import queue
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

# Configura identificador do aplicativo no Windows para agrupar na barra de tarefas com ícone HD
try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MacroAutomacao.App.HD.3")
except Exception:
    pass

from PIL import Image, ImageDraw
from pynput import keyboard, mouse

from app_paths import (
    APP_NAME,
    get_app_dir,
    get_data_dir,
    get_resource_path,
    log,
    setup_logging,
)
from auto_updater import (
    CURRENT_VERSION,
    GITHUB_REPO_URL,
    UpdateCheckResult,
    check_and_consume_post_update_notice,
    check_for_updates,
    download_and_install_update,
    get_local_version,
)
from vision_engine import (
    AFTER_PREV_CLICK_MODES,
    PrevClick,
    RawRecordedClick,
    ScreenVisionEngine,
    StepAction,
    VerificationResult,
    b64_to_pil,
    extract_letters_edge_pil,
    pil_to_b64,
    read_button_letters_ocr,
)
from license_core import (
    activate_and_save_license,
    get_hwid,
    load_and_verify_saved_license,
)
from keyboard_input import (
    MODIFIER_KEY_VKS,
    NUMPAD_CHARS,
    ComboError,
    combo_main_name,
    compose_dead_key,
    display_combo,
    key_step_title,
    normalize_combo,
    send_combo,
    send_text,
    short_text,
)
from failure_log import FailureLog
from creator import Creator
from record_bar import RecordBar
from run_scheduler import RunScheduler
from screen_marker import ScreenMarker
from single_instance import SingleInstance

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002


@dataclass
class RecordedKeys:
    """Teclas gravadas (texto digitado ou um atalho), na ordem em que aconteceram."""
    step_id: int
    mode: str  # "text" ou "combo"
    delay_before: float
    text: str = ""
    combo: str = ""
    repeat: int = 1


RecordedItem = Union[RawRecordedClick, RecordedKeys]

UNDO_LIMIT = 30
# Revisão das preferências salvas (1 = v0.32: "minimizar ao gravar" passa a vir ligado)
PREFS_REV = 1
OWN_WINDOW_CLICK_MSG = "Clique no MacroAutomacao não é gravado"
# Fotos de falha: no máximo esta quantidade por passo a cada repetição (evita encher a pasta)
MAX_SKIP_PHOTOS_PER_STEP = 2
SLOW_PHOTO_AFTER_S = 30.0

# Constantes Win32 para movimento e clique nativos sem atrasos
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040


def win32_set_cursor(x: int, y: int) -> None:
    """Move o cursor instantaneamente e dispara MOUSEEVENTF_MOVE para ativar efeito Hover (:hover)."""
    ctypes.windll.user32.SetCursorPos(int(x), int(y))
    ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, 0, 0, 0, 0)


def _win32_syscommand(hwnd: int, command: int) -> None:
    # Mesmo comando dos botões da janela. Com ShowWindow chamado de outra thread, o WebView2
    # às vezes volta em branco e fica assim (medido: 5 de 8 vezes; com este comando, 0 de 8).
    result = ctypes.c_size_t()
    ctypes.windll.user32.SendMessageTimeoutW(
        hwnd, 0x0112, command, 0, 0x0002, 2000, ctypes.byref(result)  # WM_SYSCOMMAND, SMTO_ABORTIFHUNG
    )


def win32_minimize(hwnd: int) -> None:
    _win32_syscommand(hwnd, 0xF020)  # SC_MINIMIZE


def win32_restore(hwnd: int) -> None:
    _win32_syscommand(hwnd, 0xF120)  # SC_RESTORE


def win32_cursor_pos() -> Tuple[int, int]:
    pt = ctypes.wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def win32_nudge_hover(x: int, y: int) -> None:
    """Micro-movimento de 1px sobre o botão para forçar a janela alvo a atualizar o estado Hover."""
    ctypes.windll.user32.SetCursorPos(int(x) - 1, int(y))
    ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, -1, 0, 0, 0)
    time.sleep(0.012)
    ctypes.windll.user32.SetCursorPos(int(x), int(y))
    ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, 1, 0, 0, 0)


def win32_mouse_down(x: int, y: int, button: str = "left") -> None:
    """Pressiona e segura o botão do mouse via Win32 (início de Clique Longo / Seleção de Pastas)."""
    win32_set_cursor(x, y)
    time.sleep(0.015)
    if button == "right":
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
    elif button == "middle":
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MIDDLEDOWN, 0, 0, 0, 0)
    else:
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)


def win32_mouse_up(x: int, y: int, button: str = "left") -> None:
    """Solta o botão do mouse via Win32 (final de Clique Longo / Seleção de Pastas)."""
    win32_set_cursor(x, y)
    time.sleep(0.012)
    if button == "right":
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
    elif button == "middle":
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MIDDLEUP, 0, 0, 0, 0)
    else:
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def win32_click(x: int, y: int, button: str = "left") -> None:
    """Executa clique nativo via Win32 ultra-rápido."""
    win32_set_cursor(x, y)
    time.sleep(0.015)
    if button == "right":
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
        time.sleep(0.015)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
    elif button == "middle":
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MIDDLEDOWN, 0, 0, 0, 0)
        time.sleep(0.015)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MIDDLEUP, 0, 0, 0, 0)
    elif button == "double":
        for _ in range(2):
            ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            time.sleep(0.012)
            ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            time.sleep(0.04)
    else:
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.015)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


CLICK_LABELS = {
    "left": "Clique Esquerdo",
    "right": "Clique Direito",
    "double": "Duplo Clique",
    "middle": "Clique do Meio",
}

VK_MAP: Dict[str, int] = {
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "SPACE": 0x20,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "TAB": 0x09,
    "PAUSE": 0x13,
    "BACKSPACE": 0x08,
    "CAPS_LOCK": 0x14,
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F5": 0x74,
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "PAGE_UP": 0x21,
    "PAGE_DOWN": 0x22,
}


def win32_key_name_to_vk(key_name: str) -> int:
    """Converte nome da tecla (ex: 'F12', 'ESC', 'A') em Virtual Key Code do Windows."""
    kn = str(key_name).upper().strip()
    if kn in VK_MAP:
        return VK_MAP[kn]
    if len(kn) == 1:
        res = ctypes.windll.user32.VkKeyScanW(ord(kn))
        if res != -1:
            return res & 0xFF
    return 0


def win32_is_key_down(vk: int) -> bool:
    """Verifica diretamente no hardware Win32 se a tecla física está pressionada (ignora foco e tela cheia F11)."""
    if vk <= 0:
        return False
    return bool(ctypes.windll.user32.GetAsyncKeyState(int(vk)) & 0x8000)

SPEED_MODES = {
    "turbo": "⚡ Turbo (Super Rápido)",
    "4x": "🚀 4x Mais Rápido",
    "2x": "⏩ 2x Rápido",
    "1x": "⏱️ 1x Tempo Original Gravado",
}

SEARCH_MODE_LABELS = {
    "region": "Região Próxima (±90px — Rápido)",
    "exact": "Posição Exata do Mouse",
    "fullscreen": "Tela Inteira (Mais Lento)",
}

WAIT_MODE_LABELS = {
    "wait_until_appear": "Aguardar até a tela/botão aparecer (Nunca clicar antes)",
    "skip_after_timeout": "Pular passo se não aparecer no tempo limite",
    "stop_after_timeout": "Parar repetição se não aparecer no tempo limite",
}

THEMES: Dict[str, Dict[str, str]] = {
    "dark_modern": {
        "label": "Linear Escuro (Padrão)",
        "is_dark": "1",
        "bg_main": "#0B0F19",
        "bg_panel": "#111827",
        "bg_input": "#1E293B",
        "bg_hover": "#334155",
        "border": "#26334D",
        "fg_primary": "#F8FAFC",
        "fg_secondary": "#CBD5E1",
        "fg_muted": "#94A3B8",
        "accent": "#3B82F6",
        "accent_hover": "#2563EB",
        "tab_sel_bg": "#111827",
        "card_sel_bg": "#172554",
    },
    "win11_graphite": {
        "label": "Grafite Minimalista",
        "is_dark": "1",
        "bg_main": "#111113",
        "bg_panel": "#1A1A1E",
        "bg_input": "#242429",
        "bg_hover": "#32323A",
        "border": "#2E2E36",
        "fg_primary": "#FAFAFA",
        "fg_secondary": "#D4D4D8",
        "fg_muted": "#8E8E99",
        "accent": "#6366F1",
        "accent_hover": "#4F46E5",
        "tab_sel_bg": "#1A1A1E",
        "card_sel_bg": "#232334",
    },
    "oled_black": {
        "label": "Tech Preto (Alto Contraste)",
        "is_dark": "1",
        "bg_main": "#000000",
        "bg_panel": "#0F131C",
        "bg_input": "#171D2B",
        "bg_hover": "#232C40",
        "border": "#222B3E",
        "fg_primary": "#FFFFFF",
        "fg_secondary": "#D0D7DE",
        "fg_muted": "#8B949E",
        "accent": "#0EA5E9",
        "accent_hover": "#0284C7",
        "tab_sel_bg": "#0F131C",
        "card_sel_bg": "#0C253D",
    },
    "ocean_blue": {
        "label": "Oceano Profundo",
        "is_dark": "1",
        "bg_main": "#0E1A24",
        "bg_panel": "#1A2332",
        "bg_input": "#243044",
        "bg_hover": "#30405A",
        "border": "#2E3E58",
        "fg_primary": "#F1FAEE",
        "fg_secondary": "#CBD5E1",
        "fg_muted": "#94A3B8",
        "accent": "#2D8B8B",
        "accent_hover": "#236E6E",
        "tab_sel_bg": "#1A2332",
        "card_sel_bg": "#1D3549",
    },
    "light_clean": {
        "label": "Claro Linear (Ártico)",
        "is_dark": "0",
        "bg_main": "#EEF2F7",
        "bg_panel": "#F8FAFC",
        "bg_input": "#FFFFFF",
        "bg_hover": "#CBD5E1",
        "border": "#CBD5E1",
        "fg_primary": "#0F172A",
        "fg_secondary": "#334155",
        "fg_muted": "#64748B",
        "accent": "#2563EB",
        "accent_hover": "#1D4ED8",
        "tab_sel_bg": "#F8FAFC",
        "card_sel_bg": "#DBEAFE",
    },
}


class MacroWebViewAPI:
    """Ponte assíncrona JavaScript <-> Python para a interface WebView2."""

    def __init__(self, app: "MacroWebViewApp") -> None:
        self._app = app

    def init_ui(self) -> None:
        self._app.on_frontend_ready()

    def toggle_recording(self) -> None:
        self._app.enqueue_action("toggle_recording")

    def toggle_playback(self) -> None:
        self._app.toggle_playback()

    def stop_all(self) -> None:
        self._app.stop_all()

    def select_step(self, idx: int) -> None:
        self._app.select_step(int(idx))

    def move_step(self, delta: int, idx: Optional[int] = None) -> None:
        self._app.move_selected_step(int(delta), None if idx is None else int(idx))

    def delete_step(self, idx: Optional[int] = None) -> None:
        self._app.delete_selected_step(None if idx is None else int(idx))

    def clear_steps_confirmed(self) -> None:
        self._app.clear_steps_confirmed()

    def save_step_inspector(self, payload: Dict[str, Any]) -> None:
        self._app.apply_inspector_payload(payload, silent=False)

    def test_selected_step(self, payload: Dict[str, Any], click_if_found: bool = False) -> None:
        threading.Thread(
            target=self._app.test_selected_step_now,
            args=(payload, bool(click_if_found)),
            daemon=True,
        ).start()

    def reread_ocr(self) -> None:
        self._app.reread_ocr_selected_step()

    def update_global_settings(self, payload: Dict[str, Any]) -> None:
        self._app.update_global_settings(payload)

    def set_theme(self, theme_key: str) -> None:
        self._app.set_theme(str(theme_key))

    def set_hotkey(self, target: str, key_name: str) -> None:
        self._app.apply_hotkey(str(target), str(key_name))

    def start_hotkey_capture(self, target: str) -> None:
        self._app.start_hotkey_capture(str(target))

    def reset_hotkeys(self) -> None:
        self._app.reset_default_hotkeys()

    def save_recording(self) -> None:
        threading.Thread(target=self._app.save_recording_dialog, daemon=True).start()

    def load_recording(self) -> None:
        threading.Thread(target=self._app.load_recording_dialog, daemon=True).start()

    def save_then_load_recording(self) -> None:
        threading.Thread(target=self._app.save_then_load_dialog, daemon=True).start()

    def has_unsaved_steps(self) -> bool:
        return self._app.has_unsaved_steps()

    def keep_only_new_steps(self) -> None:
        self._app.keep_only_new_steps()

    def check_updates_manual(self) -> None:
        self._app.trigger_update_check(silent=False)

    def start_update_download(self) -> None:
        self._app.start_update_download()

    def get_license_state(self) -> Dict[str, Any]:
        return self._app.get_license_state()

    def activate_license(self, license_key: str) -> Dict[str, Any]:
        return self._app.activate_license(str(license_key))

    def close_app(self) -> None:
        self._app.close()

    # ---------- Passos de teclado ----------
    def add_key_step(self, after_idx: Optional[int] = None) -> int:
        return self._app.add_key_step(None if after_idx is None else int(after_idx))

    def test_key_step(self, payload: Dict[str, Any]) -> None:
        threading.Thread(target=self._app.test_key_step_now, args=(payload,), daemon=True).start()

    def set_ui_key_capture(self, on: bool) -> None:
        self._app._ui_key_capture = bool(on)

    # ---------- Modo ensaio ----------
    def start_rehearsal(self) -> None:
        self._app.start_rehearsal()

    # ---------- Agendamento ----------
    def set_schedule(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self._app.set_schedule(payload)

    def cancel_schedule(self) -> None:
        self._app.cancel_schedule()

    # ---------- Desfazer ----------
    def undo(self) -> None:
        self._app.undo_last()

    # ---------- Fotos de falhas ----------
    def get_failures(self) -> List[Dict[str, Any]]:
        return self._app.failures.list_entries()

    def get_failure_image(self, fid: str) -> str:
        return self._app.failures.get_image_b64(str(fid))

    def open_failures_folder(self) -> None:
        self._app.open_failures_folder()

    def clear_failures(self) -> None:
        self._app.clear_failures()

    # ---------- Criador (macros desenhados) ----------
    def cr(self, name: str, args: Optional[List[Any]] = None) -> Dict[str, Any]:
        return self._app.creator.call(str(name), list(args or []))


class MacroWebViewApp:
    """
    Controlador principal do MacroAutomacao com interface moderna em HTML5 + CSS3 + JS (WebView2).
    """

    def __init__(self) -> None:
        self.app_version = get_local_version()
        self.window_title = f"MacroAutomacao v{self.app_version}"
        self.window: Any = None
        self._hwnd: int = 0

        # Atalhos padrão
        self.hotkey_record = "F8"
        self.hotkey_play = "F9"
        self.hotkey_stop = "ESC"
        self.current_theme_key = "dark_modern"
        self._capturing_hotkey_target: Optional[str] = None

        # Configurações globais persistentes
        self.speed_mode: str = "turbo"
        self.default_long_click_mode: str = "start_and_end"
        self.infinite_loop: bool = True
        self.repeat_count: int = 10
        self.loop_interval: float = 0.3
        self.template_w: int = 96
        self.template_h: int = 56
        # Esconde a janela ao gravar: se ela ficar na frente do programa da pessoa, os cliques
        # em cima dela não são gravados (de propósito) e a gravação "perde" passos.
        # Ao repetir/ensaiar também: na frente, ela cobre os botões que precisam ser encontrados.
        self.minimize_on_record: bool = True
        self.ocr_on_postprocess: bool = False
        self.record_keyboard: bool = True   # grava também o que é digitado
        self.failure_photos: bool = True    # foto da tela quando um passo falha
        self._schedule_prefs: Any = None

        self._load_user_prefs()

        self.vision = ScreenVisionEngine()
        self.steps: List[StepAction] = []
        self.selected_index: Optional[int] = None
        self._steps_lock = threading.RLock()
        self._undo_stack: List[Tuple[Any, ...]] = []
        self._saved_sig: str = ""  # conteúdo que está guardado em arquivo (ver has_unsaved_steps)
        self._last_recorded: List[StepAction] = []  # passos da última gravação

        # Modo ensaio (mostra onde clicaria, sem clicar) e moldura na tela
        self.is_rehearsal = False
        self.marker = ScreenMarker()

        # Barrinha com botão Parar enquanto a janela está escondida (gravando, repetindo, ensaiando)
        self.record_bar = RecordBar(on_stop=self._stop_from_bar)
        self.creator = Creator(self)  # segunda parte do programa: macros desenhados
        self._hidden_for_run = False  # a repetição escondeu a janela (e deve trazê-la de volta)

        # Fotos de falhas e agendamento
        self.failures = FailureLog(get_data_dir())
        self.scheduler = RunScheduler(
            on_fire=self._on_schedule_fire,
            on_change=self._on_schedule_change,
            notify=self._toast,
        )
        self.scheduler.load_prefs(self._schedule_prefs)

        # Gravação de teclado: texto sendo digitado e acento "morto" pendente (´ ~ ^ ...)
        self._rec_open_text: Optional[RecordedKeys] = None
        self._rec_pending_dead: str = ""
        self._ui_key_capture = False

        # Fila assíncrona de comandos para nunca travar o gancho de teclado do Windows
        self._action_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._action_dispatcher_thread = threading.Thread(target=self._action_dispatcher, daemon=True)
        self._action_dispatcher_thread.start()

        # Fila e buffers de gravação assíncrona (Zero Lag)
        self._click_event_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._raw_recorded_clicks: List[RecordedItem] = []
        self._current_mouse_path: List[Tuple[float, int, int]] = []
        self._current_drag_path: List[Tuple[float, int, int]] = []
        self._is_mouse_down: bool = False
        self._last_move_sample_t: float = 0.0
        self._last_move_xy: Tuple[int, int] = (0, 0)

        # Estados de execução e controle estrito de reprodução
        self.is_recording = False
        self.is_processing_recording = False
        self.is_playing = False
        self.stop_event = threading.Event()
        self._playback_lock = threading.RLock()
        self._playback_token: int = 0
        self.last_record_timestamp = 0.0
        self._last_update_res: Optional[UpdateCheckResult] = None

        # Listeners e hooks de baixo nível do Windows (gerenciamento sob demanda)
        self.mouse_listener: Optional[mouse.Listener] = None
        self._mouse_listener_lock = threading.Lock()
        self.kb_listener: Optional[keyboard.Listener] = None
        self._kb_listener_lock = threading.Lock()
        self._closing_lock = threading.Lock()
        self._is_closing: bool = False
        self._is_closing_cleaned: bool = False

        # Sistema de Licenciamento Criptográfico Offline (RSA-2048 + HWID)
        self.hwid: str = get_hwid()
        self.is_licensed: bool = False
        self.license_info: Optional[Dict[str, Any]] = None
        self._check_initial_license()

        # Carrega gravação padrão (primeiro busca em data_dir, depois na pasta do app)
        default_file = get_data_dir() / "ultima_gravacao.json"
        if not default_file.exists():
            default_file = get_app_dir() / "ultima_gravacao.json"
        if default_file.exists():
            try:
                self._load_from_path(default_file, silent=True)
            except Exception as exc:
                log.warning("Falha ao carregar gravação inicial: %s", exc)

    def enqueue_action(self, action_name: str) -> None:
        """Enfileira ação para execução imediata fora da thread do hook do teclado."""
        self._action_queue.put(action_name)

    def _action_dispatcher(self) -> None:
        """Consome comandos enfileirados, mantendo o hook de teclado leve e responsivo."""
        while True:
            action = self._action_queue.get()
            if action is None or action == "__exit__":
                break
            try:
                if isinstance(action, tuple) and action[0] == "apply_hotkey":
                    self.apply_hotkey(action[1], action[2])
                elif action == "toggle_recording":
                    self.toggle_recording()
                elif action == "toggle_playback":
                    self.toggle_playback()
                elif action == "stop_all":
                    self.stop_all()
                elif action == "creator_run":
                    self._eval_js("window.crRunHotkey && window.crRunHotkey();")
                elif action == "creator_no_rec":
                    self._toast("Para gravar, saia da aba Criador.", "warn")
                elif action == "creator_photo":
                    self.creator.photo_take()
                elif action == "creator_stop":
                    self.creator.stop()
            except Exception as exc:
                log.exception("Erro ao despachar ação '%s': %s", action, exc)

    # ==================== SISTEMA DE LICENCIAMENTO OFFLINE ====================
    def _check_initial_license(self) -> None:
        """Verifica a licença na inicialização (vitalícia liberada para todos na v0.27)."""
        ok, info, err = load_and_verify_saved_license()
        self.is_licensed = True
        self.license_info = info or {
            "app": "MacroAutomacao",
            "client": "Vitalícia",
            "type": "vitalicia",
            "hwid": self.hwid,
        }
        log.info("Licença vitalícia ativa: %s", self.license_info.get("client", "Vitalícia"))

    def get_license_state(self) -> Dict[str, Any]:
        """Retorna o estado completo da licença para a UI."""
        return {
            "isLicensed": True,
            "hwid": self.hwid,
            "client": (self.license_info or {}).get("client", "Vitalícia"),
            "type": (self.license_info or {}).get("type", "vitalicia"),
            "issuedAt": (self.license_info or {}).get("issued_at", ""),
        }

    def activate_license(self, license_key: str) -> Dict[str, Any]:
        """Processa a ativação de uma chave de licença fornecida pelo usuário."""
        ok, info, msg = activate_and_save_license(license_key.strip())
        if ok and info:
            self.is_licensed = True
            self.license_info = info
            self._push_full_state()
            self._update_status_ui(f"LICENCIADO: {info.get('client', 'Vitalícia')}", "#22C55E")
            return {"success": True, "message": msg, "client": info.get("client", "")}
        return {"success": False, "message": msg}

    def _get_prefs_file(self) -> Path:
        return get_data_dir() / "user_prefs.json"

    def _load_user_prefs(self) -> None:
        try:
            pf = self._get_prefs_file()
            if pf.exists():
                data = json.loads(pf.read_text(encoding="utf-8"))
                self.hotkey_record = str(data.get("hotkey_record", "F8")).upper().strip() or "F8"
                self.hotkey_play = str(data.get("hotkey_play", "F9")).upper().strip() or "F9"
                self.hotkey_stop = str(data.get("hotkey_stop", "ESC")).upper().strip() or "ESC"
                tk_key = str(data.get("theme", "dark_modern")).strip()
                if tk_key in THEMES:
                    self.current_theme_key = tk_key

                # Configurações globais persistidas
                self.speed_mode = str(data.get("speed_mode", "turbo"))
                self.default_long_click_mode = str(data.get("default_long_click_mode", "start_and_end"))
                self.infinite_loop = bool(data.get("infinite_loop", True))
                self.repeat_count = max(1, int(data.get("repeat_count", 10)))
                self.loop_interval = max(0.05, float(data.get("loop_interval", 0.3)))
                self.template_w = max(36, int(data.get("template_w", 96)))
                self.template_h = max(24, int(data.get("template_h", 56)))
                # Até a v0.31 "minimizar ao gravar" vinha desligado e era salvo assim para todos,
                # sem ninguém ter escolhido. Na primeira abertura da v0.32 passa a valer ligado;
                # daí em diante vale o que a pessoa escolher.
                if int(data.get("prefs_rev", 0) or 0) >= PREFS_REV:
                    self.minimize_on_record = bool(data.get("minimize_on_record", True))
                else:
                    self.minimize_on_record = True
                self.record_keyboard = bool(data.get("record_keyboard", True))
                self.failure_photos = bool(data.get("failure_photos", True))
                self._schedule_prefs = data.get("schedule")
        except Exception as exc:
            log.warning("Falha ao carregar preferências do usuário: %s", exc)

    def _save_user_prefs(self) -> None:
        # O agendamento (outra thread) também salva as preferências: um de cada vez
        lock = self.__dict__.setdefault("_prefs_lock", threading.Lock())
        with lock:
            self._write_user_prefs()

    def _write_user_prefs(self) -> None:
        try:
            pf = self._get_prefs_file()
            data = {
                "prefs_rev": PREFS_REV,
                "hotkey_record": self.hotkey_record,
                "hotkey_play": self.hotkey_play,
                "hotkey_stop": self.hotkey_stop,
                "theme": self.current_theme_key,
                "speed_mode": self.speed_mode,
                "default_long_click_mode": self.default_long_click_mode,
                "infinite_loop": self.infinite_loop,
                "repeat_count": self.repeat_count,
                "loop_interval": self.loop_interval,
                "template_w": self.template_w,
                "template_h": self.template_h,
                "minimize_on_record": self.minimize_on_record,
                "record_keyboard": self.record_keyboard,
                "failure_photos": self.failure_photos,
                "schedule": self.scheduler.to_prefs() if hasattr(self, "scheduler") else self._schedule_prefs,
            }
            tmp = pf.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(pf)
        except Exception as exc:
            log.warning("Falha ao salvar preferências: %s", exc)

    def _eval_js(self, script: str) -> None:
        if getattr(self, "_is_closing", False):
            return
        if self.window is not None:
            try:
                self.window.evaluate_js(script)
            except Exception as exc:
                log.debug("evaluate_js falhou (janela fechando?): %s", exc)

    def _push_full_state(self) -> None:
        with self._steps_lock:
            steps_list = []
            for idx, s in enumerate(self.steps):
                s.id = idx + 1
                if not s.letters_map_b64 and s.template_b64:
                    try:
                        s.letters_map_b64 = pil_to_b64(extract_letters_edge_pil(b64_to_pil(s.template_b64)))
                    except Exception:
                        pass
                steps_list.append(
                    {
                        "id": s.id,
                        "name": s.name,
                        "x": s.x,
                        "y": s.y,
                        "button": s.button,
                        "delay_before": s.delay_before,
                        "delay_locked": s.delay_locked,
                        "after_prev_click": s.after_prev_click,
                        "is_long_click": s.is_long_click,
                        "hold_duration": s.hold_duration,
                        "end_x": s.end_x if s.end_x else s.x,
                        "end_y": s.end_y if s.end_y else s.y,
                        "long_click_mode": s.long_click_mode,
                        "end_pixel_hex": s.end_pixel_hex,
                        "end_template_b64": s.end_template_b64,
                        "min_confidence": s.min_confidence,
                        "color_tolerance": s.color_tolerance,
                        "search_mode": s.search_mode,
                        "wait_mode": s.wait_mode,
                        "timeout_seconds": s.timeout_seconds,
                        "skip_keys_after_skip": s.skip_keys_after_skip,
                        "pixel_hex": s.pixel_hex,
                        "patch_hex": s.patch_hex,
                        "button_text": s.button_text,
                        "use_letters_mode": s.use_letters_mode,
                        "replay_mouse_path": s.replay_mouse_path,
                        "template_w": s.template_w,
                        "template_h": s.template_h,
                        "click_offset_x": s.click_offset_x,
                        "click_offset_y": s.click_offset_y,
                        "template_b64": s.template_b64,
                        "letters_map_b64": s.letters_map_b64,
                        "context_b64": s.context_b64,
                        "last_live_b64": s.last_live_b64,
                        "last_status": s.last_status,
                        "kind": s.kind,
                        "key_mode": s.key_mode,
                        "key_text": s.key_text,
                        "key_combo": s.key_combo,
                        "key_display": display_combo(s.key_combo) if s.key_combo else "",
                        "key_repeat": s.key_repeat,
                        "last_fail_id": s.last_fail_id,
                    }
                )

            state = {
                "version": self.app_version,
                "theme": self.current_theme_key,
                "hotkeys": {
                    "record": self.hotkey_record,
                    "play": self.hotkey_play,
                    "stop": self.hotkey_stop,
                },
                "isRecording": self.is_recording,
                "isProcessing": self.is_processing_recording,
                "isPlaying": self.is_playing,
                "isRehearsal": self.is_rehearsal,
                "steps": steps_list,
                "selectedIndex": self.selected_index,
                "undo": self._undo_state(),
                "schedule": self.scheduler.to_state(),
                "failuresCount": self.failures.count(),
                "failureTimes": self.failures.times(),
                "settings": {
                    "speed_mode": self.speed_mode,
                    "default_long_click_mode": self.default_long_click_mode,
                    "infinite_loop": self.infinite_loop,
                    "repeat_count": self.repeat_count,
                    "loop_interval": self.loop_interval,
                    "template_w": self.template_w,
                    "template_h": self.template_h,
                    "minimize_on_record": self.minimize_on_record,
                    "record_keyboard": self.record_keyboard,
                    "failure_photos": self.failure_photos,
                },
                "license": self.get_license_state(),
            }
        payload_json = json.dumps(state, ensure_ascii=False)
        self._eval_js(f"window.receiveFullState && window.receiveFullState({payload_json});")

    def _update_status_ui(
        self, text: Optional[str] = None, color: str = "#3B82F6", cycle_text: Optional[str] = None
    ) -> None:
        t_json = json.dumps(text, ensure_ascii=False)
        c_json = json.dumps(color)
        cy_json = json.dumps(cycle_text, ensure_ascii=False)
        self._eval_js(f"window.updateGlobalStatus && window.updateGlobalStatus({t_json}, {c_json}, {cy_json});")

    def _show_dialog(self, title: str, message: str) -> None:
        t_json = json.dumps(title, ensure_ascii=False)
        m_json = json.dumps(message, ensure_ascii=False)
        self._eval_js(f"window.showLinearDialog && window.showLinearDialog({t_json}, {m_json});")

    def _toast(self, message: str, kind: str = "info") -> None:
        m_json = json.dumps(message, ensure_ascii=False)
        k_json = json.dumps(kind)
        self._eval_js(f"window.showToast && window.showToast({m_json}, {k_json});")

    def _find_own_hwnd(self) -> int:
        if self._hwnd and ctypes.windll.user32.IsWindow(self._hwnd):
            return self._hwnd
        hwnd = ctypes.windll.user32.FindWindowW(None, self.window_title)
        if hwnd:
            self._hwnd = int(hwnd)
        return self._hwnd

    def _apply_win32_window_styling(self) -> None:
        """Aplica ícone HD 256x256 e sincroniza a barra de título Dark/Light do Windows 10/11."""
        try:
            hwnd = self._find_own_hwnd()
            if not hwnd:
                return

            theme_info = THEMES.get(self.current_theme_key, THEMES["dark_modern"])
            is_dark = 1 if theme_info.get("is_dark", "1") == "1" else 0
            val = ctypes.c_int(is_dark)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))

            ico_path = get_resource_path("icone.ico")
            if ico_path.exists():
                IMAGE_ICON = 1
                LR_LOADFROMFILE = 0x0010
                WM_SETICON = 0x0080
                hicon_big = ctypes.windll.user32.LoadImageW(0, str(ico_path), IMAGE_ICON, 256, 256, LR_LOADFROMFILE)
                if not hicon_big:
                    hicon_big = ctypes.windll.user32.LoadImageW(0, str(ico_path), IMAGE_ICON, 64, 64, LR_LOADFROMFILE)
                hicon_small = ctypes.windll.user32.LoadImageW(0, str(ico_path), IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
                if hicon_big:
                    ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, 1, hicon_big)
                if hicon_small:
                    ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, 0, hicon_small)
        except Exception as exc:
            log.debug("Aviso ao aplicar estilo Win32: %s", exc)

    def on_frontend_ready(self) -> None:
        self._apply_win32_window_styling()
        self._push_full_state()

        # Verifica se acabou de ser atualizado
        notice = check_and_consume_post_update_notice(self.app_version)
        if notice is not None:
            prev_v, curr_v, notes = notice
            self._update_status_ui(f"Atualizado da v{prev_v} para v{curr_v}!", "#22C55E")
            self._show_dialog(
                f"MacroAutomacao Atualizado para v{curr_v}",
                f"Atualização instalada com sucesso!\n\n"
                f"• Versão anterior: v{prev_v}\n"
                f"• Nova versão instalada: v{curr_v}\n\n"
                f"Novidades desta versão:\n{notes}",
            )

        # Verificação automática em segundo plano via GitHub
        threading.Timer(1.5, lambda: self.trigger_update_check(silent=True)).start()

    # ==================== TEMAS E ATALHOS ====================
    def set_theme(self, theme_key: str) -> None:
        if theme_key not in THEMES:
            return
        self.current_theme_key = theme_key
        self._save_user_prefs()
        self._apply_win32_window_styling()

    def start_hotkey_capture(self, target: str) -> None:
        self._capturing_hotkey_target = target
        self._update_status_ui("Pressione uma tecla para o atalho...", "#F59E0B")

    def apply_hotkey(self, target: str, key_name: str) -> None:
        new_key = key_name.upper().strip()
        if not new_key:
            return

        other_keys = {
            "record": self.hotkey_record,
            "play": self.hotkey_play,
            "stop": self.hotkey_stop,
        }
        for k, existing in other_keys.items():
            if k != target and existing == new_key:
                self._capturing_hotkey_target = None
                self._push_full_state()
                self._show_dialog(
                    "Tecla em Uso",
                    f"A tecla '{new_key}' já está sendo usada para outra ação. Escolha uma tecla diferente.",
                )
                return

        if target == "record":
            self.hotkey_record = new_key
        elif target == "play":
            self.hotkey_play = new_key
        else:
            self.hotkey_stop = new_key

        self._capturing_hotkey_target = None
        self._save_user_prefs()
        self._push_full_state()
        self._update_status_ui("PRONTO", "#3B82F6")

    def reset_default_hotkeys(self) -> None:
        self.hotkey_record = "F8"
        self.hotkey_play = "F9"
        self.hotkey_stop = "ESC"
        self._capturing_hotkey_target = None
        self._save_user_prefs()
        self._push_full_state()

    def update_global_settings(self, payload: Dict[str, Any]) -> None:
        self.speed_mode = str(payload.get("speed_mode", "turbo"))
        dlm = str(payload.get("default_long_click_mode", "start_and_end"))
        if dlm in ("start_and_end", "ignore_verification", "start_only"):
            self.default_long_click_mode = dlm
        self.infinite_loop = bool(payload.get("infinite_loop", True))
        self.repeat_count = max(1, int(payload.get("repeat_count", 10)))
        self.loop_interval = max(0.05, float(payload.get("loop_interval", 0.3)))
        self.template_w = max(36, int(payload.get("template_w", 96)))
        self.template_h = max(24, int(payload.get("template_h", 56)))
        self.minimize_on_record = bool(payload.get("minimize_on_record", False))
        self.record_keyboard = bool(payload.get("record_keyboard", self.record_keyboard))
        self.failure_photos = bool(payload.get("failure_photos", self.failure_photos))
        self._save_user_prefs()
        self._auto_save_default()

    # ==================== AGENDAMENTO ====================
    def set_schedule(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        time_str = str(payload.get("time", "")).strip()
        daily = bool(payload.get("daily", False))
        nxt = self.scheduler.configure(time_str, daily)
        if nxt is None:
            return {"ok": False, "message": "Horário inválido. Use o formato HH:MM (ex.: 08:30)."}
        self._save_user_prefs()
        self._push_full_state()
        state = self.scheduler.to_state()
        quando = state.get("next_label", "")
        extra = " e depois todos os dias" if daily else ""
        self._toast(f"Repetição agendada para {quando}{extra}.", "ok")
        return {"ok": True, "message": quando}

    def cancel_schedule(self) -> None:
        self.scheduler.cancel()
        self._save_user_prefs()
        self._push_full_state()
        self._toast("Agendamento cancelado.", "info")

    def _on_schedule_fire(self) -> None:
        if self.is_playing or self.is_recording or self.is_processing_recording or self.creator.busy:
            self._toast("Chegou a hora agendada, mas o programa já estava ocupado — o agendamento foi ignorado.", "warn")
            return
        with self._steps_lock:
            has_steps = bool(self.steps)
        if not has_steps:
            self._toast("Chegou a hora agendada, mas não há passos gravados.", "warn")
            return
        self._toast("Hora agendada: começando a repetição.", "ok")
        self.toggle_playback()

    def _on_schedule_change(self) -> None:
        self._save_user_prefs()
        self._push_full_state()

    # ==================== LISTENERS GLOBAIS ULTRALEVES ====================
    def _start_global_listeners(self) -> None:
        """Inicia listener global de atalhos de teclado e consumidor de eventos."""
        with self._kb_listener_lock:
            if self.kb_listener is None:
                self.kb_listener = keyboard.Listener(on_press=self._on_global_key_press)
                self.kb_listener.daemon = True
                self.kb_listener.start()

        self._click_consumer_thread = threading.Thread(target=self._click_capture_consumer, daemon=True)
        self._click_consumer_thread.start()

    def _start_mouse_listener(self) -> None:
        """
        Ativa o hook global do mouse (WH_MOUSE_LL) EXCLUSIVAMENTE durante a gravação.
        Evita sobrecarga e elimina qualquer congelamento do mouse em uso normal.
        """
        with self._mouse_listener_lock:
            if self.mouse_listener is not None:
                try:
                    self.mouse_listener.stop()
                    self.mouse_listener.join(timeout=0.3)
                except Exception:
                    pass
                self.mouse_listener = None

            try:
                self.mouse_listener = mouse.Listener(
                    on_move=self._on_global_mouse_move,
                    on_click=self._on_global_mouse_click,
                )
                self.mouse_listener.daemon = True
                self.mouse_listener.start()
                log.info("Hook de mouse ativado para gravação.")
            except Exception as exc:
                log.exception("Falha ao iniciar listener do mouse: %s", exc)

    def _stop_mouse_listener(self) -> None:
        """Desativa e desvincula completamente o hook do mouse do Windows."""
        with self._mouse_listener_lock:
            if self.mouse_listener is not None:
                try:
                    self.mouse_listener.stop()
                    self.mouse_listener.join(timeout=0.4)
                    log.info("Hook de mouse desativado com sucesso.")
                except Exception as exc:
                    log.warning("Erro ao desativar hook do mouse: %s", exc)
                finally:
                    self.mouse_listener = None

    def _stop_keyboard_listener(self) -> None:
        """Desativa e desvincula completamente o hook do teclado do Windows."""
        with self._kb_listener_lock:
            if self.kb_listener is not None:
                try:
                    self.kb_listener.stop()
                    self.kb_listener.join(timeout=0.4)
                    log.info("Hook de teclado desativado com sucesso.")
                except Exception as exc:
                    log.warning("Erro ao desativar hook do teclado: %s", exc)
                finally:
                    self.kb_listener = None

    def _format_pynput_key_name(self, key: Any) -> str:
        try:
            if hasattr(key, "name") and key.name:
                name = str(key.name).upper()
                alias_map = {
                    "ESCAPE": "ESC",
                    "RETURN": "ENTER",
                    "BACKSPACE": "BACKSPACE",
                    "CAPS_LOCK": "CAPS_LOCK",
                }
                return alias_map.get(name, name)
            if hasattr(key, "char") and key.char:
                return str(key.char).upper()
        except Exception:
            pass
        return ""

    def _on_global_key_press(self, key: Any, injected: bool = False) -> None:
        """
        Executado dentro do hook do Windows. Deve retornar imediatamente (< 1ms)
        para garantir que o sistema operacional nunca desative o hook por lentidão.
        """
        try:
            # Teclas enviadas pelo próprio programa (passos de teclado) não são atalhos
            # nem devem ser gravadas.
            if injected:
                return
            key_name = self._format_pynput_key_name(key)

            # Capturando um atalho na tela de edição: nenhuma tecla dispara Gravar/Repetir/Parar
            if self._ui_key_capture and self._hwnd and ctypes.windll.user32.GetForegroundWindow() == self._hwnd:
                return

            if not key_name:
                if self.is_recording and key is not None:
                    self._enqueue_recorded_key(key)
                return

            if self._capturing_hotkey_target is not None:
                target = self._capturing_hotkey_target
                self._capturing_hotkey_target = None
                self.enqueue_action(("apply_hotkey", target, key_name))
                return

            # Criador: com a aba aberta ou um macro desenhado rodando, os atalhos são dele
            if self._creator_hotkey(key_name):
                return

            # Parar: sinaliza na hora (barato) e deixa a atualização da tela para a fila.
            # Só age se algo estiver rodando — antes, qualquer ESC no Windows
            # reenviava o estado completo (com todas as imagens) para a interface.
            if key_name == self.hotkey_stop or key_name == "ESC":
                if self.is_playing or self.is_recording:
                    self.stop_event.set()
                    self.is_playing = False
                    self.enqueue_action("stop_all")
            elif key_name == self.hotkey_play:
                if self.is_playing:
                    self.stop_event.set()
                    self.is_playing = False
                    self.enqueue_action("stop_all")
                else:
                    self.enqueue_action("toggle_playback")
            elif key_name == self.hotkey_record:
                self.enqueue_action("toggle_recording")
            elif self.is_recording:
                self._enqueue_recorded_key(key)
        except Exception as exc:
            log.debug("Erro no key press listener: %s", exc)

    def _creator_hotkey(self, key_name: str) -> bool:
        cr = self.creator
        if cr.running:
            if key_name in (self.hotkey_stop, "ESC", self.hotkey_play):
                cr.stop()
            return True
        if cr.photo_wait:
            if key_name == self.hotkey_record:
                self.enqueue_action("creator_photo")
            elif key_name in (self.hotkey_stop, "ESC"):
                self.enqueue_action("creator_stop")
            return True
        if cr.active and not (self.is_playing or self.is_recording or self.is_processing_recording):
            if key_name == self.hotkey_play:
                self.enqueue_action("creator_run")
                return True
            if key_name == self.hotkey_record:
                self.enqueue_action("creator_no_rec")
                return True
        return False

    def _enqueue_recorded_key(self, key: Any) -> None:
        """Ainda dentro do hook: só copia os dados da tecla e o estado dos modificadores."""
        if not self.record_keyboard:
            return
        vk = getattr(key, "vk", None)
        char = getattr(key, "char", None)
        is_dead = bool(getattr(key, "is_dead", False))
        if vk is None and hasattr(key, "value"):
            vk = getattr(key.value, "vk", None)
            char = getattr(key.value, "char", None)
        if vk is None:
            return
        vk = int(vk)
        if vk in MODIFIER_KEY_VKS:
            return
        u32 = ctypes.windll.user32
        mods = (
            bool(u32.GetAsyncKeyState(0x11) & 0x8000),  # Ctrl
            bool(u32.GetAsyncKeyState(0x12) & 0x8000),  # Alt
            bool(u32.GetAsyncKeyState(0x10) & 0x8000),  # Shift
            bool((u32.GetAsyncKeyState(0x5B) | u32.GetAsyncKeyState(0x5C)) & 0x8000),  # Win
        )
        caps = bool(u32.GetKeyState(0x14) & 1)
        fg_own = bool(self._hwnd) and u32.GetForegroundWindow() == self._hwnd
        now = time.perf_counter()
        elapsed = now - self.last_record_timestamp if self.last_record_timestamp > 0 else 0.35
        self.last_record_timestamp = now
        self._click_event_queue.put(("key", vk, char, is_dead, mods, caps, elapsed, fg_own))

    def _on_global_mouse_move(self, x: int, y: int) -> None:
        if not self.is_recording:
            return
        now = time.perf_counter()
        dt = now - self._last_move_sample_t
        if dt < 0.014:
            return
        ix, iy = int(x), int(y)
        lx, ly = self._last_move_xy
        if abs(ix - lx) + abs(iy - ly) < 4:
            return
        self._last_move_sample_t = now
        self._last_move_xy = (ix, iy)
        if self._is_mouse_down:
            self._current_drag_path.append((min(dt, 0.5), ix, iy))
            if len(self._current_drag_path) > 250:
                del self._current_drag_path[0]
        else:
            self._current_mouse_path.append((min(dt, 0.5), ix, iy))
            if len(self._current_mouse_path) > 120:
                del self._current_mouse_path[0]

    def _is_click_inside_own_window(self, x: int, y: int) -> bool:
        try:
            hwnd = self._find_own_hwnd()
            if not hwnd or ctypes.windll.user32.IsIconic(hwnd):
                return False

            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            rect = RECT()
            if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return (rect.left <= x <= rect.right) and (rect.top <= y <= rect.bottom)
        except Exception:
            pass
        return False

    def _on_global_mouse_click(self, x: int, y: int, button: Any, pressed: bool) -> None:
        if not self.is_recording:
            return

        x_int, y_int = int(x), int(y)
        now = time.perf_counter()

        btn_map = {
            mouse.Button.left: "left",
            mouse.Button.right: "right",
            mouse.Button.middle: "middle",
        }
        btn_str = btn_map.get(button, "left")

        if pressed:
            # Clique na barrinha "Gravando" (Parar ou arrastar): nunca vira passo
            if self.record_bar.contains(x_int, y_int):
                return
            elapsed = now - self.last_record_timestamp if self.last_record_timestamp > 0 else 0.35
            self.last_record_timestamp = now
            path_snapshot = list(self._current_mouse_path)
            self._current_mouse_path.clear()
            self._current_drag_path.clear()
            self._is_mouse_down = True
            self._last_move_sample_t = now
            self._last_move_xy = (x_int, y_int)
            self._click_event_queue.put(("down", x_int, y_int, btn_str, elapsed, path_snapshot, now))
        else:
            if not self._is_mouse_down:
                return
            self._is_mouse_down = False
            self.last_record_timestamp = now
            drag_snapshot = list(self._current_drag_path)
            self._current_drag_path.clear()
            self._last_move_sample_t = now
            self._last_move_xy = (x_int, y_int)
            self._click_event_queue.put(("up", x_int, y_int, btn_str, now, drag_snapshot))

    # ==================== GRAVAÇÃO DO TECLADO ====================
    def _next_raw_step_id(self) -> int:
        return len(self.steps) + len(self._raw_recorded_clicks) + 1

    def _close_open_text(self) -> None:
        """Termina o texto que estava sendo digitado (o próximo texto vira outro passo)."""
        item = self._rec_open_text
        self._rec_open_text = None
        if item is not None and not item.text:
            for i, it in enumerate(self._raw_recorded_clicks):
                if it is item:
                    del self._raw_recorded_clicks[i]
                    break

    def _recording_status(self, last_label: str) -> None:
        count = len(self._raw_recorded_clicks)
        self.record_bar.set_count(count)
        self._update_status_ui(f"GRAVANDO ({count} passo(s) — último: {last_label})", "#F87171")

    def _decimal_char(self) -> str:
        """Tecla ',' do teclado numérico: vírgula no layout brasileiro, ponto nos demais."""
        try:
            u32 = ctypes.windll.user32
            thread_id = u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), None)
            lang = u32.GetKeyboardLayout(thread_id) & 0xFFFF
            return "," if lang == 0x0416 else "."
        except Exception:
            return "."

    def _consume_key_event(self, item: Tuple[Any, ...]) -> None:
        _, vk, char, is_dead, mods, caps, elapsed, fg_own = item
        if fg_own:
            return  # digitando no próprio MacroAutomacao
        ctrl, alt, shift, win = mods
        # Texto: sem Ctrl/Alt/Win — ou com Ctrl+Alt juntos (AltGr: / ? ° ² ...)
        text_ok = not win and ((not ctrl and not alt) or (ctrl and alt))

        ch: Optional[str] = None
        if text_ok:
            if 0x60 <= vk <= 0x69:
                ch = str(vk - 0x60)
            elif vk in NUMPAD_CHARS:
                ch = NUMPAD_CHARS[vk]
            elif vk == 0x6E:
                ch = self._decimal_char()
            elif vk == 0x20:
                ch = " "
            elif is_dead and char:
                self._rec_pending_dead = str(char)
                return
            elif char and len(char) == 1 and char.isprintable():
                ch = char
                if caps and ch.isalpha():
                    ch = ch.swapcase()

        if ch is not None:
            if self._rec_pending_dead:
                ch = compose_dead_key(self._rec_pending_dead, ch)
                self._rec_pending_dead = ""
            open_item = self._rec_open_text
            if (
                open_item is not None
                and elapsed <= 2.0
                and self._raw_recorded_clicks
                and self._raw_recorded_clicks[-1] is open_item
            ):
                open_item.text += ch
            else:
                self._close_open_text()
                open_item = RecordedKeys(
                    step_id=self._next_raw_step_id(),
                    mode="text",
                    delay_before=min(max(0.08, elapsed), 10.0),
                    text=ch,
                )
                self._raw_recorded_clicks.append(open_item)
                self._rec_open_text = open_item
            self._recording_status(f'digitando "{short_text(open_item.text, 18)}"')
            return

        # Backspace corrige o texto que acabou de ser digitado
        if vk == 0x08 and not (ctrl or alt or win) and self._rec_open_text is not None:
            open_item = self._rec_open_text
            open_item.text = open_item.text[:-1]
            if not open_item.text:
                self._close_open_text()
            self._recording_status("apagou uma letra")
            return

        self._rec_pending_dead = ""
        name = combo_main_name(vk, char)
        if name is None:
            return
        parts = [m for m, on in zip(("CTRL", "ALT", "SHIFT", "WIN"), (ctrl, alt, shift, win)) if on]
        try:
            combo = normalize_combo("+".join(parts + [name]))
        except ComboError:
            return
        self._close_open_text()
        last = self._raw_recorded_clicks[-1] if self._raw_recorded_clicks else None
        if isinstance(last, RecordedKeys) and last.mode == "combo" and last.combo == combo and elapsed < 1.2:
            last.repeat += 1  # Tab Tab Tab → "Apertar Tab ×3"
        else:
            self._raw_recorded_clicks.append(
                RecordedKeys(
                    step_id=self._next_raw_step_id(),
                    mode="combo",
                    delay_before=min(max(0.08, elapsed), 10.0),
                    combo=combo,
                )
            )
        self._recording_status(f"tecla {display_combo(combo)}")

    def _click_capture_consumer(self) -> None:
        pending_down: Optional[Dict[str, Any]] = None
        while True:
            item = self._click_event_queue.get()
            if item is None or item == "__exit__":
                break
            ev_type = item[0]
            if ev_type == "flush":
                # Fim da gravação: tudo que estava na fila antes já foi processado
                self._close_open_text()
                self._rec_pending_dead = ""
                item[1].set()
                continue
            if not self.is_recording:
                pending_down = None
                continue

            if ev_type == "key":
                try:
                    self._consume_key_event(item)
                except Exception as exc:
                    log.warning("Erro ao gravar tecla: %s", exc)
                continue

            if ev_type == "down":
                self._close_open_text()
                self._rec_pending_dead = ""
                _, x_int, y_int, btn_str, elapsed, path_snapshot, down_t = item
                if self._is_click_inside_own_window(x_int, y_int):
                    pending_down = None
                    # Avisa: quem não percebe que a janela está na frente "perde" passos sem saber
                    self.record_bar.flash(OWN_WINDOW_CLICK_MSG)
                    continue
                try:
                    # Captura o recorte no início do clique antes da caixa de seleção
                    crop_img, crop_left, crop_top = self.vision.grab_fast_click_crop(x_int, y_int)
                    pending_down = {
                        "x": x_int,
                        "y": y_int,
                        "button": btn_str,
                        "elapsed": elapsed,
                        "path": path_snapshot,
                        "down_t": down_t,
                        "crop_img": crop_img,
                        "crop_left": crop_left,
                        "crop_top": crop_top,
                    }
                except Exception as exc:
                    log.warning("Erro na captura de clique: %s", exc)
                    pending_down = None

            elif ev_type == "up":
                _, end_x, end_y, btn_str, up_t, drag_snapshot = item
                if pending_down is None:
                    continue

                start_x = int(pending_down["x"])
                start_y = int(pending_down["y"])
                elapsed = float(pending_down["elapsed"])
                down_t = float(pending_down["down_t"])
                hold_duration = max(0.0, up_t - down_t)
                drag_dist = math.hypot(end_x - start_x, end_y - start_y)

                # Considera Clique Longo / Seleção se arrastou >= 12px ou segurou >= 0.35s
                is_long = (drag_dist >= 12.0) or (hold_duration >= 0.35)

                if (
                    not is_long
                    and self._raw_recorded_clicks
                    and isinstance(self._raw_recorded_clicks[-1], RawRecordedClick)
                    and not self._raw_recorded_clicks[-1].is_long_click
                    and btn_str == "left"
                    and elapsed < 0.30
                    and abs(self._raw_recorded_clicks[-1].x - start_x) <= 6
                    and abs(self._raw_recorded_clicks[-1].y - start_y) <= 6
                ):
                    self._raw_recorded_clicks[-1].button = "double"
                    pending_down = None
                    continue

                end_crop_img = None
                end_crop_left = 0
                end_crop_top = 0
                if is_long:
                    try:
                        end_crop_img, end_crop_left, end_crop_top = self.vision.grab_fast_click_crop(end_x, end_y)
                    except Exception:
                        pass

                raw_click = RawRecordedClick(
                    step_id=self._next_raw_step_id(),
                    x=start_x,
                    y=start_y,
                    button=btn_str,
                    delay_before=min(max(0.08, elapsed), 10.0),
                    crop_img=pending_down["crop_img"],
                    crop_left=pending_down["crop_left"],
                    crop_top=pending_down["crop_top"],
                    template_w=self.template_w,
                    template_h=self.template_h,
                    mouse_path=pending_down["path"],
                    is_long_click=is_long,
                    hold_duration=round(hold_duration, 3),
                    end_x=end_x,
                    end_y=end_y,
                    drag_path=drag_snapshot,
                    end_crop_img=end_crop_img,
                    end_crop_left=end_crop_left,
                    end_crop_top=end_crop_top,
                    long_click_mode=self.default_long_click_mode,
                )
                self._raw_recorded_clicks.append(raw_click)
                pending_down = None
                tipo_lbl = "seleção/arrasto" if (is_long and drag_dist >= 12) else ("clique longo" if is_long else "clique")
                self._recording_status(tipo_lbl)

    # ==================== CONTROLE DE GRAVAÇÃO E REPRODUÇÃO ====================
    def _stop_from_bar(self) -> None:
        """Botão "Parar" da barrinha: termina a gravação ou a repetição (nunca começa uma nova)."""
        if self.creator.photo_wait:
            self.enqueue_action("creator_photo")
        elif self.creator.running:
            self.creator.stop()
        elif self.is_playing:
            self.stop_all()
        elif self.is_recording and not self.is_processing_recording:
            self.enqueue_action("toggle_recording")

    def toggle_recording(self) -> None:
        if not self.is_licensed:
            self._update_status_ui("BLOQUEADO: Licença não ativada!", "#EF4444")
            self._eval_js("window.openLicenseModal && window.openLicenseModal(true);")
            return
        if self.is_processing_recording or self.creator.busy:
            return
        if self.is_playing:
            self.stop_all()

        if not self.is_recording:
            self._raw_recorded_clicks.clear()
            self._rec_open_text = None
            self._rec_pending_dead = ""
            self._current_mouse_path.clear()
            self._current_drag_path.clear()
            self._is_mouse_down = False
            self._last_move_sample_t = time.perf_counter()
            self.last_record_timestamp = time.perf_counter()
            self.is_recording = True
            self._start_mouse_listener()
            self._push_full_state()
            self._update_status_ui("GRAVANDO...", "#F87171")
            self.record_bar.show(0, self.hotkey_record)
            if self.minimize_on_record:
                try:
                    hwnd = self._find_own_hwnd()
                    if hwnd:
                        win32_minimize(hwnd)
                except Exception:
                    pass
        else:
            self.record_bar.hide()
            self._stop_mouse_listener()
            # Espera a fila terminar de processar os cliques/teclas que já aconteceram
            flushed = threading.Event()
            self._click_event_queue.put(("flush", flushed))
            flushed.wait(2.0)
            time.sleep(0.02)
            self.is_recording = False
            self._is_mouse_down = False
            try:
                hwnd = self._find_own_hwnd()
                if hwnd and ctypes.windll.user32.IsIconic(hwnd):
                    win32_restore(hwnd)
            except Exception:
                pass

            raw_batch = list(self._raw_recorded_clicks)
            self._raw_recorded_clicks.clear()

            if not raw_batch:
                self._push_full_state()
                self._update_status_ui("PRONTO", "#3B82F6")
                return

            self.is_processing_recording = True
            self._push_full_state()
            self._update_status_ui(f"PROCESSANDO {len(raw_batch)} PASSO(S)...", "#F59E0B")
            threading.Thread(target=self._post_process_recorded_batch, args=(raw_batch,), daemon=True).start()

    def _post_process_recorded_batch(self, raw_batch: List[RecordedItem]) -> None:
        new_steps: List[StepAction] = []
        total = len(raw_batch)
        for idx, raw in enumerate(raw_batch, start=1):
            try:
                self._update_status_ui(f"Processando {idx}/{total}...", "#F59E0B")
                if isinstance(raw, RecordedKeys):
                    if raw.mode == "text" and not raw.text:
                        continue
                    new_steps.append(self._make_key_step(raw.mode, raw.text, raw.combo, raw.repeat, raw.delay_before))
                    continue
                step = self.vision.build_step_from_raw(raw, run_ocr=self.ocr_on_postprocess)
                new_steps.append(step)
            except Exception as exc:
                log.error("Erro ao pós-processar passo: %s", exc)

        with self._steps_lock:
            old_count = len(self.steps)
            if new_steps:
                self._push_undo(self._snapshot_undo(
                    f"gravação de {len(new_steps)} passo(s)", f"{len(new_steps)} passo(s) gravado(s) removido(s)."
                ))
            self.steps.extend(new_steps)
            self._last_recorded = list(new_steps)
            if self.steps:
                self.selected_index = len(self.steps) - 1

        self.is_processing_recording = False
        self._auto_save_default()
        self._push_full_state()
        self._update_status_ui("PRONTO", "#22C55E")
        if old_count and new_steps:
            # Pergunta depois de gravar: assim vale também para quem começa pelo atalho
            self._eval_js(
                f"window.askKeepOldSteps && window.askKeepOldSteps({old_count}, {len(new_steps)});"
            )

    def keep_only_new_steps(self) -> None:
        """Depois de gravar: tira os passos antigos e fica só com a última gravação."""
        if self.is_playing or self.is_recording or self.is_processing_recording:
            self._toast("Pare a repetição ou a gravação antes de mudar os passos.", "warn")
            return
        with self._steps_lock:
            new_ids = {id(s) for s in self._last_recorded}
            kept = [s for s in self.steps if id(s) in new_ids]
            removed = len(self.steps) - len(kept)
            if not kept or not removed:
                return
            self._push_undo(self._snapshot_undo(
                f"tirar {removed} passo(s) antigo(s)", f"{removed} passo(s) antigo(s) restaurado(s)."
            ))
            self.steps = kept
            self.selected_index = len(kept) - 1
        self._auto_save_default()
        self._push_full_state()
        self._undo_toast(f"{removed} passo(s) antigo(s) removido(s)")

    def _get_speed_factor(self) -> float:
        if self.speed_mode == "turbo":
            return 0.0
        if self.speed_mode == "4x":
            return 0.25
        if self.speed_mode == "2x":
            return 0.50
        return 1.0

    def _is_stop_key_pressed(self, worker_start: float = 0.0) -> bool:
        """
        Verificação direta de hardware Win32 (GetAsyncKeyState).
        Funciona mesmo se outro aplicativo estiver em Tela Cheia (F11),
        em modo exclusivo, com gancho desativado ou com foco travado.
        """
        try:
            # 1. Tecla ESC (0x1B) sempre para a repetição imediatamente
            if win32_is_key_down(0x1B):
                return True

            # 2. Tecla de Parar configurada (se diferente de ESC)
            vk_stop = win32_key_name_to_vk(self.hotkey_stop)
            if vk_stop and win32_is_key_down(vk_stop):
                return True

            # 3. Tecla de Play/Pause configurada (ex: F12)
            # Ignora os primeiros 350ms para não detectar o toque que iniciou o macro
            if time.perf_counter() - worker_start > 0.35:
                vk_play = win32_key_name_to_vk(self.hotkey_play)
                if vk_play and win32_is_key_down(vk_play):
                    return True
        except Exception:
            pass
        return False

    def _move_mouse_to_step_target(
        self, step: StepAction, speed_factor: float, token: int, worker_start: float = 0.0
    ) -> bool:
        if self._is_stop_key_pressed(worker_start) or self.stop_event.is_set() or self._playback_token != token:
            self.stop_all()
            return False

        if step.replay_mouse_path and step.mouse_path:
            pts = step.mouse_path
            if speed_factor == 0.0:
                sample_pts = pts[-6:] if len(pts) > 6 else pts
                for _, px, py in sample_pts:
                    if (
                        self._is_stop_key_pressed(worker_start)
                        or self.stop_event.is_set()
                        or self._playback_token != token
                    ):
                        self.stop_all()
                        return False
                    win32_set_cursor(px, py)
                    time.sleep(0.004)
            else:
                for dt, px, py in pts:
                    if (
                        self._is_stop_key_pressed(worker_start)
                        or self.stop_event.is_set()
                        or self._playback_token != token
                    ):
                        self.stop_all()
                        return False
                    win32_set_cursor(px, py)
                    wait_t = min(0.08, dt * speed_factor)
                    if wait_t >= 0.005:
                        time.sleep(wait_t)

        win32_set_cursor(step.x, step.y)
        win32_nudge_hover(step.x, step.y)
        return True

    def _execute_long_click_step(
        self,
        step: StepAction,
        start_x: int,
        start_y: int,
        speed_factor: float,
        token: int,
        worker_start: float = 0.0,
    ) -> Tuple[bool, str]:
        """Executa clique longo ou arrasto com proteção finally para sempre soltar o botão."""
        dx_offset = start_x - step.x
        dy_offset = start_y - step.y
        target_end_x = int((step.end_x if step.end_x else step.x) + dx_offset)
        target_end_y = int((step.end_y if step.end_y else step.y) + dy_offset)
        drag_dist = math.hypot(target_end_x - start_x, target_end_y - start_y)

        eff_speed = 0.22 if speed_factor == 0.0 else speed_factor

        win32_mouse_down(start_x, start_y, step.button)
        try:
            time.sleep(0.025)
            if drag_dist >= 8.0:
                if step.drag_path and len(step.drag_path) >= 2:
                    pts = step.drag_path
                    if speed_factor == 0.0 and len(pts) > 18:
                        step_stride = max(1, len(pts) // 18)
                        pts = pts[::step_stride]
                    for dt, px, py in pts:
                        if (
                            self._is_stop_key_pressed(worker_start)
                            or self.stop_event.is_set()
                            or self._playback_token != token
                        ):
                            self.stop_all()
                            return False, "Interrompido"
                        win32_set_cursor(int(px + dx_offset), int(py + dy_offset))
                        w_t = 0.007 if speed_factor == 0.0 else min(0.06, max(0.005, dt * eff_speed))
                        time.sleep(w_t)
                else:
                    steps_n = 14
                    total_t = max(0.12, float(step.hold_duration) * eff_speed)
                    dt_step = total_t / steps_n
                    for i in range(1, steps_n + 1):
                        if (
                            self._is_stop_key_pressed(worker_start)
                            or self.stop_event.is_set()
                            or self._playback_token != token
                        ):
                            self.stop_all()
                            return False, "Interrompido"
                        ix = int(start_x + (target_end_x - start_x) * (i / steps_n))
                        iy = int(start_y + (target_end_y - start_y) * (i / steps_n))
                        win32_set_cursor(ix, iy)
                        time.sleep(min(0.04, max(0.006, dt_step)))

                win32_set_cursor(target_end_x, target_end_y)
                time.sleep(0.025)
            else:
                hold_t = max(0.15, float(step.hold_duration) * (0.45 if speed_factor == 0.0 else eff_speed))
                end_hold = time.perf_counter() + hold_t
                while time.perf_counter() < end_hold:
                    if (
                        self._is_stop_key_pressed(worker_start)
                        or self.stop_event.is_set()
                        or self._playback_token != token
                    ):
                        self.stop_all()
                        return False, "Interrompido"
                    time.sleep(min(0.025, max(0.004, end_hold - time.perf_counter())))

            end_info = f"Fim ({target_end_x}, {target_end_y})"
            if step.long_click_mode == "start_and_end":
                _, end_info = self.vision.verify_step_end_on_screen(step)
        finally:
            win32_mouse_up(target_end_x, target_end_y, step.button)

        if drag_dist >= 8.0:
            return True, f"Seleção/Arrasto ({start_x}, {start_y}) ➔ {end_info}"
        return True, f"Clique Longo ({start_x}, {start_y}) por {step.hold_duration:.2f}s"

    def toggle_playback(self) -> None:
        self._start_playback(rehearsal=False)

    def start_rehearsal(self) -> None:
        """Modo ensaio: percorre os passos uma vez mostrando onde clicaria — sem clicar nem digitar."""
        if self.is_playing and not self.is_rehearsal:
            self._toast("Pare a repetição antes de ensaiar.", "warn")
            return
        self._start_playback(rehearsal=True)

    def _start_playback(self, rehearsal: bool) -> None:
        if not self.is_licensed:
            self._update_status_ui("BLOQUEADO: Licença não ativada!", "#EF4444")
            self._eval_js("window.openLicenseModal && window.openLicenseModal(true);")
            return
        if self.is_processing_recording or self.creator.busy:
            return
        if self.is_recording:
            if not rehearsal:
                self.toggle_recording()
            return

        with self._playback_lock:
            if self.is_playing:
                self.stop_all()
                return

            with self._steps_lock:
                if not self.steps:
                    acao = "ensaiar" if rehearsal else "iniciar a repetição"
                    self._show_dialog(
                        "Nenhum Passo Gravado",
                        f"Grave pelo menos um passo ({self.hotkey_record}) antes de {acao}.",
                    )
                    return

            self._playback_token += 1
            current_token = self._playback_token
            self.stop_event.clear()
            self.is_rehearsal = rehearsal
            self.is_playing = True
            self._push_full_state()
            if rehearsal:
                self._update_status_ui("ENSAIANDO (sem clicar)", "#38BDF8")
            else:
                self._update_status_ui("REPRODUZINDO", "#22C55E")
            self.record_bar.show(0, self.hotkey_stop, mode="rehearsal" if rehearsal else "play")
            self._hide_window_for_run()

            threading.Thread(
                target=self._playback_worker, args=(current_token, rehearsal), daemon=True
            ).start()

    # ---------- janela escondida durante a repetição ----------
    def _hide_window_for_run(self) -> None:
        self._hidden_for_run = False
        if not self.minimize_on_record:
            return
        try:
            hwnd = self._find_own_hwnd()
            if hwnd and not ctypes.windll.user32.IsIconic(hwnd):
                self._hidden_for_run = True
                win32_minimize(hwnd)
        except Exception as exc:
            log.debug("Não foi possível esconder a janela: %s", exc)

    def _show_window_after_run(self) -> None:
        """Só traz a janela de volta se foi a repetição que a escondeu."""
        if self.is_recording:
            return  # a barrinha e a janela agora são da gravação
        self.record_bar.hide()
        if not self._hidden_for_run:
            return
        self._hidden_for_run = False
        if getattr(self, "_is_closing", False):
            return
        try:
            hwnd = self._find_own_hwnd()
            if hwnd and ctypes.windll.user32.IsIconic(hwnd):
                win32_restore(hwnd)
        except Exception as exc:
            log.debug("Não foi possível trazer a janela de volta: %s", exc)

    def _own_window_in_front(self) -> bool:
        return bool(self._hwnd) and ctypes.windll.user32.GetForegroundWindow() == self._hwnd

    def _wait_window_hidden(self, token: int, worker_start: float) -> bool:
        """Espera a animação de minimizar e o programa de trás receber o foco."""
        if not self._hidden_for_run:
            return True
        if not self._interruptible_sleep(0.35, token, worker_start):
            return False
        deadline = time.perf_counter() + 1.0
        while self._own_window_in_front() and time.perf_counter() < deadline:
            if not self._interruptible_sleep(0.05, token, worker_start):
                return False
        return True

    def _clear_bar_from(self, step: StepAction, points: List[Tuple[int, int]]) -> None:
        """A barrinha não pode estar em cima de onde o programa vai clicar."""
        if self.record_bar.dodge(points, step.template_w // 2 + 8, step.template_h // 2 + 8):
            time.sleep(0.03)

    def _step_points(self, step: StepAction) -> List[Tuple[int, int]]:
        pts = [(step.x, step.y)]
        if step.is_long_click:
            pts.append((step.end_x or step.x, step.end_y or step.y))
            pts.extend((px, py) for _, px, py in step.drag_path)
        return pts

    def stop_all(self) -> None:
        self.stop_event.set()
        self.is_playing = False
        self.is_rehearsal = False
        self.marker.hide()
        with self._playback_lock:
            self._playback_token += 1
        self._show_window_after_run()

        if self.is_recording:
            self.toggle_recording()
            return

        if not getattr(self, "_is_closing", False):
            self._push_full_state()
            self._update_status_ui("PRONTO", "#3B82F6")

    def _interruptible_sleep(self, seconds: float, token: int, worker_start: float = 0.0) -> bool:
        if seconds <= 0.002:
            if self._is_stop_key_pressed(worker_start):
                self.stop_all()
                return False
            return not (self.stop_event.is_set() or not self.is_playing or self._playback_token != token)
        end_time = time.perf_counter() + seconds
        while time.perf_counter() < end_time:
            if self._is_stop_key_pressed(worker_start):
                self.stop_all()
                return False
            if self.stop_event.is_set() or not self.is_playing or self._playback_token != token:
                return False
            time.sleep(min(0.02, max(0.004, end_time - time.perf_counter())))
        return not (self.stop_event.is_set() or not self.is_playing or self._playback_token != token)

    def _push_step_live_status(
        self,
        idx: int,
        status_text: str,
        ok: Optional[bool],
        scores_text: Optional[str] = None,
        live_b64: Optional[str] = None,
    ) -> None:
        st_json = json.dumps(status_text, ensure_ascii=False)
        ok_json = json.dumps(ok)
        sc_json = json.dumps(scores_text, ensure_ascii=False)
        lb_json = json.dumps(live_b64)
        self._eval_js(
            f"window.updateStepLiveStatus && window.updateStepLiveStatus({idx}, {st_json}, {ok_json}, {sc_json}, {lb_json});"
        )

    @staticmethod
    def _set_keep_awake(on: bool) -> None:
        """Durante a repetição a tela não desliga/bloqueia (os botões precisam estar visíveis)."""
        try:
            flags = ES_CONTINUOUS | ((ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED) if on else 0)
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
        except Exception:
            pass

    # ---------- passos de teclado ----------
    def _execute_key_step(self, step: StepAction, token: int, worker_start: float) -> Tuple[bool, str]:
        def should_stop() -> bool:
            if self._is_stop_key_pressed(worker_start):
                self.stop_all()
                return True
            return self.stop_event.is_set() or self._playback_token != token

        try:
            if step.key_mode == "text":
                if not step.key_text:
                    return True, "Texto vazio (nada para digitar)"
                char_delay = 0.006 if self._get_speed_factor() == 0.0 else 0.012
                return send_text(step.key_text, char_delay=char_delay, should_stop=should_stop)
            if not step.key_combo:
                return False, "Nenhuma tecla definida neste passo"
            return send_combo(step.key_combo, repeat=step.key_repeat, gap=0.06, should_stop=should_stop)
        except ComboError as exc:
            return False, f"Atalho inválido: {exc}"
        except Exception as exc:
            log.warning("Erro ao enviar teclas: %s", exc)
            return False, f"Erro ao enviar teclas: {exc}"

    # ---------- fotos de falhas ----------
    def _capture_failure(self, idx: int, step: StepAction, kind: str, reason: str) -> None:
        if not self.failure_photos:
            return
        try:
            shot = self.vision.grab_full_screen()
        except Exception as exc:
            log.warning("Não foi possível fotografar a tela: %s", exc)
            return
        threading.Thread(
            target=self._save_failure_photo, args=(shot, idx, step, kind, reason), daemon=True
        ).start()

    def _save_failure_photo(
        self, shot: Tuple[Image.Image, int, int], idx: int, step: StepAction, kind: str, reason: str
    ) -> None:
        img, left, top = shot
        expected = None
        if step.template_b64:
            try:
                expected = b64_to_pil(step.template_b64)
            except Exception:
                expected = None
        try:
            entry = self.failures.add(img, left, top, step, idx, kind, reason, expected)
        except Exception as exc:
            log.warning("Falha ao salvar a foto da falha: %s", exc)
            return
        step.last_fail_id = entry["id"]
        payload = json.dumps(self.failures.with_thumb(entry), ensure_ascii=False)
        self._eval_js(f"window.onFailureCaptured && window.onFailureCaptured({payload});")

    def open_failures_folder(self) -> None:
        try:
            os.startfile(str(self.failures.dir))  # type: ignore[attr-defined]
        except Exception as exc:
            self._show_dialog("Não foi possível abrir a pasta", str(exc))

    def clear_failures(self) -> None:
        self.failures.clear()
        with self._steps_lock:
            for s in self.steps:
                s.last_fail_id = ""
        self._push_full_state()

    # ---------- execução ----------
    def _playback_worker(self, token: int, rehearsal: bool = False) -> None:
        if not self.is_licensed:
            self.stop_all()
            return
        worker_start = time.perf_counter()
        self._set_keep_awake(True)
        try:
            if not self._wait_window_hidden(token, worker_start):
                return
            if rehearsal:
                self._rehearsal_pass(token, worker_start)
            else:
                self._playback_loop(token, worker_start)
        except Exception as exc:
            log.exception("Erro durante a repetição: %s", exc)
        finally:
            self._set_keep_awake(False)
            self.marker.hide()
            with self._playback_lock:
                if self._playback_token == token:
                    self.is_playing = False
                    self.is_rehearsal = False
                    self.stop_event.set()
                    self._show_window_after_run()
                    self._push_full_state()
                    self._update_status_ui("PRONTO", "#3B82F6")

    def _should_abort(self, token: int, worker_start: float) -> bool:
        if self._is_stop_key_pressed(worker_start):
            self.stop_all()
            return True
        return self.stop_event.is_set() or not self.is_playing or self._playback_token != token

    def _playback_loop(self, token: int, worker_start: float) -> None:
        cycle = 0
        infinite = bool(self.infinite_loop)
        max_cycles = max(1, int(self.repeat_count))
        # Último clique feito: o próximo passo não pode confundir esse botão com o dele.
        prev_click: Optional[PrevClick] = None
        skip_photos: Dict[int, int] = {}
        slow_photo_taken: set = set()

        while not self.stop_event.is_set() and self.is_playing and self._playback_token == token:
            if not infinite and cycle >= max_cycles:
                break

            cycle += 1
            self._update_status_ui("REPRODUZINDO", "#22C55E")

            with self._steps_lock:
                steps_snapshot = list(self.steps)
            total_steps = len(steps_snapshot)
            max_cycles_js = "null" if infinite else str(max_cycles)
            lap_txt = "" if (not infinite and max_cycles == 1) else (
                f" · volta {cycle}" + ("" if infinite else f" de {max_cycles}")
            )
            # Número do clique pulado: a digitação que vem logo depois dele também é pulada
            skipped_click: Optional[int] = None

            for idx, step in enumerate(steps_snapshot):
                if self._should_abort(token, worker_start):
                    return

                self._eval_js(
                    f"window.setRunningStep && window.setRunningStep({idx}, {total_steps}, {cycle}, {max_cycles_js});"
                )
                self.record_bar.set_detail(f"passo {idx + 1} de {total_steps}{lap_txt}")

                if step.is_keys and skipped_click is not None:
                    msg = f"Não digitado: o clique do passo {skipped_click} foi pulado"
                    step.last_status = msg
                    self._push_step_live_status(idx, msg, False)
                    continue

                speed_factor = self._get_speed_factor()
                if step.delay_locked:
                    # Espera definida à mão pelo usuário: vale em qualquer velocidade.
                    effective_delay = step.delay_before
                elif speed_factor == 0.0:
                    # Turbo: um respiro maior antes de digitar, para o campo receber o foco
                    effective_delay = 0.12 if step.is_keys else 0.04
                else:
                    effective_delay = step.delay_before * speed_factor

                if not self._interruptible_sleep(effective_delay, token, worker_start):
                    return

                if step.is_keys:
                    if self._own_window_in_front():
                        ok, msg = False, "Não digitado: a janela do MacroAutomacao estava na frente"
                    else:
                        ok, msg = self._execute_key_step(step, token, worker_start)
                    if msg == "Interrompido":
                        return
                    step.last_status = msg
                    self._push_step_live_status(idx, msg, ok)
                    if not ok:
                        self._toast(f"Passo {idx + 1}: {msg}", "err")
                    continue

                outcome, prev_click = self._run_click_step(
                    idx, step, speed_factor, token, worker_start, prev_click, skip_photos, slow_photo_taken
                )
                if outcome in ("stop", "interrupted"):
                    return
                skipped_click = idx + 1 if (outcome == "skipped" and step.skip_keys_after_skip) else None

            if not self._interruptible_sleep(float(self.loop_interval), token, worker_start):
                return

    def _run_click_step(
        self,
        idx: int,
        step: StepAction,
        speed_factor: float,
        token: int,
        worker_start: float,
        prev_click: Optional[PrevClick],
        skip_photos: Dict[int, int],
        slow_photo_taken: set,
    ) -> Tuple[str, Optional[PrevClick]]:
        """Executa um passo de clique. Retorna ('done'|'skipped'|'stop'|'interrupted', último clique)."""
        self._clear_bar_from(step, self._step_points(step))
        if not self._move_mouse_to_step_target(step, speed_factor, token, worker_start):
            return "interrupted", prev_click
        time.sleep(0.035)

        # MODO 1: Ignorar verificação (arrastar direto)
        if step.is_long_click and step.long_click_mode == "ignore_verification":
            prev_click = self.vision.grab_prev_click_snapshot(step, step.x, step.y)
            ok_exec, msg_exec = self._execute_long_click_step(
                step, step.x, step.y, speed_factor, token, worker_start
            )
            if not ok_exec:
                return "interrupted", prev_click
            done_msg = f"{msg_exec} [Sem Verificação]"
            step.last_status = done_msg
            self._push_step_live_status(idx, done_msg, True)
            return "done", prev_click

        wait_start = time.perf_counter()
        last_ui_update = 0.0
        waiting_shown = False
        last_cursor = win32_cursor_pos()
        user_moving_until = 0.0
        step_key = id(step)
        # Confirmação dupla: o botão precisa ser encontrado no mesmo lugar em duas
        # leituras seguidas (evita clicar no meio de uma animação de troca de tela).
        pending_hit: Optional[Tuple[int, int]] = None

        while not self.stop_event.is_set() and self.is_playing and self._playback_token == token:
            if self._is_stop_key_pressed(worker_start):
                self.stop_all()
                return "interrupted", prev_click

            res = self.vision.verify_step_on_screen(
                step,
                encode_live_crop=False,
                run_live_ocr_check=False,
                prev=prev_click,
            )
            step.last_match_score = res.template_score
            step.last_letters_score = res.letters_score
            step.last_color_score = res.color_score
            step.last_live_hex = res.current_hex
            step.last_status = res.reason

            confirmed = False
            if res.matched:
                if (
                    pending_hit is not None
                    and abs(pending_hit[0] - res.target_x) <= 3
                    and abs(pending_hit[1] - res.target_y) <= 3
                ):
                    confirmed = True
                else:
                    pending_hit = (res.target_x, res.target_y)
            else:
                pending_hit = None

            if confirmed:
                if not step.is_long_click:
                    # O botão pode ter sido achado um pouco fora do lugar gravado
                    self._clear_bar_from(step, [(res.target_x, res.target_y)])
                prev_click = self.vision.grab_prev_click_snapshot(step, res.target_x, res.target_y)
                if step.is_long_click:
                    ok_exec, msg_exec = self._execute_long_click_step(
                        step, res.target_x, res.target_y, speed_factor, token, worker_start
                    )
                    if not ok_exec:
                        return "interrupted", prev_click
                    clicked_msg = f"{msg_exec} | Início {res.letters_score:.0f}%"
                else:
                    win32_click(res.target_x, res.target_y, step.button)
                    clicked_msg = (
                        f"Clicado ({res.target_x}, {res.target_y}) | "
                        f"Contorno/Letras {res.letters_score:.0f}% | Cor {res.current_hex}"
                    )
                step.last_status = clicked_msg
                self._push_step_live_status(idx, clicked_msg, True)
                return "done", prev_click

            now_p = time.perf_counter()
            elapsed_wait = now_p - wait_start

            if now_p - last_ui_update >= 0.25:
                last_ui_update = now_p
                self._push_step_live_status(idx, res.reason, None)
                if elapsed_wait >= 3.0 and not waiting_shown:
                    waiting_shown = True
                    self.record_bar.set_detail(f"passo {idx + 1} · esperando o botão…")
                # Se a pessoa está mexendo no mouse (ex.: indo clicar em Parar), não puxa de volta
                cur = win32_cursor_pos()
                if abs(cur[0] - last_cursor[0]) + abs(cur[1] - last_cursor[1]) > 6:
                    user_moving_until = now_p + 2.5
                    last_cursor = cur
                elif now_p >= user_moving_until and not self.record_bar.contains(*cur):
                    win32_nudge_hover(step.x, step.y)
                    last_cursor = win32_cursor_pos()

            if step.wait_mode == "wait_until_appear":
                # Esperando sem limite: uma foto (por passo e por repetição) se demorar demais
                if elapsed_wait >= SLOW_PHOTO_AFTER_S and step_key not in slow_photo_taken:
                    slow_photo_taken.add(step_key)
                    self._capture_failure(
                        idx, step, "slow", f"Esperando há {SLOW_PHOTO_AFTER_S:.0f}s. {res.reason}"
                    )
            elif elapsed_wait >= step.timeout_seconds:
                if step.wait_mode == "skip_after_timeout":
                    skip_msg = f"Pulado após {step.timeout_seconds:.0f}s (Tela não apareceu)"
                    step.last_status = skip_msg
                    self._push_step_live_status(idx, skip_msg, False)
                    if skip_photos.get(step_key, 0) < MAX_SKIP_PHOTOS_PER_STEP:
                        skip_photos[step_key] = skip_photos.get(step_key, 0) + 1
                        self._capture_failure(idx, step, "skipped", f"{skip_msg}. {res.reason}")
                    return "skipped", prev_click

                stop_msg = f"Parado: o botão do passo {idx + 1} não apareceu em {step.timeout_seconds:.0f}s"
                step.last_status = stop_msg
                self._push_step_live_status(idx, stop_msg, False)
                self._capture_failure(idx, step, "stopped", f"{stop_msg}. {res.reason}")
                self.stop_all()
                self._update_status_ui(f"PARADO NO PASSO {idx + 1}", "#EF4444")
                return "stop", prev_click

            if not self._interruptible_sleep(0.045, token, worker_start):
                return "interrupted", prev_click

        return "interrupted", prev_click

    # ---------- modo ensaio ----------
    def _rehearsal_pass(self, token: int, worker_start: float) -> None:
        with self._steps_lock:
            steps_snapshot = list(self.steps)
        total = len(steps_snapshot)
        found = 0
        clicks = 0
        for idx, step in enumerate(steps_snapshot):
            if self._should_abort(token, worker_start):
                return
            self._eval_js(f"window.setRunningStep && window.setRunningStep({idx}, {total}, 1, 1);")
            self.record_bar.set_detail(f"passo {idx + 1} de {total} (sem clicar)")
            if not step.is_keys:
                self._clear_bar_from(step, self._step_points(step))
            result = self._rehearse_step(idx, step, token, worker_start)
            if result is None:
                return
            if result != "keys":
                clicks += 1
                found += 1 if result == "found" else 0
        self.marker.hide()
        if clicks:
            msg = f"Ensaio concluído: {found} de {clicks} botões estão na tela agora."
            if found < clicks:
                msg += " Os amarelos só aparecem depois dos cliques anteriores — na repetição, o programa espera por eles."
            self._toast(msg, "ok" if found == clicks else "info")
        else:
            self._toast("Ensaio concluído.", "ok")

    def _rehearse_step(self, idx: int, step: StepAction, token: int, worker_start: float) -> Optional[str]:
        """Mostra o que o passo faria. Retorna 'found', 'missing', 'keys' ou None se interrompido."""
        if not self._interruptible_sleep(0.2, token, worker_start):
            return None
        self.marker.hide()

        if step.is_keys:
            if step.key_mode == "text":
                msg = f'Ensaio: digitaria "{short_text(step.key_text, 40)}"'
            else:
                msg = f"Ensaio: apertaria {display_combo(step.key_combo)}" + (
                    f" ×{step.key_repeat}" if step.key_repeat > 1 else ""
                )
            step.last_status = msg
            self._push_step_live_status(idx, msg, True)
            # Com a janela escondida, a barrinha é onde dá para ver o que seria digitado
            self.record_bar.set_detail(msg.replace("Ensaio: ", f"passo {idx + 1}: "))
            return "keys" if self._interruptible_sleep(0.6, token, worker_start) else None

        if not self._move_mouse_to_step_target(step, 0.35, token, worker_start):
            return None

        if step.is_long_click and step.long_click_mode == "ignore_verification":
            ok_found, tx, ty = True, step.x, step.y
        else:
            deadline = time.perf_counter() + 1.2
            res = None
            while True:
                if self._should_abort(token, worker_start):
                    return None
                res = self.vision.verify_step_on_screen(
                    step, encode_live_crop=False, run_live_ocr_check=False, prev=None
                )
                if res.matched or time.perf_counter() >= deadline:
                    break
                if not self._interruptible_sleep(0.06, token, worker_start):
                    return None
            ok_found = bool(res and res.matched)
            tx, ty = (res.target_x, res.target_y) if ok_found else (step.x, step.y)

        win32_set_cursor(tx, ty)
        self.marker.show(tx, ty, step.template_w, step.template_h, "found" if ok_found else "missing")
        if ok_found:
            msg = f"Ensaio: clicaria aqui ({tx}, {ty})"
        else:
            msg = "Ensaio: o botão não está na tela agora (na repetição, esperaria aparecer)"
        step.last_status = msg
        self._push_step_live_status(idx, msg, True if ok_found else None)
        if not self._interruptible_sleep(0.9, token, worker_start):
            return None

        # Arrastar: mostra também onde soltaria
        if step.is_long_click:
            ex = int((step.end_x or step.x) + (tx - step.x))
            ey = int((step.end_y or step.y) + (ty - step.y))
            if abs(ex - tx) + abs(ey - ty) >= 8:
                win32_set_cursor(ex, ey)
                self.marker.show(ex, ey, step.template_w, step.template_h, "drag")
                if not self._interruptible_sleep(0.7, token, worker_start):
                    return None
        return "found" if ok_found else "missing"

    # ==================== EDIÇÃO E INSPETOR DE PASSOS ====================
    def select_step(self, idx: int) -> None:
        with self._steps_lock:
            if 0 <= idx < len(self.steps):
                self.selected_index = idx

    def apply_inspector_payload(self, payload: Dict[str, Any], silent: bool = False) -> None:
        with self._steps_lock:
            # A interface envia o índice junto; evita gravar no passo errado se a
            # seleção mudou entre o clique e a chegada desta chamada.
            idx = payload.get("index")
            if isinstance(idx, int) and 0 <= idx < len(self.steps):
                self.selected_index = idx
            if self.selected_index is None or not (0 <= self.selected_index < len(self.steps)):
                return
            step = self.steps[self.selected_index]
            if step.is_keys:
                self._apply_key_step_payload(step, payload, silent)
            else:
                self._apply_click_step_payload(step, payload, silent)
        self._auto_save_default()
        self._push_full_state()

    @staticmethod
    def _apply_delay_payload(step: StepAction, payload: Dict[str, Any]) -> None:
        new_delay = max(0.02, float(payload.get("delay_before", step.delay_before)))
        if "delay_locked" in payload:
            step.delay_locked = bool(payload.get("delay_locked"))
        elif abs(new_delay - step.delay_before) > 0.0005:
            step.delay_locked = True
        step.delay_before = new_delay

    def _apply_click_step_payload(self, step: StepAction, payload: Dict[str, Any], silent: bool) -> None:
        step.name = str(payload.get("name", "")).strip() or f"Botão #{step.id}"
        step.button_text = str(payload.get("button_text", "")).strip()
        step.use_letters_mode = bool(payload.get("use_letters_mode", True))
        step.replay_mouse_path = bool(payload.get("replay_mouse_path", True))
        step.is_long_click = bool(payload.get("is_long_click", False))
        lcm = str(payload.get("long_click_mode", "start_and_end"))
        step.long_click_mode = lcm if lcm in ("start_and_end", "ignore_verification", "start_only") else "start_and_end"
        step.hold_duration = max(0.0, float(payload.get("hold_duration", 0.0)))
        step.end_x = int(payload.get("end_x", step.x))
        step.end_y = int(payload.get("end_y", step.y))

        btn = str(payload.get("button", "left"))
        step.button = btn if btn in CLICK_LABELS else "left"
        self._apply_delay_payload(step, payload)
        apc = str(payload.get("after_prev_click", step.after_prev_click))
        step.after_prev_click = apc if apc in AFTER_PREV_CLICK_MODES else "auto"
        step.min_confidence = max(30.0, min(99.5, float(payload.get("min_confidence", 74.0))))
        step.color_tolerance = max(2.0, min(180.0, float(payload.get("color_tolerance", 45.0))))
        step.timeout_seconds = max(1.0, float(payload.get("timeout_seconds", 15.0)))
        step.skip_keys_after_skip = bool(payload.get("skip_keys_after_skip", step.skip_keys_after_skip))
        sm = str(payload.get("search_mode", "region"))
        step.search_mode = sm if sm in SEARCH_MODE_LABELS else "region"
        wm = str(payload.get("wait_mode", "wait_until_appear"))
        step.wait_mode = wm if wm in WAIT_MODE_LABELS else "wait_until_appear"

        if not silent:
            step.last_status = "Ajustes salvos com sucesso!"

    def _apply_key_step_payload(self, step: StepAction, payload: Dict[str, Any], silent: bool) -> None:
        old_auto = key_step_title(step.key_mode, step.key_text, step.key_combo, step.key_repeat)
        mode = str(payload.get("key_mode", step.key_mode))
        step.key_mode = mode if mode in ("text", "combo") else "combo"
        step.key_text = str(payload.get("key_text", step.key_text))
        try:
            step.key_repeat = max(1, min(500, int(payload.get("key_repeat", step.key_repeat) or 1)))
        except (TypeError, ValueError):
            step.key_repeat = 1
        combo_error = ""
        raw_combo = str(payload.get("key_combo", step.key_combo) or "")
        if raw_combo.strip():
            try:
                step.key_combo = normalize_combo(raw_combo)
            except ComboError as exc:
                combo_error = str(exc)
        else:
            step.key_combo = ""
        self._apply_delay_payload(step, payload)

        # O nome automático acompanha o conteúdo enquanto o usuário não der outro nome
        name = str(payload.get("name", "")).strip()
        if not name or name == old_auto:
            name = key_step_title(step.key_mode, step.key_text, step.key_combo, step.key_repeat)
        step.name = name

        if combo_error:
            step.last_status = f"Atalho não reconhecido: {combo_error}"
        elif not silent:
            step.last_status = "Ajustes salvos com sucesso!"

    def _make_key_step(
        self, mode: str, text: str, combo: str, repeat: int, delay_before: float, delay_locked: bool = False
    ) -> StepAction:
        return StepAction(
            id=0,
            name=key_step_title(mode, text, combo, repeat),
            x=0,
            y=0,
            delay_before=round(max(0.02, float(delay_before)), 3),
            delay_locked=delay_locked,
            kind="keys",
            key_mode=mode,
            key_text=text,
            key_combo=combo,
            key_repeat=max(1, int(repeat)),
            last_status="Pronto",
        )

    def add_key_step(self, after_idx: Optional[int] = None) -> int:
        """Adiciona um passo de teclado logo depois do passo selecionado (ou no fim)."""
        with self._steps_lock:
            if after_idx is not None and 0 <= after_idx < len(self.steps):
                pos = after_idx + 1
            else:
                pos = len(self.steps)
            step = self._make_key_step("combo", "", "ENTER", 1, 0.3, delay_locked=True)
            self.steps.insert(pos, step)
            self.selected_index = pos
            self._push_undo(("add", step))
        self._auto_save_default()
        self._push_full_state()
        return pos

    def test_key_step_now(self, payload: Dict[str, Any]) -> None:
        """Testa um passo de teclado: dá 3 segundos para o usuário clicar no programa de destino."""
        if self.is_playing or self.is_recording:
            self._show_dialog("Em uso", "Pare a repetição ou a gravação antes de testar um passo.")
            return
        with self._steps_lock:
            idx = payload.get("index")
            if isinstance(idx, int) and 0 <= idx < len(self.steps):
                self.selected_index = idx
            if self.selected_index is None or not (0 <= self.selected_index < len(self.steps)):
                return
            idx = self.selected_index
            step = self.steps[idx]
            if not step.is_keys:
                return
            self._apply_key_step_payload(step, payload, silent=True)
        self._push_full_state()
        for n in (3, 2, 1):
            self._push_step_live_status(idx, f"Clique no programa onde quer digitar — começa em {n}…", None)
            time.sleep(1.0)
        self.stop_event.clear()
        ok, msg = self._execute_key_step(step, self._playback_token, worker_start=0.0)
        step.last_status = msg if ok else f"Falhou: {msg}"
        self._push_step_live_status(idx, step.last_status, ok)

    # ==================== DESFAZER ====================
    def _push_undo(self, entry: Tuple[Any, ...]) -> None:
        self._undo_stack.append(entry)
        if len(self._undo_stack) > UNDO_LIMIT:
            del self._undo_stack[0]

    def _snapshot_undo(self, what: str, done_msg: str, with_settings: bool = False) -> Tuple[Any, ...]:
        """Guarda a lista inteira como está agora (chamar com _steps_lock)."""
        settings = (
            (self.infinite_loop, self.repeat_count, self.loop_interval, self._saved_sig) if with_settings else None
        )
        return ("restore", what, done_msg, list(self.steps), self.selected_index, settings)

    def _undo_toast(self, message: str) -> None:
        """Aviso na tela com o botão Desfazer."""
        self._eval_js(f"window.showUndoToast && window.showUndoToast({json.dumps(message, ensure_ascii=False)});")

    def _undo_state(self) -> Dict[str, Any]:
        if not self._undo_stack:
            return {"available": False, "label": ""}
        op = self._undo_stack[-1]
        if op[0] == "delete":
            label = f"Desfazer: excluir passo {op[1] + 1}"
        elif op[0] == "clear":
            label = f"Desfazer: limpar {len(op[1])} passo(s)"
        elif op[0] == "move":
            label = "Desfazer: mudar a ordem"
        elif op[0] == "restore":
            label = f"Desfazer: {op[1]}"
        else:
            label = "Desfazer: adicionar passo"
        return {"available": True, "label": label}

    @staticmethod
    def _index_of(steps: List[StepAction], step: StepAction) -> int:
        for i, s in enumerate(steps):
            if s is step:
                return i
        return -1

    def undo_last(self) -> None:
        if self.is_playing:
            self._toast("Pare a repetição antes de desfazer.", "warn")
            return
        with self._steps_lock:
            if not self._undo_stack:
                msg, kind = "Nada para desfazer.", "info"
            else:
                op = self._undo_stack.pop()
                kind = "ok"
                if op[0] == "delete":
                    _, idx, step = op
                    pos = max(0, min(idx, len(self.steps)))
                    self.steps.insert(pos, step)
                    self.selected_index = pos
                    msg = f"Passo {pos + 1} restaurado."
                elif op[0] == "clear":
                    restored = list(op[1])
                    self.steps = restored + self.steps
                    self.selected_index = 0 if self.steps else None
                    msg = f"{len(restored)} passo(s) restaurado(s)."
                elif op[0] == "move":
                    _, step, old_idx = op
                    cur = self._index_of(self.steps, step)
                    if cur >= 0:
                        del self.steps[cur]
                        pos = max(0, min(old_idx, len(self.steps)))
                        self.steps.insert(pos, step)
                        self.selected_index = pos
                    msg = "Ordem restaurada."
                elif op[0] == "restore":
                    _, _, msg, old_steps, old_sel, settings = op
                    self.steps = list(old_steps)
                    self.selected_index = old_sel if old_sel is not None and old_sel < len(self.steps) else None
                    if settings is not None:
                        self.infinite_loop, self.repeat_count, self.loop_interval, self._saved_sig = settings
                else:
                    _, step = op
                    cur = self._index_of(self.steps, step)
                    if cur >= 0:
                        del self.steps[cur]
                        self.selected_index = min(cur, len(self.steps) - 1) if self.steps else None
                    msg = "O passo adicionado foi removido."
        self._auto_save_default()
        self._push_full_state()
        self._toast(msg, kind)

    def reread_ocr_selected_step(self) -> None:
        with self._steps_lock:
            if self.selected_index is None or not (0 <= self.selected_index < len(self.steps)):
                return
            step = self.steps[self.selected_index]
            txt = read_button_letters_ocr(b64_to_pil(step.template_b64))
            if txt:
                step.button_text = txt
                step.last_status = f'Letras detectadas por OCR: "{txt}"'
            else:
                step.last_status = "O reconhecimento já usa o Mapa de Contorno + Letras completo."
        self._push_full_state()

    def test_selected_step_now(self, payload: Dict[str, Any], click_if_found: bool = False) -> None:
        if self.is_playing:
            self._show_dialog("Em Reprodução", "Aguarde ou pare a repetição atual antes de testar um passo individual.")
            return

        with self._steps_lock:
            if self.selected_index is None or not (0 <= self.selected_index < len(self.steps)):
                self._show_dialog("Selecione um Passo", "Selecione um passo na lista primeiro.")
                return

            self.apply_inspector_payload(payload, silent=True)
            step = self.steps[self.selected_index]

        self.stop_event.clear()
        self._move_mouse_to_step_target(step, speed_factor=0.0, token=self._playback_token)
        time.sleep(0.06)

        if step.is_long_click and step.long_click_mode == "ignore_verification":
            if click_if_found:
                _, msg_exec = self._execute_long_click_step(step, step.x, step.y, speed_factor=0.25, token=self._playback_token)
                step.last_status = f"{msg_exec} [Sem Verificação]"
                self._push_step_live_status(self.selected_index, step.last_status, True)
            else:
                step.last_status = f"Pronto para arrastar ({step.x}, {step.y}) ➔ ({step.end_x}, {step.end_y}) [Sem Verificação]"
                self._push_step_live_status(self.selected_index, step.last_status, True)
            return

        res = self.vision.verify_step_on_screen(step, encode_live_crop=True, run_live_ocr_check=True)
        step.last_match_score = res.template_score
        step.last_letters_score = res.letters_score
        step.last_color_score = res.color_score
        step.last_live_b64 = res.live_crop_b64
        step.last_live_hex = res.current_hex
        step.last_status = res.reason

        scores_txt = (
            f"Visão: {res.template_score:.0f}%  |  "
            f"Contorno/Letras: {res.letters_score:.0f}%  |  "
            f"Cor: {res.color_score:.0f}% (dif={res.color_diff:.0f})"
        )
        self._push_step_live_status(
            self.selected_index,
            res.reason,
            res.matched,
            scores_text=scores_txt,
            live_b64=res.live_crop_b64,
        )

        if click_if_found:
            if res.matched:
                if step.is_long_click:
                    _, msg_exec = self._execute_long_click_step(step, res.target_x, res.target_y, speed_factor=0.25, token=self._playback_token)
                    step.last_status = msg_exec
                    self._push_step_live_status(self.selected_index, msg_exec, True)
                else:
                    win32_click(res.target_x, res.target_y, step.button)
            else:
                self._show_dialog(
                    "Botão Não Confirmado — Clique Bloqueado",
                    f"O mouse foi movido até ({step.x}, {step.y}), mas não clicou porque o botão esperado não foi confirmado.\n\nMotivo:\n{res.reason}",
                )

    def move_selected_step(self, delta: int, idx: Optional[int] = None) -> None:
        with self._steps_lock:
            if idx is not None and 0 <= idx < len(self.steps):
                self.selected_index = idx
            if self.selected_index is None:
                return
            new_idx = self.selected_index + delta
            if 0 <= new_idx < len(self.steps):
                moved = self.steps[self.selected_index]
                self._push_undo(("move", moved, self.selected_index))
                self.steps[self.selected_index], self.steps[new_idx] = (
                    self.steps[new_idx],
                    self.steps[self.selected_index],
                )
                self.selected_index = new_idx
        self._auto_save_default()
        self._push_full_state()

    def delete_selected_step(self, idx: Optional[int] = None) -> None:
        if self.is_playing:
            self._show_dialog("Em Reprodução", "Pare a repetição antes de excluir passos.")
            return
        with self._steps_lock:
            if idx is not None and 0 <= idx < len(self.steps):
                self.selected_index = idx
            if self.selected_index is None or not (0 <= self.selected_index < len(self.steps)):
                return
            removed = self.steps.pop(self.selected_index)
            self._push_undo(("delete", self.selected_index, removed))
            self.selected_index = min(self.selected_index, len(self.steps) - 1) if self.steps else None
        self._auto_save_default()
        self._push_full_state()

    def clear_steps_confirmed(self) -> None:
        self.stop_all()
        with self._steps_lock:
            if self.steps:
                self._push_undo(("clear", list(self.steps)))
            self.steps = []
            self.selected_index = None
        self._auto_save_default()
        self._push_full_state()

    # ==================== SALVAMENTO ATÔMICO E CARREGAMENTO ====================
    def _auto_save_default(self) -> None:
        try:
            self._save_to_path(get_data_dir() / "ultima_gravacao.json", {"saved_sig": self._saved_sig})
        except Exception as exc:
            log.warning("Falha no auto-save: %s", exc)

    def _content_sig(self) -> str:
        """Resumo do conteúdo dos passos (sem o que muda sozinho, como a numeração)."""
        with self._steps_lock:
            data = [{k: v for k, v in s.to_dict().items() if k not in ("id", "letters_map_b64")} for s in self.steps]
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()

    def has_unsaved_steps(self) -> bool:
        """True se os passos atuais não estão guardados em nenhum arquivo escolhido pela pessoa."""
        with self._steps_lock:
            return bool(self.steps) and self._content_sig() != self._saved_sig

    def _save_to_path(self, path: Path, extra: Optional[Dict[str, Any]] = None) -> None:
        """Salva a gravação atomicamente para prevenir corrupção em desligamentos inesperados."""
        with self._steps_lock:
            payload = {
                "app": "SmartMacro Vision",
                "version": "3.0",
                "infinite_loop": bool(self.infinite_loop),
                "repeat_count": int(self.repeat_count),
                "loop_interval": float(self.loop_interval),
                "steps": [s.to_dict() for s in self.steps],
                **(extra or {}),
            }
        content = json.dumps(payload, indent=2, ensure_ascii=False)
        temp_file = path.with_suffix(".tmp")
        temp_file.write_text(content, encoding="utf-8")
        temp_file.replace(path)

    def _load_from_path(self, path: Path, silent: bool = False) -> None:
        # Lê tudo antes de mexer nos passos atuais: um arquivo errado não pode apagá-los
        not_a_recording = ValueError(f"\"{path.name}\" não é uma gravação do MacroAutomacao.")
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:  # JSON quebrado ou arquivo de outro tipo
            raise not_a_recording from exc
        if not isinstance(raw, dict) or not isinstance(raw.get("steps"), list):
            raise not_a_recording
        try:
            loaded_steps = [StepAction.from_dict(item) for item in raw["steps"]]
            infinite = bool(raw.get("infinite_loop", True))
            repeat = int(raw.get("repeat_count", 10))
            interval = float(raw.get("loop_interval", 0.3))
        except Exception as exc:
            raise not_a_recording from exc
        for s in loaded_steps:
            try:
                s.ensure_runtime_cache()
            except Exception:
                pass

        with self._steps_lock:
            had_steps = bool(self.steps)
            if not silent and had_steps:
                self._push_undo(self._snapshot_undo(
                    "abrir outra gravação", "A gravação que estava antes voltou.", with_settings=True
                ))
            self.infinite_loop, self.repeat_count, self.loop_interval = infinite, repeat, interval
            self.steps = loaded_steps
            self.selected_index = 0 if self.steps else None
            # Na abertura do programa, a gravação automática diz se os passos já estavam em arquivo
            self._saved_sig = str(raw.get("saved_sig", "")) if silent else self._content_sig()

        if not silent:
            self._auto_save_default()  # se fechar agora, reabre com esta gravação
            self._push_full_state()
            self._update_status_ui(f"Carregado: {path.name} ({len(self.steps)} passos)", "#3B82F6")
            if had_steps:
                self._undo_toast(f"Aberta: {path.name}")

    def save_recording_dialog(self) -> bool:
        """Retorna True se a pessoa escolheu um arquivo e a gravação foi salva."""
        if not self.is_licensed:
            self._eval_js("window.openLicenseModal && window.openLicenseModal(true);")
            return False
        with self._steps_lock:
            if not self.steps:
                self._show_dialog("Sem Passos", "Não há passos gravados para salvar.")
                return False
        try:
            import webview

            dialog_type = getattr(webview, "FileDialog", None)
            save_mode = dialog_type.SAVE if dialog_type else webview.SAVE_DIALOG
            res = self.window.create_file_dialog(
                save_mode,
                directory=str(get_app_dir()),
                save_filename="minha_automacao.json",
                file_types=("Gravação MacroAutomacao (*.json)",),
            )
            if res:
                target = res[0] if isinstance(res, (list, tuple)) else str(res)
                if target:
                    if not target.lower().endswith(".json"):
                        target += ".json"
                    with self._steps_lock:
                        self._save_to_path(Path(target))
                        self._saved_sig = self._content_sig()
                    self._auto_save_default()
                    self._toast(f"Gravação salva: {Path(target).name}", "ok")
                    return True
        except Exception as exc:
            self._show_dialog("Erro ao Salvar", str(exc))
        return False

    def save_then_load_dialog(self) -> None:
        """Opção "Salvar antes" ao abrir outra gravação: só abre se realmente salvou."""
        if self.save_recording_dialog():
            self.load_recording_dialog()

    def load_recording_dialog(self) -> None:
        if not self.is_licensed:
            self._eval_js("window.openLicenseModal && window.openLicenseModal(true);")
            return
        if self.is_playing or self.is_recording or self.is_processing_recording:
            self._toast("Pare a repetição ou a gravação antes de abrir outra.", "warn")
            return
        try:
            import webview

            dialog_type = getattr(webview, "FileDialog", None)
            open_mode = dialog_type.OPEN if dialog_type else webview.OPEN_DIALOG
            res = self.window.create_file_dialog(
                open_mode,
                directory=str(get_app_dir()),
                allow_multiple=False,
                file_types=("Gravação MacroAutomacao (*.json)",),
            )
            if res:
                target = res[0] if isinstance(res, (list, tuple)) else str(res)
                if target and Path(target).exists():
                    self._load_from_path(Path(target), silent=False)
        except Exception as exc:
            self._show_dialog("Não foi possível abrir", str(exc))

    # ==================== AUTO-UPDATER VIA GITHUB ====================
    def trigger_update_check(self, silent: bool = False) -> None:
        if not silent:
            self._update_status_ui("Consultando GitHub...", "#F59E0B")

        def _worker() -> None:
            res = check_for_updates(self.app_version)
            self._last_update_res = res
            if res.has_update:
                self._update_status_ui(f"Nova versão v{res.remote_version} encontrada!", "#22C55E")
                lv = json.dumps(res.local_version)
                rv = json.dumps(res.remote_version)
                cl = json.dumps(res.changelog or "", ensure_ascii=False)
                au = "true" if silent else "false"
                self._eval_js(f"window.openUpdateModalUI && window.openUpdateModalUI({lv}, {rv}, {cl}, {au});")
            else:
                if not silent:
                    if res.error:
                        self._show_dialog(
                            "Verificação de Atualização (GitHub)",
                            f"Versão instalada: v{self.app_version}\nRepositório: {GITHUB_REPO_URL}\n\nStatus: {res.error}",
                        )
                    else:
                        self._update_status_ui(f"v{self.app_version} é a mais recente", "#22C55E")
                        self._show_dialog(
                            "MacroAutomacao Atualizado",
                            f"Você já está usando a versão mais recente (v{self.app_version}).\n\nRepositório oficial:\n{GITHUB_REPO_URL}",
                        )

        threading.Thread(target=_worker, daemon=True).start()

    def start_update_download(self) -> None:
        res = self._last_update_res
        if res is None or not res.has_update:
            return

        def _on_prog(pct: float, msg: str) -> None:
            m_json = json.dumps(msg, ensure_ascii=False)
            self._eval_js(f"window.updateDownloadProgressUI && window.updateDownloadProgressUI({pct}, {m_json}, false);")

        def _dl_worker() -> None:
            ok, message = download_and_install_update(res, progress_cb=_on_prog)
            if ok:
                self.close()
            else:
                m_json = json.dumps(message, ensure_ascii=False)
                self._eval_js(f"window.updateDownloadProgressUI && window.updateDownloadProgressUI(0, {m_json}, true);")

        threading.Thread(target=_dl_worker, daemon=True).start()

    def _on_window_closing(self) -> None:
        """Chamado pelo WebView2 quando o usuário clica no botão 'X' de fechar a janela."""
        self._is_closing = True
        threading.Thread(target=self._cleanup_on_exit, daemon=True).start()

    def _cleanup_on_exit(self) -> None:
        """Desinstala todos os hooks do Windows de forma síncrona e encerra threads com segurança."""
        with self._closing_lock:
            if getattr(self, "_is_closing_cleaned", False):
                return
            self._is_closing_cleaned = True
            self._is_closing = True

        log.info("Encerrando aplicação e liberando hooks do sistema...")
        with self._playback_lock:
            self._playback_token += 1
            self.stop_event.set()
            self.is_playing = False
        self.is_recording = False
        self.creator.shutdown()
        self.record_bar.hide()

        self._stop_mouse_listener()
        self._stop_keyboard_listener()

        try:
            self._action_queue.put_nowait("__exit__")
        except Exception:
            pass

        try:
            self._click_event_queue.put_nowait("__exit__")
        except Exception:
            pass
        log.info("Hooks desinstalados e encerramento limpo concluído.")

    def close(self) -> None:
        self._is_closing = True
        self.creator.shutdown()  # solta as teclas que o macro estiver segurando antes de sair
        threading.Thread(target=self._cleanup_on_exit, daemon=True).start()
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
        time.sleep(0.06)
        os._exit(0)

    def run(self) -> None:
        import webview
        from ui_webview import WEBVIEW_HTML

        self._start_global_listeners()
        api = MacroWebViewAPI(self)
        bg = THEMES.get(self.current_theme_key, THEMES["dark_modern"])["bg_main"]
        self.window = webview.create_window(
            self.window_title,
            html=WEBVIEW_HTML,
            js_api=api,
            width=1040,
            height=760,
            min_size=(620, 560),
            background_color=bg,
        )
        self.window.events.closing += self._on_window_closing
        try:
            webview.start(debug=False)
        finally:
            self._cleanup_on_exit()


def main() -> None:
    setup_logging()
    log.info("Iniciando MacroAutomacao v%s", get_local_version())
    instance = SingleInstance(get_data_dir())
    if not instance.acquire_or_show_other():
        log.info("O programa já estava aberto: esta segunda cópia foi fechada.")
        sys.exit(0)
    try:
        app = MacroWebViewApp()
        app.run()
    except Exception as exc:
        log.exception("Falha na inicialização do WebView2: %s", exc)
        print(f"[ERRO]: Não foi possível abrir o WebView2 ({exc}).")
        print("Certifique-se de que o Microsoft Edge WebView2 Runtime está instalado.")
    finally:
        sys.exit(0)


if __name__ == "__main__":
    main()
