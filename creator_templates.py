"""
Criador — modelos prontos
=========================
Desenhos que servem de ponto de partida. Os olhos vêm com nome, mas sem área: cada pessoa marca
na própria tela (menos no Treino de pesca, que já vem completo).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

Node = Tuple[str, str, float, float, Dict[str, Any]]


def _macro(name: str, eyes: List[Dict[str, Any]], nodes: List[Node], links: str) -> Dict[str, Any]:
    """`links`: "a>b" liga a saída principal; "a:porta>b" liga outra saída."""
    edges = []
    main = {"wait_until": "ok", "if": "yes", "follow": "done", "loop": "body"}
    kinds = {n[0]: n[1] for n in nodes}
    for link in links.split():
        src, dst = link.split(">")
        nid, _, port = src.partition(":")
        edges.append({"from": nid, "port": port or main.get(kinds[nid], "out"), "to": dst})
    return {"name": name, "eyes": eyes, "edges": edges,
            "nodes": [{"id": i, "type": t, "x": x, "y": y, "p": p} for i, t, x, y, p in nodes]}


def _see(eye: str) -> Dict[str, Any]:
    return {"what": "see", "eye": eye}


def blank() -> Dict[str, Any]:
    return _macro("Novo macro", [], [("ini", "start", 60, 40, {})], "")


def fishing(name: str = "Pesca", areas: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Lançar → esperar morder → puxar → seguir o peixe → fechar o aviso → lançar de novo.
    Com `areas`, já sai pronto para o Treino de pesca.
    """
    a = areas or {}
    bar = {"id": "barra", "name": "Barra verde", "area": a.get("track")}
    fish = {"id": "peixe", "name": "Peixe", "area": a.get("track")}
    bite = {"id": "mordeu", "name": "Aviso que mordeu (!)", "area": a.get("bang")}
    eyes = [bar, fish, bite]
    if areas:
        bar.update(colors=["#78dc3c", "#5faa46"], tol=8, min_size=60)
        fish.update(colors=["#ff6a3d"], tol=10, min_size=20)
        bite.update(colors=["#ffd400"], tol=8, min_size=60)
        eyes.append({"id": "aviso", "name": "Aviso roxo", "area": a.get("popup"), "colors": ["#6d3df2"],
                     "tol": 8, "min_size": 500})
        close: Node = ("fecha", "wait_until", 60, 940, {"cond": _see("aviso"), "stable": 0.6, "timeout": 4})
    else:
        bite["kind"] = "image"
        close = ("fecha", "wait", 60, 940, {"min": 2, "max": 2.4})
    nodes: List[Node] = [
        ("ini", "start", 60, 40, {}),
        ("mouse", "click", 60, 150, {"at": "point", "point": a.get("water"), "button": "move"}),
        ("lanca", "key", 60, 280, {"key": "MOUSE_LEFT", "action": "hold", "secs": 0.9}),
        ("espera", "wait_until", 60, 410, {"cond": _see("mordeu"), "stable": 0.03, "timeout": 40}),
        ("puxa", "key", 60, 540, {"key": "MOUSE_LEFT", "action": "tap"}),
        ("barra1", "wait_until", 60, 670, {"cond": _see("barra"), "stable": 0.05, "timeout": 4}),
        ("segue", "follow", 60, 800, {"mover": "barra", "goal": "peixe", "push": "up", "key": "MOUSE_LEFT"}),
        close,
        ("ok", "key", 60, 1070, {"key": "MOUSE_LEFT", "action": "tap"}),
        ("conta", "counter", 60, 1200, {"name": "pescarias", "op": "add", "value": 1}),
        ("pausa", "wait", 60, 1330, {"min": 1, "max": 1.4}),
    ]
    links = ("ini>mouse mouse>lanca lanca>espera espera>puxa espera:timeout>lanca puxa>barra1 barra1>segue "
             "barra1:timeout>lanca segue>fecha ok>conta conta>pausa pausa>lanca fecha>ok")
    if areas:
        links += " fecha:timeout>ok"
    return _macro(name, eyes, nodes, links)


def click_when() -> Dict[str, Any]:
    eyes = [{"id": "alvo", "name": "Botão", "kind": "image"}]
    return _macro("Clicar quando aparecer", eyes, [
        ("ini", "start", 60, 40, {}),
        ("ve", "wait_until", 60, 150, {"cond": _see("alvo"), "stable": 0.2}),
        ("clica", "click", 60, 280, {"at": "eye", "eye": "alvo"}),
        ("pausa", "wait", 60, 410, {"min": 1, "max": 1}),
    ], "ini>ve ve>clica clica>pausa clica:miss>pausa pausa>ve")


def key_when_low() -> Dict[str, Any]:
    eyes = [{"id": "vida", "name": "Barra de vida"}]
    return _macro("Tecla quando a barra baixar", eyes, [
        ("ini", "start", 60, 40, {}),
        ("baixa", "if", 60, 150, {"cond": {"what": "measure", "eye": "vida", "measure": "fill", "op": "<", "value": 40}}),
        ("tecla", "key", 60, 290, {"key": "1", "action": "tap"}),
        ("pausa", "wait", 60, 420, {"min": 1, "max": 1}),
        ("olha", "wait", 340, 290, {"min": 0.2, "max": 0.2}),
    ], "ini>baixa baixa>tecla tecla>pausa pausa>baixa baixa:no>olha olha>baixa")


TEMPLATES = {"blank": blank, "fishing": fishing, "click": click_when, "low": key_when_low}
