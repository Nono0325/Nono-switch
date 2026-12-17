# ==============================================================================
#  Rack Master v2.0 - SQLite 加密儲存與時序資料庫核心 (Database & Schema Manager)
# ==============================================================================

import os
import json
import time
import sqlite3
import threading
from typing import Dict, Any, List, Optional

from core.security import SecurityManager


class DatabaseManager:
    """統一管理 SQLite 資料庫 (管理員、多機櫃、加密設備憑證、待配對節點、功耗時序、告警與 OTA 紀錄)"""

    def __init__(self, data_dir: str, security: Optional[SecurityManager] = None):
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self.db_path = os.path.join(self.data_dir, "rackmaster.db")
        self.security = security or SecurityManager(self.data_dir)
        self._lock = threading.RLock()
        self._tv_cache: Dict[str, int] = {}
        self._meta_cache: Dict[str, Optional[str]] = {}
        self._racks_cache: Optional[List[Dict[str, Any]]] = None
        self._shared_conn: Optional[sqlite3.Connection] = None
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        with self._lock:
            if self._shared_conn is None:
                conn = sqlite3.connect(self.db_path, timeout=15.0, check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute("PRAGMA temp_store=MEMORY;")
                conn.execute("PRAGMA cache_size=-8000;")
                conn.execute("PRAGMA mmap_size=67108864;")
                conn.execute("PRAGMA foreign_keys=ON;")
                self._shared_conn = conn
            return self._shared_conn

    def close(self):
        with self._lock:
            if self._shared_conn is not None:
                try:
                    self._shared_conn.close()
                except Exception:
                    pass
                self._shared_conn = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def prune_and_optimize(self, uptime_days: int = 7, metrics_days: int = 7, energy_days: int = 30, max_news: int = 600) -> Dict[str, int]:
        """定期清理高頻時序表與過期新聞文章並執行 PRAGMA optimize，防止長期運作 DB 膨脹"""
        now = time.time()
        removed: Dict[str, int] = {}
        with self._lock, self._connect() as conn:
            for tbl, col, cutoff in (
                ("service_uptime_checks", "ts", now - uptime_days * 86400.0),
                ("node_metrics_ts", "ts", now - metrics_days * 86400.0),
                ("energy_samples", "ts", now - energy_days * 86400.0),
            ):
                try:
                    cur = conn.execute(f"DELETE FROM {tbl} WHERE {col} < ?", (cutoff,))
                    removed[tbl] = cur.rowcount
                except Exception:
                    pass
            try:
                cur = conn.execute(
                    """DELETE FROM news_articles
                       WHERE id NOT IN (SELECT id FROM news_articles ORDER BY published_ts DESC LIMIT ?)""",
                    (max_news,),
                )
                removed["news_articles"] = cur.rowcount
            except Exception:
                pass
            try:
                conn.execute("PRAGMA optimize;")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
        return removed

    def downsample_telemetry(self, raw_keep_hours: int = 24, hourly_keep_days: int = 90) -> Dict[str, Any]:
        """v12.0 B2: 將超過 24 小時之高頻 1 分鐘監控與 Uptime 紀錄降採樣彙總至每小時表，大幅縮減 SQLite 寫入與體積"""
        now = time.time()
        raw_cutoff = now - max(1, int(raw_keep_hours)) * 3600.0
        hourly_cutoff = now - max(7, int(hourly_keep_days)) * 86400.0
        stats: Dict[str, Any] = {
            "metrics_rolled_hours": 0,
            "metrics_raw_pruned": 0,
            "uptime_rolled_hours": 0,
            "uptime_raw_pruned": 0,
            "hourly_expired_pruned": 0,
        }
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS node_metrics_hourly (
                    device_id TEXT NOT NULL,
                    hour_bucket INTEGER NOT NULL,
                    samples INTEGER DEFAULT 0,
                    cpu_avg REAL DEFAULT 0,
                    cpu_max REAL DEFAULT 0,
                    gpu_avg REAL DEFAULT 0,
                    mem_avg REAL DEFAULT 0,
                    temp_avg REAL DEFAULT 0,
                    temp_max REAL DEFAULT 0,
                    power_avg REAL DEFAULT 0,
                    PRIMARY KEY (device_id, hour_bucket)
                );
                CREATE TABLE IF NOT EXISTS service_uptime_hourly (
                    service_id TEXT NOT NULL,
                    hour_bucket INTEGER NOT NULL,
                    checks INTEGER DEFAULT 0,
                    up_count INTEGER DEFAULT 0,
                    latency_avg_ms REAL DEFAULT 0,
                    latency_max_ms REAL DEFAULT 0,
                    PRIMARY KEY (service_id, hour_bucket)
                );
                """
            )
            try:
                cur_m = conn.execute(
                    """INSERT INTO node_metrics_hourly
                       (device_id, hour_bucket, samples, cpu_avg, cpu_max, gpu_avg, mem_avg, temp_avg, temp_max, power_avg)
                       SELECT device_id,
                              CAST(ts / 3600 AS INTEGER) * 3600 AS hb,
                              COUNT(*),
                              ROUND(AVG(cpu_pct), 2),
                              ROUND(MAX(cpu_pct), 2),
                              ROUND(AVG(gpu_pct), 2),
                              ROUND(AVG(mem_pct), 2),
                              ROUND(AVG(temp_c), 2),
                              ROUND(MAX(temp_c), 2),
                              ROUND(AVG(power_w), 2)
                       FROM node_metrics_ts
                       WHERE ts < ?
                       GROUP BY device_id, hb
                       ON CONFLICT(device_id, hour_bucket) DO UPDATE SET
                         samples=excluded.samples,
                         cpu_avg=excluded.cpu_avg,
                         cpu_max=excluded.cpu_max,
                         gpu_avg=excluded.gpu_avg,
                         mem_avg=excluded.mem_avg,
                         temp_avg=excluded.temp_avg,
                         temp_max=excluded.temp_max,
                         power_avg=excluded.power_avg""",
                    (raw_cutoff,),
                )
                stats["metrics_rolled_hours"] = cur_m.rowcount
                stats["metrics_raw_pruned"] = conn.execute("DELETE FROM node_metrics_ts WHERE ts < ?", (raw_cutoff,)).rowcount
            except Exception as e:
                stats["metrics_error"] = str(e)

            try:
                cur_u = conn.execute(
                    """INSERT INTO service_uptime_hourly
                       (service_id, hour_bucket, checks, up_count, latency_avg_ms, latency_max_ms)
                       SELECT service_id,
                              CAST(ts / 3600 AS INTEGER) * 3600 AS hb,
                              COUNT(*),
                              SUM(CASE WHEN up != 0 THEN 1 ELSE 0 END),
                              ROUND(AVG(latency_ms), 2),
                              ROUND(MAX(latency_ms), 2)
                       FROM service_uptime_checks
                       WHERE ts < ?
                       GROUP BY service_id, hb
                       ON CONFLICT(service_id, hour_bucket) DO UPDATE SET
                         checks=excluded.checks,
                         up_count=excluded.up_count,
                         latency_avg_ms=excluded.latency_avg_ms,
                         latency_max_ms=excluded.latency_max_ms""",
                    (raw_cutoff,),
                )
                stats["uptime_rolled_hours"] = cur_u.rowcount
                stats["uptime_raw_pruned"] = conn.execute("DELETE FROM service_uptime_checks WHERE ts < ?", (raw_cutoff,)).rowcount
            except Exception as e:
                stats["uptime_error"] = str(e)

            try:
                p1 = conn.execute("DELETE FROM node_metrics_hourly WHERE hour_bucket < ?", (int(hourly_cutoff),)).rowcount
                p2 = conn.execute("DELETE FROM service_uptime_hourly WHERE hour_bucket < ?", (int(hourly_cutoff),)).rowcount
                stats["hourly_expired_pruned"] = p1 + p2
                conn.execute("PRAGMA optimize;")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
        return stats

    def _init_schema(self):
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS system_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'admin',
                    token_version INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    last_login REAL
                );

                CREATE TABLE IF NOT EXISTS racks (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    location TEXT DEFAULT '',
                    sort_order INTEGER DEFAULT 0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY,
                    rack_id TEXT NOT NULL DEFAULT 'default',
                    name TEXT NOT NULL,
                    hostname TEXT DEFAULT '',
                    category TEXT DEFAULT '節點',
                    type TEXT DEFAULT 'universal_agent',
                    driver TEXT DEFAULT 'agent',
                    ip TEXT NOT NULL,
                    port INTEGER DEFAULT 9100,
                    mac TEXT DEFAULT '',
                    gpio_pin INTEGER,
                    ssh_user TEXT DEFAULT 'root',
                    ssh_pass_enc TEXT DEFAULT '',
                    agent_token_enc TEXT DEFAULT '',
                    extra_config_enc TEXT DEFAULT '',
                    paired INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pending_devices (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    hostname TEXT DEFAULT '',
                    type TEXT DEFAULT 'universal_agent',
                    ip TEXT NOT NULL,
                    port INTEGER DEFAULT 9100,
                    mac TEXT DEFAULT '',
                    capabilities_json TEXT DEFAULT '[]',
                    agent_version TEXT DEFAULT '',
                    first_seen REAL NOT NULL,
                    last_seen REAL NOT NULL,
                    status TEXT DEFAULT 'pending'
                );

                CREATE TABLE IF NOT EXISTS service_configs (
                    service_key TEXT PRIMARY KEY,
                    enabled INTEGER DEFAULT 1,
                    public_json TEXT DEFAULT '{}',
                    secret_enc TEXT DEFAULT '',
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS energy_samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    total_watts REAL NOT NULL,
                    baseline_watts REAL NOT NULL,
                    saved_watts REAL NOT NULL,
                    night_mode_active INTEGER DEFAULT 0,
                    online_nodes INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_energy_ts ON energy_samples(ts);

                CREATE TABLE IF NOT EXISTS notification_channels (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    enabled INTEGER DEFAULT 1,
                    config_enc TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alert_rules (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    operator TEXT NOT NULL DEFAULT '>',
                    threshold REAL NOT NULL,
                    cooldown_secs INTEGER DEFAULT 300,
                    trigger_ha_fan INTEGER DEFAULT 0,
                    ha_fan_entity TEXT DEFAULT '',
                    enabled INTEGER DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS alert_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    severity TEXT NOT NULL,
                    device_id TEXT DEFAULT '',
                    rule_id TEXT DEFAULT '',
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    notified INTEGER DEFAULT 0,
                    acknowledged INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alert_events(ts DESC);

                CREATE TABLE IF NOT EXISTS ai_deployments (
                    id TEXT PRIMARY KEY,
                    app_id TEXT NOT NULL,
                    target_device_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    url TEXT DEFAULT '',
                    config_json TEXT DEFAULT '{}',
                    logs_text TEXT DEFAULT '',
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ota_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    target_id TEXT NOT NULL,
                    from_version TEXT DEFAULT '',
                    to_version TEXT DEFAULT '',
                    status TEXT NOT NULL,
                    rollback_performed INTEGER DEFAULT 0,
                    detail TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS quant_orders (
                    id TEXT PRIMARY KEY,
                    ts REAL NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'paper',
                    role TEXT NOT NULL DEFAULT 'champion',
                    model_id TEXT DEFAULT '',
                    inst_id TEXT NOT NULL,
                    side TEXT NOT NULL,
                    order_type TEXT NOT NULL DEFAULT 'market',
                    qty REAL NOT NULL DEFAULT 0,
                    price REAL NOT NULL DEFAULT 0,
                    notional_usdt REAL NOT NULL DEFAULT 0,
                    fee_usdt REAL NOT NULL DEFAULT 0,
                    slippage_bps REAL NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'filled',
                    okx_ord_id TEXT DEFAULT '',
                    stop_loss_px REAL DEFAULT 0,
                    take_profit_px REAL DEFAULT 0,
                    pnl_usdt REAL DEFAULT 0,
                    reason TEXT DEFAULT '',
                    risk_checks_json TEXT DEFAULT '[]'
                );
                CREATE INDEX IF NOT EXISTS idx_quant_orders_ts ON quant_orders(ts DESC);

                CREATE TABLE IF NOT EXISTS quant_positions (
                    pos_key TEXT PRIMARY KEY,
                    role TEXT NOT NULL DEFAULT 'champion',
                    inst_id TEXT NOT NULL,
                    qty REAL NOT NULL DEFAULT 0,
                    avg_entry_px REAL NOT NULL DEFAULT 0,
                    stop_loss_px REAL NOT NULL DEFAULT 0,
                    take_profit_px REAL NOT NULL DEFAULT 0,
                    sl_ord_id TEXT DEFAULT '',
                    opened_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS quant_equity_ts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    role TEXT NOT NULL DEFAULT 'champion',
                    mode TEXT NOT NULL DEFAULT 'paper',
                    equity_usdt REAL NOT NULL,
                    cash_usdt REAL NOT NULL,
                    unrealized_pnl REAL NOT NULL DEFAULT 0,
                    realized_pnl REAL NOT NULL DEFAULT 0,
                    drawdown_pct REAL NOT NULL DEFAULT 0,
                    regime TEXT DEFAULT 'range'
                );
                CREATE INDEX IF NOT EXISTS idx_quant_eq_ts ON quant_equity_ts(role, ts DESC);

                CREATE TABLE IF NOT EXISTS quant_models (
                    model_id TEXT PRIMARY KEY,
                    version TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'challenger',
                    created_at REAL NOT NULL,
                    trained_on_node TEXT DEFAULT 'jetson_agx',
                    sha256 TEXT DEFAULT '',
                    artifact_json TEXT NOT NULL,
                    backtest_metrics_json TEXT DEFAULT '{}',
                    shadow_metrics_json TEXT DEFAULT '{}',
                    shadow_started_at REAL DEFAULT 0,
                    promoted_at REAL DEFAULT 0,
                    notes TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS quant_risk_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'warning',
                    event_type TEXT NOT NULL,
                    inst_id TEXT DEFAULT '',
                    detail TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_quant_risk_ts ON quant_risk_events(ts DESC);

                CREATE TABLE IF NOT EXISTS quant_daily_digests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date_str TEXT NOT NULL,
                    ts REAL NOT NULL,
                    engine TEXT NOT NULL DEFAULT 'ollama',
                    model_name TEXT DEFAULT '',
                    title TEXT NOT NULL,
                    summary_md TEXT NOT NULL,
                    metrics_json TEXT DEFAULT '{}',
                    pushed INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_quant_digest_ts ON quant_daily_digests(ts DESC);

                CREATE TABLE IF NOT EXISTS dev_studio_jobs (
                    job_id TEXT PRIMARY KEY,
                    project_slug TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    template TEXT NOT NULL DEFAULT 'python_cli',
                    llm_provider TEXT NOT NULL DEFAULT 'xavier_ollama',
                    llm_model TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'queued',
                    iteration INTEGER DEFAULT 0,
                    max_iterations INTEGER DEFAULT 3,
                    files_json TEXT DEFAULT '{}',
                    security_report_json TEXT DEFAULT '{}',
                    test_report_json TEXT DEFAULT '{}',
                    logs_text TEXT DEFAULT '',
                    github_repo_url TEXT DEFAULT '',
                    github_branch TEXT DEFAULT '',
                    github_pr_url TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_dev_jobs_ts ON dev_studio_jobs(created_at DESC);

                CREATE TABLE IF NOT EXISTS firewall_rules (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    direction TEXT NOT NULL DEFAULT 'in',
                    action TEXT NOT NULL DEFAULT 'allow',
                    port TEXT NOT NULL,
                    proto TEXT NOT NULL DEFAULT 'tcp',
                    source_cidr TEXT NOT NULL DEFAULT '192.168.50.0/24',
                    protected INTEGER DEFAULT 0,
                    enabled INTEGER DEFAULT 1,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS firewall_blocked_ips (
                    ip TEXT PRIMARY KEY,
                    reason TEXT DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'manual',
                    created_at REAL NOT NULL,
                    expires_at REAL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS firewall_audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'info',
                    event_type TEXT NOT NULL,
                    ip TEXT DEFAULT '',
                    detail TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_fw_audit_ts ON firewall_audit_logs(ts DESC);

                CREATE TABLE IF NOT EXISTS news_sources (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'world',
                    url TEXT NOT NULL,
                    lang TEXT NOT NULL DEFAULT 'en',
                    enabled INTEGER DEFAULT 1,
                    builtin INTEGER DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS news_articles (
                    id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    title TEXT NOT NULL,
                    link TEXT NOT NULL,
                    summary TEXT DEFAULT '',
                    title_zh TEXT DEFAULT '',
                    summary_zh TEXT DEFAULT '',
                    published_ts REAL NOT NULL,
                    fetched_ts REAL NOT NULL,
                    bookmarked INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_news_pub_ts ON news_articles(published_ts DESC);

                CREATE TABLE IF NOT EXISTS news_briefings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date_str TEXT NOT NULL,
                    ts REAL NOT NULL,
                    engine TEXT NOT NULL DEFAULT 'openclaw_ollama',
                    model_name TEXT DEFAULT '',
                    title TEXT NOT NULL,
                    briefing_md TEXT NOT NULL,
                    article_count INTEGER DEFAULT 0,
                    pushed INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_news_brief_ts ON news_briefings(ts DESC);

                CREATE TABLE IF NOT EXISTS node_metrics_ts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    device_id TEXT NOT NULL,
                    cpu_pct REAL DEFAULT 0,
                    gpu_pct REAL DEFAULT 0,
                    mem_pct REAL DEFAULT 0,
                    temp_c REAL DEFAULT 0,
                    power_w REAL DEFAULT 0,
                    gpu_vram_gb REAL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_node_metrics_dev_ts ON node_metrics_ts(device_id, ts DESC);

                CREATE TABLE IF NOT EXISTS service_uptime_checks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    service_id TEXT NOT NULL,
                    up INTEGER NOT NULL DEFAULT 0,
                    latency_ms REAL DEFAULT 0,
                    status_code INTEGER DEFAULT 0,
                    note TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS scheduler_telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    source TEXT NOT NULL DEFAULT 'ollama_pool',
                    routing_mode TEXT NOT NULL DEFAULT 'dueling_ddqn',
                    requested_model TEXT DEFAULT '',
                    effective_model TEXT DEFAULT '',
                    selected_node_id TEXT DEFAULT '',
                    shadow_node_id TEXT DEFAULT '',
                    agreed INTEGER DEFAULT 1,
                    predicted_t_secs REAL DEFAULT 0,
                    actual_elapsed_secs REAL DEFAULT 0,
                    ttft_ms REAL DEFAULT 0,
                    tpot_ms REAL DEFAULT 0,
                    load_secs REAL DEFAULT 0,
                    deadline_secs REAL DEFAULT 15.0,
                    sla_hit INTEGER DEFAULT 1,
                    status_code INTEGER DEFAULT 200
                );
                CREATE INDEX IF NOT EXISTS idx_sched_tel_ts ON scheduler_telemetry(ts DESC);

                CREATE TABLE IF NOT EXISTS creative_jobs (
                    job_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL DEFAULT 'image',
                    title TEXT DEFAULT '',
                    prompt TEXT NOT NULL,
                    style TEXT DEFAULT 'anime',
                    engine TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'queued',
                    progress_pct INTEGER DEFAULT 0,
                    stage_text TEXT DEFAULT '',
                    script_json TEXT DEFAULT '{}',
                    outputs_json TEXT DEFAULT '{}',
                    error_text TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_creative_jobs_ts ON creative_jobs(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_uptime_svc_ts ON service_uptime_checks(service_id, ts DESC);

                CREATE TABLE IF NOT EXISTS backup_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    filename TEXT NOT NULL,
                    size_bytes INTEGER DEFAULT 0,
                    destination TEXT NOT NULL DEFAULT 'local',
                    status TEXT NOT NULL DEFAULT 'success',
                    note TEXT DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_backup_ts ON backup_history(ts DESC);

                CREATE TABLE IF NOT EXISTS audit_trail (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    actor TEXT NOT NULL DEFAULT 'admin',
                    ip TEXT DEFAULT '',
                    action TEXT NOT NULL,
                    target TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'success',
                    detail TEXT DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_trail(ts DESC);
                """
            )
            # Safe idempotent column migrations for existing databases
            existing_news_cols = {r["name"] for r in conn.execute("PRAGMA table_info(news_articles)").fetchall()}
            if "title_zh" not in existing_news_cols:
                conn.execute("ALTER TABLE news_articles ADD COLUMN title_zh TEXT DEFAULT ''")
            if "summary_zh" not in existing_news_cols:
                conn.execute("ALTER TABLE news_articles ADD COLUMN summary_zh TEXT DEFAULT ''")
            existing_user_cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "token_version" not in existing_user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1")

            # Ensure default rack exists
            cur = conn.execute("SELECT COUNT(*) AS c FROM racks")
            if cur.fetchone()["c"] == 0:
                conn.execute(
                    "INSERT INTO racks (id, name, location, sort_order, created_at) VALUES (?, ?, ?, ?, ?)",
                    ("default", "主機櫃 (Main Rack)", "機房 / 書房", 0, time.time()),
                )
            # Ensure default alert rules exist
            cur_rules = conn.execute("SELECT COUNT(*) AS c FROM alert_rules")
            if cur_rules.fetchone()["c"] == 0:
                default_rules = [
                    ("disk_temp_high", "NAS 硬碟溫度過高告警", "disk_temp_c", ">", 52.0, 300, 1, "switch.rack_exhaust_fan", 1),
                    ("node_temp_high", "運算節點核心過熱告警", "node_temp_c", ">", 78.0, 300, 1, "switch.rack_exhaust_fan", 1),
                    ("smart_unhealthy", "硬碟 SMART 健康異常", "smart_failed", ">=", 1.0, 600, 0, "", 1),
                    ("node_offline", "關鍵節點異常離線", "node_offline_secs", ">", 90.0, 600, 0, "", 1),
                ]
                conn.executemany(
                    """INSERT INTO alert_rules
                       (id, name, metric, operator, threshold, cooldown_secs, trigger_ha_fan, ha_fan_entity, enabled)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    default_rules,
                )

    # ------------------------------------------------------------------
    # System Meta Helpers
    # ------------------------------------------------------------------
    def get_meta(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self._lock:
            if key in self._meta_cache:
                val = self._meta_cache[key]
                return val if val is not None else default
            with self._connect() as conn:
                row = conn.execute("SELECT value FROM system_meta WHERE key = ?", (key,)).fetchone()
                val = row["value"] if row else None
                self._meta_cache[key] = val
                return val if val is not None else default

    def set_meta(self, key: str, value: Any):
        str_val = str(value)
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO system_meta (key, value, updated_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
                (key, str_val, time.time()),
            )
            self._meta_cache[key] = str_val

    def is_setup_completed(self) -> bool:
        return self.get_meta("setup_completed", "false") == "true"

    # ------------------------------------------------------------------
    # Users & Auth
    # ------------------------------------------------------------------
    def count_users(self) -> int:
        with self._lock, self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"])

    def upsert_user(self, username: str, password: str, role: str = "admin"):
        pw_hash = self.security.hash_password(password)
        now = time.time()
        uname = username.strip()
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO users (username, password_hash, role, token_version, created_at)
                   VALUES (?, ?, ?, 1, ?)
                   ON CONFLICT(username) DO UPDATE SET
                     password_hash = excluded.password_hash,
                     role = excluded.role,
                     token_version = users.token_version + 1""",
                (uname, pw_hash, role, now),
            )
            row = conn.execute("SELECT token_version FROM users WHERE username = ?", (uname,)).fetchone()
            if row:
                self._tv_cache[uname] = int(row["token_version"])

    def get_user_token_version(self, username: str) -> Optional[int]:
        uname = (username or "").strip()
        if not uname:
            return None
        if uname in self._tv_cache:
            return self._tv_cache[uname]
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT token_version FROM users WHERE username = ?", (uname,)).fetchone()
            if not row:
                return None
            tv = int(row["token_version"] or 1)
            self._tv_cache[uname] = tv
            return tv

    def bump_user_token_version(self, username: str) -> int:
        uname = (username or "").strip()
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE users SET token_version = token_version + 1 WHERE username = ?", (uname,))
            row = conn.execute("SELECT token_version FROM users WHERE username = ?", (uname,)).fetchone()
            tv = int(row["token_version"]) if row else 1
            self._tv_cache[uname] = tv
            return tv

    def bump_all_token_versions(self) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute("UPDATE users SET token_version = token_version + 1")
            self._tv_cache.clear()
            return cur.rowcount

    def authenticate_user(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
            if not row:
                return None
            if not self.security.verify_password(password, row["password_hash"]):
                return None
            conn.execute("UPDATE users SET last_login = ? WHERE id = ?", (time.time(), row["id"]))
            tv = int(row["token_version"] or 1)
            self._tv_cache[row["username"]] = tv
            return {"id": row["id"], "username": row["username"], "role": row["role"], "token_version": tv}

    def list_users(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT id, username, role, token_version, created_at, last_login FROM users ORDER BY id").fetchall()
            return [dict(r) for r in rows]

    def update_user_role(self, username: str, role: str):
        role = (role or "").strip().lower()
        if role not in ("admin", "operator", "viewer"):
            raise ValueError("角色僅支援 admin / operator / viewer")
        uname = username.strip()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT role FROM users WHERE username = ?", (uname,)).fetchone()
            if not row:
                raise KeyError("找不到該使用者帳號")
            if row["role"] == "admin" and role != "admin":
                admins = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin'").fetchone()["c"]
                if admins <= 1:
                    raise ValueError("系統至少須保留一位 admin 管理員")
            conn.execute("UPDATE users SET role = ?, token_version = token_version + 1 WHERE username = ?", (role, uname))
            self._tv_cache.pop(uname, None)

    def delete_user(self, username: str):
        uname = username.strip()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT role FROM users WHERE username = ?", (uname,)).fetchone()
            if not row:
                raise KeyError("找不到該使用者帳號")
            if row["role"] == "admin":
                admins = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin'").fetchone()["c"]
                if admins <= 1:
                    raise ValueError("系統至少須保留一位 admin 管理員，禁止刪除最後一位管理員")
            conn.execute("DELETE FROM users WHERE username = ?", (uname,))
            self._tv_cache.pop(uname, None)

    def run_retention_maintenance(
        self,
        telemetry_days: int = 30,
        energy_days: int = 90,
        news_days: int = 30,
        audit_days: int = 90,
    ) -> Dict[str, Any]:
        """v4.1 SD 卡壽命保護：清理超齡歷史紀錄並執行 WAL checkpoint 與統計最佳化"""
        now = time.time()
        removed: Dict[str, int] = {}
        with self._lock, self._connect() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            plan = [
                ("telemetry_samples", "ts", telemetry_days, ""),
                ("energy_samples", "ts", energy_days, ""),
                ("uptime_checks", "ts", telemetry_days, ""),
                ("news_articles", "published_ts", news_days, "AND bookmarked = 0"),
                ("audit_trail", "ts", audit_days, ""),
                ("firewall_audit_logs", "ts", audit_days, ""),
                ("alert_events", "ts", audit_days, "AND acknowledged = 1"),
            ]
            for tbl, col, days, extra in plan:
                if tbl not in tables:
                    continue
                cutoff = now - max(1, int(days)) * 86400.0
                try:
                    cur = conn.execute(f"DELETE FROM {tbl} WHERE {col} < ? {extra}", (cutoff,))
                    removed[tbl] = cur.rowcount
                except Exception:
                    removed[tbl] = 0
            try:
                conn.execute("PRAGMA optimize;")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
        db_size = os.path.getsize(self.db_path) if os.path.exists(self.db_path) else 0
        self.set_meta("last_retention_ts", str(now))
        return {
            "status": "ok",
            "removed": removed,
            "total_removed": sum(removed.values()),
            "db_size_bytes": db_size,
            "ran_at": now,
        }

    # ------------------------------------------------------------------
    # Racks (Multi-Rack Support)
    # ------------------------------------------------------------------
    def list_racks(self) -> List[Dict[str, Any]]:
        with self._lock:
            if self._racks_cache is not None:
                return [dict(r) for r in self._racks_cache]
            with self._connect() as conn:
                rows = conn.execute("SELECT * FROM racks ORDER BY sort_order, created_at").fetchall()
                self._racks_cache = [dict(r) for r in rows]
                return [dict(r) for r in self._racks_cache]

    def upsert_rack(self, rack_id: str, name: str, location: str = "", sort_order: int = 0):
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO racks (id, name, location, sort_order, created_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET name = excluded.name, location = excluded.location, sort_order = excluded.sort_order""",
                (rack_id, name, location, sort_order, time.time()),
            )
            self._racks_cache = None

    def delete_rack(self, rack_id: str):
        if rack_id == "default":
            raise ValueError("預設主機櫃不可刪除")
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE devices SET rack_id = 'default' WHERE rack_id = ?", (rack_id,))
            conn.execute("DELETE FROM racks WHERE id = ?", (rack_id,))
            self._racks_cache = None

    # ------------------------------------------------------------------
    # Devices (Encrypted Credentials Vault)
    # ------------------------------------------------------------------
    def upsert_device(self, dev: Dict[str, Any]):
        dev_id = dev["id"]
        now = time.time()
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT * FROM devices WHERE id = ?", (dev_id,)).fetchone()
            ssh_pass_raw = dev.get("ssh_pass")
            if ssh_pass_raw is None and existing:
                ssh_pass_enc = existing["ssh_pass_enc"]
            elif ssh_pass_raw == "********" and existing:
                ssh_pass_enc = existing["ssh_pass_enc"]
            else:
                ssh_pass_enc = self.security.encrypt_secret(ssh_pass_raw or "")

            agent_token_raw = dev.get("agent_token")
            if agent_token_raw is None and existing:
                agent_token_enc = existing["agent_token_enc"]
            else:
                agent_token_enc = self.security.encrypt_secret(agent_token_raw or "")

            extra_cfg = dev.get("extra_config")
            base_extra = self.security.decrypt_json(existing["extra_config_enc"]) if existing else {}
            if extra_cfg is None:
                merged_extra = dict(base_extra)
            else:
                merged_extra = {**base_extra, **(extra_cfg or {})}
            for flag_k in ("ephemeral", "suppress_offline_alert", "compute_pool_enabled", "ollama_port"):
                if flag_k in dev and dev[flag_k] is not None:
                    merged_extra[flag_k] = dev[flag_k]
            extra_enc = self.security.encrypt_json(merged_extra)

            sort_order = dev.get("sort_order")
            if sort_order is None:
                if existing:
                    sort_order = existing["sort_order"]
                else:
                    max_row = conn.execute("SELECT COALESCE(MAX(sort_order), -1) AS m FROM devices").fetchone()
                    sort_order = int(max_row["m"]) + 1

            conn.execute(
                """INSERT INTO devices
                   (id, rack_id, name, hostname, category, type, driver, ip, port, mac, gpio_pin,
                    ssh_user, ssh_pass_enc, agent_token_enc, extra_config_enc, paired, sort_order, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                    rack_id = excluded.rack_id,
                    name = excluded.name,
                    hostname = excluded.hostname,
                    category = excluded.category,
                    type = excluded.type,
                    driver = excluded.driver,
                    ip = excluded.ip,
                    port = excluded.port,
                    mac = CASE WHEN excluded.mac != '' THEN excluded.mac ELSE devices.mac END,
                    gpio_pin = COALESCE(excluded.gpio_pin, devices.gpio_pin),
                    ssh_user = excluded.ssh_user,
                    ssh_pass_enc = excluded.ssh_pass_enc,
                    agent_token_enc = excluded.agent_token_enc,
                    extra_config_enc = excluded.extra_config_enc,
                    paired = excluded.paired,
                    sort_order = excluded.sort_order,
                    updated_at = excluded.updated_at""",
                (
                    dev_id,
                    dev.get("rack_id", existing["rack_id"] if existing else "default"),
                    dev.get("name", dev_id),
                    dev.get("hostname", existing["hostname"] if existing else ""),
                    dev.get("category", existing["category"] if existing else "節點"),
                    dev.get("type", existing["type"] if existing else "universal_agent"),
                    dev.get("driver", existing["driver"] if existing else "agent"),
                    dev.get("ip", "127.0.0.1"),
                    int(dev.get("port", existing["port"] if existing else 9100)),
                    dev.get("mac", existing["mac"] if existing else ""),
                    dev.get("gpio_pin", existing["gpio_pin"] if existing else None),
                    dev.get("ssh_user", existing["ssh_user"] if existing else "root"),
                    ssh_pass_enc,
                    agent_token_enc,
                    extra_enc,
                    int(dev.get("paired", existing["paired"] if existing else 1)),
                    int(sort_order),
                    now,
                ),
            )
            conn.execute("DELETE FROM pending_devices WHERE id = ? OR ip = ?", (dev_id, dev.get("ip", "")))

    def list_devices(self, include_secrets: bool = False) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM devices ORDER BY sort_order ASC, updated_at ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                ssh_pass = self.security.decrypt_secret(d.pop("ssh_pass_enc", ""))
                agent_token = self.security.decrypt_secret(d.pop("agent_token_enc", ""))
                extra_cfg = self.security.decrypt_json(d.pop("extra_config_enc", ""))
                if include_secrets:
                    d["ssh_pass"] = ssh_pass
                    d["agent_token"] = agent_token
                    d["extra_config"] = extra_cfg
                else:
                    d["has_ssh_pass"] = bool(ssh_pass)
                    d["has_agent_token"] = bool(agent_token)
                    # Mask secret fields in extra_config
                    safe_extra = {
                        k: ("********" if any(s in k.lower() for s in ["pass", "secret", "token", "community"]) and v else v)
                        for k, v in extra_cfg.items()
                    }
                    d["extra_config"] = safe_extra
                d["paired"] = bool(d.get("paired", 1))
                d["ephemeral"] = bool(extra_cfg.get("ephemeral", False))
                d["suppress_offline_alert"] = bool(extra_cfg.get("suppress_offline_alert", False) or d["ephemeral"])
                d["compute_pool_enabled"] = bool(extra_cfg.get("compute_pool_enabled", False))
                d["ollama_port"] = int(extra_cfg.get("ollama_port", 11434))
                out.append(d)
            return out

    def get_device(self, dev_id: str, include_secrets: bool = True) -> Optional[Dict[str, Any]]:
        for d in self.list_devices(include_secrets=include_secrets):
            if d["id"] == dev_id:
                return d
        return None

    def delete_device(self, dev_id: str):
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM devices WHERE id = ?", (dev_id,))

    def reorder_devices(self, order_ids: List[str]):
        with self._lock, self._connect() as conn:
            for idx, did in enumerate(order_ids):
                conn.execute("UPDATE devices SET sort_order = ? WHERE id = ?", (idx, did))

    # ------------------------------------------------------------------
    # Pending Unapproved Devices (Discovery Pairing Queue)
    # ------------------------------------------------------------------
    def record_pending_device(self, info: Dict[str, Any]):
        dev_id = info.get("id")
        ip = info.get("ip")
        if not dev_id or not ip:
            return
        now = time.time()
        caps = json.dumps(info.get("capabilities", []), ensure_ascii=False)
        with self._lock, self._connect() as conn:
            # Skip if already paired by id or ip
            already = conn.execute("SELECT id FROM devices WHERE id = ? OR ip = ?", (dev_id, ip)).fetchone()
            if already:
                return
            existing = conn.execute("SELECT status, first_seen FROM pending_devices WHERE id = ?", (dev_id,)).fetchone()
            if existing and existing["status"] == "rejected":
                return
            first_seen = existing["first_seen"] if existing else now
            conn.execute(
                """INSERT INTO pending_devices
                   (id, name, hostname, type, ip, port, mac, capabilities_json, agent_version, first_seen, last_seen, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                   ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    hostname = excluded.hostname,
                    type = excluded.type,
                    ip = excluded.ip,
                    port = excluded.port,
                    mac = CASE WHEN excluded.mac != '' THEN excluded.mac ELSE pending_devices.mac END,
                    capabilities_json = excluded.capabilities_json,
                    agent_version = excluded.agent_version,
                    last_seen = excluded.last_seen""",
                (
                    dev_id,
                    info.get("name", dev_id),
                    info.get("hostname", ""),
                    info.get("type", "universal_agent"),
                    ip,
                    int(info.get("port", 9100)),
                    info.get("mac", ""),
                    caps,
                    info.get("agent_version", ""),
                    first_seen,
                    now,
                ),
            )

    def list_pending_devices(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM pending_devices WHERE status = 'pending' ORDER BY last_seen DESC"
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["capabilities"] = json.loads(d.pop("capabilities_json", "[]"))
                except Exception:
                    d["capabilities"] = []
                out.append(d)
            return out

    def reject_pending_device(self, dev_id: str):
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE pending_devices SET status = 'rejected' WHERE id = ?", (dev_id,))

    # ------------------------------------------------------------------
    # Service Configs (Switch, Router, HA, Pi-hole, Tailscale, NightMode)
    # ------------------------------------------------------------------
    def set_service_config(self, service_key: str, enabled: bool, public_cfg: Dict[str, Any], secret_cfg: Dict[str, Any]):
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT secret_enc FROM service_configs WHERE service_key = ?", (service_key,)).fetchone()
            merged_secrets = self.security.decrypt_json(existing["secret_enc"]) if existing else {}
            for k, v in (secret_cfg or {}).items():
                if v is not None and v != "********":
                    merged_secrets[k] = v
            conn.execute(
                """INSERT INTO service_configs (service_key, enabled, public_json, secret_enc, updated_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(service_key) DO UPDATE SET
                    enabled = excluded.enabled,
                    public_json = excluded.public_json,
                    secret_enc = excluded.secret_enc,
                    updated_at = excluded.updated_at""",
                (
                    service_key,
                    1 if enabled else 0,
                    json.dumps(public_cfg or {}, ensure_ascii=False),
                    self.security.encrypt_json(merged_secrets),
                    time.time(),
                ),
            )

    def get_service_config(self, service_key: str, include_secrets: bool = True) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM service_configs WHERE service_key = ?", (service_key,)).fetchone()
            if not row:
                return {}
            pub = json.loads(row["public_json"] or "{}")
            sec = self.security.decrypt_json(row["secret_enc"])
            merged = {"enabled": bool(row["enabled"]), **pub}
            if include_secrets:
                merged.update(sec)
            else:
                for k, v in sec.items():
                    merged[k] = "********" if v else ""
            return merged

    # ------------------------------------------------------------------
    # v6.1 Scheduler A/B Telemetry (Real-World /api/ollama-pool Metrics)
    # ------------------------------------------------------------------
    def record_scheduler_telemetry(self, row: Dict[str, Any]):
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO scheduler_telemetry (
                    ts, source, routing_mode, requested_model, effective_model,
                    selected_node_id, shadow_node_id, agreed, predicted_t_secs,
                    actual_elapsed_secs, ttft_ms, tpot_ms, load_secs, deadline_secs,
                    sla_hit, status_code
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    float(row.get("ts") or time.time()),
                    str(row.get("source") or "ollama_pool"),
                    str(row.get("routing_mode") or "dueling_ddqn"),
                    str(row.get("requested_model") or ""),
                    str(row.get("effective_model") or ""),
                    str(row.get("selected_node_id") or ""),
                    str(row.get("shadow_node_id") or ""),
                    1 if row.get("agreed", True) else 0,
                    float(row.get("predicted_t_secs") or 0.0),
                    float(row.get("actual_elapsed_secs") or 0.0),
                    float(row.get("ttft_ms") or 0.0),
                    float(row.get("tpot_ms") or 0.0),
                    float(row.get("load_secs") or 0.0),
                    float(row.get("deadline_secs") or 15.0),
                    1 if row.get("sla_hit", True) else 0,
                    int(row.get("status_code") or 200),
                ),
            )
            conn.execute(
                "DELETE FROM scheduler_telemetry WHERE id NOT IN (SELECT id FROM scheduler_telemetry ORDER BY id DESC LIMIT 2000)"
            )

    def list_scheduler_telemetry(self, limit: int = 200) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scheduler_telemetry ORDER BY id DESC LIMIT ?",
                (max(1, min(2000, int(limit))),),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_scheduler_ab_summary(self) -> Dict[str, Any]:
        rows = self.list_scheduler_telemetry(limit=1000)
        groups: Dict[str, List[Dict[str, Any]]] = {"dueling_ddqn": [], "static_priority": []}
        for r in rows:
            m = r.get("routing_mode") or "dueling_ddqn"
            groups.setdefault(m, []).append(r)

        def _agg(items: List[Dict[str, Any]]) -> Dict[str, Any]:
            if not items:
                return {"count": 0, "avg_elapsed_s": 0.0, "p95_elapsed_s": 0.0, "avg_ttft_ms": 0.0, "avg_tpot_ms": 0.0, "sla_hit_pct": 0.0, "cold_load_pct": 0.0, "shadow_agree_pct": 0.0}
            el = sorted(float(x.get("actual_elapsed_secs") or 0.0) for x in items)
            p95 = el[min(len(el) - 1, int(round(0.95 * (len(el) - 1))))]
            ttfts = [float(x.get("ttft_ms") or 0.0) for x in items if (x.get("ttft_ms") or 0) > 0]
            tpots = [float(x.get("tpot_ms") or 0.0) for x in items if (x.get("tpot_ms") or 0) > 0]
            return {
                "count": len(items),
                "avg_elapsed_s": round(sum(el) / len(el), 3),
                "p95_elapsed_s": round(p95, 3),
                "avg_ttft_ms": round(sum(ttfts) / len(ttfts), 1) if ttfts else 0.0,
                "avg_tpot_ms": round(sum(tpots) / len(tpots), 1) if tpots else 0.0,
                "sla_hit_pct": round((sum(1 for x in items if x.get("sla_hit")) / len(items)) * 100.0, 1),
                "cold_load_pct": round((sum(1 for x in items if float(x.get("load_secs") or 0) > 0.5) / len(items)) * 100.0, 1),
                "shadow_agree_pct": round((sum(1 for x in items if x.get("agreed")) / len(items)) * 100.0, 1),
            }

        return {
            "total_samples": len(rows),
            "by_mode": {k: _agg(v) for k, v in groups.items()},
        }

    # ------------------------------------------------------------------
    # v6.2 Creative Studio Jobs (Comic / Image / Video / Voice / Script)
    # ------------------------------------------------------------------
    def upsert_creative_job(self, job: Dict[str, Any]):
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO creative_jobs (
                    job_id, kind, title, prompt, style, engine, status, progress_pct,
                    stage_text, script_json, outputs_json, error_text, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    kind = excluded.kind,
                    title = excluded.title,
                    prompt = excluded.prompt,
                    style = excluded.style,
                    engine = excluded.engine,
                    status = excluded.status,
                    progress_pct = excluded.progress_pct,
                    stage_text = excluded.stage_text,
                    script_json = excluded.script_json,
                    outputs_json = excluded.outputs_json,
                    error_text = excluded.error_text,
                    updated_at = excluded.updated_at""",
                (
                    job["job_id"],
                    job.get("kind", "image"),
                    job.get("title", ""),
                    job.get("prompt", ""),
                    job.get("style", "anime"),
                    job.get("engine", ""),
                    job.get("status", "queued"),
                    int(job.get("progress_pct", 0)),
                    job.get("stage_text", ""),
                    json.dumps(job.get("script") or {}, ensure_ascii=False),
                    json.dumps(job.get("outputs") or {}, ensure_ascii=False),
                    job.get("error_text", ""),
                    float(job.get("created_at") or now),
                    now,
                ),
            )

    def _hydrate_creative_row(self, r) -> Dict[str, Any]:
        d = dict(r)
        try:
            d["script"] = json.loads(d.pop("script_json", "{}") or "{}")
        except Exception:
            d["script"] = {}
        try:
            d["outputs"] = json.loads(d.pop("outputs_json", "{}") or "{}")
        except Exception:
            d["outputs"] = {}
        return d

    def get_creative_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            r = conn.execute("SELECT * FROM creative_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._hydrate_creative_row(r) if r else None

    def list_creative_jobs(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM creative_jobs ORDER BY created_at DESC LIMIT ?",
                (max(1, min(100, int(limit))),),
            ).fetchall()
            return [self._hydrate_creative_row(r) for r in rows]

    def delete_creative_job(self, job_id: str):
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM creative_jobs WHERE job_id = ?", (job_id,))
