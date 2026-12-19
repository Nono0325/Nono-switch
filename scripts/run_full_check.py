#!/usr/bin/env python3
"""
Rack Master Full Project Health & Regression Check Suite
========================================================
Permanent repeatable verification runner for CI, local dev, and live cluster checks.

Usage:
  Offline full check (syntax + security gate + OpenAPI zero-warning + all unit tests + static bundle):
    python scripts/run_full_check.py --offline

  Full check + Live Master & NAS Portal sweep:
    set RACKMASTER_CHECK_USER=admin
    set RACKMASTER_CHECK_PASS=<password>
    python scripts/run_full_check.py --live --host 127.0.0.1
"""

import argparse
import compileall
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import warnings
from typing import Any, Dict, List, Tuple

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent
MASTER_DIR = ROOT_DIR / "master"
TESTS_DIR = ROOT_DIR / "tests"
STATIC_DIR = MASTER_DIR / "static"

if str(MASTER_DIR) not in sys.path:
    sys.path.insert(0, str(MASTER_DIR))


def _section(title: str):
    print(f"\n{'=' * 72}\n[CHECK] {title}\n{'=' * 72}")


def check_python_syntax() -> Tuple[bool, Dict[str, Any]]:
    _section("1. Python Syntax & Bytecode Compile Check (master / agents / tests / scripts)")
    targets = ["master", "agents", "tests", "scripts"]
    failed: List[str] = []
    for d in targets:
        p = ROOT_DIR / d
        if not p.exists():
            continue
        ok = compileall.compile_dir(
            str(p),
            rx=re.compile(r"(__pycache__|node_modules|\.venv|venv|\.sd_venv)"),
            quiet=1,
            force=False,
        )
        if not ok:
            failed.append(d)
    passed = len(failed) == 0
    print(f"  Result: {'PASS' if passed else 'FAIL'} (targets={targets}, failed={failed})")
    return passed, {"targets": targets, "failed": failed}


def check_static_security_gate() -> Tuple[bool, Dict[str, Any]]:
    _section("2. Static Security & Repo Hygiene Gate")
    violations: List[str] = []

    # 2a. Zero AutoAddPolicy / shell-echo sudo across master/
    for p in MASTER_DIR.rglob("*.py"):
        if p.name == "ssh_security.py" or "__pycache__" in p.parts:
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for pat in (r"AutoAddPolicy\(", r"echo\s+.*\|\s*sudo\s+-S"):
            if re.search(pat, txt):
                violations.append(f"{p.relative_to(ROOT_DIR)}: matched forbidden pattern {pat}")

    # 2b. No plaintext token artifacts in repo root or master
    for bad_name in ("ha_long_token.txt", "secrets.txt"):
        for hit in ROOT_DIR.rglob(bad_name):
            violations.append(f"Plaintext secret file present: {hit.relative_to(ROOT_DIR)}")

    # 2c. Static frontend 100% offline (no external http(s) script/link CDN in index.html)
    idx = STATIC_DIR / "index.html"
    if idx.exists():
        html = idx.read_text(encoding="utf-8", errors="ignore")
        cdn_hits = re.findall(r'(?:src|href)=["\'](https?://[^"\']+)["\']', html, flags=re.I)
        for u in cdn_hits:
            violations.append(f"External CDN URL in master/static/index.html: {u}")

    # 2d. Frontend source & built bundle zero leaked personal credentials
    frontend_src = ROOT_DIR / "frontend" / "src"
    if frontend_src.exists():
        for fp in frontend_src.rglob("*"):
            if fp.suffix not in (".vue", ".js", ".ts") or "node_modules" in fp.parts:
                continue
            ftxt = fp.read_text(encoding="utf-8", errors="ignore")
            for bad_secret in ("password=50915133", "#token=50915133", "50915133"):
                if bad_secret in ftxt:
                    violations.append(f"Leaked personal credential in frontend source: {fp.relative_to(ROOT_DIR)}")
                    break

    # 2e. Critical runtime dependency check in master/requirements.txt
    req_file = MASTER_DIR / "requirements.txt"
    if req_file.exists():
        req_txt = req_file.read_text(encoding="utf-8", errors="ignore").lower()
        for must_dep in ("fastapi", "uvicorn", "httpx", "cryptography", "python-multipart", "pypdf"):
            if must_dep not in req_txt:
                violations.append(f"Missing critical dependency in master/requirements.txt: {must_dep}")

    passed = len(violations) == 0
    if violations:
        for v in violations:
            print(f"  [FAIL] {v}")
    print(f"  Result: {'PASS' if passed else 'FAIL'} (violations={len(violations)})")
    return passed, {"violations": violations}


def check_frontend_bundle_integrity() -> Tuple[bool, Dict[str, Any]]:
    _section("3. Frontend Production Bundle Integrity (master/static)")
    idx = STATIC_DIR / "index.html"
    missing: List[str] = []
    refs: List[str] = []
    if not idx.exists():
        missing.append("master/static/index.html")
    else:
        html = idx.read_text(encoding="utf-8", errors="ignore")
        refs = re.findall(r'(?:src|href)=["\'](\./assets/[^"\']+)["\']', html)
        for ref in refs:
            fpath = STATIC_DIR / ref.lstrip("./")
            if not fpath.exists() or fpath.stat().st_size == 0:
                missing.append(ref)
    assets_dir = STATIC_DIR / "assets"
    asset_count = len(list(assets_dir.glob("*"))) if assets_dir.exists() else 0
    passed = (len(missing) == 0) and (len(refs) >= 2) and (asset_count >= 5)
    print(f"  Result: {'PASS' if passed else 'FAIL'} (index refs={len(refs)}, asset files={asset_count}, missing={missing})")
    return passed, {"index_refs": len(refs), "asset_files": asset_count, "missing": missing}


def check_fastapi_openapi() -> Tuple[bool, Dict[str, Any], List[str]]:
    _section("4. FastAPI App Factory & OpenAPI Zero-Warning Check")
    from listener import RackListener
    from server import create_app
    from routers.nas_portal_router import create_nas_portal_app

    dup_warnings: List[str] = []
    static_gets: List[str] = []
    nas_gets: List[str] = []

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        listener = RackListener(data_dir=td)
        try:
            app = create_app(listener)
            nas_app = create_nas_portal_app(listener)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                schema = app.openapi()
                nas_schema = nas_app.openapi()
            for w in caught:
                msg = str(w.message)
                if "Duplicate Operation ID" in msg:
                    dup_warnings.append(msg)
            static_gets = sorted([
                p for p, m in (schema.get("paths") or {}).items()
                if "get" in m and p.startswith("/api/") and "{" not in p
            ])
            nas_gets = sorted([
                p for p, m in (nas_schema.get("paths") or {}).items()
                if "get" in m and "{" not in p
            ])
        finally:
            listener.db.close()

    passed = (len(dup_warnings) == 0) and (len(static_gets) >= 80)
    if dup_warnings:
        for dw in dup_warnings:
            print(f"  [WARN] {dw}")
    print(
        f"  Result: {'PASS' if passed else 'FAIL'} "
        f"(master static GETs={len(static_gets)}, nas GETs={len(nas_gets)}, duplicate_op_warnings={len(dup_warnings)})"
    )
    return passed, {
        "master_static_gets": len(static_gets),
        "nas_static_gets": len(nas_gets),
        "duplicate_op_warnings": dup_warnings,
    }, static_gets


def check_unit_tests() -> Tuple[bool, Dict[str, Any]]:
    _section("5. Full Automated Unit & Integration Test Suite (tests/test_*.py)")
    t0 = time.perf_counter()
    loader = unittest.TestLoader()
    suite = loader.discover(str(TESTS_DIR), pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=1, stream=sys.stdout)
    res = runner.run(suite)
    elapsed = round(time.perf_counter() - t0, 2)
    passed = res.wasSuccessful()
    if not passed and os.environ.get("GITHUB_ACTIONS") == "true":
        for test_case, tb in list(res.failures) + list(res.errors):
            tail = " | ".join(ln.strip() for ln in tb.strip().splitlines()[-4:])
            print(f"::error title=UnitTestFailed {test_case}::{tail[:400]}")
    summary = {
        "tests_run": res.testsRun,
        "failures": len(res.failures),
        "errors": len(res.errors),
        "skipped": len(res.skipped),
        "elapsed_sec": elapsed,
    }
    print(f"  Result: {'PASS' if passed else 'FAIL'} ({summary})")
    return passed, summary


STANDALONE_E2E_SUITES = [
    "tests/test_product_v2.py",
    "tests/test_quant_safety.py",
    "tests/test_dev_studio.py",
    "tests/test_firewall_and_news.py",
    "tests/test_v40_suite.py",
    "tests/test_v50_suite.py",
    "tests/test_v51_elastic_compute.py",
    "tests/test_v60_research_suite.py",
    "tests/test_v62_creative_studio.py",
    "tests/test_v70_nas_portal.py",
]


def check_standalone_e2e_suites() -> Tuple[bool, Dict[str, Any]]:
    _section(f"5b. Standalone End-to-End Verification Suites ({len(STANDALONE_E2E_SUITES)} suites)")
    results = []
    failed = []
    t0 = time.perf_counter()
    for rel in STANDALONE_E2E_SUITES:
        fpath = ROOT_DIR / rel
        if not fpath.exists():
            failed.append({"suite": rel, "error": "missing"})
            continue
        ts = time.perf_counter()
        try:
            proc = subprocess.run(
                [sys.executable, str(fpath)],
                cwd=str(ROOT_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
            )
            dt = round(time.perf_counter() - ts, 2)
            ok = proc.returncode == 0
            out_txt = proc.stdout or ""
            rc = proc.returncode
        except subprocess.TimeoutExpired as te:
            dt = round(time.perf_counter() - ts, 2)
            ok = False
            out_txt = (te.stdout or "") if isinstance(te.stdout, str) else ""
            rc = -1
        results.append({"suite": rel, "passed": ok, "elapsed_sec": dt})
        badge = "PASS" if ok else "FAIL"
        print(f"  [{badge}] {rel:<40} ({dt:>5.2f}s)")
        if not ok:
            tail = "\n".join(out_txt.splitlines()[-15:])
            failed.append({"suite": rel, "rc": rc, "tail": tail})
            print(f"    --- tail (rc={rc}) ---\n{tail}\n    ------------")
            if os.environ.get("GITHUB_ACTIONS") == "true":
                short_tail = " | ".join(ln.strip() for ln in out_txt.splitlines()[-5:])
                print(f"::error title=E2EFailed {rel} (rc={rc})::{short_tail[:400]}")
    passed = len(failed) == 0
    total_sec = round(time.perf_counter() - t0, 2)
    print(f"  Result: {'PASS' if passed else 'FAIL'} ({len(results) - len(failed)}/{len(results)} passed in {total_sec}s)")
    return passed, {
        "suites_run": len(results),
        "suites_passed": len(results) - len(failed),
        "failed": failed,
        "elapsed_sec": total_sec,
    }


def _http_req(url: str, method: str = "GET", token: str = "", data: Any = None, headers: Dict[str, str] = None, timeout: int = 15):
    hdr = dict(headers or {})
    if token:
        hdr["Authorization"] = f"Bearer {token}"
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        hdr.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, headers=hdr, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, dict(resp.headers), raw, round((time.perf_counter() - t0) * 1000.0, 1)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        return e.code, dict(e.headers), raw, round((time.perf_counter() - t0) * 1000.0, 1)
    except Exception as e:
        return -1, {}, str(e), round((time.perf_counter() - t0) * 1000.0, 1)


def check_live_cluster(host: str, port: int, nas_port: int, user: str, password: str, static_gets: List[str]) -> Tuple[bool, Dict[str, Any]]:
    _section(f"6. Live Cluster & Full API Endpoint Verification ({host}:{port} & :{nas_port})")
    base = f"http://{host}:{port}"
    nas_base = f"http://{host}:{nas_port}"
    issues: List[str] = []

    # 6a. Security baseline checks
    st_unauth, _, _, _ = _http_req(f"{base}/api/status")
    if st_unauth != 401:
        issues.append(f"Unauthenticated /api/status returned {st_unauth} (expected 401)")

    for doc_p in ("/docs", "/redoc", "/openapi.json"):
        st_d, _, _, _ = _http_req(f"{base}{doc_p}")
        if st_d != 404:
            issues.append(f"{doc_p} returned {st_d} (expected 404)")

    _, hdr_bad, _, _ = _http_req(f"{base}/api/health", headers={"Origin": "https://evil.example.com"})
    if hdr_bad.get("access-control-allow-origin") or hdr_bad.get("Access-Control-Allow-Origin"):
        issues.append("Untrusted CORS origin https://evil.example.com was allowed!")

    # 6b. Admin Login
    st_login, _, raw_login, _ = _http_req(
        f"{base}/api/auth/login", "POST", data={"username": user, "password": password}
    )
    if st_login != 200:
        issues.append(f"Admin login failed (HTTP {st_login}): {raw_login[:160]}")
        print(f"  [FAIL] {issues[-1]}")
        return False, {"issues": issues}
    token = json.loads(raw_login)["access_token"]

    # 6c. Sweep all safe static GET endpoints
    skip_sub = (
        "/download", "/export", "/stream", "/speedtest/run", "/scan",
        "/csv", "/preview", "/thumbnail", "/raw", "/file", "/browse",
    )
    test_eps = [p for p in static_gets if not any(s in p for s in skip_sub)]
    ok_cnt = 0
    failed_eps: List[Dict[str, Any]] = []
    status_snapshot = None
    for ep in test_eps:
        st, _, body, dt = _http_req(f"{base}{ep}", token=token, timeout=18)
        if st == 200:
            ok_cnt += 1
            if ep == "/api/status":
                status_snapshot = json.loads(body)
        else:
            failed_eps.append({"path": ep, "status": st, "ms": dt, "body": body[:160]})
            issues.append(f"GET {ep} returned HTTP {st}")

    # 6d. NAS Portal check
    st_nas_info, _, _, dt_nas = _http_req(f"{nas_base}/nas-api/portal/info")
    st_nas_me, _, _, _ = _http_req(f"{nas_base}/nas-api/me")
    if st_nas_info != 200:
        issues.append(f"NAS Portal /nas-api/portal/info returned HTTP {st_nas_info}")
    if st_nas_me != 401:
        issues.append(f"NAS Portal unauth /nas-api/me returned HTTP {st_nas_me} (expected 401)")

    # 6e. Cluster snapshot health
    nodes_total = 0
    nodes_online = 0
    ha_online = False
    plugins_installed = 0
    if isinstance(status_snapshot, dict):
        nodes = status_snapshot.get("nodes") or {}
        nodes_total = len(nodes)
        nodes_online = sum(1 for n in nodes.values() if n.get("online"))
        ha_online = bool((status_snapshot.get("homeassistant") or {}).get("online"))
        plugins_installed = int(((status_snapshot.get("plugins_nav") or {}).get("counts") or {}).get("installed") or 0)
        if nodes_total == 0:
            issues.append("No nodes reported in /api/status")
        if not ha_online:
            issues.append("Home Assistant reported offline in /api/status")

    passed = len(issues) == 0
    info = {
        "endpoints_ok": ok_cnt,
        "endpoints_tested": len(test_eps),
        "failed_endpoints": failed_eps,
        "nas_portal_info_status": st_nas_info,
        "nas_portal_ms": dt_nas,
        "nodes_online": f"{nodes_online}/{nodes_total}",
        "ha_online": ha_online,
        "plugins_installed": plugins_installed,
        "issues": issues,
    }
    print(
        f"  Live APIs: {ok_cnt}/{len(test_eps)} OK | NAS Portal :8090={st_nas_info} ({dt_nas} ms) | "
        f"Nodes={nodes_online}/{nodes_total} | HA={ha_online} | Plugins={plugins_installed}"
    )
    if issues:
        for iss in issues:
            print(f"  [FAIL] {iss}")
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
    return passed, info


def main():
    parser = argparse.ArgumentParser(description="Rack Master Full Project Health & Regression Check")
    parser.add_argument("--offline", action="store_true", help="Run offline checks only (default unless --live is set)")
    parser.add_argument("--live", action="store_true", help="Also run live cluster & API sweep against Pi 4 Master")
    parser.add_argument("--host", default=os.environ.get("RACKMASTER_CHECK_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--nas-port", type=int, default=8090)
    parser.add_argument("--user", default=os.environ.get("RACKMASTER_CHECK_USER", "admin"))
    parser.add_argument("--password", default=os.environ.get("RACKMASTER_CHECK_PASS", ""))
    parser.add_argument("--json-out", default="", help="Optional path to write machine-readable JSON report")
    args = parser.parse_args()

    t_start = time.perf_counter()
    report: Dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "checks": {},
    }

    ok1, d1 = check_python_syntax()
    report["checks"]["python_syntax"] = {"passed": ok1, **d1}

    ok2, d2 = check_static_security_gate()
    report["checks"]["security_gate"] = {"passed": ok2, **d2}

    ok3, d3 = check_frontend_bundle_integrity()
    report["checks"]["frontend_bundle"] = {"passed": ok3, **d3}

    ok4, d4, static_gets = check_fastapi_openapi()
    report["checks"]["fastapi_openapi"] = {"passed": ok4, **d4}

    ok5, d5 = check_unit_tests()
    report["checks"]["unit_tests"] = {"passed": ok5, **d5}

    ok5b, d5b = check_standalone_e2e_suites()
    report["checks"]["standalone_e2e_suites"] = {"passed": ok5b, **d5b}

    all_ok = ok1 and ok2 and ok3 and ok4 and ok5 and ok5b

    if args.live and not args.offline:
        if not args.password:
            print("\n[ERROR] --live requires --password or RACKMASTER_CHECK_PASS env var.")
            sys.exit(2)
        ok6, d6 = check_live_cluster(args.host, args.port, args.nas_port, args.user, args.password, static_gets)
        report["checks"]["live_cluster"] = {"passed": ok6, **d6}
        all_ok = all_ok and ok6

    report["all_passed"] = all_ok
    report["total_elapsed_sec"] = round(time.perf_counter() - t_start, 2)

    if args.json_out:
        out_p = pathlib.Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n{'=' * 72}")
    print(f"OVERALL VERDICT: {'ALL CHECKS PASSED' if all_ok else 'FAILED'} ({report['total_elapsed_sec']}s)")
    print(f"{'=' * 72}")
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
