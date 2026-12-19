# Changelog

All notable changes to **Rack Master OS** and its companion modules are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

---

## [13.0.0] — 2026-12-19 (Public Release Readiness Edition)

### Added
- **Zero-Hardware Demo Sandbox Mode (`RACKMASTER_DEMO_MODE=1`)**: Instant 6-node virtual rack with smooth real-time telemetry, auto-seeded `demo` account, UI sandbox banner, and safe simulation of power/reboot endpoints.
- **Dynamic LAN & Environment Discovery (`master/core/net_env.py`)**: Automatically detects host LAN IP, `/24` subnet CIDR, gateway, and OS user with zero hardcoded private LAN defaults.
- **Multi-Stage Production `Dockerfile` & Caddy HTTPS Compose (`docker-compose.https.yml`)**: Builds the Vue 3 / Vite offline frontend inside Stage 1 (`node:20-alpine`) and runs a hardened non-root Python 3.11 runtime with healthcheck and OCI labels.
- **Automated Multi-Arch Public Release Pipeline (`.github/workflows/release.yml`)**: Publishes `linux/amd64` and `linux/arm64` images to GHCR (`rack-master` and `femme-soule-bot`), cross-compiles native `rack_ssd_guard` binaries, exports standalone bot tarball, and generates `SHA256SUMS.txt` on every `v*.*.*` tag.
- **Standalone Femme Soule Bot Packaging & Repo Split**: Added `bots/pandemonium_bot/Dockerfile`, `docker-compose.yml`, `.dockerignore`, and `scripts/export_femme_bot_repo.sh` for clean dual-repository public release.
- **Version Single Source of Truth (`scripts/sync_version.py`)**: Enforces strict alignment across `VERSION`, `frontend/package.json`, `frontend/src/App.vue`, and CI gates.
- **Community & Governance Docs**: Bilingual `README.md` + `README.zh-TW.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, Dependabot config, and GitHub Issue/PR templates.

### Changed
- **Full Repository De-Personalization**: Untracked `master/config.yaml` (now gitignored; auto-initialized from `config.example.yaml`), removed personal LAN IPs and usernames across 20+ backend services, failover scripts, and bot systemd units, and tightened `RACKMASTER_TRUSTED_PROXIES` default to loopback-only.
- **Femme Soule Bot Multi-Guild Isolation & Public Hardening**: Upgraded `CompanionDB` with composite `(guild_id, user_id)` primary keys and automatic zero-downtime v1→v2 migration so `/rank` and chat history never leak across Discord servers; switched to `AutoShardedBot`; added per-minute sliding-window anti-spam rate limiting.
- **Lean, Copyright-Clean Public Repository**: Untracked 25.8 MB of third-party GIFs from `bots/pandemonium_bot/assets/moods/` and replaced them with empty upload slots + `README.md` + `stickers.manifest.example.json` (graceful text-only fallback when no stickers are installed).
- **CI Security & Hygiene Gates**: Expanded `.github/workflows/ci.yml` with de-personalization regression checks, version sync checks, Pandemonium Bot unit tests, `pip-audit`, and Docker Demo Sandbox smoke tests.

---

## [12.3.0] — 2026-12-18
- Added **Femme Soule Discord AI Companion Bot** (`bots/pandemonium_bot/`) and native Rack Master Control Center plugin (`addon_femme_soule_bot`) with hot-reloaded persona settings, Ollama VRAM warmup + streaming edits, masked token storage, and 8-mood portrait gallery.
- Published bilingual `TERMS.md` and `PRIVACY.md` for Discord App verification.

## [12.2.0] — 2026-12-17
- Added **5-Layer NVMe SSD → microSD Auto-Failover** (`scripts/failover/rack_ssd_guard.c`, `rack-sd-mirror.sh`, `rack-ssd-failback.sh`, HW Watchdog, `Storage HA` UI banner & 2.8" TFT failover alert).

## [12.0.0] — 2026-12-15
- Hardened RBAC (`admin` / `operator` / `viewer`), instant JWT `token_version` revocation, bounded sliding-window WAF rate limiter, SSH TOFU host-key pinning, and Ed25519 offline licensing (`RMPRO2-`).

## [11.1.0] — 2026-12-12
- Launched **Plugin SDK v2** ecosystem (`P1`–`P11` native & container plugins), **Auto-OTA v2** rolling fleet upgrades, **AI Offline Watchdog**, **Course PPT/PDF AI Hub**, and **GitHub Weekly Trending Radar**.
