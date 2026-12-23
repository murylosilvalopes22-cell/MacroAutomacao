"""
Publicador Oficial de Releases no GitHub — MacroAutomacao
=========================================================
Repositório: https://github.com/murylosilvalopes22-cell/MacroAutomacao

O executável MacroAutomacao.exe é distribuído como Asset de Release do GitHub,
incluindo verificação de integridade criptográfica SHA-256 e version.json atualizado em tempo real.
"""

from __future__ import annotations

import argparse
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
from pathlib import Path
from typing import Optional, Tuple

from app_paths import get_app_dir, log
from auto_updater import GITHUB_OWNER, GITHUB_REPO, GITHUB_REPO_URL

ROOT_DIR = Path(__file__).resolve().parent

try:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def get_github_token() -> str:
    """Recupera o token de acesso do GitHub de variáveis de ambiente ou do Git Credential Manager."""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()

    try:
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        proc = subprocess.run(
            ["git", "-c", "credential.interactive=never", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=10,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                if line.startswith("password="):
                    return line.split("=", 1)[1].strip()
    except Exception as exc:
        log.warning("Falha ao recuperar token do Git Credential Manager: %s", exc)

    return ""


def calculate_sha256_and_size(file_path: Path) -> Tuple[str, int]:
    """Calcula hash SHA-256 e tamanho exato em bytes de um arquivo."""
    hasher = hashlib.sha256()
    size = 0
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
            size += len(chunk)
    return hasher.hexdigest().lower(), size


def _api_request(
    url: str,
    method: str = "GET",
    token: Optional[str] = None,
    data: Optional[bytes] = None,
    headers: Optional[dict] = None,
    timeout: float = 60.0,
) -> Tuple[int, bytes, dict]:
    """Executa requisição autenticada à API do GitHub."""
    req_headers = {
        "User-Agent": "MacroAutomacao-Publisher",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        req_headers["Authorization"] = f"Bearer {token}"
    if headers:
        req_headers.update(headers)

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)

    ctx = None
    try:
        import certifi

        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass

    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            code = resp.getcode()
            body = resp.read()
            resp_headers = dict(resp.info())
            return code, body, resp_headers
    except urllib.error.HTTPError as err:
        return err.code, err.read(), dict(err.headers)


def publish_release(
    tag: str,
    name: str,
    body: str,
    asset_path: Path,
    make_latest: bool = True,
    token: Optional[str] = None,
) -> dict:
    """
    Cria ou atualiza uma Release no GitHub e faz upload do binário MacroAutomacao.exe como Asset.
    Retorna dicionário com release_url, exe_url e release_id.
    """
    if not token:
        raise ValueError("Token do GitHub não encontrado. Autentique-se ou defina GITHUB_TOKEN.")

    api_base = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}"

    # 1. Verifica se a release com essa tag já existe
    code, resp_bytes, _ = _api_request(f"{api_base}/releases/tags/{tag}", token=token)
    release_data = {}

    if code == 200:
        release_data = json.loads(resp_bytes.decode("utf-8"))
        release_id = release_data["id"]
        print(f"[INFO] Release {tag} já existe (ID: {release_id}). Atualizando dados...")
        patch_payload = json.dumps({"name": name, "body": body, "make_latest": "true" if make_latest else "false"}).encode("utf-8")
        _api_request(
            f"{api_base}/releases/{release_id}",
            method="PATCH",
            token=token,
            data=patch_payload,
            headers={"Content-Type": "application/json"},
        )
    else:
        # Cria a release
        print(f"[INFO] Criando nova Release no GitHub: {tag}...")
        create_payload = json.dumps(
            {
                "tag_name": tag,
                "target_commitish": "main",
                "name": name,
                "body": body,
                "draft": False,
                "prerelease": False,
                "make_latest": "true" if make_latest else "false",
            }
        ).encode("utf-8")
        code, resp_bytes, _ = _api_request(
            f"{api_base}/releases",
            method="POST",
            token=token,
            data=create_payload,
            headers={"Content-Type": "application/json"},
        )
        if code not in (200, 201):
            raise RuntimeError(f"Falha ao criar Release (HTTP {code}): {resp_bytes.decode('utf-8', errors='replace')}")
        release_data = json.loads(resp_bytes.decode("utf-8"))
        release_id = release_data["id"]

    release_html_url = release_data.get("html_url", f"{GITHUB_REPO_URL}/releases/tag/{tag}")

    # 2. Deleta asset anterior com o mesmo nome se existir
    for existing_asset in release_data.get("assets", []):
        if existing_asset.get("name") == asset_path.name:
            asset_id = existing_asset.get("id")
            print(f"[INFO] Removendo asset anterior {asset_path.name} (ID: {asset_id})...")
            _api_request(f"{api_base}/releases/assets/{asset_id}", method="DELETE", token=token)
            time.sleep(1)

    # 3. Upload do novo asset binário
    print(f"[INFO] Fazendo upload do executável {asset_path.name} ({asset_path.stat().st_size / (1024*1024):.1f} MB)...")
    upload_url = f"https://uploads.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/{release_id}/assets?name={asset_path.name}"

    with open(asset_path, "rb") as f:
        file_bytes = f.read()

    code, resp_bytes, _ = _api_request(
        upload_url,
        method="POST",
        token=token,
        data=file_bytes,
        headers={
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(file_bytes)),
        },
        timeout=600.0,
    )

    if code not in (200, 201):
        raise RuntimeError(f"Falha no upload do executável para a Release (HTTP {code}): {resp_bytes.decode('utf-8', errors='replace')}")

    asset_resp = json.loads(resp_bytes.decode("utf-8"))
    exe_download_url = asset_resp.get("browser_download_url", f"{GITHUB_REPO_URL}/releases/download/{tag}/{asset_path.name}")
    print(f"[SUCESSO] Asset publicado com sucesso na Release!")

    return {
        "release_url": release_html_url,
        "exe_url": exe_download_url,
        "release_id": release_id,
    }


def update_remote_version_json(version_data: dict, token: str, message: str) -> None:
    """Atualiza version.json no repositório remoto via GitHub Contents API."""
    api_url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/version.json?ref=main"
    code, resp_bytes, _ = _api_request(api_url, token=token)
    sha = None
    if code == 200:
        meta = json.loads(resp_bytes.decode("utf-8"))
        sha = meta.get("sha")

    new_content_bytes = json.dumps(version_data, indent=2, ensure_ascii=False).encode("utf-8") + b"\n"
    content_b64 = base64.b64encode(new_content_bytes).decode("ascii")

    put_payload = {
        "message": message,
        "content": content_b64,
        "branch": "main",
    }
    if sha:
        put_payload["sha"] = sha

    put_url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/version.json"
    put_code, put_resp, _ = _api_request(
        put_url,
        method="PUT",
        token=token,
        data=json.dumps(put_payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    if put_code not in (200, 201):
        raise RuntimeError(f"Falha ao atualizar version.json no GitHub (HTTP {put_code}): {put_resp.decode('utf-8', errors='replace')}")

    print(f"[OK] version.json remoto atualizado na branch main!")


def remove_exe_from_main(token: str) -> None:
    """Remove o binário MacroAutomacao.exe do repositório git principal se ele ainda estiver rastreado."""
    api_url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/MacroAutomacao.exe?ref=main"
    code, resp_bytes, _ = _api_request(api_url, token=token)
    if code != 200:
        return

    meta = json.loads(resp_bytes.decode("utf-8"))
    sha = meta.get("sha")
    if not sha:
        return

    print("[INFO] Removendo MacroAutomacao.exe do repositório git (agora distribuído via Releases)...")
    del_payload = json.dumps(
        {
            "message": "Executável agora é distribuído exclusivamente pelo GitHub Releases",
            "sha": sha,
            "branch": "main",
        }
    ).encode("utf-8")

    del_code, _, _ = _api_request(
        f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/MacroAutomacao.exe",
        method="DELETE",
        token=token,
        data=del_payload,
        headers={"Content-Type": "application/json"},
    )
    if del_code in (200, 204):
        print("[OK] Executável antigo removido do histórico git principal!")


def build_executable() -> bool:
    """Compila o executável MacroAutomacao.exe utilizando o MacroAutomacao.spec como fonte única."""
    pyinstaller_exe = ROOT_DIR / ".venv" / "Scripts" / "pyinstaller.exe"
    if not pyinstaller_exe.exists():
        pyinstaller_exe = Path("pyinstaller")

    # Fecha instâncias abertas
    subprocess.run(["taskkill", "/F", "/IM", "MacroAutomacao.exe"], capture_output=True)
    time.sleep(1)

    # Converte icone.png para icone.ico se necessário
    png_path = ROOT_DIR / "icone.png"
    ico_path = ROOT_DIR / "icone.ico"
    if png_path.exists() and not ico_path.exists():
        try:
            from PIL import Image

            img = Image.open(png_path).convert("RGBA")
            img.save(
                ico_path,
                format="ICO",
                sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
            )
        except Exception as exc:
            log.warning("Falha ao converter ícone: %s", exc)

    print(f"\n[INFO] Compilando MacroAutomacao.exe via PyInstaller (spec)...")
    cmd = [str(pyinstaller_exe), "--noconfirm", "--clean", "MacroAutomacao.spec"]
    proc = subprocess.run(cmd, cwd=str(ROOT_DIR))
    if proc.returncode != 0:
        print("[ERRO] Falha na compilação do executável.")
        return False

    dist_exe = ROOT_DIR / "dist" / "MacroAutomacao.exe"
    target_exe = ROOT_DIR / "MacroAutomacao.exe"

    if not dist_exe.exists():
        print("[ERRO] dist/MacroAutomacao.exe não foi encontrado.")
        return False

    # Copia para a raiz com tentativas
    copied = False
    for _ in range(10):
        try:
            shutil.copy2(dist_exe, target_exe)
            copied = True
            break
        except PermissionError:
            subprocess.run(["taskkill", "/F", "/IM", "MacroAutomacao.exe"], capture_output=True)
            time.sleep(0.8)

    if copied:
        print(f"[OK] MacroAutomacao.exe atualizado na raiz do projeto ({target_exe.stat().st_size / (1024*1024):.1f} MB)!")
        return True

    print("[ERRO] Não foi possível copiar o executável compilado.")
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Publicador de Releases do MacroAutomacao no GitHub")
    parser.add_argument("--version", dest="version", help="Número da nova versão (ex: 0.22)")
    parser.add_argument("--changelog", dest="changelog", help="Resumo das novidades da versão")
    parser.add_argument("--yes", action="store_true", help="Executa sem prompts interativos")
    parser.add_argument("--dry-run", action="store_true", help="Simula o processo sem alterar o GitHub")
    parser.add_argument("--skip-build", action="store_true", help="Pula a etapa de compilação do executável")

    args = parser.parse_args()

    print("=" * 76)
    print("  PUBLICADOR DE RELEASES GITHUB — MACROAUTOMACAO")
    print(f"  Repositório Oficial: {GITHUB_REPO_URL}")
    print("=" * 76)

    version_file = ROOT_DIR / "version.json"
    updater_file = ROOT_DIR / "auto_updater.py"

    current_data = {
        "app": "MacroAutomacao",
        "version": "0.21",
        "repository": GITHUB_REPO_URL,
        "changelog": "Versão atualizada",
    }
    if version_file.exists():
        try:
            current_data.update(json.loads(version_file.read_text(encoding="utf-8")))
        except Exception:
            pass

    versao_atual = str(current_data.get("version", "0.21"))
    changelog_atual = str(current_data.get("changelog", ""))

    print(f"  • Versão configurada atualmente: v{versao_atual}")
    print(f"  • Novidades atuais              : {changelog_atual}")
    print("-" * 76)

    nova_versao = args.version
    if not nova_versao:
        if args.yes:
            nova_versao = versao_atual
        else:
            nova_versao = input(f"Digite a nova versão (ENTER para manter v{versao_atual}): ").strip()
            if nova_versao.lower().startswith("v"):
                nova_versao = nova_versao[1:].strip()
            if not nova_versao:
                nova_versao = versao_atual

    novo_changelog = args.changelog
    if novo_changelog is None:
        if args.yes:
            novo_changelog = changelog_atual
        else:
            novo_changelog = input(f"Digite as novidades desta versão (ENTER para manter): ").strip()
            if not novo_changelog:
                novo_changelog = changelog_atual

    print(f"\n[INFO] Versão alvo para release: v{nova_versao}")
    print(f"[INFO] Resumo das novidades: {novo_changelog}")

    # 1. Atualização prévia dos arquivos locais para embutir a nova versão no executável
    current_data["version"] = nova_versao
    current_data["changelog"] = novo_changelog
    current_data["release_url"] = f"{GITHUB_REPO_URL}/releases/tag/v{nova_versao}"
    current_data["exe_url"] = f"{GITHUB_REPO_URL}/releases/download/v{nova_versao}/MacroAutomacao.exe"

    if not args.dry_run:
        version_file.write_text(json.dumps(current_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if updater_file.exists():
            txt = updater_file.read_text(encoding="utf-8")
            txt_novo = re.sub(r'CURRENT_VERSION\s*=\s*"[^"]+"', f'CURRENT_VERSION = "{nova_versao}"', txt)
            updater_file.write_text(txt_novo, encoding="utf-8")
        print(f"[OK] version.json e auto_updater.py preparados com a versão v{nova_versao}!")
    else:
        print(f"[DRY-RUN] Simulação: arquivos locais não foram alterados.")

    # 2. Compilação do Executável com a nova versão já embutida
    target_exe = ROOT_DIR / "MacroAutomacao.exe"
    if not args.skip_build:
        if not build_executable():
            sys.exit(1)
    else:
        print("[INFO] Compilação pulada (--skip-build).")

    if not target_exe.exists():
        print(f"[ERRO] Executável {target_exe} não encontrado!")
        sys.exit(1)

    # 3. Cálculo de SHA-256 e tamanho do executável recém-compilado
    sha256_hex, file_size = calculate_sha256_and_size(target_exe)
    print(f"\n[INTEGRIDADE CRIPTOGRÁFICA]")
    print(f"  • Arquivo : {target_exe.name}")
    print(f"  • Tamanho : {file_size:,} bytes ({file_size / (1024*1024):.2f} MB)")
    print(f"  • SHA-256 : {sha256_hex}")

    current_data["sha256"] = sha256_hex
    current_data["size"] = file_size

    if not args.dry_run:
        version_file.write_text(json.dumps(current_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 4. Token do GitHub
    token = get_github_token()
    if not token and not args.dry_run:
        print("[ERRO] Token do GitHub não disponível. Configure GITHUB_TOKEN ou execute git credential.")
        sys.exit(1)

    if args.dry_run:
        print(f"\n[DRY-RUN] Release a ser criada no GitHub: tag v{nova_versao}")
        print(f"[DRY-RUN] Upload planejado para: {current_data['exe_url']}")
        print(f"[DRY-RUN] Conteúdo planejado para version.json:")
        print(json.dumps(current_data, indent=2, ensure_ascii=False))
        print("\n[DRY-RUN] Simulação concluída com sucesso! Nenhuma alteração remota foi enviada.")
        return

    # 5. Publicação no GitHub Releases
    tag_name = f"v{nova_versao}"
    rel_name = f"Release MacroAutomacao v{nova_versao}"
    rel_body = (
        f"## MacroAutomacao v{nova_versao}\n\n"
        f"**Novidades desta versão:**\n"
        f"{novo_changelog}\n\n"
        f"---\n"
        f"**Verificação de Integridade:**\n"
        f"- **Arquivo:** `MacroAutomacao.exe`\n"
        f"- **Tamanho:** `{file_size:,} bytes`\n"
        f"- **SHA-256:** `{sha256_hex}`\n"
    )

    release_info = publish_release(
        tag=tag_name,
        name=rel_name,
        body=rel_body,
        asset_path=target_exe,
        make_latest=True,
        token=token,
    )

    current_data["exe_url"] = release_info["exe_url"]
    current_data["release_url"] = release_info["release_url"]
    version_file.write_text(json.dumps(current_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 6. Atualização do version.json na branch main
    update_remote_version_json(
        version_data=current_data,
        token=token,
        message=f"Release MacroAutomacao v{nova_versao} - version.json",
    )

    # 7. Limpeza do repositório remoto (remover .exe antigo de main se existir)
    remove_exe_from_main(token)

    # 8. Commit local no Git
    try:
        subprocess.run(["git", "add", "-A"], cwd=str(ROOT_DIR), check=True)
        commit_msg = f"Release MacroAutomacao v{nova_versao} - {novo_changelog[:70]}"
        subprocess.run(["git", "commit", "-m", commit_msg], cwd=str(ROOT_DIR), capture_output=True)
        subprocess.run(["git", "tag", "-f", tag_name], cwd=str(ROOT_DIR), capture_output=True)
        print(f"[OK] Commit e tag {tag_name} registrados no repositório git local.")
    except Exception as exc:
        log.warning("Aviso ao commitar no git local: %s", exc)

    print("\n" + "=" * 76)
    print(f"  ✅ SUCESSO! MacroAutomacao v{nova_versao} publicado oficialmente!")
    print(f"  🔗 Página da Release : {release_info['release_url']}")
    print(f"  📥 Download Direto   : {release_info['exe_url']}")
    print(f"  🔒 SHA-256           : {sha256_hex}")
    print("=" * 76)

    if not args.yes:
        input("\nPressione ENTER para fechar...")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"\n[ERRO]: {exc}")
        if "--yes" not in sys.argv:
            input("\nPressione ENTER para sair...")
