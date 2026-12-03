# ==============================================================================
#  Rack Master v5.0 - 安全沙盒 NAS 網頁檔案總管 (NasFileService)
#  嚴格 Path-Jail (realpath 檢核) 防範目錄穿越，提供瀏覽、建目錄、下載與刪除
# ==============================================================================

import os
import shutil
import logging
from typing import Dict, Any, List

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.NasFiles")


class NasFileService:
    """提供安全沙盒化的機櫃共享資料夾瀏覽與管理（零目錄穿越風險）"""

    def __init__(self, db: DatabaseManager, root_dir: str = ""):
        self.db = db
        default_root = os.path.join(self.db.data_dir, "nas_shared")
        chosen = root_dir or self.db.get_meta("nas_files_root", "") or default_root
        os.makedirs(chosen, exist_ok=True)
        self.root_dir = os.path.realpath(chosen)

    def _safe_resolve(self, rel_path: str = "") -> str:
        clean = (rel_path or "").strip().lstrip("/\\")
        if ".." in clean.replace("\\", "/").split("/"):
            raise ValueError("禁止使用上層路徑穿越字元 (..)")
        target = os.path.realpath(os.path.join(self.root_dir, clean))
        if target != self.root_dir and not target.startswith(self.root_dir + os.sep):
            raise ValueError("存取路徑超出 NAS 允許根目錄範圍")
        return target

    def list_dir(self, rel_path: str = "") -> Dict[str, Any]:
        target = self._safe_resolve(rel_path)
        if not os.path.isdir(target):
            raise FileNotFoundError("指定的目錄不存在")
        entries: List[Dict[str, Any]] = []
        for name in sorted(os.listdir(target), key=lambda x: (not os.path.isdir(os.path.join(target, x)), x.lower())):
            full = os.path.join(target, name)
            try:
                st = os.stat(full)
                is_dir = os.path.isdir(full)
                entries.append({
                    "name": name,
                    "path": os.path.relpath(full, self.root_dir).replace("\\", "/"),
                    "is_dir": is_dir,
                    "size_bytes": 0 if is_dir else st.st_size,
                    "mtime": st.st_mtime,
                })
            except Exception:
                continue
        cur_rel = "" if target == self.root_dir else os.path.relpath(target, self.root_dir).replace("\\", "/")
        return {
            "root_dir": self.root_dir,
            "current_path": cur_rel,
            "entries": entries,
            "count": len(entries),
        }

    def create_folder(self, rel_path: str) -> Dict[str, Any]:
        target = self._safe_resolve(rel_path)
        if target == self.root_dir:
            raise ValueError("請指定有效的子資料夾名稱")
        os.makedirs(target, exist_ok=True)
        return {"status": "created", "path": os.path.relpath(target, self.root_dir).replace("\\", "/")}

    def save_file(self, rel_path: str, content: bytes) -> Dict[str, Any]:
        if len(content) > 50 * 1024 * 1024:
            raise ValueError("單檔上限 50 MB")
        target = self._safe_resolve(rel_path)
        if target == self.root_dir:
            raise ValueError("請指定檔案名稱")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as wf:
            wf.write(content)
        return {"status": "uploaded", "path": os.path.relpath(target, self.root_dir).replace("\\", "/"), "size_bytes": len(content)}

    def delete_path(self, rel_path: str) -> Dict[str, Any]:
        target = self._safe_resolve(rel_path)
        if target == self.root_dir:
            raise ValueError("禁止刪除 NAS 根目錄")
        if not os.path.exists(target):
            raise FileNotFoundError("找不到指定檔案或目錄")
        if os.path.isdir(target):
            shutil.rmtree(target)
        else:
            os.remove(target)
        return {"status": "deleted", "path": rel_path}

    def resolve_download_path(self, rel_path: str) -> str:
        target = self._safe_resolve(rel_path)
        if not os.path.isfile(target):
            raise FileNotFoundError("找不到指定檔案")
        return target
