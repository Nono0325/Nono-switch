# Contributing to Rack Master OS

Thank you for your interest in contributing to **Rack Master OS**! We welcome bug reports, hardware drivers, Plugin SDK v2 modules, i18n translations, and security improvements.

---

## 1. Local Development Setup

### Backend (Python 3.11+)
```bash
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r master/requirements.txt pillow httpx pytest
cp master/config.example.yaml master/config.yaml

# Run in zero-hardware Demo Sandbox Mode:
RACKMASTER_DEMO_MODE=1 python master/main.py
```

### Frontend (Node.js 20+)
```bash
cd frontend
npm ci
npm run dev      # Hot-reload dev server
npm run build    # Production offline bundle -> master/static/
```

### Companion Bot (Optional)
```bash
cd bots/pandemonium_bot
cp .env.example .env
pip install -r requirements.txt
python -m unittest tests/test_pandemonium_bot.py -v
```

---

## 2. Mandatory Pre-PR Verification Gates

Before opening a Pull Request, please ensure all offline checks pass locally:

```bash
# 1. Verify canonical VERSION sync
python scripts/sync_version.py --check

# 2. Run full backend, security, OpenAPI & i18n check suite
python scripts/run_full_check.py --offline

# 3. Run Femme Soule Bot unit tests
python -m unittest bots.pandemonium_bot.tests.test_pandemonium_bot -v
```

### Strict Code Hygiene Rules (Enforced by CI)
- **Zero Hardcoded Personal Environments**: Never commit private LAN IPs, real hostnames, domains, passwords, or API tokens. Use `master/core/net_env.py`, environment variables, or encrypted SQLite settings.
- **SSH Security**: Never use `paramiko.AutoAddPolicy()` or `echo <pw> | sudo -S`. Always use `master/core/ssh_security.py`.
- **i18n Parity**: All user-facing strings in Vue `<template>` must use `$t(...)` with matching keys in both `frontend/src/i18n/locales/en.js` and `frontend/src/i18n/locales/ja.js` (verified by `tests/test_v33_i18n.py`).
- **Copyright-Clean Assets**: Do not commit third-party copyrighted images, GIFs, or proprietary binaries.

---

## 3. Developing New Plugins (Plugin SDK v2)
- Lightweight native plugins live under `master/services/` + `master/routers/` and register in `master/core/plugin_manager.py`.
- Containerized plugins can declare memory thresholds, ports, and Compose templates via the Plugin Store catalog so Rack Master automatically prevents OOM on low-RAM Raspberry Pi / Jetson nodes.

---

## 4. Reporting Security Vulnerabilities
Please do **not** open a public Issue for security vulnerabilities. Follow the private disclosure instructions in [SECURITY.md](./SECURITY.md).
