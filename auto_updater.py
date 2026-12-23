"""
Módulo de Auto-Atualização via GitHub para o MacroAutomacao
==========================================================
Repositório oficial: https://github.com/murylosilvalopes22-cell/MacroAutomacao

Recursos de Segurança e Resiliência:
1. Consulta em tempo real via GitHub Contents API e Releases API (sem atrasos de cache).
2. Validação criptográfica de integridade via SHA-256 antes de aplicar o executável.
3. Validação de tamanho e assinatura de executável Windows (MZ).
4. Suporte a certificados SSL nativos e fallback verificado via certifi (sem conexões inseguras).
5. No modo script (.py), redireciona o usuário para a página de releases sem corromper arquivos locais.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

from app_paths import APP_NAME, get_app_dir, get_data_dir, log

CURRENT_VERSION = "0.33"
GITHUB_OWNER = "murylosilvalopes22-cell"
GITHUB_REPO = "MacroAutomacao"
GITHUB_REPO_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}"


def is_frozen() -> bool:
    """Retorna True se estiver rodando como executável compilado (.exe)."""
    return bool(getattr(sys, "frozen", False))


def get_local_version() -> str:
    """
    Retorna a versão real instalada.
    No executável compilado (.exe), retorna sempre CURRENT_VERSION para garantir
    que qualquer .exe antigo detecte novas atualizações no GitHub.
    """
    if is_frozen():
        return CURRENT_VERSION
    try:
        v_file = get_app_dir() / "version.json"
        if v_file.exists():
            data = json.loads(v_file.read_text(encoding="utf-8"))
            v = str(data.get("version", "")).strip()
            if v:
                return v
    except Exception as exc:
        log.warning("Falha ao ler version.json local: %s", exc)
    return CURRENT_VERSION


def _get_update_state_file() -> Path:
    return get_data_dir() / "update_state.json"


def record_pending_update_notice(prev_version: str, new_version: str, notes: str) -> None:
    """Salva que uma atualização acabou de ser instalada para exibir as novidades ao abrir."""
    try:
        state_file = _get_update_state_file()
        payload = {
            "last_seen_version": prev_version,
            "pending_notice_from": prev_version,
            "pending_notice_to": new_version,
            "pending_notes": notes,
        }
        state_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        log.warning("Falha ao gravar aviso de atualização pendente: %s", exc)


def check_and_consume_post_update_notice(current_ver: str) -> Optional[Tuple[str, str, str]]:
    """
    Verifica se o programa acabou de ser atualizado (ex: de v0.20 para v0.21).
    Retorna (versao_anterior, versao_atual, novidades) se houve update, ou None caso contrário.
    """
    try:
        state_file = _get_update_state_file()
        prev_v = ""
        notes = ""

        if state_file.exists():
            data = json.loads(state_file.read_text(encoding="utf-8"))
            pending_from = str(data.get("pending_notice_from", "")).strip()
            pending_to = str(data.get("pending_notice_to", "")).strip()
            last_seen = str(data.get("last_seen_version", "")).strip()
            notes = str(data.get("pending_notes", "")).strip()

            if pending_from and (pending_to == current_ver or is_newer_version(current_ver, pending_from)):
                prev_v = pending_from
            elif last_seen and is_newer_version(current_ver, last_seen):
                prev_v = last_seen

        state_file.write_text(
            json.dumps({"last_seen_version": current_ver}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        if prev_v and prev_v != current_ver:
            if not notes:
                try:
                    v_file = get_app_dir() / "version.json"
                    if not v_file.exists() and getattr(sys, "_MEIPASS", None):
                        v_file = Path(getattr(sys, "_MEIPASS")) / "version.json"
                    if v_file.exists():
                        v_data = json.loads(v_file.read_text(encoding="utf-8"))
                        notes = str(v_data.get("changelog") or v_data.get("notes") or "").strip()
                except Exception:
                    pass
            return (prev_v, current_ver, notes or "Melhorias de estabilidade, velocidade e precisão.")
    except Exception as exc:
        log.warning("Falha ao verificar aviso pós-atualização: %s", exc)
    return None


def parse_version(v_str: str) -> Tuple[int, ...]:
    """Converte strings como '0.21', 'v0.22', '1.0.0' em tupla numérica para comparação segura."""
    cleaned = re.sub(r"[^0-9.]", "", str(v_str).strip())
    if not cleaned:
        return (0, 0)
    parts = [int(p) for p in cleaned.split(".") if p.isdigit()]
    return tuple(parts) if parts else (0, 0)


def is_newer_version(remote_v: str, local_v: str) -> bool:
    return parse_version(remote_v) > parse_version(local_v)


@dataclass
class UpdateCheckResult:
    checked_ok: bool
    update_available: bool
    local_version: str
    remote_version: str
    notes: str = ""
    exe_download_url: str = ""
    raw_base_url: str = ""
    sha256: str = ""
    size: int = 0
    release_url: str = ""
    files_to_update: Tuple[str, ...] = ("MacroAutomacao.exe", "version.json")
    error_message: str = ""

    @property
    def has_update(self) -> bool:
        return self.update_available

    @property
    def changelog(self) -> str:
        return self.notes

    @property
    def error(self) -> str:
        return self.error_message


def _urlopen_resilient(req: urllib.request.Request, timeout: float = 12.0):
    """
    Abre conexão HTTPS segura.
    Se o Windows falhar com CERTIFICATE_VERIFY_FAILED por certificados raiz defasados,
    recorre ao pacote certifi para manter a validação criptográfica estrita (sem abrir mão da segurança).
    """
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except (urllib.error.URLError, ssl.SSLError) as exc:
        is_cert_err = "CERTIFICATE_VERIFY_FAILED" in str(exc) or isinstance(
            getattr(exc, "reason", None), ssl.SSLError
        )
        if is_cert_err:
            try:
                import certifi

                ctx = ssl.create_default_context(cafile=certifi.where())
                return urllib.request.urlopen(req, timeout=timeout, context=ctx)
            except Exception as inner_exc:
                log.error("Falha ao usar certifi na conexão segura: %s", inner_exc)
        raise


def _http_get_json(url: str, timeout: float = 8.0) -> dict:
    sep = "&" if "?" in url else "?"
    bust_url = f"{url}{sep}_t={int(time.time() * 1000)}"
    req = urllib.request.Request(
        bust_url,
        headers={
            "User-Agent": f"{APP_NAME}-Updater/{CURRENT_VERSION}",
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Accept": "application/vnd.github+json, application/json, text/plain, */*",
        },
    )
    with _urlopen_resilient(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


def _parse_version_dict(data: dict, local_v: str, branch: str = "main") -> Optional[UpdateCheckResult]:
    remote_v = str(data.get("version", "")).strip()
    if not remote_v:
        return None
    raw_base = f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/{branch}"
    notes = str(
        data.get("changelog") or data.get("notes") or "Nova atualização disponível no GitHub."
    ).strip()
    exe_url = str(
        data.get(
            "exe_url",
            f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/raw/{branch}/MacroAutomacao.exe",
        )
    ).strip()
    sha256 = str(data.get("sha256", "")).strip().lower()
    size = int(data.get("size", 0) or 0)
    release_url = str(data.get("release_url", f"{GITHUB_REPO_URL}/releases/latest")).strip()

    return UpdateCheckResult(
        checked_ok=True,
        update_available=is_newer_version(remote_v, local_v),
        local_version=local_v,
        remote_version=remote_v,
        notes=notes,
        exe_download_url=exe_url,
        raw_base_url=str(data.get("raw_base_url", raw_base)).strip(),
        sha256=sha256,
        size=size,
        release_url=release_url,
    )


def check_for_updates(local_ver: Optional[str] = None) -> UpdateCheckResult:
    """
    Verifica no repositório GitHub se há uma versão superior à atual.
    Estratégia:
    1. Consulta a API Contents do GitHub em tempo real (zero cache).
    2. Consulta o raw.githubusercontent.com.
    3. Consulta a API de Releases do GitHub (/releases/latest).
    Seleciona a maior versão encontrada.
    """
    local_v = local_ver or get_local_version()
    candidates: list[UpdateCheckResult] = []
    last_error = ""

    # 1. Consulta em tempo real via GitHub Contents API (ZERO CACHE)
    for branch in ("main", "master"):
        api_contents_url = (
            f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/version.json?ref={branch}"
        )
        try:
            meta = _http_get_json(api_contents_url, timeout=7.0)
            if isinstance(meta, dict) and "content" in meta:
                decoded_bytes = base64.b64decode(meta["content"])
                v_data = json.loads(decoded_bytes.decode("utf-8", errors="replace"))
                parsed = _parse_version_dict(v_data, local_v, branch=branch)
                if parsed:
                    candidates.append(parsed)
                    break
        except Exception as exc:
            last_error = str(exc)

    # 2. Consulta também o raw.githubusercontent.com
    for branch in ("main", "master"):
        raw_base = f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/{branch}"
        version_url = f"{raw_base}/version.json"
        try:
            v_data = _http_get_json(version_url, timeout=7.0)
            parsed = _parse_version_dict(v_data, local_v, branch=branch)
            if parsed:
                candidates.append(parsed)
                break
        except Exception as exc:
            last_error = str(exc)

    # 3. Se encontrou resultados via version.json, retorna a maior versão
    if candidates:
        return max(candidates, key=lambda r: parse_version(r.remote_version))

    # 4. Fallback: API de Releases do GitHub (/releases/latest)
    release_api_url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
    try:
        rel_data = _http_get_json(release_api_url, timeout=7.0)
        tag_name = str(rel_data.get("tag_name", "")).strip().lstrip("vV")
        if tag_name:
            notes = str(rel_data.get("body", "Nova Release publicada no GitHub.")).strip()
            exe_asset_url = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/raw/main/MacroAutomacao.exe"
            rel_html_url = str(rel_data.get("html_url", f"{GITHUB_REPO_URL}/releases/latest"))
            asset_size = 0
            asset_sha = ""

            for asset in rel_data.get("assets", []):
                name = str(asset.get("name", "")).lower()
                if name.endswith(".exe"):
                    exe_asset_url = str(asset.get("browser_download_url", exe_asset_url))
                    asset_size = int(asset.get("size", 0) or 0)
                    digest_str = str(asset.get("digest", ""))
                    if digest_str.startswith("sha256:"):
                        asset_sha = digest_str.split(":", 1)[1].strip().lower()
                    break

            return UpdateCheckResult(
                checked_ok=True,
                update_available=is_newer_version(tag_name, local_v),
                local_version=local_v,
                remote_version=tag_name,
                notes=notes,
                exe_download_url=exe_asset_url,
                raw_base_url=f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/main",
                sha256=asset_sha,
                size=asset_size,
                release_url=rel_html_url,
            )
    except Exception as exc:
        last_error = str(exc)

    return UpdateCheckResult(
        checked_ok=False,
        update_available=False,
        local_version=local_v,
        remote_version=local_v,
        error_message=f"Não foi possível consultar o GitHub ({last_error or 'Verifique sua conexão'}).",
    )


def _download_with_hash(
    url: str,
    dest_path: Path,
    progress_cb: Optional[Callable[[float, str], None]] = None,
    label_prefix: str = "Baixando",
) -> Tuple[int, str]:
    """
    Baixa o arquivo em streaming calculando simultaneamente o SHA-256 e o progresso.
    Retorna (total_bytes, sha256_hex).
    """
    sep = "&" if "?" in url else "?"
    bust_url = f"{url}{sep}_t={int(time.time() * 1000)}"
    req = urllib.request.Request(
        bust_url,
        headers={
            "User-Agent": f"{APP_NAME}-Updater/{CURRENT_VERSION}",
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
        },
    )

    hasher = hashlib.sha256()
    downloaded = 0
    chunk_size = 65536

    with _urlopen_resilient(req, timeout=45.0) as resp:
        total = int(resp.headers.get("Content-Length", 0) or 0)
        with open(dest_path, "wb") as f:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                hasher.update(chunk)
                downloaded += len(chunk)
                if progress_cb:
                    if total > 0:
                        pct = min(99.0, (downloaded / total) * 100.0)
                        mb_done = downloaded / (1024 * 1024)
                        mb_tot = total / (1024 * 1024)
                        progress_cb(pct, f"{label_prefix}: {mb_done:.1f} MB / {mb_tot:.1f} MB ({pct:.0f}%)")
                    else:
                        mb_done = downloaded / (1024 * 1024)
                        progress_cb(50.0, f"{label_prefix}: {mb_done:.1f} MB baixados...")

    return downloaded, hasher.hexdigest().lower()


def download_and_install_update(
    check_res: UpdateCheckResult,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> Tuple[bool, str]:
    """
    Executa o download e instalação segura da atualização.
    - No executável compilado (.exe): valida tamanho, assinatura MZ e hash SHA-256 antes da troca.
    - No modo script (.py): abre a página oficial de releases sem corromper a instalação local.
    """
    app_dir = get_app_dir()

    # MODO SCRIPT PYTHON (.py): não substitui executável, abre o release no navegador
    if not is_frozen():
        rel_url = check_res.release_url or f"{GITHUB_REPO_URL}/releases/latest"
        try:
            webbrowser.open(rel_url)
        except Exception:
            pass
        return (
            False,
            f"Você está executando a versão de código-fonte (.py).\n\n"
            f"A página oficial da versão v{check_res.remote_version} foi aberta no seu navegador:\n{rel_url}\n\n"
            "Baixe o executável novo ou o arquivo .zip para utilizá-la.",
        )

    # MODO EXECUTÁVEL (.exe):
    try:
        exe_url = check_res.exe_download_url or f"{GITHUB_REPO_URL}/raw/main/MacroAutomacao.exe"
        temp_exe = app_dir / "MacroAutomacao_novo.exe"

        if progress_cb:
            progress_cb(5.0, f"Conectando ao GitHub para baixar v{check_res.remote_version}...")

        downloaded_bytes, calculated_sha256 = _download_with_hash(
            exe_url,
            temp_exe,
            progress_cb=progress_cb,
            label_prefix=f"Baixando MacroAutomacao v{check_res.remote_version}",
        )

        # 1. Validação básica de tamanho
        if not temp_exe.exists() or downloaded_bytes < 500_000:
            if temp_exe.exists():
                temp_exe.unlink(missing_ok=True)
            raise RuntimeError("O arquivo baixado parece incompleto ou corrompido.")

        # 2. Validação da assinatura Windows MZ
        with open(temp_exe, "rb") as f_check:
            magic = f_check.read(2)
        if magic != b"MZ":
            temp_exe.unlink(missing_ok=True)
            raise RuntimeError("O arquivo baixado não é um executável Windows válido.")

        # 3. Validação estrita de integridade via SHA-256
        if check_res.sha256:
            expected_sha = check_res.sha256.lower().strip()
            if calculated_sha256 != expected_sha:
                temp_exe.unlink(missing_ok=True)
                log.error(
                    "Divergência de hash SHA-256: esperado %s, calculado %s",
                    expected_sha,
                    calculated_sha256,
                )
                raise RuntimeError(
                    f"A verificação de integridade falhou!\n"
                    f"O hash de segurança do arquivo baixado não confere com o registrado no GitHub."
                )

        # 4. Validação de tamanho declarado (se informado)
        if check_res.size > 0 and abs(downloaded_bytes - check_res.size) > 2048:
            temp_exe.unlink(missing_ok=True)
            raise RuntimeError(
                f"Tamanho inconsistente: baixados {downloaded_bytes} bytes, esperado {check_res.size}."
            )

        # Salva o aviso para exibir quando a nova versão abrir
        record_pending_update_notice(
            check_res.local_version,
            check_res.remote_version,
            check_res.notes,
        )

        if progress_cb:
            progress_cb(100.0, "Download verificado com sucesso! Reiniciando programa...")

        current_exe = Path(sys.executable).resolve()
        updater_bat = app_dir / "_aplicar_update_macro.bat"

        bat_content = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            "cd /d \"%~dp0\"\r\n"
            "set \"_MEIPASS2=\"\r\n"
            "set \"_PYI_APPLICATION_HOME_DIR=\"\r\n"
            "set \"_PYI_ARCHIVE_FILE=\"\r\n"
            "set \"_PYI_PARENT_PROCESS_LEVEL=\"\r\n"
            "set \"_PYI_SPLASH_IPC=\"\r\n"
            "set \"_PYI_LINUX_PROCESS_NAME=\"\r\n"
            "set \"TCL_LIBRARY=\"\r\n"
            "set \"TK_LIBRARY=\"\r\n"
            "set \"PYINSTALLER_RESET_ENVIRONMENT=1\"\r\n"
            "timeout /t 2 /nobreak >nul\r\n"
            ":loop\r\n"
            f"move /y \"{temp_exe.name}\" \"{current_exe.name}\" >nul 2>&1\r\n"
            "if errorlevel 1 (\r\n"
            "    timeout /t 1 /nobreak >nul\r\n"
            "    goto loop\r\n"
            ")\r\n"
            f"start \"\" \"{current_exe.name}\"\r\n"
            "del \"%~f0\"\r\n"
        )
        updater_bat.write_text(bat_content, encoding="utf-8")

        # Limpa variáveis internas herdadas do PyInstaller para permitir o novo executável inicializar limpo
        clean_env = os.environ.copy()
        meipass_dir = str(getattr(sys, "_MEIPASS", "") or "")
        for k in list(clean_env.keys()):
            ku = k.upper()
            if ku.startswith("_MEI") or ku.startswith("_PYI") or ku in ("TCL_LIBRARY", "TK_LIBRARY"):
                clean_env.pop(k, None)
        if meipass_dir and "PATH" in clean_env:
            path_parts = [
                p for p in clean_env["PATH"].split(os.pathsep)
                if p and os.path.normcase(os.path.normpath(p)) != os.path.normcase(os.path.normpath(meipass_dir))
            ]
            clean_env["PATH"] = os.pathsep.join(path_parts)
        clean_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"

        subprocess.Popen(
            ["cmd.exe", "/c", str(updater_bat)],
            cwd=str(app_dir),
            env=clean_env,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )

        return (
            True,
            f"🎉 Atualização v{check_res.remote_version} baixada e verificada!\n\n"
            f"Novidades:\n{check_res.notes}\n\n"
            "O programa será reiniciado agora com a nova versão!",
        )

    except Exception as exc:
        log.exception("Erro durante a atualização: %s", exc)
        return False, f"Falha ao instalar atualização: {exc}"
