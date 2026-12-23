"""
Carregador da Interface Desktop Moderna em HTML5 + CSS3 + JavaScript (WebView2).
Lê os arquivos desacoplados da pasta ui/ (index.html, app.css, app.js).
"""

from __future__ import annotations

import re
from pathlib import Path
from app_paths import get_resource_path


def load_webview_html() -> str:
    """Carrega index.html, app.css e app.js e os combina em um HTML autônomo de alta performance."""
    ui_dir = get_resource_path("ui")
    index_file = ui_dir / "index.html"
    css_file = ui_dir / "app.css"
    js_file = ui_dir / "app.js"

    html_content = index_file.read_text(encoding="utf-8")
    css_content = css_file.read_text(encoding="utf-8")
    js_content = js_file.read_text(encoding="utf-8")

    # Usa função como substituição: o conteúdo do CSS/JS pode ter barras invertidas
    # (ex.: expressões regulares) que o re.sub interpretaria como escapes.
    # Substitui <link rel="stylesheet" href="app.css" /> por <style>...</style>
    html_content = re.sub(
        r'<link\s+rel=["\']stylesheet["\']\s+href=["\']app\.css["\']\s*/>',
        lambda _m: f"<style>\n{css_content}\n</style>",
        html_content,
        flags=re.IGNORECASE,
    )

    # Substitui <script src="app.js"></script> por <script>...</script>
    html_content = re.sub(
        r'<script\s+src=["\']app\.js["\']\s*></script>',
        lambda _m: f"<script>\n{js_content}\n</script>",
        html_content,
        flags=re.IGNORECASE,
    )

    return html_content


WEBVIEW_HTML = load_webview_html()
