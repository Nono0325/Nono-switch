# ==============================================================================
#  Rack Dev Studio v1.0 - 純 HTTPS GitHub 安全發佈器 (GitHubPublisher)
#  安全鐵律：
#    1. 全程使用 httpx 呼叫 GitHub REST API v3，絕不將 Token 寫入 shell 指令或 .git/config
#    2. 推送前強制二次執行 CodeSecurityGate (若含機密外洩或 CRITICAL 立即阻斷)
#    3. 強制使用獨立功能分支 ai-dev/<slug>-<ts> 或新建 Private 私有儲存庫，
#       物理禁止直接覆寫 main / master / product-v2 等保護分支！
# ==============================================================================

import re
import time
import base64
import logging
from typing import Dict, Any, Optional

import httpx

from services.code_security_gate import CodeSecurityGate, validate_relative_path

logger = logging.getLogger("RackDevStudio.GitHub")

GITHUB_API = "https://api.github.com"
PROTECTED_BRANCHES = {"main", "master", "product-v2", "release", "production"}


def slugify_project_name(name: str, fallback: str = "ai-project") -> str:
    clean = re.sub(r"[^a-zA-Z0-9\-_]+", "-", (name or "").strip().lower()).strip("-_")
    clean = re.sub(r"-{2,}", "-", clean)
    return (clean[:36] or fallback)


def build_safe_branch_name(project_slug: str) -> str:
    slug = slugify_project_name(project_slug)
    ts_tag = time.strftime("%Y%m%d-%H%M%S")
    branch = f"ai-dev/{slug}-{ts_tag}"
    if branch.lower() in PROTECTED_BRANCHES:
        raise ValueError(f"禁止直接推送至保護分支: {branch}")
    return branch


class GitHubSecurityBlockError(PermissionError):
    """推送前安檢或測試未達標遭安全閘道攔截"""


class GitHubPublisher:
    """純 REST API GitHub 安全發佈客戶端"""

    def __init__(self, token: str, timeout: float = 20.0):
        self.token = (token or "").strip()
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        if not self.token:
            raise ValueError("尚未設定 GitHub Personal Access Token (PAT)")
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "RackMaster-DevStudio/1.0",
        }

    async def verify_token(self) -> Dict[str, Any]:
        """驗證 GitHub PAT 是否有效，並回傳登入帳號與權限範圍"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await client.get(f"{GITHUB_API}/user", headers=self._headers())
            if r.status_code == 401:
                raise PermissionError("GitHub Token 無效或已過期 (401 Unauthorized)")
            r.raise_for_status()
            data = r.json()
            scopes = r.headers.get("X-OAuth-Scopes", "")
            return {
                "ok": True,
                "login": data.get("login", ""),
                "name": data.get("name", ""),
                "scopes": [s.strip() for s in scopes.split(",") if s.strip()],
                "html_url": data.get("html_url", ""),
            }

    async def publish_project(
        self,
        owner: str,
        mode: str,
        repo_name: str,
        project_slug: str,
        files: Dict[str, str],
        verification_report_md: str,
        commit_title: str = "",
        open_pr: bool = True,
    ) -> Dict[str, Any]:
        """
        安全發佈已驗證專案至 GitHub：
          - mode='branch_in_existing_repo': 在既有儲存庫建立獨立分支 ai-dev/<slug>-<ts> 並上傳於 projects/<slug>/
          - mode='new_private_repo': 自動建立全新私有儲存庫 (private=True) 並推送至 ai-dev/<slug>-<ts> 分支
        """
        # 推送前強制二次靜態安全與機密外洩掃描 (防任何繞過或竄改)
        all_files = dict(files or {})
        all_files["VERIFICATION_REPORT.md"] = verification_report_md
        sec = CodeSecurityGate.scan_project(all_files)
        if not sec.get("can_publish_github", False):
            msgs = "; ".join(f["message"] for f in sec["findings"] if f["severity"] == "CRITICAL")
            raise GitHubSecurityBlockError(f"安全閘道強制攔截推送 (評級 {sec['grade']}): {msgs}")

        slug = slugify_project_name(project_slug)
        branch_name = build_safe_branch_name(slug)
        commit_msg = commit_title or f"feat(ai-dev): add verified project {slug}"

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            # 確保 owner 正確
            eff_owner = (owner or "").strip()
            if not eff_owner:
                user_info = await self.verify_token()
                eff_owner = user_info["login"]

            target_repo = (repo_name or "").strip()
            prefix_dir = ""

            if mode == "new_private_repo":
                target_repo = slugify_project_name(target_repo or f"ai-dev-{slug}", fallback=f"ai-dev-{slug}")
                create_r = await client.post(
                    f"{GITHUB_API}/user/repos",
                    headers=self._headers(),
                    json={
                        "name": target_repo,
                        "description": f"Generated & verified by Rack Master Dev Studio ({slug})",
                        "private": True,  # 強制預設私有，保護使用者程式碼隱私
                        "auto_init": True,
                    },
                )
                if create_r.status_code not in (200, 201):
                    # 若同名已存在則直接改用該 Repo 的新分支
                    if create_r.status_code != 422:
                        raise RuntimeError(f"建立私有 Repo 失敗 ({create_r.status_code}): {create_r.text[:200]}")
                default_branch = "main"
            else:
                if not target_repo:
                    raise ValueError("請填寫目標 GitHub 儲存庫名稱 (例如 ai-lab-projects 或 Nono-switch)")
                repo_r = await client.get(f"{GITHUB_API}/repos/{eff_owner}/{target_repo}", headers=self._headers())
                if repo_r.status_code == 404:
                    raise RuntimeError(f"找不到 GitHub 儲存庫 {eff_owner}/{target_repo}，請確認名稱或 Token 權限")
                repo_r.raise_for_status()
                default_branch = repo_r.json().get("default_branch", "main")
                prefix_dir = f"ai_projects/{slug}/"

            # 取得預設分支最新 commit SHA 並建立獨立安全分支 ai-dev/*
            ref_r = await client.get(
                f"{GITHUB_API}/repos/{eff_owner}/{target_repo}/git/ref/heads/{default_branch}",
                headers=self._headers(),
            )
            ref_r.raise_for_status()
            base_sha = ref_r.json()["object"]["sha"]

            new_ref_r = await client.post(
                f"{GITHUB_API}/repos/{eff_owner}/{target_repo}/git/refs",
                headers=self._headers(),
                json={"ref": f"refs/heads/{branch_name}", "sha": base_sha},
            )
            if new_ref_r.status_code not in (200, 201):
                raise RuntimeError(f"建立安全分支 {branch_name} 失敗 ({new_ref_r.status_code}): {new_ref_r.text[:200]}")

            # 逐檔透過 Contents API 寫入新分支 (絕不碰 main!)
            uploaded_paths = []
            for raw_path, content in all_files.items():
                ok, norm = validate_relative_path(raw_path)
                if not ok:
                    continue
                gh_path = f"{prefix_dir}{norm}"
                b64_content = base64.b64encode(content.encode("utf-8")).decode("ascii")
                put_r = await client.put(
                    f"{GITHUB_API}/repos/{eff_owner}/{target_repo}/contents/{gh_path}",
                    headers=self._headers(),
                    json={
                        "message": f"{commit_msg} ({norm})",
                        "content": b64_content,
                        "branch": branch_name,
                    },
                )
                if put_r.status_code not in (200, 201):
                    raise RuntimeError(f"上傳檔案 {gh_path} 失敗 ({put_r.status_code}): {put_r.text[:200]}")
                uploaded_paths.append(gh_path)

            repo_url = f"https://github.com/{eff_owner}/{target_repo}"
            branch_url = f"{repo_url}/tree/{branch_name}"
            pr_url = ""

            if open_pr:
                pr_r = await client.post(
                    f"{GITHUB_API}/repos/{eff_owner}/{target_repo}/pulls",
                    headers=self._headers(),
                    json={
                        "title": f"[Rack Dev Studio] {slug} (自動測試與安檢通過)",
                        "head": branch_name,
                        "base": default_branch,
                        "body": verification_report_md[:60000],
                    },
                )
                if pr_r.status_code in (200, 201):
                    pr_url = pr_r.json().get("html_url", "")

            return {
                "status": "published",
                "owner": eff_owner,
                "repo": target_repo,
                "branch": branch_name,
                "repo_url": repo_url,
                "branch_url": branch_url,
                "pr_url": pr_url,
                "uploaded_files": uploaded_paths,
            }
