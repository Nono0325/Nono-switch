# ==============================================================================
#  Rack Master v3.0 — 統一自動化測試總入口 (Unified Test Suite Runner)
#  一鍵連續執行全系統 5 大安全與功能測試套件並輸出彙整總表
# ==============================================================================

import os
import sys
import time
import subprocess

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TESTS_DIR)

SUITES = [
    ("Core v2.0 Platform & Security", "tests/test_product_v2.py"),
    ("OKX Quant Risk Firewall & Safety", "tests/test_quant_safety.py"),
    ("AI Dev Studio Gate & Sandbox", "tests/test_dev_studio.py"),
    ("Dual-Layer Firewall & Global News", "tests/test_firewall_and_news.py"),
    ("Minimalist v3.0 Queue & Workloads", "tests/test_minimalist_v3.py"),
    ("v3.2 Docker Fleet, 2FA & Audit", "tests/test_v32_p1_p2.py"),
    ("v3.3 Full-Site i18n (zh-TW/en/ja)", "tests/test_v33_i18n.py"),
    ("v3.4 Trad-ZH & Workspace Embed", "tests/test_v34_trad_and_embed.py"),
    ("v4.0 Enterprise Suite (P0+P1+P2)", "tests/test_v40_suite.py"),
    ("v5.0 Security/UPS/LAN/NAS/TFT", "tests/test_v50_suite.py"),
    ("v5.1 Elastic PC Compute & TFT+", "tests/test_v51_elastic_compute.py"),
    ("v6.0 Privacy-Aware DRL & LDP", "tests/test_v60_research_suite.py"),
]


def main() -> int:
    t0 = time.time()
    print("=" * 74, flush=True)
    print(f"  RACK MASTER v6.0 — UNIFIED VERIFICATION SUITE ({len(SUITES)} SUITES)", flush=True)
    print("=" * 74, flush=True)

    summary = []
    any_failed = False

    for label, rel_path in SUITES:
        full_path = os.path.join(REPO_ROOT, rel_path)
        print(f"\n>>> [{label}] ({rel_path})", flush=True)
        st = time.time()
        proc = subprocess.run([sys.executable, full_path], cwd=REPO_ROOT)
        dt = round(time.time() - st, 2)
        ok = proc.returncode == 0
        if not ok:
            any_failed = True
        summary.append((label, rel_path, ok, dt))

    total_dt = round(time.time() - t0, 2)
    print("\n" + "=" * 74, flush=True)
    print("  UNIFIED TEST SUMMARY", flush=True)
    print("-" * 74, flush=True)
    for label, rel_path, ok, dt in summary:
        badge = "PASS" if ok else "FAIL"
        print(f"  [{badge}] {label:<36} ({dt:>5.2f}s)  {rel_path}", flush=True)
    print("-" * 74, flush=True)
    passed_cnt = sum(1 for _, _, ok, _ in summary if ok)
    print(f"  TOTAL: {passed_cnt}/{len(summary)} suites passed in {total_dt}s", flush=True)
    print("=" * 74, flush=True)
    return 0 if not any_failed else 1


if __name__ == "__main__":
    sys.exit(main())
