"""
Carregador da Interface Desktop Moderna em HTML5 + CSS3 + JavaScript (WebView2).
Lê os arquivos desacoplados da pasta ui/ (index.html e os .css e .js que ele cita).
"""

from __future__ import annotations

import re
from app_paths import get_resource_path


def load_webview_html() -> str:
    """Carrega index.html, app.css e app.js e os combina em um HTML autônomo de alta performance."""
    ui_dir = get_resource_path("ui")

    def read(name: str) -> str:
        return (ui_dir / name).read_text(encoding="utf-8")

    # Usa função como substituição: o conteúdo do CSS/JS pode ter barras invertidas
    # (ex.: expressões regulares) que o re.sub interpretaria como escapes.
    html_content = re.sub(
        r'<link\s+rel="stylesheet"\s+href="([\w.-]+\.css)"\s*/>',
        lambda m: f"<style>\n{read(m.group(1))}\n</style>",
        read("index.html"),
    )
    html_content = re.sub(
        r'<script\s+src="([\w.-]+\.js)"\s*></script>',
        lambda m: f"<script>\n{read(m.group(1))}\n</script>",
        html_content,
    )

    return html_content


WEBVIEW_HTML = load_webview_html()
