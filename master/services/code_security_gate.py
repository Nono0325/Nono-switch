# ==============================================================================
#  Rack Dev Studio v1.0 - 獨立靜態安全檢測與防機密外洩閘道 (CodeSecurityGate)
#  設計鐵律：
#    - 純確定性規則與 Python AST 分析，AI 無法繞過或自行宣稱通過
#    - 偵測任何 CRITICAL (危險系統呼叫 / eval / exec / shell=True / 路徑穿越 /
#      硬編碼 GitHub Token、API Key、私鑰) 一律評為 F (BLOCKED)，物理禁止執行與推送！
# ==============================================================================

import os
import re
import ast
import hashlib
from typing import Dict, Any, List, Tuple

SECRET_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("GitHub Classic PAT 外洩風險", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
    ("GitHub Fine-Grained PAT 外洩風險", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("GitHub OAuth Token 外洩風險", re.compile(r"gho_[A-Za-z0-9]{20,}")),
    ("OpenAI / 類似 API Key 外洩風險", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}")),
    ("Google / Gemini API Key 外洩風險", re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}")),
    ("AWS Access Key 外洩風險", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("私鑰 PEM 區塊外洩風險", re.compile(r"-----BEGIN\s+(RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----")),
]

HARDCODED_CRED_RE = re.compile(
    r"""(?i)\b(github_token|api_key|secret_key|private_key|passphrase|db_password|ssh_pass)\s*[:=]\s*['"]([^'"]{10,})['"]"""
)
SAFE_PLACEHOLDER_HINTS = ("your_", "example", "placeholder", "dummy", "changeme", "xxx", "test_", "fake_", "sample", "****")

SENSITIVE_HOST_PATHS = (
    "/etc/passwd",
    "/etc/shadow",
    "master.key",
    "rackmaster.db",
    ".ssh/id_rsa",
    ".ssh/authorized_keys",
    "rm -rf /",
    "rm -rf ~",
)

FORBIDDEN_BUILTINS = {"eval", "exec", "compile", "__import__"}
FORBIDDEN_ATTR_CALLS = {
    ("os", "system"),
    ("os", "popen"),
    ("os", "execv"),
    ("os", "execve"),
    ("os", "execl"),
    ("pickle", "loads"),
    ("pickle", "load"),
    ("marshal", "loads"),
    ("commands", "getoutput"),
}


def validate_relative_path(path: str) -> Tuple[bool, str]:
    """檢查檔案路徑是否安全 (嚴禁絕對路徑、.. 跳脫目錄或覆寫 .git)"""
    if not path or not isinstance(path, str):
        return False, "檔案路徑為空"
    norm = path.replace("\\", "/").strip()
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return False, f"禁止使用絕對路徑: {path}"
    parts = [p for p in norm.split("/") if p]
    if not parts or any(p in ("..", ".") for p in parts):
        return False, f"禁止目錄穿越路徑 (..): {path}"
    if parts[0].lower() == ".git":
        return False, f"禁止寫入 .git 內部目錄: {path}"
    return True, "/".join(parts)


class CodeSecurityGate:
    """獨立靜態資安審計器：掃描所有生成檔案並產出 A/B/F 評級與放行決策"""

    @classmethod
    def scan_project(cls, files: Dict[str, str]) -> Dict[str, Any]:
        findings: List[Dict[str, Any]] = []
        file_hashes: Dict[str, str] = {}

        if not files or not isinstance(files, dict):
            findings.append({
                "severity": "CRITICAL",
                "category": "empty_project",
                "file": "",
                "line": 0,
                "message": "專案未產出任何檔案",
            })

        for raw_path, content in (files or {}).items():
            ok_path, norm_path = validate_relative_path(raw_path)
            if not ok_path:
                findings.append({
                    "severity": "CRITICAL",
                    "category": "path_traversal",
                    "file": str(raw_path),
                    "line": 0,
                    "message": norm_path,
                })
                continue

            text = content if isinstance(content, str) else str(content)
            file_hashes[norm_path] = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

            # 1. 全檔案機密外洩掃描 (Secret Leak Scanner)
            cls._scan_secrets(norm_path, text, findings)

            # 2. 敏感主機路徑與破壞性指令掃描
            cls._scan_sensitive_literals(norm_path, text, findings)

            # 3. Python 檔案語法與 AST 深度安全掃描
            if norm_path.endswith(".py"):
                cls._scan_python_ast(norm_path, text, findings)

        crit = sum(1 for f in findings if f["severity"] == "CRITICAL")
        med = sum(1 for f in findings if f["severity"] == "MEDIUM")
        low = sum(1 for f in findings if f["severity"] == "LOW")

        if crit > 0:
            grade = "F"
            status = "BLOCKED"
            passed = False
        elif med > 0:
            grade = "B"
            status = "PASS_WITH_WARNINGS"
            passed = True
        else:
            grade = "A"
            status = "PASS"
            passed = True

        return {
            "passed": passed,
            "grade": grade,
            "status": status,
            "can_run_sandbox": passed,
            "can_publish_github": passed,
            "counts": {"critical": crit, "medium": med, "low": low, "total": len(findings)},
            "findings": findings,
            "file_hashes": file_hashes,
        }

    @staticmethod
    def _scan_secrets(filename: str, text: str, findings: List[Dict[str, Any]]):
        lines = text.splitlines()
        for idx, line in enumerate(lines, start=1):
            for label, pat in SECRET_PATTERNS:
                if pat.search(line):
                    findings.append({
                        "severity": "CRITICAL",
                        "category": "secret_leak",
                        "file": filename,
                        "line": idx,
                        "message": f"偵測到疑似硬編碼憑證：{label}（嚴禁寫入程式碼或推送至 GitHub）",
                    })
            m = HARDCODED_CRED_RE.search(line)
            if m:
                val = m.group(2).lower()
                if not any(h in val for h in SAFE_PLACEHOLDER_HINTS) and "environ" not in line and "getenv" not in line:
                    findings.append({
                        "severity": "CRITICAL",
                        "category": "secret_leak",
                        "file": filename,
                        "line": idx,
                        "message": f"偵測到疑似硬編碼機密變數 ({m.group(1)})，請改用環境變數讀取",
                    })

    @staticmethod
    def _scan_sensitive_literals(filename: str, text: str, findings: List[Dict[str, Any]]):
        low_text = text.lower()
        for pat in SENSITIVE_HOST_PATHS:
            if pat in low_text:
                findings.append({
                    "severity": "CRITICAL",
                    "category": "sensitive_host_access",
                    "file": filename,
                    "line": 0,
                    "message": f"偵測到存取主機敏感路徑或破壞性指令特徵：{pat}",
                })

    @staticmethod
    def _scan_python_ast(filename: str, text: str, findings: List[Dict[str, Any]]):
        try:
            tree = ast.parse(text, filename=filename)
        except SyntaxError as e:
            findings.append({
                "severity": "CRITICAL",
                "category": "syntax_error",
                "file": filename,
                "line": int(e.lineno or 0),
                "message": f"Python 語法錯誤: {e.msg}",
            })
            return

        # 追蹤別名 import (例如 import os as o)
        aliases: Dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    aliases[alias.asname or alias.name] = alias.name
            elif isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"

        for node in ast.walk(tree):
            # 1. 檢查函式呼叫
            if isinstance(node, ast.Call):
                lineno = int(getattr(node, "lineno", 0))
                func = node.func

                # 直接內建危險呼叫 eval / exec / compile / __import__
                if isinstance(func, ast.Name):
                    resolved = aliases.get(func.id, func.id)
                    if func.id in FORBIDDEN_BUILTINS:
                        findings.append({
                            "severity": "CRITICAL",
                            "category": "dangerous_call",
                            "file": filename,
                            "line": lineno,
                            "message": f"禁止使用高危動態執行函式 {func.id}()",
                        })
                    elif resolved in ("os.system", "os.popen", "pickle.loads", "pickle.load", "marshal.loads"):
                        findings.append({
                            "severity": "CRITICAL",
                            "category": "dangerous_call",
                            "file": filename,
                            "line": lineno,
                            "message": f"禁止呼叫高危系統/反序列化函式 {resolved}()",
                        })

                # 模組屬性呼叫 mod.attr(...)
                elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                    mod_name = aliases.get(func.value.id, func.value.id)
                    attr_name = func.attr
                    if (mod_name, attr_name) in FORBIDDEN_ATTR_CALLS:
                        findings.append({
                            "severity": "CRITICAL",
                            "category": "dangerous_call",
                            "file": filename,
                            "line": lineno,
                            "message": f"禁止呼叫高危函式 {mod_name}.{attr_name}()",
                        })

                    # subprocess.*(shell=True)
                    if mod_name == "subprocess" or func.value.id == "subprocess":
                        for kw in node.keywords:
                            if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                findings.append({
                                    "severity": "CRITICAL",
                                    "category": "shell_injection",
                                    "file": filename,
                                    "line": lineno,
                                    "message": "禁止使用 subprocess(..., shell=True)，存在命令注入風險",
                                })

                    # yaml.load without SafeLoader
                    if mod_name == "yaml" and attr_name == "load":
                        has_safe_loader = any(
                            kw.arg == "Loader" and ("SafeLoader" in ast.dump(kw.value) or "CSafeLoader" in ast.dump(kw.value))
                            for kw in node.keywords
                        )
                        if not has_safe_loader:
                            findings.append({
                                "severity": "CRITICAL",
                                "category": "unsafe_deserialization",
                                "file": filename,
                                "line": lineno,
                                "message": "yaml.load() 未指定 SafeLoader，請改用 yaml.safe_load()",
                            })

                    # 低危建議：網路請求缺少 timeout
                    if mod_name in ("requests", "httpx") and attr_name in ("get", "post", "put", "delete"):
                        if not any(kw.arg == "timeout" for kw in node.keywords):
                            findings.append({
                                "severity": "LOW",
                                "category": "missing_timeout",
                                "file": filename,
                                "line": lineno,
                                "message": f"建議在 {mod_name}.{attr_name}() 加上明確 timeout 參數避免請求卡死",
                            })

            # 2. 中危建議：裸 except:
            elif isinstance(node, ast.ExceptHandler) and node.type is None:
                findings.append({
                    "severity": "LOW",
                    "category": "bare_except",
                    "file": filename,
                    "line": int(getattr(node, "lineno", 0)),
                    "message": "建議避免使用裸 except:，改為捕獲具體 Exception 型別",
                })
