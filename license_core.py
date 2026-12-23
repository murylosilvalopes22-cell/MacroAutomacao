"""
Módulo de Verificação de Licença Criptográfica Offline — MacroAutomacao
=======================================================================
Executado localmente no cliente (puro Python, sem dependências externas).
Valida a assinatura digital RSA-2048 usando a Chave Mestra Pública e amarra
a ativação à impressão digital física exclusiva deste computador (HWID).
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import subprocess
import winreg
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from app_paths import get_data_dir, log

# Chave Mestra Pública RSA-2048 oficial da MacroAutomação
MASTER_PUBLIC_E: int = 65537
MASTER_PUBLIC_N: int = 26069801319240271613783095706295321328028130618706470289072964718520059839887856688764008306729677102079727901890777940637795814893604476354414957143900332690885963338634259040432771377398133621756445697406365188930206256700960196800881837348857614534466741972181862173601194363418740289530293318761364016057941269631852598439101343286040157895097816025759875452654196320249121365968449736727131750302361375794376288285184295072990974363876914758387839285821712930713145901477343461649631718353433990041913849632911695819142061517007558450127148413701005120594145762077887490650274166816034172945939144416419739778121

# ASN.1 DigestInfo prefix para SHA-256 (RFC 8017 / PKCS#1 v1.5)
SHA256_DIGEST_INFO_PREFIX: bytes = bytes.fromhex("3031300d060960864801650304020105000420")

_CACHED_HWID: Optional[str] = None


def _get_registry_machine_guid() -> str:
    """Lê o GUID único de instalação do Windows a partir do Registro."""
    try:
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
        )
        guid, _ = winreg.QueryValueEx(key, "MachineGuid")
        winreg.CloseKey(key)
        return str(guid).strip()
    except Exception:
        return "UNKNOWN_GUID"


def _get_system_drive_serial() -> str:
    """Lê o serial de volume do disco principal (C:)."""
    try:
        serial = ctypes.c_ulong()
        res = ctypes.windll.kernel32.GetVolumeInformationW(
            "C:\\", None, 0, ctypes.byref(serial), None, None, None, 0
        )
        if res:
            return hex(serial.value).upper()
    except Exception:
        pass
    return "UNKNOWN_VOL"


def _bios_cache_file() -> Path:
    return get_data_dir() / "hwid_cache.json"


def _get_bios_uuid(machine_guid: str = "") -> str:
    """
    Lê o UUID da placa-mãe.

    - Usa o valor já lido antes (cache em %LOCALAPPDATA%), válido só para o mesmo
      MachineGuid: abre instantâneo e o HWID não muda se o PowerShell demorar.
    - Na primeira vez consulta o PowerShell OCULTO (CREATE_NO_WINDOW). Antes, o .exe
      sem console fazia o Windows abrir uma janela do PowerShell a cada abertura.
    """
    cache = _bios_cache_file()
    try:
        if cache.exists():
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("guid") == machine_guid and str(data.get("bios", "")).strip():
                return str(data["bios"]).strip().upper()
    except Exception:
        pass

    try:
        cmd = [
            "powershell", "-NoProfile", "-NonInteractive", "-Command",
            "(Get-CimInstance Win32_ComputerSystemProduct).UUID",
        ]
        out = subprocess.run(
            cmd,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.strip()
        if out and len(out) > 8 and "error" not in out.lower():
            bios = out.upper()
            try:
                cache.write_text(json.dumps({"guid": machine_guid, "bios": bios}), encoding="utf-8")
            except Exception:
                pass
            return bios
    except Exception as exc:
        log.warning("Falha ao ler UUID da placa-mãe: %s", exc)
    return "UNKNOWN_BIOS"


def get_hwid() -> str:
    """
    Gera a Impressão Digital Única (HWID) deste computador.
    Formato amigável: XXXX-XXXX-XXXX-XXXX
    """
    global _CACHED_HWID
    if _CACHED_HWID is not None:
        return _CACHED_HWID

    guid = _get_registry_machine_guid()
    vol = _get_system_drive_serial()
    bios = _get_bios_uuid(guid)

    raw_signature = f"MACRO_HWID:{guid}:{vol}:{bios}"
    digest = hashlib.sha256(raw_signature.encode("utf-8")).hexdigest().upper()

    _CACHED_HWID = f"{digest[0:4]}-{digest[4:8]}-{digest[8:12]}-{digest[12:16]}"
    return _CACHED_HWID


def get_license_file_path() -> Path:
    """Caminho absoluto do arquivo onde a licença ativada é gravada."""
    return get_data_dir() / "license.key"


def verify_rsa_signature(data_bytes: bytes, signature_bytes: bytes) -> bool:
    """
    Verificação pura em Python do algoritmo RSA PKCS#1 v1.5 com SHA-256.
    Não depende de OpenSSL, Rust ou bibliotecas externas C.
    """
    if len(signature_bytes) != 256:
        return False

    try:
        sig_int = int.from_bytes(signature_bytes, "big")
        # Descriptografia modular com chave pública: s^e mod n
        decrypted_int = pow(sig_int, MASTER_PUBLIC_E, MASTER_PUBLIC_N)
        decrypted_em = decrypted_int.to_bytes(256, "big")

        # Constrói o bloco de preenchimento PKCS#1 v1.5 esperado
        # EM = 0x00 || 0x01 || PS (0xFF) || 0x00 || T (DigestInfo + SHA256)
        data_hash = hashlib.sha256(data_bytes).digest()
        t = SHA256_DIGEST_INFO_PREFIX + data_hash
        pad_len = 256 - 3 - len(t)
        if pad_len < 8:
            return False

        expected_em = b"\x00\x01" + (b"\xff" * pad_len) + b"\x00" + t
        return decrypted_em == expected_em
    except Exception as exc:
        log.warning("Falha matemática na verificação da assinatura: %s", exc)
        return False


def parse_and_validate_license_string(license_str: str) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """
    Decodifica e valida uma chave de licença no formato:
    MACRO-LIC-<base64_json>.<base64_sig>
    """
    raw = str(license_str).strip()
    if not raw:
        return False, None, "Chave de licença vazia."

    # Remove prefixo se presente
    if raw.startswith("MACRO-LIC-"):
        raw = raw[len("MACRO-LIC-") :]

    parts = raw.split(".")
    if len(parts) != 2:
        return False, None, "Formato de chave inválido (esperado dados e assinatura)."

    try:
        data_bytes = base64.b64decode(parts[0])
        sig_bytes = base64.b64decode(parts[1])
    except Exception:
        return False, None, "Erro de decodificação Base64 na chave."

    if not verify_rsa_signature(data_bytes, sig_bytes):
        return False, None, "Assinatura digital inválida! A licença foi adulterada ou não é autêntica."

    try:
        payload = json.loads(data_bytes.decode("utf-8"))
    except Exception:
        return False, None, "Dados da licença corrompidos."

    # Validação do HWID contra esta máquina física
    current_hwid = get_hwid()
    lic_hwid = str(payload.get("hwid", "")).upper().strip()

    if lic_hwid != current_hwid:
        return (
            False,
            None,
            f"Esta licença foi gerada para o computador ID '{lic_hwid}' e não funciona neste ({current_hwid}).",
        )

    return True, payload, "Licença vitalícia válida e autêntica!"


def load_and_verify_saved_license() -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """
    Carrega a licença salva no disco ou retorna ativação vitalícia por padrão (v0.27+).
    """
    lic_path = get_license_file_path()
    if lic_path.exists():
        try:
            content = lic_path.read_text(encoding="utf-8").strip()
            ok, payload, msg = parse_and_validate_license_string(content)
            if ok and payload:
                return True, payload, msg
        except Exception as exc:
            log.warning("Erro ao ler arquivo de licença: %s", exc)

    # Na versão v0.27+, o acesso é vitalício e liberado para todos os usuários
    return (
        True,
        {
            "app": "MacroAutomacao",
            "client": "Vitalícia",
            "hwid": get_hwid(),
            "type": "vitalicia",
            "status": "active",
        },
        "Licença Vitalícia Ativa (Acesso Liberado)",
    )


def activate_and_save_license(license_str: str) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """Valida a chave informada e, se correta, salva permanentemente no computador."""
    ok, payload, msg = parse_and_validate_license_string(license_str)
    if not ok or payload is None:
        return False, None, msg

    try:
        lic_path = get_license_file_path()
        lic_path.parent.mkdir(parents=True, exist_ok=True)
        # Gravação atômica (.tmp + rename)
        tmp_path = lic_path.with_suffix(".tmp")
        tmp_path.write_text(license_str.strip(), encoding="utf-8")
        if tmp_path.exists():
            tmp_path.replace(lic_path)
        log.info("Licença ativada com sucesso para: %s (%s)", payload.get("client"), payload.get("type"))
        return True, payload, f"Licença ativada com sucesso para {payload.get('client', 'Usuário')}!"
    except Exception as exc:
        log.exception("Erro ao salvar licença: %s", exc)
        return False, None, f"Erro ao salvar arquivo de ativação: {exc}"
