# ==============================================================================
#  Rack Master v11.0 - 安全 SSH 連線管理 (TOFU 主機金鑰釘選 + 無明文 stdin Sudo)
#  核心防護：
#    1. 全面取代 paramiko.AutoAddPolicy()，首次連線自動釘選遠端主機金鑰 SHA256 指紋，
#       後續連線若主機金鑰異動（疑似區網 MITM/ARP 欺騙）立即阻斷連線。
#    2. 全面取代 `echo <password> | sudo -S ...`，一律透過獨立 stdin 管道傳遞密碼，
#       徹底消除命令列密碼側錄 (ps aux) 與 Shell 特殊字元注入風險。
# ==============================================================================

import os
import hmac
import json
import time
import shlex
import base64
import hashlib
import logging
import threading
from typing import Optional, Tuple, Dict, Any, List

try:
    import paramiko
    HAS_PARAMIKO = True
except ImportError:
    paramiko = None
    HAS_PARAMIKO = False

logger = logging.getLogger("RackMaster.SSHSecurity")

_MEM_PINS: Dict[str, Dict[str, Any]] = {}
_MEM_LOCK = threading.Lock()


class SSHHostKeyMismatchError(Exception):
    """遠端 SSH 主機金鑰指紋與釘選紀錄不符（疑似 MITM 攻擊或重裝系統）"""


def _key_fingerprint_sha256(key) -> str:
    digest = hashlib.sha256(key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def _load_pins(db) -> Dict[str, Dict[str, Any]]:
    if db is not None:
        try:
            raw = db.get_meta("ssh_tofu_host_pins")
            if raw:
                obj = json.loads(raw)
                if isinstance(obj, dict):
                    return obj
        except Exception:
            pass
    with _MEM_LOCK:
        return dict(_MEM_PINS)


def _save_pins(db, pins: Dict[str, Dict[str, Any]]) -> None:
    with _MEM_LOCK:
        _MEM_PINS.clear()
        _MEM_PINS.update(pins)
    if db is not None:
        try:
            db.set_meta("ssh_tofu_host_pins", json.dumps(pins, ensure_ascii=False))
        except Exception as e:
            logger.debug(f"[SSH TOFU] 寫入指紋庫略過: {e}")


def list_pinned_hosts(db=None) -> List[Dict[str, Any]]:
    pins = _load_pins(db)
    return [
        {"host": host, **meta}
        for host, meta in sorted(pins.items())
    ]


def reset_host_fingerprint(db, hostname: str) -> bool:
    pins = _load_pins(db)
    if hostname in pins:
        pins.pop(hostname, None)
        _save_pins(db, pins)
        logger.warning(f"[SSH TOFU] 管理員已重置主機 {hostname} 之指紋釘選")
        return True
    return False


if HAS_PARAMIKO:
    class TOFUPolicy(paramiko.MissingHostKeyPolicy):
        """Trust-On-First-Use (TOFU) SSH 主機金鑰指紋釘選策略"""

        def __init__(self, db=None, allow_auto_pin: bool = True):
            self.db = db
            self.allow_auto_pin = allow_auto_pin

        def missing_host_key(self, client, hostname, key):
            fp = _key_fingerprint_sha256(key)
            key_type = key.get_name()
            pins = _load_pins(self.db)
            existing = pins.get(hostname)
            if existing:
                expected_fp = str(existing.get("fingerprint") or "")
                if hmac.compare_digest(fp, expected_fp):
                    return
                raise SSHHostKeyMismatchError(
                    f"SSH 主機金鑰指紋不符 ({hostname})！預期 {expected_fp}，實測 {fp}。"
                    f"若此節點曾重裝系統，請至安全設定重置該主機指紋。"
                )

            if not self.allow_auto_pin:
                raise SSHHostKeyMismatchError(f"拒絕未預先釘選之 SSH 主機 ({hostname}, {fp})")

            pins[hostname] = {
                "fingerprint": fp,
                "key_type": key_type,
                "pinned_at": int(time.time()),
            }
            _save_pins(self.db, pins)
            logger.info(f"[SSH TOFU] 首次信任並釘選主機金鑰: {hostname} ({key_type} {fp})")
else:
    class TOFUPolicy:  # pragma: no cover
        def __init__(self, db=None, allow_auto_pin: bool = True):
            self.db = db


def create_hardened_ssh_client(db=None):
    """建立套用 TOFU 主機金鑰釘選策略之 Paramiko SSHClient"""
    if not HAS_PARAMIKO:
        raise RuntimeError("主控端未安裝 paramiko")
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(TOFUPolicy(db=db))
    return cli


def connect_ssh(
    host: str,
    username: str,
    password: str = "",
    db=None,
    port: int = 22,
    timeout: float = 10.0,
    key_filename: Optional[str] = None,
):
    """透過 TOFU 釘選建立安全 SSH 連線（優先使用 Ed25519 私鑰，否則使用加密憑證密碼）"""
    cli = create_hardened_ssh_client(db=db)
    kf = key_filename or os.environ.get("RACKMASTER_SSH_KEY_PATH", "").strip() or None
    if kf and not os.path.exists(kf):
        kf = None
    cli.connect(
        hostname=host,
        port=int(port),
        username=username,
        password=password or None,
        key_filename=kf,
        timeout=timeout,
        allow_agent=False,
        look_for_keys=bool(kf),
    )
    return cli


def exec_sudo(
    ssh,
    command: str,
    password: str = "",
    timeout: float = 20.0,
) -> Tuple[int, str, str]:
    """
    安全執行遠端 sudo 指令：
      - 絕不把密碼串進 shell 字串 (`echo <pw> | sudo -S`)
      - 透過 stdin 管道輸入密碼，並使用 shlex.quote 包裹執行內容防注入
    """
    wrapped = f"sudo -S -p '' sh -c {shlex.quote(command)}"
    stdin, stdout, stderr = ssh.exec_command(wrapped, timeout=timeout)
    if password:
        try:
            stdin.write(password + "\n")
            stdin.flush()
        except Exception:
            pass
    try:
        stdin.channel.shutdown_write()
    except Exception:
        pass
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    rc = stdout.channel.recv_exit_status()
    return rc, out, err
