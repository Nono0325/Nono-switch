# ==============================================================================
#  Rack Master v2.0 - 資安核心模組 (Security Vault, Password Hash, JWT & Agent Token)
# ==============================================================================

import os
import json
import time
import hmac
import base64
import secrets
import hashlib
import stat
from typing import Optional, Dict, Any

try:
    from cryptography.fernet import Fernet
    HAS_FERNET = True
except ImportError:
    HAS_FERNET = False


ENC_PREFIX = "enc:v1:"
FALLBACK_PREFIX = "enc:hmac1:"


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode((text + pad).encode("ascii"))


class SecurityManager:
    """負責管理主金鑰、敏感欄位加密儲存 (Vault)、管理員密碼雜湊與 JWT / Agent 簽章驗證"""

    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self.key_path = os.path.join(self.data_dir, "master.key")
        self.raw_key = self._load_or_create_master_key()
        self.fernet_key = base64.urlsafe_b64encode(hashlib.sha256(self.raw_key + b":fernet").digest())
        self.jwt_secret = hashlib.sha256(self.raw_key + b":jwt-hs256").digest()
        self._fernet = Fernet(self.fernet_key) if HAS_FERNET else None

    def _load_or_create_master_key(self) -> bytes:
        env_key = os.environ.get("RACKMASTER_MASTER_KEY")
        if env_key:
            return hashlib.sha256(env_key.encode("utf-8")).digest()

        if os.path.exists(self.key_path):
            with open(self.key_path, "rb") as f:
                data = f.read().strip()
                if len(data) >= 32:
                    return data[:32]

        key = secrets.token_bytes(32)
        with open(self.key_path, "wb") as f:
            f.write(key)
        try:
            os.chmod(self.key_path, stat.S_IRUSR | stat.S_IWUSR)
        except Exception:
            pass
        return key

    # ------------------------------------------------------------------
    # 1. 敏感憑證欄位加解密 (AES-CBC+HMAC via Fernet, 或純標準庫 CTR+HMAC 備援)
    # ------------------------------------------------------------------
    def encrypt_secret(self, plaintext: Optional[str]) -> str:
        if plaintext is None or plaintext == "":
            return ""
        text_str = str(plaintext)
        if text_str.startswith(ENC_PREFIX) or text_str.startswith(FALLBACK_PREFIX):
            return text_str

        raw = text_str.encode("utf-8")
        if self._fernet is not None:
            token = self._fernet.encrypt(raw).decode("ascii")
            return f"{ENC_PREFIX}{token}"

        # Pure-stdlib authenticated stream cipher fallback (SHA256-CTR + HMAC-SHA256)
        nonce = secrets.token_bytes(16)
        stream = self._keystream(nonce, len(raw))
        ciphertext = bytes(a ^ b for a, b in zip(raw, stream))
        mac = hmac.new(self.raw_key, nonce + ciphertext, hashlib.sha256).digest()
        return FALLBACK_PREFIX + _b64u_encode(nonce + mac + ciphertext)

    def decrypt_secret(self, stored: Optional[str]) -> str:
        if not stored:
            return ""
        text_str = str(stored)
        if text_str.startswith(ENC_PREFIX):
            token = text_str[len(ENC_PREFIX):].encode("ascii")
            if self._fernet is None:
                raise RuntimeError("cryptography package required to decrypt enc:v1 secret")
            return self._fernet.decrypt(token).decode("utf-8")

        if text_str.startswith(FALLBACK_PREFIX):
            blob = _b64u_decode(text_str[len(FALLBACK_PREFIX):])
            nonce, mac, ciphertext = blob[:16], blob[16:48], blob[48:]
            expected = hmac.new(self.raw_key, nonce + ciphertext, hashlib.sha256).digest()
            if not hmac.compare_digest(mac, expected):
                raise ValueError("Secret integrity verification failed")
            stream = self._keystream(nonce, len(ciphertext))
            return bytes(a ^ b for a, b in zip(ciphertext, stream)).decode("utf-8")

        # 向後相容未加密舊字串
        return text_str

    def encrypt_json(self, obj: Dict[str, Any]) -> str:
        if not obj:
            return ""
        return self.encrypt_secret(json.dumps(obj, ensure_ascii=False))

    def decrypt_json(self, stored: Optional[str]) -> Dict[str, Any]:
        if not stored:
            return {}
        try:
            raw = self.decrypt_secret(stored)
            return json.loads(raw) if raw else {}
        except Exception:
            return {}

    def _keystream(self, nonce: bytes, length: int) -> bytes:
        out = bytearray()
        counter = 0
        while len(out) < length:
            block = hashlib.sha256(self.raw_key + nonce + counter.to_bytes(4, "big")).digest()
            out.extend(block)
            counter += 1
        return bytes(out[:length])

    # ------------------------------------------------------------------
    # 2. 管理員密碼雜湊 (PBKDF2-HMAC-SHA256, 200k iterations)
    # ------------------------------------------------------------------
    @staticmethod
    def hash_password(password: str) -> str:
        salt = secrets.token_bytes(16)
        iterations = 200_000
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return f"pbkdf2_sha256${iterations}${_b64u_encode(salt)}${_b64u_encode(dk)}"

    @staticmethod
    def verify_password(password: str, stored_hash: str) -> bool:
        if not password or not stored_hash:
            return False
        try:
            algo, iter_str, salt_b64, dk_b64 = stored_hash.split("$", 3)
            if algo != "pbkdf2_sha256":
                return False
            salt = _b64u_decode(salt_b64)
            expected = _b64u_decode(dk_b64)
            actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iter_str))
            return hmac.compare_digest(actual, expected)
        except Exception:
            return False

    # ------------------------------------------------------------------
    # 3. 輕量無依賴 JWT Session 簽發與驗證 (HS256)
    # ------------------------------------------------------------------
    def issue_jwt(self, username: str, role: str = "admin", ttl_seconds: int = 86400 * 7) -> str:
        header = {"alg": "HS256", "typ": "JWT"}
        now = int(time.time())
        payload = {
            "sub": username,
            "role": role,
            "iat": now,
            "exp": now + ttl_seconds,
            "jti": secrets.token_hex(8),
        }
        signing_input = f"{_b64u_encode(json.dumps(header, separators=(',', ':')).encode())}.{_b64u_encode(json.dumps(payload, separators=(',', ':')).encode())}"
        sig = hmac.new(self.jwt_secret, signing_input.encode("ascii"), hashlib.sha256).digest()
        return f"{signing_input}.{_b64u_encode(sig)}"

    def verify_jwt(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        if not token or "." not in token:
            return None
        parts = token.strip().split(".")
        if len(parts) != 3:
            return None
        signing_input = f"{parts[0]}.{parts[1]}"
        expected_sig = hmac.new(self.jwt_secret, signing_input.encode("ascii"), hashlib.sha256).digest()
        try:
            actual_sig = _b64u_decode(parts[2])
            if not hmac.compare_digest(actual_sig, expected_sig):
                return None
            payload = json.loads(_b64u_decode(parts[1]).decode("utf-8"))
            if int(payload.get("exp", 0)) < int(time.time()):
                return None
            return payload
        except Exception:
            return None

    # ------------------------------------------------------------------
    # 4. Master <-> Agent 配對專屬 Token
    # ------------------------------------------------------------------
    @staticmethod
    def generate_agent_token() -> str:
        return f"rma_{secrets.token_urlsafe(32)}"
