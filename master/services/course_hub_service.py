# ==============================================================================
#  Rack Master v8.0 Sprint 2 - #31 課程 PPT / PDF / 講義智慧整理與全文＋AI 秒查中樞
#  支援 .pptx / .pdf / .docx / .md / .txt / .ipynb / .py / .csv 頁級解析、
#  SQLite FTS5 + 中英混合關鍵字毫秒秒查、AI 科目分類/重點筆記/考題生成與跨講義 RAG 問答
# ==============================================================================

import hashlib
import io
import json
import logging
import os
import posixpath
import re
import stat
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Optional, Tuple

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.CourseHub")

COURSES_REMOTE_ROOT = "/mnt/Xavier/nas_shares/Courses"
SUPPORTED_EXTS = {".pptx", ".pdf", ".docx", ".md", ".txt", ".csv", ".py", ".ipynb"}
MAX_UPLOAD_BYTES = 120 * 1024 * 1024  # 120 MB per lecture deck/PDF
MAX_INDEX_FILE_BYTES = 120 * 1024 * 1024


def sanitize_segment(name: str, fallback: str = "未分類課程") -> str:
    clean = (name or "").strip().replace("\\", "/").split("/")[-1]
    clean = re.sub(r'[<>:"|?*\x00-\x1f]', "_", clean).strip(". ")
    if not clean or clean in (".", ".."):
        return fallback
    return clean[:80]


def extract_pages_from_bytes(filename: str, data: bytes) -> List[Dict[str, Any]]:
    """將 PPTX / PDF / DOCX / MD / TXT / IPYNB 解析為逐頁結構 [{page_num, page_title, content, notes}]"""
    ext = os.path.splitext(filename)[1].lower()
    pages: List[Dict[str, Any]] = []

    if ext == ".pptx":
        try:
            from pptx import Presentation

            prs = Presentation(io.BytesIO(data))
            for idx, slide in enumerate(prs.slides, start=1):
                title = ""
                body_parts: List[str] = []
                try:
                    if slide.shapes.title and slide.shapes.title.text:
                        title = slide.shapes.title.text.strip()
                except Exception:
                    pass
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False):
                        txt = "\n".join(p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip())
                        if txt and txt != title:
                            body_parts.append(txt)
                    if getattr(shape, "has_table", False):
                        rows_txt = []
                        for row in shape.table.rows:
                            cells = [c.text.strip() for c in row.cells if c.text.strip()]
                            if cells:
                                rows_txt.append(" | ".join(cells))
                        if rows_txt:
                            body_parts.append("\n".join(rows_txt))
                notes = ""
                try:
                    if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                        notes = slide.notes_slide.notes_text_frame.text.strip()
                except Exception:
                    pass
                pages.append({
                    "page_num": idx,
                    "page_title": title[:200] or f"第 {idx} 張投影片",
                    "content": "\n".join(body_parts).strip(),
                    "notes": notes,
                })
            return pages
        except ImportError:
            # Pure-Python ZIP/XML fallback
            return _extract_pptx_xml_fallback(data)

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        for idx, page in enumerate(reader.pages, start=1):
            try:
                txt = (page.extract_text() or "").strip()
            except Exception:
                txt = ""
            first_line = next((ln.strip() for ln in txt.splitlines() if ln.strip()), "")
            pages.append({
                "page_num": idx,
                "page_title": first_line[:160] or f"第 {idx} 頁",
                "content": txt,
                "notes": "",
            })
        return pages

    if ext == ".docx":
        try:
            import docx

            doc = docx.Document(io.BytesIO(data))
            blocks: List[str] = []
            for p in doc.paragraphs:
                if p.text.strip():
                    blocks.append(p.text.strip())
            for tbl in doc.tables:
                for r in tbl.rows:
                    cells = [c.text.strip() for c in r.cells if c.text.strip()]
                    if cells:
                        blocks.append(" | ".join(cells))
            # 每 ~1800 字切成一頁方便定位
            chunk, chunks = [], []
            clen = 0
            for b in blocks:
                if clen + len(b) > 1800 and chunk:
                    chunks.append("\n".join(chunk))
                    chunk, clen = [], 0
                chunk.append(b)
                clen += len(b)
            if chunk:
                chunks.append("\n".join(chunk))
            for idx, ch in enumerate(chunks or [""], start=1):
                first_line = next((ln.strip() for ln in ch.splitlines() if ln.strip()), f"第 {idx} 節")
                pages.append({"page_num": idx, "page_title": first_line[:160], "content": ch, "notes": ""})
            return pages
        except ImportError:
            return _extract_docx_xml_fallback(data)

    if ext == ".ipynb":
        try:
            nb = json.loads(data.decode("utf-8", "replace"))
            for idx, cell in enumerate(nb.get("cells") or [], start=1):
                src = "".join(cell.get("source") or []).strip()
                if not src:
                    continue
                ctype = cell.get("cell_type", "code")
                first_line = next((ln.strip().lstrip("# ") for ln in src.splitlines() if ln.strip()), f"Cell {idx}")
                pages.append({
                    "page_num": idx,
                    "page_title": f"[{ctype}] {first_line[:140]}",
                    "content": src,
                    "notes": "",
                })
            return pages
        except Exception:
            pass

    # Markdown / TXT / CSV / PY
    text = data.decode("utf-8", "replace")
    if ext == ".md":
        sections = re.split(r"(?m)^(?=#{1,3}\s+)", text)
        idx = 0
        for sec in sections:
            sec = sec.strip()
            if not sec:
                continue
            idx += 1
            first_line = sec.splitlines()[0].lstrip("# ").strip()
            pages.append({"page_num": idx, "page_title": first_line[:160] or f"段落 {idx}", "content": sec, "notes": ""})
        if pages:
            return pages

    # Plain chunking by 2000 chars
    step = 2000
    for idx, off in enumerate(range(0, max(1, len(text)), step), start=1):
        chunk = text[off:off + step].strip()
        first_line = next((ln.strip() for ln in chunk.splitlines() if ln.strip()), f"第 {idx} 段")
        pages.append({"page_num": idx, "page_title": first_line[:160], "content": chunk, "notes": ""})
    return pages


def _extract_pptx_xml_fallback(data: bytes) -> List[Dict[str, Any]]:
    pages = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        slide_names = sorted(
            [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda x: int(re.search(r"(\d+)", os.path.basename(x)).group(1)),
        )
        for idx, sname in enumerate(slide_names, start=1):
            root = ET.fromstring(zf.read(sname))
            texts = [el.text.strip() for el in root.iter() if el.tag.endswith("}t") and el.text and el.text.strip()]
            title = texts[0] if texts else f"第 {idx} 張投影片"
            body = "\n".join(texts[1:]) if len(texts) > 1 else ""
            pages.append({"page_num": idx, "page_title": title[:200], "content": body, "notes": ""})
    return pages


def _extract_docx_xml_fallback(data: bytes) -> List[Dict[str, Any]]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
        texts = [el.text.strip() for el in root.iter() if el.tag.endswith("}t") and el.text and el.text.strip()]
    full = "\n".join(texts)
    return [{"page_num": 1, "page_title": texts[0][:160] if texts else "文件內容", "content": full, "notes": ""}]


def _extract_search_tokens(query: str) -> List[str]:
    """同時擷取英文單字與中文 2-gram / 短詞，確保中英講義都能精準命中"""
    q = (query or "").strip()
    if not q:
        return []
    parts = [p.strip() for p in re.split(r"[\s,，、;；/]+", q) if p.strip()]
    tokens: List[str] = []
    for p in parts:
        tokens.append(p)
        # 若為較長中文句子，切 2-3 字子詞供 RAG 檢索加權
        cjk = re.findall(r"[\u4e00-\u9fff]+", p)
        for seg in cjk:
            if len(seg) >= 4:
                for i in range(0, len(seg) - 1):
                    tokens.append(seg[i:i + 2])
    # 去重保序
    seen = set()
    out = []
    for tok in tokens:
        low = tok.lower()
        if low not in seen:
            seen.add(low)
            out.append(tok)
    return out[:24]


def _make_snippet(text: str, terms: List[str], max_len: int = 220) -> str:
    clean = re.sub(r"\s+", " ", text or "").strip()
    if not clean:
        return ""
    low = clean.lower()
    best_pos = -1
    for t in terms:
        pos = low.find(t.lower())
        if pos != -1:
            best_pos = pos
            break
    if best_pos == -1:
        return clean[:max_len] + ("..." if len(clean) > max_len else "")
    start = max(0, best_pos - 60)
    end = min(len(clean), start + max_len)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return prefix + clean[start:end] + suffix


class CourseHubService:
    """課程 PPT / PDF / 講義自動整理、頁級全文秒查與 AI 筆記 / 考前 RAG 中樞"""

    def __init__(self, db: DatabaseManager, compute_pool=None):
        self.db = db
        self.compute_pool = compute_pool
        self._lock = threading.Lock()
        self._syncing = False
        self._last_sync: Dict[str, Any] = {}
        self._init_schema()
        self._ensure_courses_nas_share()

    def _init_schema(self):
        with self.db._lock, self.db._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS course_docs (
                    id TEXT PRIMARY KEY,
                    rel_path TEXT UNIQUE NOT NULL,
                    course_name TEXT NOT NULL DEFAULT '未分類課程',
                    filename TEXT NOT NULL,
                    ext TEXT NOT NULL,
                    size_bytes INTEGER DEFAULT 0,
                    mtime REAL DEFAULT 0,
                    sha256 TEXT DEFAULT '',
                    page_count INTEGER DEFAULT 0,
                    tags_json TEXT DEFAULT '[]',
                    ai_summary_md TEXT DEFAULT '',
                    ai_updated_at REAL DEFAULT 0,
                    indexed_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_course_docs_course ON course_docs(course_name);

                CREATE TABLE IF NOT EXISTS course_pages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    doc_id TEXT NOT NULL REFERENCES course_docs(id) ON DELETE CASCADE,
                    page_num INTEGER NOT NULL,
                    page_title TEXT DEFAULT '',
                    content TEXT DEFAULT '',
                    notes TEXT DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_course_pages_doc ON course_pages(doc_id, page_num);

                CREATE VIRTUAL TABLE IF NOT EXISTS course_pages_fts USING fts5(
                    doc_id UNINDEXED,
                    course_name,
                    filename,
                    page_num UNINDEXED,
                    page_title,
                    content,
                    notes,
                    tokenize='unicode61'
                );
                """
            )

    def _find_agx_node(self) -> Dict[str, Any]:
        from core.net_env import detect_default_user, detect_local_ip
        for d in self.db.list_devices(include_secrets=True):
            hay = f"{d.get('id', '')} {d.get('name', '')} {d.get('ip', '')}".lower()
            if "xavier" in hay or "agx" in hay:
                return {
                    "id": d.get("id") or "jetson_agx",
                    "name": d.get("name") or "Jetson AGX Xavier",
                    "ip": d.get("ip") or detect_local_ip(),
                    "user": d.get("ssh_user") or detect_default_user(),
                    "password": d.get("ssh_pass") or d.get("ssh_password") or "",
                    "port": int(d.get("ssh_port") or 22),
                }
        return {"id": "jetson_agx", "name": "Compute Storage Node", "ip": os.environ.get("RACKMASTER_STORAGE_NODE_IP", detect_local_ip()), "user": detect_default_user(), "password": "", "port": 22}

    def _ensure_courses_nas_share(self):
        """自動將儲存節點 SSD 上的 Courses 註冊為獨立 NAS 共享資料夾，方便透過 Cloud NAS 直接整批上傳"""
        try:
            with self.db._lock, self.db._connect() as conn:
                tbl = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='nas_shares'").fetchone()
                if not tbl:
                    return
                exists = conn.execute("SELECT id FROM nas_shares WHERE LOWER(name) = 'courses' OR id = 'sh_courses'").fetchone()
                if exists:
                    return
                agx = self._find_agx_node()
                now = time.time()
                conn.execute(
                    """
                    INSERT INTO nas_shares (id, name, description, node_id, node_name, root_path, sub_path, quota_gb, recycle_bin, enabled, is_home_pool, created_at)
                    VALUES ('sh_courses', 'Courses', '🎓 課程 PPT / PDF / 講義庫（支援自動索引與 AI 秒查）', ?, ?, ?, '', 100.0, 1, 1, 0, ?)
                    """,
                    (agx["id"], agx["name"], COURSES_REMOTE_ROOT, now),
                )
                for gid, perm in (("grp_admins", "rw"), ("grp_family", "rw"), ("grp_users", "rw"), ("grp_guests", "ro")):
                    conn.execute(
                        "INSERT OR IGNORE INTO nas_share_acl (share_id, target_type, target_id, perm) VALUES ('sh_courses', 'group', ?, ?)",
                        (gid, perm),
                    )
        except Exception as e:
            logger.debug(f"ensure_courses_nas_share skipped: {e}")

    def _open_agx_sftp(self):
        from core.ssh_security import create_hardened_ssh_client

        agx = self._find_agx_node()
        c = create_hardened_ssh_client(db=self.db)
        c.connect(
            agx["ip"],
            port=agx["port"],
            username=agx["user"],
            password=agx["password"] or None,
            timeout=12,
            look_for_keys=True,
            allow_agent=False,
        )
        return c, c.open_sftp()

    def _sftp_makedirs(self, sftp, remote_dir: str):
        parts = remote_dir.strip("/").split("/")
        cur = ""
        for p in parts:
            cur = f"{cur}/{p}"
            try:
                sftp.stat(cur)
            except IOError:
                sftp.mkdir(cur)

    # ------------------------------------------------------------------
    #  核心索引引擎（本地與 SFTP 共用）
    # ------------------------------------------------------------------
    def index_document_bytes(
        self,
        rel_path: str,
        course_name: str,
        filename: str,
        data: bytes,
        mtime: Optional[float] = None,
    ) -> Dict[str, Any]:
        ext = os.path.splitext(filename)[1].lower()
        if ext not in SUPPORTED_EXTS:
            raise ValueError(f"不支援的講義格式: {ext}")
        pages = extract_pages_from_bytes(filename, data)
        sha = hashlib.sha256(data).hexdigest()[:16]
        doc_id = hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:16]
        now = time.time()
        mtime_val = float(mtime or now)
        clean_course = sanitize_segment(course_name, "未分類課程")

        with self.db._lock, self.db._connect() as conn:
            old = conn.execute("SELECT id, tags_json, ai_summary_md, ai_updated_at FROM course_docs WHERE rel_path = ?", (rel_path,)).fetchone()
            tags_json = old["tags_json"] if old else "[]"
            ai_summary = old["ai_summary_md"] if old else ""
            ai_updated = old["ai_updated_at"] if old else 0
            if old:
                doc_id = old["id"]
                conn.execute("DELETE FROM course_pages WHERE doc_id = ?", (doc_id,))
                conn.execute("DELETE FROM course_pages_fts WHERE doc_id = ?", (doc_id,))

            conn.execute(
                """
                INSERT INTO course_docs (id, rel_path, course_name, filename, ext, size_bytes, mtime, sha256, page_count, tags_json, ai_summary_md, ai_updated_at, indexed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    course_name=excluded.course_name,
                    filename=excluded.filename,
                    ext=excluded.ext,
                    size_bytes=excluded.size_bytes,
                    mtime=excluded.mtime,
                    sha256=excluded.sha256,
                    page_count=excluded.page_count,
                    indexed_at=excluded.indexed_at
                """,
                (doc_id, rel_path, clean_course, filename, ext, len(data), mtime_val, sha, len(pages), tags_json, ai_summary, ai_updated, now),
            )
            for pg in pages:
                conn.execute(
                    "INSERT INTO course_pages (doc_id, page_num, page_title, content, notes) VALUES (?, ?, ?, ?, ?)",
                    (doc_id, pg["page_num"], pg["page_title"], pg["content"], pg["notes"]),
                )
                conn.execute(
                    "INSERT INTO course_pages_fts (doc_id, course_name, filename, page_num, page_title, content, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (doc_id, clean_course, filename, pg["page_num"], pg["page_title"], pg["content"], pg["notes"]),
                )
        return {
            "id": doc_id,
            "rel_path": rel_path,
            "course_name": clean_course,
            "filename": filename,
            "ext": ext,
            "size_bytes": len(data),
            "page_count": len(pages),
        }

    def sync_courses_from_agx(self) -> Dict[str, Any]:
        """增量掃描 AGX SSD /mnt/Xavier/nas_shares/Courses 並自動解析新/異動檔案"""
        with self._lock:
            if self._syncing:
                return {"status": "already_syncing", "last_sync": self._last_sync}
            self._syncing = True

        started = time.time()
        scanned = 0
        indexed = 0
        skipped = 0
        removed = 0
        errors: List[str] = []
        seen_rel_paths = set()

        try:
            ssh, sftp = self._open_agx_sftp()
            try:
                self._sftp_makedirs(sftp, COURSES_REMOTE_ROOT)

                # Load existing mtime/size map for fast incremental skip
                with self.db._lock, self.db._connect() as conn:
                    existing = {
                        r["rel_path"]: (float(r["mtime"]), int(r["size_bytes"]))
                        for r in conn.execute("SELECT rel_path, mtime, size_bytes FROM course_docs").fetchall()
                    }

                def _walk(cur_remote: str, rel_prefix: str):
                    nonlocal scanned, indexed, skipped
                    for attr in sftp.listdir_attr(cur_remote):
                        name = attr.filename
                        if name.startswith(".") or name == ".rack_trash":
                            continue
                        full_remote = posixpath.join(cur_remote, name)
                        rel = f"{rel_prefix}/{name}" if rel_prefix else name
                        if stat.S_ISDIR(attr.st_mode):
                            _walk(full_remote, rel)
                            continue
                        ext = os.path.splitext(name)[1].lower()
                        if ext not in SUPPORTED_EXTS:
                            continue
                        if name.endswith("_AI筆記.md"):
                            continue
                        scanned += 1
                        seen_rel_paths.add(rel)
                        if attr.st_size > MAX_INDEX_FILE_BYTES:
                            skipped += 1
                            continue
                        prev = existing.get(rel)
                        if prev and abs(prev[0] - float(attr.st_mtime)) < 1.0 and prev[1] == int(attr.st_size):
                            skipped += 1
                            continue
                        try:
                            with sftp.open(full_remote, "rb") as rf:
                                raw = rf.read()
                            course_name = rel.split("/")[0] if "/" in rel else "未分類課程"
                            self.index_document_bytes(rel, course_name, name, raw, mtime=float(attr.st_mtime))
                            indexed += 1
                        except Exception as fe:
                            errors.append(f"{rel}: {str(fe)[:100]}")

                _walk(COURSES_REMOTE_ROOT, "")

                # Prune deleted docs
                stale = [rp for rp in existing.keys() if rp not in seen_rel_paths]
                if stale:
                    with self.db._lock, self.db._connect() as conn:
                        for rp in stale:
                            row = conn.execute("SELECT id FROM course_docs WHERE rel_path = ?", (rp,)).fetchone()
                            if row:
                                conn.execute("DELETE FROM course_pages WHERE doc_id = ?", (row["id"],))
                                conn.execute("DELETE FROM course_pages_fts WHERE doc_id = ?", (row["id"],))
                                conn.execute("DELETE FROM course_docs WHERE id = ?", (row["id"],))
                                removed += 1
            finally:
                sftp.close()
                ssh.close()

            self._last_sync = {
                "status": "ok",
                "ts": time.time(),
                "duration_sec": round(time.time() - started, 2),
                "scanned": scanned,
                "indexed": indexed,
                "skipped": skipped,
                "removed": removed,
                "errors": errors[:10],
            }
            return self._last_sync
        except Exception as e:
            self._last_sync = {"status": "error", "ts": time.time(), "error": str(e)[:240]}
            raise
        finally:
            with self._lock:
                self._syncing = False

    def upload_course_file(
        self,
        course_name: str,
        filename: str,
        raw_bytes: bytes,
        rel_subpath: str = "",
        conflict_action: str = "overwrite",
        auto_classify: bool = False,
    ) -> Dict[str, Any]:
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise ValueError("單檔上限 120 MB")
        safe_name = sanitize_segment(filename, "")
        ext = os.path.splitext(safe_name)[1].lower()
        if ext not in SUPPORTED_EXTS:
            raise ValueError(f"不支援的格式 {ext}（支援 .pptx / .pdf / .docx / .md / .txt / .ipynb / .py / .csv）")

        sha = hashlib.sha256(raw_bytes).hexdigest()[:16]
        auto_tags: List[str] = []
        raw_course = (course_name or "").strip()

        # 若勾選自動分類且未指定具體科目（或為「未分類課程」），先解析文字自動辨識科目與標籤
        if auto_classify and (not raw_course or raw_course == "未分類課程"):
            try:
                pages_preview = extract_pages_from_bytes(safe_name, raw_bytes)
                existing_courses = self._list_course_names()
                cls = self.classify_lecture(safe_name, pages_preview, existing_courses, use_ai=True)
                raw_course = cls.get("course_name") or "未分類課程"
                auto_tags = cls.get("tags") or []
            except Exception as ce:
                logger.debug(f"auto_classify on upload fallback: {ce}")

        safe_course = sanitize_segment(raw_course, "未分類課程")
        sub_segs = [
            sanitize_segment(seg, "")
            for seg in (rel_subpath or "").replace("\\", "/").split("/")
            if seg.strip() and seg.strip() not in (".", "..")
        ]
        sub_segs = [s for s in sub_segs if s]

        def _build_rel(name_val: str) -> str:
            return "/".join([safe_course] + sub_segs + [name_val]) if sub_segs else f"{safe_course}/{name_val}"

        rel_path = _build_rel(safe_name)
        action = (conflict_action or "overwrite").strip().lower()
        if action not in ("overwrite", "keep_both", "skip"):
            action = "overwrite"

        # 檢查是否與現有講義衝突（同名或相同內容）
        with self.db._lock, self.db._connect() as conn:
            existing_path = conn.execute("SELECT id, rel_path, course_name, filename, size_bytes, sha256 FROM course_docs WHERE rel_path = ?", (rel_path,)).fetchone()
            existing_sha = conn.execute("SELECT id, rel_path, course_name, filename, size_bytes, sha256 FROM course_docs WHERE sha256 = ? LIMIT 1", (sha,)).fetchone()

        if action == "skip" and (existing_path or existing_sha):
            hit = dict(existing_path or existing_sha)
            return {"status": "skipped", "reason": "duplicate", "existing": hit, "filename": safe_name, "course_name": safe_course}

        if action == "keep_both" and existing_path:
            stem, fext = os.path.splitext(safe_name)
            with self.db._lock, self.db._connect() as conn:
                idx = 2
                while idx < 500:
                    cand_name = f"{stem} ({idx}){fext}"
                    cand_rel = _build_rel(cand_name)
                    if not conn.execute("SELECT 1 FROM course_docs WHERE rel_path = ?", (cand_rel,)).fetchone():
                        safe_name = cand_name
                        rel_path = cand_rel
                        break
                    idx += 1

        remote_dir = posixpath.join(COURSES_REMOTE_ROOT, safe_course, *sub_segs) if sub_segs else posixpath.join(COURSES_REMOTE_ROOT, safe_course)
        remote_path = posixpath.join(remote_dir, safe_name)

        ssh, sftp = self._open_agx_sftp()
        try:
            self._sftp_makedirs(sftp, remote_dir)
            with sftp.open(remote_path, "wb") as wf:
                wf.write(raw_bytes)
            st = sftp.stat(remote_path)
            mtime = float(st.st_mtime)
        finally:
            sftp.close()
            ssh.close()

        doc = self.index_document_bytes(rel_path, safe_course, safe_name, raw_bytes, mtime=mtime)
        if auto_tags:
            try:
                self.update_doc_meta(doc["id"], tags=auto_tags)
                doc["tags"] = auto_tags
            except Exception:
                pass
        doc["status"] = "uploaded"
        doc["auto_classified"] = bool(auto_classify)
        return doc

    def read_doc_file(self, doc_id: str) -> Tuple[str, bytes]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT rel_path, filename FROM course_docs WHERE id = ?", (doc_id,)).fetchone()
        if not row:
            raise FileNotFoundError("找不到此課程講義")
        rel_path = row["rel_path"]
        if ".." in rel_path or rel_path.startswith("/"):
            raise ValueError("無效檔案路徑")
        remote_path = posixpath.join(COURSES_REMOTE_ROOT, rel_path)
        ssh, sftp = self._open_agx_sftp()
        try:
            with sftp.open(remote_path, "rb") as rf:
                return row["filename"], rf.read()
        finally:
            sftp.close()
            ssh.close()

    def update_doc_meta(self, doc_id: str, course_name: Optional[str] = None, tags: Optional[List[str]] = None) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT * FROM course_docs WHERE id = ?", (doc_id,)).fetchone()
            if not row:
                raise FileNotFoundError("找不到講義")
            new_course = sanitize_segment(course_name, row["course_name"]) if course_name else row["course_name"]
            new_tags = json.dumps([str(x).strip().lstrip("#")[:30] for x in (tags or []) if str(x).strip()][:12], ensure_ascii=False) if tags is not None else row["tags_json"]
            conn.execute("UPDATE course_docs SET course_name = ?, tags_json = ? WHERE id = ?", (new_course, new_tags, doc_id))
            conn.execute("UPDATE course_pages_fts SET course_name = ? WHERE doc_id = ?", (new_course, doc_id))
        return self.get_doc_detail(doc_id)

    def delete_doc(self, doc_id: str, delete_remote: bool = False) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT rel_path FROM course_docs WHERE id = ?", (doc_id,)).fetchone()
            if not row:
                raise FileNotFoundError("找不到講義")
            rel_path = row["rel_path"]
            conn.execute("DELETE FROM course_pages WHERE doc_id = ?", (doc_id,))
            conn.execute("DELETE FROM course_pages_fts WHERE doc_id = ?", (doc_id,))
            conn.execute("DELETE FROM course_docs WHERE id = ?", (doc_id,))

        if delete_remote and ".." not in rel_path and not rel_path.startswith("/"):
            try:
                ssh, sftp = self._open_agx_sftp()
                try:
                    sftp.remove(posixpath.join(COURSES_REMOTE_ROOT, rel_path))
                finally:
                    sftp.close()
                    ssh.close()
            except Exception as e:
                logger.warning(f"Remote course file delete skipped: {e}")
        return {"ok": True, "id": doc_id}

    # ------------------------------------------------------------------
    #  總覽、單檔詳情、毫秒級頁級全文秒查
    # ------------------------------------------------------------------
    def get_overview(self) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            docs = conn.execute(
                "SELECT id, rel_path, course_name, filename, ext, size_bytes, mtime, page_count, tags_json, (CASE WHEN ai_summary_md != '' THEN 1 ELSE 0 END) AS has_ai_summary, indexed_at FROM course_docs ORDER BY course_name ASC, filename ASC"
            ).fetchall()
            total_pages = int(conn.execute("SELECT COUNT(*) FROM course_pages").fetchone()[0])

        courses_map: Dict[str, Dict[str, Any]] = {}
        doc_list = []
        for r in docs:
            d = dict(r)
            try:
                d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
            except Exception:
                d["tags"] = []
            d["has_ai_summary"] = bool(d["has_ai_summary"])
            doc_list.append(d)
            cn = d["course_name"]
            c = courses_map.setdefault(cn, {"name": cn, "doc_count": 0, "page_count": 0, "total_bytes": 0})
            c["doc_count"] += 1
            c["page_count"] += int(d["page_count"] or 0)
            c["total_bytes"] += int(d["size_bytes"] or 0)

        return {
            "remote_root": COURSES_REMOTE_ROOT,
            "nas_share_name": "Courses",
            "total_courses": len(courses_map),
            "total_docs": len(doc_list),
            "total_pages": total_pages,
            "courses": sorted(courses_map.values(), key=lambda x: x["name"]),
            "docs": doc_list,
            "syncing": self._syncing,
            "last_sync": self._last_sync,
        }

    def get_doc_detail(self, doc_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            doc = conn.execute("SELECT * FROM course_docs WHERE id = ?", (doc_id,)).fetchone()
            if not doc:
                raise FileNotFoundError("找不到此課程講義")
            pages = conn.execute(
                "SELECT page_num, page_title, content, notes FROM course_pages WHERE doc_id = ? ORDER BY page_num ASC",
                (doc_id,),
            ).fetchall()
        d = dict(doc)
        try:
            d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        except Exception:
            d["tags"] = []
        d["pages"] = [dict(p) for p in pages]
        return d

    def search_pages(self, query: str, course_name: str = "", ext: str = "", limit: int = 40) -> Dict[str, Any]:
        """毫秒級中英文頁級全文秒查（結合 FTS5 + 精準子字串加權，避免中文斷詞漏檢）"""
        t0 = time.time()
        q = (query or "").strip()
        if not q:
            return {"query": "", "took_ms": 0, "total": 0, "hits": []}

        terms = [t for t in re.split(r"[\s,，、]+", q) if t]
        if not terms:
            return {"query": q, "took_ms": 0, "total": 0, "hits": []}

        sql_parts = [
            "SELECT p.doc_id, d.course_name, d.filename, d.ext, p.page_num, p.page_title, p.content, p.notes",
            "FROM course_pages p JOIN course_docs d ON d.id = p.doc_id WHERE 1=1",
        ]
        params: List[Any] = []
        if course_name:
            sql_parts.append("AND d.course_name = ?")
            params.append(course_name)
        if ext:
            norm_ext = ext if ext.startswith(".") else f".{ext}"
            sql_parts.append("AND d.ext = ?")
            params.append(norm_ext.lower())

        # 多關鍵字 AND 匹配（任一欄位命中該詞即可）
        for term in terms[:6]:
            like = f"%{term}%"
            sql_parts.append(
                "AND (d.course_name LIKE ? OR d.filename LIKE ? OR p.page_title LIKE ? OR p.content LIKE ? OR p.notes LIKE ?)"
            )
            params.extend([like, like, like, like, like])

        sql_parts.append("LIMIT ?")
        params.append(min(100, max(10, limit * 2)))

        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(" ".join(sql_parts), params).fetchall()

        hits = []
        for r in rows:
            hay_title = (r["page_title"] or "").lower()
            hay_body = f"{r['content'] or ''}\n{r['notes'] or ''}"
            hay_low = hay_body.lower()
            score = 0
            for t in terms:
                tl = t.lower()
                if tl in (r["filename"] or "").lower():
                    score += 8
                if tl in hay_title:
                    score += 10
                score += min(10, hay_low.count(tl) * 2)
            hits.append({
                "doc_id": r["doc_id"],
                "course_name": r["course_name"],
                "filename": r["filename"],
                "ext": r["ext"],
                "page_num": r["page_num"],
                "page_title": r["page_title"],
                "snippet": _make_snippet(f"{r['page_title']} — {hay_body}", terms),
                "score": score,
            })
        hits.sort(key=lambda x: (-x["score"], x["course_name"], x["filename"], x["page_num"]))
        hits = hits[:limit]
        return {
            "query": q,
            "terms": terms,
            "took_ms": round((time.time() - t0) * 1000.0, 1),
            "total": len(hits),
            "hits": hits,
        }

    # ------------------------------------------------------------------
    #  本地 Ollama AI 講義重點整理 / 考題生成 & 跨講義 Course RAG
    # ------------------------------------------------------------------
    def _pick_ollama_endpoint(self, requested_model: str = "") -> Tuple[str, str]:
        raw = (requested_model or "").strip()
        if "::" in raw:
            node_id, mname = raw.split("::", 1)
            dev = self.db.get_device(node_id, include_secrets=False) or {}
            if dev.get("ip"):
                port = int(dev.get("ollama_port") or (11435 if node_id == "jetson_agx" else 11434))
                if node_id == "jetson_agx" and port == 11434:
                    port = 11435
                return f"http://{dev['ip']}:{port}", mname.strip() or "qwen2.5:7b"
            raw = mname.strip()
        if raw.lower() == "auto":
            raw = ""

        base = os.environ.get("RACKMASTER_BASE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        if self.compute_pool is not None:
            try:
                ep = self.compute_pool.get_active_ollama_url()
                if ep:
                    base = ep.rstrip("/")
            except Exception:
                pass
        model = raw
        if not model:
            try:
                req = urllib.request.Request(f"{base}/api/tags")
                with urllib.request.urlopen(req, timeout=4) as resp:
                    tags = json.loads(resp.read().decode("utf-8"))
                    models = [m.get("name") for m in (tags.get("models") or []) if m.get("name")]
                    # 優先挑選中文能力佳的 qwen / gemma / llama 模型
                    for pref in ("qwen2.5:14b", "qwen3", "qwen2.5", "gemma3", "gemma2", "llama3"):
                        hit = next((m for m in models if pref in m.lower()), None)
                        if hit:
                            model = hit
                            break
                    if not model and models:
                        model = models[0]
            except Exception:
                model = "qwen2.5:7b"
        return base, model or "qwen2.5:7b"

    def _call_ollama(self, prompt: str, system: str, model: str = "", timeout: int = 180) -> Tuple[str, str]:
        base, chosen = self._pick_ollama_endpoint(model)
        payload = {
            "model": chosen,
            "stream": False,
            "think": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "options": {"temperature": 0.25, "num_ctx": 8192},
        }
        req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
                text = ((data.get("message") or {}).get("content") or "").strip()
        except Exception:
            payload.pop("think", None)
            req2 = urllib.request.Request(
                f"{base}/api/chat",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req2, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
                text = ((data.get("message") or {}).get("content") or "").strip()
        text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
        return text, chosen

    def ai_summarize_doc(self, doc_id: str, model: str = "") -> Dict[str, Any]:
        """一鍵 AI 整理單份 PPT / PDF：自動標籤、3 分鐘核心重點、名詞公式表、5 題模擬考題與詳解"""
        detail = self.get_doc_detail(doc_id)
        chunks = []
        total_chars = 0
        for p in detail["pages"]:
            part = f"[第 {p['page_num']} 頁 | {p['page_title']}]\n{p['content']}"
            if p.get("notes"):
                part += f"\n(講者備忘錄: {p['notes']})"
            if total_chars + len(part) > 14000:
                chunks.append(part[:max(400, 14000 - total_chars)])
                break
            chunks.append(part)
            total_chars += len(part)

        lecture_text = "\n\n".join(chunks)
        if not lecture_text.strip():
            raise ValueError("此檔案未能擷取到可讀文字（可能為純掃描圖片 PDF）")

        system_prompt = (
            "你是頂尖大學助教與筆記整理專家。請使用台灣繁體中文與清晰 Markdown 格式，"
            "嚴格根據提供的講義內容整理重點，不可憑空捏造講義中未提及的數據。"
        )
        user_prompt = f"""請為以下課程講義製作高效率考前複習筆記：
課程：{detail['course_name']}
檔名：{detail['filename']}（共 {detail['page_count']} 頁）

請依序輸出以下 4 個區塊：
1. **主題標籤**：在第一行用 `#標籤1 #標籤2 #標籤3` 列出 3~5 個主題標籤。
2. **📌 3 分鐘核心重點大綱**（條列各章節關鍵概念並標註頁碼，如 `[P.3]`）。
3. **📖 關鍵專有名詞 / 公式速查表**（使用 Markdown 表格：名詞/公式 | 白話解釋 | 頁碼）。
4. **📝 5 題期中/期末模擬考題與詳解**（含選擇題或簡答題與標準答案）。

--- 講義原文 ---
{lecture_text}
"""
        md, used_model = self._call_ollama(user_prompt, system_prompt, model=model)
        # 自動擷取第一行 #標籤
        found_tags = re.findall(r"#([\w\u4e00-\u9fff\-]{2,20})", md[:300])
        tags = list(dict.fromkeys(found_tags))[:6] or detail.get("tags") or []

        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                "UPDATE course_docs SET ai_summary_md = ?, tags_json = ?, ai_updated_at = ? WHERE id = ?",
                (md, json.dumps(tags, ensure_ascii=False), time.time(), doc_id),
            )

        return {
            "doc_id": doc_id,
            "model": used_model,
            "tags": tags,
            "ai_summary_md": md,
        }

    def ai_ask_courses(self, question: str, course_name: str = "", model: str = "") -> Dict[str, Any]:
        """跨講義 Course RAG：只依據真實講義內容回答，並附帶精確 [檔名 · 第 X 頁] 引用"""
        q = (question or "").strip()
        if not q:
            raise ValueError("請輸入要查詢的課程問題")

        tokens = _extract_search_tokens(q)
        sql = "SELECT p.doc_id, d.course_name, d.filename, p.page_num, p.page_title, p.content, p.notes FROM course_pages p JOIN course_docs d ON d.id = p.doc_id"
        params: List[Any] = []
        if course_name:
            sql += " WHERE d.course_name = ?"
            params.append(course_name)

        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        if not rows:
            raise ValueError("課程庫尚無已索引的講義，請先上傳或掃描課程檔案")

        scored = []
        for r in rows:
            blob = f"{r['course_name']} {r['filename']} {r['page_title']} {r['content']} {r['notes']}".lower()
            sc = 0
            for tok in tokens:
                tl = tok.lower()
                if len(tl) < 2:
                    continue
                cnt = blob.count(tl)
                if cnt > 0:
                    sc += min(8, cnt) * (3 if len(tl) >= 3 else 1)
            if sc > 0:
                scored.append((sc, r))

        scored.sort(key=lambda x: -x[0])
        top_rows = [r for _, r in scored[:6]]
        if not top_rows:
            # Fallback: use first few pages of the selected course so user gets helpful guidance
            top_rows = list(rows[:4])

        citations = []
        ctx_blocks = []
        for i, r in enumerate(top_rows, start=1):
            excerpt = re.sub(r"\s+", " ", f"{r['page_title']} {r['content']}").strip()[:1600]
            citations.append({
                "index": i,
                "doc_id": r["doc_id"],
                "course_name": r["course_name"],
                "filename": r["filename"],
                "page_num": r["page_num"],
                "page_title": r["page_title"],
                "excerpt": excerpt[:220] + ("..." if len(excerpt) > 220 else ""),
            })
            ctx_blocks.append(f"[來源 {i}：{r['course_name']} / {r['filename']} 第 {r['page_num']} 頁]\n{excerpt}")

        system_prompt = (
            "你是使用者的專屬課程講義 AI 助教。請使用台灣繁體中文作答，"
            "僅根據提供的講義摘錄回答問題，並在每個重點後標註來源格式 `[來源：檔名 第 X 頁]`。"
            "若講義中未包含答案，請誠實說明講義未提及，不要編造。"
        )
        user_prompt = f"問題：{q}\n\n--- 檢索到的相關講義頁面 ---\n" + "\n\n".join(ctx_blocks)
        answer, used_model = self._call_ollama(user_prompt, system_prompt, model=model)
        return {
            "question": q,
            "course_name": course_name or "全部課程",
            "model": used_model,
            "answer": answer,
            "citations": citations,
        }

    # ------------------------------------------------------------------
    #  v8.6 新增：重複檔案預檢、庫內重複掃描與 AI＋規則自動分類整理
    # ------------------------------------------------------------------
    def _list_course_names(self) -> List[str]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT course_name FROM course_docs WHERE course_name != '未分類課程' ORDER BY course_name ASC"
            ).fetchall()
        return [r["course_name"] for r in rows]

    def check_duplicates(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """上傳前批次檢查重複：同時比對 SHA-256 內容指紋與同科目/同名檔案"""
        with self.db._lock, self.db._connect() as conn:
            docs = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, rel_path, course_name, filename, ext, size_bytes, mtime, sha256, page_count FROM course_docs"
                ).fetchall()
            ]
        by_rel = {d["rel_path"].lower(): d for d in docs}
        by_sha: Dict[str, Dict[str, Any]] = {}
        by_name: Dict[str, List[Dict[str, Any]]] = {}
        for d in docs:
            if d.get("sha256"):
                by_sha.setdefault(d["sha256"].lower(), d)
            by_name.setdefault(d["filename"].lower(), []).append(d)

        conflicts = []
        for idx, it in enumerate(items or []):
            cid = str(it.get("client_id") or idx)
            raw_course = sanitize_segment(str(it.get("course_name") or ""), "未分類課程")
            fname = sanitize_segment(str(it.get("filename") or ""), "")
            sub = "/".join(
                sanitize_segment(s, "")
                for s in str(it.get("rel_subpath") or "").replace("\\", "/").split("/")
                if s.strip() and s.strip() not in (".", "..")
            )
            rel = f"{raw_course}/{sub}/{fname}" if sub else f"{raw_course}/{fname}"
            sha16 = str(it.get("sha256") or "").strip().lower()[:16]
            size_b = int(it.get("size_bytes") or 0)

            hit = None
            match_type = ""
            if sha16 and sha16 in by_sha:
                hit = by_sha[sha16]
                match_type = "exact_content"
            elif rel.lower() in by_rel:
                hit = by_rel[rel.lower()]
                match_type = "same_path"
            elif fname.lower() in by_name:
                # 若未指定科目（自動分類模式）但庫內已有同名檔，同樣通知使用者確認
                hit = by_name[fname.lower()][0]
                match_type = "same_name"

            if hit:
                conflicts.append({
                    "client_id": cid,
                    "match_type": match_type,
                    "incoming": {
                        "course_name": raw_course,
                        "rel_subpath": sub,
                        "filename": fname,
                        "size_bytes": size_b,
                        "sha256": sha16,
                    },
                    "existing": {
                        "id": hit["id"],
                        "course_name": hit["course_name"],
                        "rel_path": hit["rel_path"],
                        "filename": hit["filename"],
                        "size_bytes": hit["size_bytes"],
                        "mtime": hit["mtime"],
                        "page_count": hit["page_count"],
                    },
                })
        return {"total_checked": len(items or []), "conflict_count": len(conflicts), "conflicts": conflicts}

    def find_library_duplicates(self) -> Dict[str, Any]:
        """掃描課程庫內已存在的重複講義（完全相同內容 SHA-256 或重複檔名）"""
        with self.db._lock, self.db._connect() as conn:
            docs = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, rel_path, course_name, filename, ext, size_bytes, mtime, sha256, page_count FROM course_docs ORDER BY mtime DESC"
                ).fetchall()
            ]
        by_sha: Dict[str, List[Dict[str, Any]]] = {}
        by_name: Dict[str, List[Dict[str, Any]]] = {}
        for d in docs:
            if d.get("sha256"):
                by_sha.setdefault(d["sha256"], []).append(d)
            by_name.setdefault(d["filename"].lower(), []).append(d)

        groups = []
        seen_doc_ids = set()
        for sha, grp in by_sha.items():
            if len(grp) > 1:
                groups.append({"kind": "exact_content", "key": sha, "count": len(grp), "docs": grp})
                for d in grp:
                    seen_doc_ids.add(d["id"])
        for nm, grp in by_name.items():
            rem = [d for d in grp if d["id"] not in seen_doc_ids]
            if len(grp) > 1 and len(rem) > 0:
                groups.append({"kind": "same_name", "key": nm, "count": len(grp), "docs": grp})
        return {"group_count": len(groups), "groups": groups}

    def classify_lecture(
        self,
        filename: str,
        pages: List[Dict[str, Any]],
        existing_courses: Optional[List[str]] = None,
        use_ai: bool = True,
    ) -> Dict[str, Any]:
        """兩段式智慧分類：規則特徵秒判 ＋ 本地 Ollama 結合現有科目精準歸類與標籤擷取"""
        existing = [c for c in (existing_courses or []) if c and c != "未分類課程"]
        sample_parts = [filename]
        for p in (pages or [])[:4]:
            if p.get("page_title"):
                sample_parts.append(p["page_title"])
            if p.get("content"):
                sample_parts.append(p["content"][:500])
        blob = "\n".join(sample_parts)
        low = blob.lower()

        # 萃取常見週次／章節／考前標籤
        auto_tags: List[str] = []
        for m in re.findall(r"(?:week|wk|ch|chap|chapter|lec|lecture|lab)\s*0*(\d{1,2})", low):
            pass
        wk = re.search(r"(?:week|wk)\s*[-_]?0*(\d{1,2})", low)
        if wk:
            auto_tags.append(f"Week{int(wk.group(1)):02d}")
        ch = re.search(r"(?:ch|chapter)\s*[-_]?0*(\d{1,2})", low)
        if ch:
            auto_tags.append(f"Ch{int(ch.group(1))}")
        if any(k in low for k in ("midterm", "期中")):
            auto_tags.append("期中考")
        if any(k in low for k in ("final", "期末")):
            auto_tags.append("期末考")
        if any(k in low for k in ("lab", "homework", "hw", "作業", "實驗")):
            auto_tags.append("實作作業")

        # 1. 優先比對使用者現有科目名稱（完全命中檔名或標題）
        rule_course = ""
        for ec in existing:
            if len(ec) >= 2 and ec.lower() in low:
                rule_course = ec
                break

        # 2. 常見學科特徵規則（中英雙語）
        SUBJECT_RULES = [
            ("作業系統", ("operating system", "deadlock", "semaphore", "mutex", "paging", "virtual memory", "process scheduling", "cpu scheduling", "作業系統", "死結", "排程", "行程", "分頁")),
            ("機器學習與AI", ("machine learning", "deep learning", "neural network", "backpropagation", "gradient descent", "transformer", "cnn", "rnn", "llm", "overfitting", "機器學習", "深度學習", "類神經", "梯度下降", "反向傳播")),
            ("演算法與資料結構", ("algorithm", "data structure", "dynamic programming", "binary tree", "dijkstra", "quicksort", "big-o", "np-complete", "演算法", "資料結構", "動態規劃", "二元樹", "圖論")),
            ("計算機網路", ("computer network", "tcp/ip", "udp", "http", "dns", "routing", "ospf", "congestion control", "osi model", "socket", "計算機網路", "網路協定", "擁塞控制", "封包")),
            ("資料庫系統", ("database", "sql", "b+ tree", "normalization", "acid", "transaction", "er diagram", "relational algebra", "資料庫", "正規化", "交易處理", "關聯式")),
            ("計算機結構", ("computer architecture", "pipeline", "cache", "risc-v", "mips", "assembly", "alu", "cpu design", "計算機組織", "計算機結構", "管線", "組合語言")),
            ("資訊安全", ("cybersecurity", "cryptography", "aes", "rsa", "xss", "sql injection", "firewall", "zero trust", "資訊安全", "密碼學", "滲透", "防火牆")),
            ("線性代數", ("linear algebra", "eigenvalue", "eigenvector", "matrix", "determinant", "svd", "vector space", "線性代數", "特徵值", "矩陣", "向量空間")),
            ("機率與統計", ("probability", "statistics", "bayesian", "gaussian", "normal distribution", "hypothesis testing", "variance", "機率", "統計", "貝氏", "常態分佈", "迴歸")),
            ("微積分", ("calculus", "derivative", "integral", "taylor series", "differential equation", "微積分", "導數", "積分", "微分方程")),
            ("軟體工程", ("software engineering", "agile", "scrum", "uml", "design pattern", "ci/cd", "unit test", "軟體工程", "設計模式", "敏捷")),
            ("數位邏輯與嵌入式", ("verilog", "fpga", "embedded", "arduino", "stm32", "jetson", "gpio", "pwm", "數位邏輯", "嵌入式", "微處理機")),
            ("程式設計", ("python", "c++", "java", "javascript", "object-oriented", "pointer", "recursion", "程式設計", "物件導向")),
        ]
        if not rule_course:
            best_score = 0
            best_subj = ""
            for subj, kws in SUBJECT_RULES:
                sc = sum(2 if kw in filename.lower() else 1 for kw in kws if kw in low)
                if sc > best_score:
                    best_score = sc
                    best_subj = subj
            if best_score >= 2:
                rule_course = best_subj

        # 3. 若啟用本地 Ollama AI，請 AI 做最終科目歸類與精煉標籤（優先沿用現有科目避免碎片化）
        if use_ai:
            try:
                ex_str = "、".join(existing[:25]) if existing else "（尚無，可自行命名簡潔繁中科目名）"
                sys_p = "你是大學課程講義自動分類助教。請嚴格只回傳 JSON，格式為 {\"course_name\":\"簡短科目名\",\"tags\":[\"標籤1\",\"標籤2\"]}，不要輸出其他說明文字。"
                usr_p = (
                    f"檔名：{filename}\n"
                    f"使用者現有科目清單（若符合請優先沿用）：{ex_str}\n"
                    f"規則初判建議：{rule_course or '無'}\n"
                    f"講義開頭摘錄：\n{blob[:1400]}\n\n"
                    "請回傳最適合的繁體中文科目資料夾名稱（2~12字，不含斜線）與 2~4 個精準主題標籤 JSON。"
                )
                raw_reply, _ = self._call_ollama(usr_p, sys_p, timeout=25)
                m = re.search(r"\{[\s\S]*?\}", raw_reply)
                if m:
                    parsed = json.loads(m.group(0))
                    ai_course = sanitize_segment(str(parsed.get("course_name") or ""), "")
                    ai_tags = [str(x).strip().lstrip("#")[:20] for x in (parsed.get("tags") or []) if str(x).strip()]
                    merged_tags = list(dict.fromkeys(auto_tags + ai_tags))[:6]
                    if ai_course:
                        return {"course_name": ai_course, "tags": merged_tags, "method": "ai"}
            except Exception as e:
                logger.debug(f"AI classify fallback to rule: {e}")

        final_course = rule_course or "未分類課程"
        if final_course != "未分類課程" and final_course not in auto_tags:
            auto_tags.insert(0, final_course)
        return {"course_name": final_course, "tags": list(dict.fromkeys(auto_tags))[:6], "method": "rule"}

    def move_doc_to_course(self, doc_id: str, new_course_name: str, tags: Optional[List[str]] = None, move_remote: bool = True) -> Dict[str, Any]:
        """將講義歸類至新科目並同步搬移 AGX SSD 實體檔案至對應科目資料夾"""
        new_course = sanitize_segment(new_course_name, "未分類課程")
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT * FROM course_docs WHERE id = ?", (doc_id,)).fetchone()
            if not row:
                raise FileNotFoundError("找不到講義")
            old_rel = row["rel_path"]
            fname = row["filename"]
            old_course = row["course_name"]
            new_rel = old_rel
            if old_course != new_course:
                parts = old_rel.split("/")
                sub = parts[1:-1] if len(parts) > 2 else []
                cand_rel = "/".join([new_course] + sub + [fname]) if sub else f"{new_course}/{fname}"
                # 避免目標路徑衝突
                if conn.execute("SELECT 1 FROM course_docs WHERE rel_path = ? AND id != ?", (cand_rel, doc_id)).fetchone():
                    stem, fext = os.path.splitext(fname)
                    idx = 2
                    while idx < 200:
                        alt_name = f"{stem} ({idx}){fext}"
                        alt_rel = "/".join([new_course] + sub + [alt_name]) if sub else f"{new_course}/{alt_name}"
                        if not conn.execute("SELECT 1 FROM course_docs WHERE rel_path = ?", (alt_rel,)).fetchone():
                            fname = alt_name
                            cand_rel = alt_rel
                            break
                        idx += 1
                new_rel = cand_rel

        if move_remote and new_rel != old_rel and ".." not in old_rel and ".." not in new_rel:
            try:
                ssh, sftp = self._open_agx_sftp()
                try:
                    src_remote = posixpath.join(COURSES_REMOTE_ROOT, old_rel)
                    dst_remote = posixpath.join(COURSES_REMOTE_ROOT, new_rel)
                    self._sftp_makedirs(sftp, posixpath.dirname(dst_remote))
                    sftp.rename(src_remote, dst_remote)
                finally:
                    sftp.close()
                    ssh.close()
            except Exception as e:
                logger.warning(f"Remote move skipped ({old_rel} -> {new_rel}): {e}")

        with self.db._lock, self.db._connect() as conn:
            cur_tags_json = row["tags_json"]
            if tags is not None:
                cur_tags_json = json.dumps([str(x).strip().lstrip("#")[:30] for x in tags if str(x).strip()][:12], ensure_ascii=False)
            conn.execute(
                "UPDATE course_docs SET course_name = ?, rel_path = ?, filename = ?, tags_json = ? WHERE id = ?",
                (new_course, new_rel, fname, cur_tags_json, doc_id),
            )
            conn.execute(
                "UPDATE course_pages_fts SET course_name = ?, filename = ? WHERE doc_id = ?",
                (new_course, fname, doc_id),
            )
        return self.get_doc_detail(doc_id)

    def auto_organize_library(
        self,
        only_uncategorized: bool = False,
        use_ai: bool = True,
        move_remote: bool = True,
    ) -> Dict[str, Any]:
        """一鍵自動整理分類課程講義並同步搬移至各科目資料夾"""
        with self.db._lock, self.db._connect() as conn:
            if only_uncategorized:
                docs = conn.execute("SELECT id, course_name, filename FROM course_docs WHERE course_name = '未分類課程'").fetchall()
            else:
                docs = conn.execute("SELECT id, course_name, filename FROM course_docs WHERE course_name != '使用指南'").fetchall()

        existing_courses = self._list_course_names()
        moved = []
        unchanged = 0
        for d in docs:
            detail = self.get_doc_detail(d["id"])
            cls = self.classify_lecture(detail["filename"], detail["pages"], existing_courses, use_ai=use_ai)
            target_course = cls["course_name"]
            new_tags = list(dict.fromkeys((detail.get("tags") or []) + (cls.get("tags") or [])))[:8]
            if target_course != "未分類課程" and target_course not in existing_courses:
                existing_courses.append(target_course)
            if target_course != detail["course_name"] or set(new_tags) != set(detail.get("tags") or []):
                self.move_doc_to_course(d["id"], target_course, tags=new_tags, move_remote=move_remote)
                moved.append({
                    "id": d["id"],
                    "filename": detail["filename"],
                    "from": detail["course_name"],
                    "to": target_course,
                    "tags": new_tags,
                    "method": cls.get("method", "rule"),
                })
            else:
                unchanged += 1
        return {
            "status": "ok",
            "total_checked": len(docs),
            "organized_count": len(moved),
            "unchanged_count": unchanged,
            "changes": moved,
        }
