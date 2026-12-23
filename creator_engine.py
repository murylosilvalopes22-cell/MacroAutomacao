"""
Criador — o motor
=================
Executa um macro desenhado em blocos ligados por setas.

    macro = {name, eyes: [...], nodes: [{id, type, x, y, p}], edges: [{from, port, to}]}

O bloco principal é o SEGUIR: mantém uma coisa (a barra) em cima de outra (o peixe),
segurando e soltando uma tecla. Ele aprende sozinho a força da barra enquanto joga.

O motor não fala direto com o Windows: tudo passa por um objeto `io` (ver creator.py),
o que permite testar com um jogo simulado.
"""

from __future__ import annotations

import random
import re
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from creator_vision import Found, find, group_rects
from keyboard_input import display_combo, normalize_combo

SCHEMA_VERSION = 1

MOUSE_KEYS = {
    "MOUSE_LEFT": "Botão esquerdo do mouse",
    "MOUSE_RIGHT": "Botão direito do mouse",
    "MOUSE_MIDDLE": "Botão do meio do mouse",
}

# Saídas de cada bloco: (porta, texto mostrado na interface)
PORTS: Dict[str, Tuple[str, ...]] = {
    "start": ("out",),
    "wait_until": ("ok", "timeout"),
    "if": ("yes", "no"),
    "follow": ("done", "timeout"),
    "key": ("out",),
    "click": ("out", "miss"),
    "text": ("out",),
    "wait": ("out",),
    "loop": ("body", "done"),
    "counter": ("out",),
    "notify": ("out",),
    "stop": (),
}

TITLES = {
    "start": "Início", "wait_until": "Esperar até", "if": "Decidir", "follow": "Seguir",
    "key": "Tecla", "click": "Clicar", "text": "Digitar", "wait": "Esperar tempo",
    "loop": "Repetir", "counter": "Contador", "notify": "Avisar", "stop": "Parar",
}


class CreatorError(ValueError):
    """Problema no macro, com mensagem pronta para mostrar à pessoa."""


class Stopped(Exception):
    """A pessoa mandou parar."""


# ==================== VALIDAÇÃO ====================
def _num(v: Any, default: float, lo: float, hi: float) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    if f != f:
        return default
    return min(hi, max(lo, f))


def _int(v: Any, default: int, lo: int, hi: int) -> int:
    return int(round(_num(v, default, lo, hi)))


def _pick(v: Any, options: Tuple[str, ...], default: str) -> str:
    return v if isinstance(v, str) and v in options else default


def _text(v: Any, limit: int, default: str = "") -> str:
    return v[:limit] if isinstance(v, str) else default


def _win(v: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(v, dict):
        return None
    return {
        "exe": _text(v.get("exe"), 200), "cls": _text(v.get("cls"), 256), "title": _text(v.get("title"), 512),
        "x": _int(v.get("x"), 0, -100000, 100000), "y": _int(v.get("y"), 0, -100000, 100000),
    }


def _area(v: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(v, dict):
        return None
    w, h = _int(v.get("w"), 0, 0, 20000), _int(v.get("h"), 0, 0, 20000)
    if w < 2 or h < 2:
        return None
    return {"x": _int(v.get("x"), 0, -100000, 100000), "y": _int(v.get("y"), 0, -100000, 100000),
            "w": w, "h": h, "win": _win(v.get("win"))}


def _point(v: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(v, dict) or "x" not in v or "y" not in v:
        return None
    return {"x": _int(v["x"], 0, -100000, 100000), "y": _int(v["y"], 0, -100000, 100000), "win": _win(v.get("win"))}


def _b64(v: Any, limit: int = 12_000_000) -> str:
    if not isinstance(v, str) or len(v) > limit:
        return ""
    v = v.split(",", 1)[-1]
    return v if re.fullmatch(r"[A-Za-z0-9+/=]*", v) else ""


def _key(v: Any, default: str = "") -> str:
    s = str(v or "").strip()
    if s in MOUSE_KEYS:
        return s
    if not s:
        return default
    try:
        return normalize_combo(s)
    except ValueError:
        return default


def key_label(key: str) -> str:
    if not key:
        return "tecla"
    return MOUSE_KEYS.get(key) or display_combo(key)


def normalize_eye(raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    colors = [c.lower() for c in raw.get("colors") or [] if isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c)]
    return {
        "id": _text(raw.get("id"), 40) or uuid.uuid4().hex[:8],
        "name": _text(raw.get("name"), 60).strip() or "Olho",
        "kind": _pick(raw.get("kind"), ("color", "image"), "color"),
        "area": _area(raw.get("area")),
        "colors": colors[:8],
        "tol": _num(raw.get("tol"), 10, 1, 60),
        "min_size": _int(raw.get("min_size"), 12, 1, 1_000_000),
        "pieces": _pick(raw.get("pieces"), ("join", "largest"), "join"),
        "image_b64": _b64(raw.get("image_b64")),
        "min_conf": _num(raw.get("min_conf"), 70, 20, 99),
        "snap_b64": _b64(raw.get("snap_b64")),
    }


def _cond(raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    return {
        "what": _pick(raw.get("what"), ("see", "gone", "measure", "relation", "counter"), "see"),
        "eye": _text(raw.get("eye"), 40),
        "measure": _pick(raw.get("measure"), ("fill", "x", "y", "w", "h"), "fill"),
        "op": _pick(raw.get("op"), ("<", ">", "="), "<"),
        "value": _num(raw.get("value"), 50, -1e9, 1e9),
        "rel": _pick(raw.get("rel"), ("inside", "outside", "above", "below", "left", "right"), "inside"),
        "other": _text(raw.get("other"), 40),
        "counter": _text(raw.get("counter"), 40).strip() or "contador",
    }


def _params(kind: str, p: Any) -> Dict[str, Any]:
    p = p if isinstance(p, dict) else {}
    if kind == "wait_until":
        return {"cond": _cond(p.get("cond")), "stable": _num(p.get("stable"), 0.1, 0, 30),
                "timeout": _num(p.get("timeout"), 0, 0, 86400)}
    if kind == "if":
        return {"cond": _cond(p.get("cond"))}
    if kind == "follow":
        return {
            "mover": _text(p.get("mover"), 40), "goal": _text(p.get("goal"), 40),
            "mode": _pick(p.get("mode"), ("hold", "two"), "hold"),
            "push": _pick(p.get("push"), ("up", "down", "left", "right"), "up"),
            "key": _key(p.get("key"), "MOUSE_LEFT"), "key2": _key(p.get("key2"), ""),
            "slack": _num(p.get("slack"), 10, 0, 90), "delay_ms": _num(p.get("delay_ms"), 40, 0, 400),
            "end_eye": _text(p.get("end_eye"), 40), "lost": _num(p.get("lost"), 0.8, 0.1, 60),
            "max": _num(p.get("max"), 0, 0, 86400),
        }
    if kind == "key":
        return {"key": _key(p.get("key"), "SPACE"), "action": _pick(p.get("action"), ("tap", "hold", "down", "up"), "tap"),
                "secs": _num(p.get("secs"), 1.0, 0.01, 3600), "times": _int(p.get("times"), 1, 1, 10000),
                "gap": _num(p.get("gap"), 0.1, 0, 60)}
    if kind == "click":
        return {"at": _pick(p.get("at"), ("eye", "point"), "eye"), "eye": _text(p.get("eye"), 40),
                "point": _point(p.get("point")),
                "button": _pick(p.get("button"), ("left", "right", "middle", "double", "move"), "left"),
                "dx": _int(p.get("dx"), 0, -5000, 5000), "dy": _int(p.get("dy"), 0, -5000, 5000)}
    if kind == "text":
        return {"text": _text(p.get("text"), 5000)}
    if kind == "wait":
        a = _num(p.get("min"), 1.0, 0, 86400)
        return {"min": a, "max": max(a, _num(p.get("max"), a, 0, 86400))}
    if kind == "loop":
        return {"times": _int(p.get("times"), 0, 0, 1_000_000)}
    if kind == "counter":
        return {"name": _text(p.get("name"), 40).strip() or "contador", "op": _pick(p.get("op"), ("add", "set"), "add"),
                "value": _num(p.get("value"), 1, -1e9, 1e9)}
    if kind == "notify":
        return {"text": _text(p.get("text"), 200) or "Aviso do macro", "beep": bool(p.get("beep", True))}
    return {}


def normalize_macro(raw: Any) -> Dict[str, Any]:
    """Confere e completa um macro vindo da interface ou de um arquivo."""
    if not isinstance(raw, dict) or not isinstance(raw.get("nodes"), list):
        raise CreatorError("Este arquivo não é um macro do Criador.")
    if _int(raw.get("version"), 1, 0, 1_000_000) > SCHEMA_VERSION:
        raise CreatorError("Este macro foi feito em uma versão mais nova do programa. Atualize para abrir.")
    eyes: List[Dict[str, Any]] = []
    for e in (raw.get("eyes") if isinstance(raw.get("eyes"), list) else [])[:100]:
        eye = normalize_eye(e)
        if all(eye["id"] != o["id"] for o in eyes):
            eyes.append(eye)
    nodes: List[Dict[str, Any]] = []
    seen = set()
    for n in raw["nodes"][:500]:
        if not isinstance(n, dict) or n.get("type") not in PORTS:
            continue
        nid = _text(n.get("id"), 40) or uuid.uuid4().hex[:8]
        if nid in seen or (n["type"] == "start" and any(o["type"] == "start" for o in nodes)):
            continue
        seen.add(nid)
        nodes.append({"id": nid, "type": n["type"], "x": _num(n.get("x"), 0, -1e5, 1e5),
                      "y": _num(n.get("y"), 0, -1e5, 1e5), "p": _params(n["type"], n.get("p"))})
    if not any(n["type"] == "start" for n in nodes):
        nodes.insert(0, {"id": uuid.uuid4().hex[:8], "type": "start", "x": 0.0, "y": 0.0, "p": {}})
        seen.add(nodes[0]["id"])
    kinds = {n["id"]: n["type"] for n in nodes}
    edges: List[Dict[str, str]] = []
    used = set()
    for e in raw.get("edges") if isinstance(raw.get("edges"), list) else []:
        if not isinstance(e, dict):
            continue
        a, port, b = e.get("from"), e.get("port"), e.get("to")
        if a not in kinds or b not in kinds or kinds[b] == "start" or port not in PORTS[kinds[a]] or (a, port) in used:
            continue
        used.add((a, port))
        edges.append({"from": a, "port": port, "to": b})
    return {
        "version": SCHEMA_VERSION,
        "id": _text(raw.get("id"), 40) if re.fullmatch(r"[A-Za-z0-9_-]{4,40}", str(raw.get("id") or "")) else uuid.uuid4().hex[:12],
        "name": _text(raw.get("name"), 80).strip() or "Macro sem nome",
        "eyes": eyes, "nodes": nodes, "edges": edges,
    }


def _eye_problem(eyes: Dict[str, Dict[str, Any]], eid: str, what: str) -> Optional[str]:
    if not eid:
        return f"Escolha {what}."
    eye = eyes.get(eid)
    if eye is None:
        return f"O olho escolhido para {what} foi apagado."
    if eye["kind"] == "color" and not eye["colors"]:
        return f'O olho "{eye["name"]}" ainda não tem uma cor.'
    if eye["kind"] == "image" and not eye["image_b64"]:
        return f'O olho "{eye["name"]}" ainda não tem uma imagem.'
    return None


def check_macro(m: Dict[str, Any]) -> List[Dict[str, str]]:
    """O que falta para poder rodar. Só olha os blocos que têm caminho desde o Início."""
    eyes = {e["id"]: e for e in m["eyes"]}
    nodes = {n["id"]: n for n in m["nodes"]}
    out: Dict[str, List[str]] = {}
    for e in m["edges"]:
        out.setdefault(e["from"], []).append(e["to"])
    start = next(n["id"] for n in m["nodes"] if n["type"] == "start")
    problems: List[Dict[str, str]] = []
    if not out.get(start):
        return [{"node": start, "msg": "Ligue o Início ao primeiro bloco."}]
    todo, reach = [start], set()
    while todo:
        nid = todo.pop()
        if nid not in reach:
            reach.add(nid)
            todo.extend(out.get(nid, []))
    for nid in (n["id"] for n in m["nodes"] if n["id"] in reach):
        n, p = nodes[nid], nodes[nid]["p"]
        msgs: List[Optional[str]] = []
        cond = p.get("cond")
        if cond and cond["what"] != "counter":
            msgs.append(_eye_problem(eyes, cond["eye"], "o que ele deve ver"))
            if cond["what"] == "relation":
                msgs.append(_eye_problem(eyes, cond["other"], "o segundo olho"))
        if n["type"] == "follow":
            msgs += [_eye_problem(eyes, p["mover"], "o que você controla"), _eye_problem(eyes, p["goal"], "o que ele deve seguir")]
            if p["mover"] and p["mover"] == p["goal"]:
                msgs.append("Os dois olhos do Seguir precisam ser diferentes.")
            if p["end_eye"]:
                msgs.append(_eye_problem(eyes, p["end_eye"], "o fim do Seguir"))
            if p["mode"] == "two" and not p["key2"]:
                msgs.append("Escolha a segunda tecla.")
        if n["type"] == "click":
            if p["at"] == "eye":
                msgs.append(_eye_problem(eyes, p["eye"], "onde clicar"))
            elif not p["point"]:
                msgs.append("Marque na tela onde clicar.")
        if n["type"] == "text" and not p["text"]:
            msgs.append("Escreva o texto.")
        msg = next((x for x in msgs if x), None)
        if msg:
            problems.append({"node": nid, "msg": msg})
    return problems


# ==================== CONTROLE DO "SEGUIR" ====================
class Track:
    """Estima posição e velocidade a partir de medidas com um pouco de tremor."""

    def __init__(self, alpha: float, beta: float) -> None:
        self.alpha, self.beta = alpha, beta
        self.p: Optional[float] = None
        self.v = 0.0
        self.t = 0.0

    def step(self, t: float, z: float, accel: float = 0.0, jump: float = 1e9) -> Optional[float]:
        """Retorna o quanto a previsão errou na velocidade (None se recomeçou)."""
        dt = t - self.t
        if self.p is None or dt <= 0 or dt > 0.3:
            self.p, self.t = z, t
            self.v = 0.0
            return None
        self.t = t
        pred = self.p + self.v * dt + 0.5 * accel * dt * dt
        r = z - pred
        if abs(r) > jump:  # batida na ponta ou salto: a velocidade antiga não vale mais
            self.v = (z - self.p) / dt * 0.5
            self.p = z
            return None
        dv = self.beta * r / dt
        self.p = pred + self.alpha * r
        self.v += accel * dt + dv
        return dv


class FollowController:
    """
    Decide se aperta ou solta. Posições em pixels ao longo do trilho, já viradas de modo que
    apertar DIMINUI a posição.

    A barra tem peso: não basta "está embaixo, aperta", ela passa do ponto. O controle calcula
    onde a barra pararia se freasse agora (v² / 2a) e age antes. A força de apertar e a de soltar
    são aprendidas durante o uso, porque cada jogo tem a sua.
    """

    START = 0.8  # força inicial suposta, em trilhos por segundo²

    def __init__(self, length: float, delay: float = 0.04, slack: float = 0.1, two_keys: bool = False) -> None:
        self.length = max(20.0, float(length))
        self.delay = delay
        self.slack = slack
        self.two = two_keys
        base = self.START * self.length
        self.a_push = base
        self.a_free = base
        self.mover = Track(0.6, 0.25)
        self.goal = Track(0.6, 0.15)
        self.action = 0  # 1 = aperta, 0 = solta, -1 = segunda tecla
        self._changed = 0.0

    def _accel(self) -> float:
        if self.two:
            return 0.0
        return -self.a_push if self.action == 1 else self.a_free

    def update(self, t: float, m: float, g: float, size: float, at_edge: bool = False) -> int:
        dt = t - self.mover.t
        dv = self.mover.step(t, m, 0.0 if at_edge else self._accel(), jump=0.06 * self.length)
        # Aprende a força: só longe das pontas e depois que o último toque fez efeito
        if dv is not None and not self.two and not at_edge and 0 < dt < 0.1 and t - self._changed > self.delay + 0.02:
            lo, hi = 0.15 * self.length, 15.0 * self.length
            if self.action == 1:
                self.a_push = min(hi, max(lo, self.a_push - 0.08 * dv / dt))
            else:
                self.a_free = min(hi, max(lo, self.a_free + 0.08 * dv / dt))
        self.goal.step(t, g, 0.0, jump=0.25 * self.length)

        mv, gv = self.mover.v, 0.7 * self.goal.v
        d = self.delay
        x = (self.mover.p + mv * d + 0.5 * self._accel() * d * d) - (self.goal.p + gv * d)
        v = mv + self._accel() * d - gv
        band = self.slack * max(4.0, size) / 2
        if self.two:
            ahead = x + v * 0.05
            want = 1 if ahead > band else (-1 if ahead < -band else 0)
            if want == 0 and self.action and self.action * ahead > band * 0.4:
                want = self.action
        else:
            stop = x - v * v / (2 * self.a_free) if v < 0 else x + v * v / (2 * self.a_push)
            # Dentro da folga mantém o que está fazendo: menos toques, movimento mais suave
            want = self.action if abs(stop) < band * 0.35 else (1 if stop > 0 else 0)
        if want != self.action:
            self.action = want
            self._changed = t
        return want


class FollowStats:
    """Resumo do Seguir para a pessoa ajustar o macro."""

    def __init__(self) -> None:
        self.t0: Optional[float] = None
        self.last = 0.0
        self.total = 0.0
        self.inside = 0.0
        self.frames = 0
        self.presses = 0
        self.samples: List[Tuple[float, float, float, float]] = []

    def add(self, t: float, m: float, g: float, size: float, inside: bool) -> None:
        if self.t0 is None:
            self.t0 = self.last = t
        dt = min(0.2, t - self.last)
        self.last = t
        self.total += dt
        self.inside += dt if inside else 0.0
        self.frames += 1
        self.samples.append((t - self.t0, m, g, size))
        if len(self.samples) > 6000:
            self.samples = self.samples[::2]

    @property
    def percent(self) -> int:
        return int(round(100 * self.inside / self.total)) if self.total > 0 else 0

    def report(self) -> Dict[str, Any]:
        step = max(1, len(self.samples) // 240)
        return {
            "secs": round(self.total, 1), "inside": self.percent, "presses": self.presses,
            "fps": int(round(self.frames / self.total)) if self.total > 0 else 0,
            "samples": [[round(a, 2), round(b, 1), round(c, 1), round(d, 1)] for a, b, c, d in self.samples[::step]],
        }


# ==================== EXECUÇÃO ====================
class FlowRunner:
    """Percorre os blocos. `io` faz as capturas, as teclas, o relógio e as esperas."""

    POLL = 0.03

    def __init__(self, macro: Dict[str, Any], io: Any, on_status: Optional[Callable[[str, str], None]] = None) -> None:
        self.m = normalize_macro(macro)
        self.io = io
        self.eyes = {e["id"]: e for e in self.m["eyes"]}
        self.nodes = {n["id"]: n for n in self.m["nodes"]}
        self.next = {(e["from"], e["port"]): e["to"] for e in self.m["edges"]}
        self.on_status = on_status or (lambda _nid, _text: None)
        self.counters: Dict[str, float] = {}
        self.loops: Dict[str, int] = {}
        self.follows: List[Dict[str, Any]] = []
        self.learned: Dict[str, Tuple[float, float]] = {}  # força da barra aprendida em cada bloco Seguir
        self.blocks = 0
        self.current = ""

    # ---------- olhos ----------
    def look(self, ids: List[str]) -> Tuple[float, Dict[str, Found]]:
        """Olha para todos ao mesmo tempo. Retorna (instante da foto, resultados)."""
        want = {i: self.io.resolve(self.eyes[i]["area"]) for i in dict.fromkeys(ids) if i in self.eyes}
        out: Dict[str, Found] = {}
        t = self.io.now()
        for (gx, gy, gw, gh), keys in group_rects(want):
            img = self.io.grab((gx, gy, gw, gh))
            for k in keys:
                x, y, w, h = want[k]
                out[k] = find(img[y - gy:y - gy + h, x - gx:x - gx + w], self.eyes[k], x, y)
        return (t + self.io.now()) / 2, out

    def test(self, c: Dict[str, Any]) -> bool:
        what = c["what"]
        if what == "counter":
            return self._compare(self.counters.get(c["counter"], 0.0), c["op"], c["value"])
        _t, seen = self.look([c["eye"]] + ([c["other"]] if what == "relation" else []))
        a = seen.get(c["eye"], Found())
        if what == "see":
            return a.found
        if what == "gone":
            return not a.found
        if what == "measure":
            if c["measure"] == "fill":
                return self._compare(a.fill, c["op"], c["value"])
            if not a.found:
                return False
            val = {"x": 100 * a.x / a.area_w, "y": 100 * a.y / a.area_h, "w": a.w, "h": a.h}[c["measure"]]
            return self._compare(val, c["op"], c["value"])
        b = seen.get(c["other"], Found())
        if not (a.found and b.found):
            return False
        ax, ay, bx, by = a.ox + a.x, a.oy + a.y, b.ox + b.x, b.oy + b.y
        inside = abs(ax - bx) <= b.w / 2 and abs(ay - by) <= b.h / 2
        return {"inside": inside, "outside": not inside, "above": ay < by, "below": ay > by,
                "left": ax < bx, "right": ax > bx}[c["rel"]]

    @staticmethod
    def _compare(a: float, op: str, b: float) -> bool:
        return a < b if op == "<" else (a > b if op == ">" else abs(a - b) < 0.5)

    # ---------- blocos ----------
    def run(self) -> Dict[str, Any]:
        """Roda até acabar o desenho, um bloco Parar ou a pessoa interromper."""
        t0 = self.io.now()
        reason = "end"
        nid: Optional[str] = next(n["id"] for n in self.m["nodes"] if n["type"] == "start")
        try:
            while nid:
                self.current = nid
                node = self.nodes[nid]
                self.on_status(nid, TITLES[node["type"]])
                if node["type"] == "stop":
                    reason = "stop"
                    break
                port = getattr(self, "_do_" + node["type"])(node["p"])
                self.blocks += 1
                self.io.sleep(0.002)  # um desenho em círculo sem esperas não pode travar o PC
                nid = self.next.get((nid, port))
        except Stopped:
            reason = "user"
        finally:
            self.io.release_all()
        return {"reason": reason, "secs": round(self.io.now() - t0, 1), "blocks": self.blocks,
                "counters": dict(self.counters), "follows": self.follows[-10:], "node": self.current}

    def _do_start(self, _p: Dict[str, Any]) -> str:
        return "out"

    def _do_wait_until(self, p: Dict[str, Any]) -> str:
        t0 = self.io.now()
        since: Optional[float] = None
        while True:
            ok = self.test(p["cond"])
            now = self.io.now()
            if ok:
                since = now if since is None else since
                if now - since >= p["stable"]:
                    return "ok"
            else:
                since = None
            if p["timeout"] and now - t0 >= p["timeout"]:
                return "timeout"
            self.io.sleep(self.POLL)

    def _do_if(self, p: Dict[str, Any]) -> str:
        return "yes" if self.test(p["cond"]) else "no"

    def _do_key(self, p: Dict[str, Any]) -> str:
        key = p["key"]
        if p["action"] == "down":
            self.io.key_down(key)
        elif p["action"] == "up":
            self.io.key_up(key)
        else:
            for i in range(p["times"]):
                if i:
                    self.io.sleep(p["gap"])
                self.io.key_down(key)
                try:
                    self.io.sleep(p["secs"] if p["action"] == "hold" else 0.04)
                finally:
                    self.io.key_up(key)
        return "out"

    def _do_click(self, p: Dict[str, Any]) -> str:
        if p["at"] == "point":
            x, y = self.io.resolve_point(p["point"])
        else:
            f = self.look([p["eye"]])[1].get(p["eye"], Found())
            if not f.found:
                return "miss"
            x, y = f.screen_x, f.screen_y
        self.io.click(x + p["dx"], y + p["dy"], p["button"])
        return "out"

    def _do_text(self, p: Dict[str, Any]) -> str:
        self.io.text(p["text"])
        return "out"

    def _do_wait(self, p: Dict[str, Any]) -> str:
        self.io.sleep(random.uniform(p["min"], p["max"]))
        return "out"

    def _do_loop(self, p: Dict[str, Any]) -> str:
        n = self.loops.get(self.current, 0) + 1
        if p["times"] and n > p["times"]:
            self.loops[self.current] = 0
            return "done"
        self.loops[self.current] = n
        return "body"

    def _do_counter(self, p: Dict[str, Any]) -> str:
        cur = self.counters.get(p["name"], 0.0)
        self.counters[p["name"]] = p["value"] if p["op"] == "set" else cur + p["value"]
        return "out"

    def _do_notify(self, p: Dict[str, Any]) -> str:
        self.io.notify(p["text"], p["beep"])
        return "out"

    def _do_follow(self, p: Dict[str, Any]) -> str:
        vertical = p["push"] in ("up", "down")
        sign = 1.0 if p["push"] in ("up", "left") else -1.0  # apertar sempre diminui a posição
        ids = [p["mover"], p["goal"]] + ([p["end_eye"]] if p["end_eye"] else [])
        two = p["mode"] == "two"
        ctrl: Optional[FollowController] = None
        stats = FollowStats()
        t0 = self.io.now()
        last_ok = last_both = t0
        size = 0.0
        g_last = 0.0
        told = -1.0
        action = 0
        nid = self.current

        def apply(new: int) -> None:
            nonlocal action
            if new == action:
                return
            if action == 1:
                self.io.key_up(p["key"])
            elif action == -1:
                self.io.key_up(p["key2"])
            action = new
            if new:
                stats.presses += 1
                self.io.key_down(p["key"] if new == 1 else p["key2"])

        def span(f: Found) -> Tuple[float, float]:
            return (f.oy + f.top, f.h) if vertical else (f.ox + f.left, f.w)

        try:
            while True:
                t, seen = self.look(ids)
                m, g = seen[p["mover"]], seen[p["goal"]]
                both = m.found and g.found
                if (seen[p["end_eye"]].found if p["end_eye"] else both):
                    last_ok = t
                elif t - last_ok >= p["lost"]:
                    return "done"
                if p["max"] and t - t0 >= p["max"]:
                    return "timeout"

                if m.found and (g.found or t - last_both < 0.25):
                    top, length = span(m)
                    if g.found:
                        gtop, glen = span(g)
                        g_last = gtop + glen / 2
                        last_both = t
                    # Tamanho normal da barra. Se o alvo cobre uma ponta, ela parece menor do que é
                    size = length if size == 0 else max(length, size * 0.999)
                    if length < size * 0.95:
                        if abs(g_last - top) < abs(g_last - (top + length)):
                            top = top + length - size
                    center = top + size / 2
                    lo, full = (m.oy, m.area_h) if vertical else (m.ox, m.area_w)
                    if ctrl is None:
                        ctrl = FollowController(full, p["delay_ms"] / 1000, p["slack"] / 100, two)
                        if nid in self.learned:
                            ctrl.a_push, ctrl.a_free = self.learned[nid]
                    edge = top - lo < 0.012 * full or lo + full - (top + size) < 0.012 * full
                    apply(ctrl.update(t, sign * center, sign * g_last, size, edge))
                    if g.found:
                        inside = top <= g_last <= top + size
                        stats.add(t, 100 * (center - lo) / full, 100 * (g_last - lo) / full, 100 * size / full, inside)
                        if t - told > 0.25:
                            told = t
                            self.on_status(nid, f"Seguindo · {stats.percent}% em cima")
                elif t - last_both > 0.15:
                    apply(0)
                self.io.pace()
        finally:
            apply(0)
            if ctrl is not None and stats.total > 2:
                self.learned[nid] = (ctrl.a_push, ctrl.a_free)
            if stats.frames > 5:
                self.follows.append({**stats.report(), "node": nid})
