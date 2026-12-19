# Rack Master OS v13.0 — Modular Edge AI, Cloud NAS & Heterogeneous Rack OS

[![CI & DevSecOps](https://github.com/Nono0325/Nono-switch/actions/workflows/ci.yml/badge.svg)](https://github.com/Nono0325/Nono-switch/actions/workflows/ci.yml)
[![Release](https://github.com/Nono0325/Nono-switch/actions/workflows/release.yml/badge.svg)](https://github.com/Nono0325/Nono-switch/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Arch: amd64 | arm64](https://img.shields.io/badge/arch-amd64%20%7C%20arm64-brightgreen.svg)](./Dockerfile)

**Language:** **English** | [繁體中文 (Traditional Chinese)](./README.zh-TW.md)

**Rack Master OS** is a local-first, zero-telemetry operating dashboard and automation controller built for **heterogeneous home server racks & edge AI clusters** (Raspberry Pi 4/5, NVIDIA Jetson Nano/Xavier/Orin, Windows RTX GPU workstations, managed switches, and routers).

Featuring a minimalist dual-theme UI (**Obsidian Dark** / **Swiss Light**, 100% offline **繁體中文 / English / 日本語** with zero CDN dependencies), **Plugin SDK v2**, **Elastic Local Ollama GPU Pool**, **Standalone Cloud NAS**, **5-Layer NVMe SSD → microSD Auto-Failover**, and **Enterprise Security Hardening**.

---

## Try in 30 Seconds — Zero-Hardware Demo Sandbox

No Raspberry Pi or Jetson on hand? Spin up a live **6-node virtual cluster** right on your laptop:

```bash
docker run --rm -p 8080:8080 -e RACKMASTER_DEMO_MODE=1 ghcr.io/nono0325/rack-master:latest
```

Open `http://localhost:8080` and sign in with `demo` / `rackmaster-demo`. All telemetry streams live and all destructive controls are safely simulated.

---

## Quick Start (Production)

### Option 1: Docker Compose (Recommended — `amd64` & `arm64`)

```bash
git clone https://github.com/Nono0325/Nono-switch.git rack-master
cd rack-master
docker compose up -d
```

For automatic HTTPS (Let's Encrypt or LAN TLS via Caddy):

```bash
RACK_DOMAIN=rackmaster.local docker compose -f docker-compose.https.yml up -d
```

### Option 2: Native Linux / Raspberry Pi / Jetson One-Liner

```bash
# Install Master Controller
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash

# Install Edge Node Agent on worker Pi / Jetson
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install-agent.sh | bash
```

Windows GPU Workstation Agent (background service with Wake-on-LAN & automatic gaming GPU yield):

```powershell
powershell -ExecutionPolicy Bypass -File .\install-agent.ps1
```

---

## Architecture Overview

```mermaid
flowchart TB
    UI["Vue 3 + Vite Offline UI<br/>(Obsidian Dark / Swiss Light · ZH/EN/JA)"] --> API["FastAPI Control Plane (:8080)<br/>RBAC · 2FA · WAF · Plugin SDK v2"]
    API --> NAS["Standalone Cloud NAS Portal (:8090)<br/>Share Links · QR Codes · Drag-and-Drop"]
    API --> POOL["Elastic Local Ollama Pool<br/>(/api/ollama-pool · Auto-Discovery · WoL)"]
    API --> HA["5-Layer Storage HA<br/>(NVMe SSD Boot + RAM-Locked Guard + Cold SD Mirror)"]
    API --> OTA["Auto-OTA v2<br/>(SHA256 + Ed25519 Signed + 15s Rollback)"]
    POOL --> GPU["Windows RTX GPU / Jetson AGX / Nano"]
    API --> EDGE["Raspberry Pi Workers · Managed Switch · Router · Matter HA"]
```

---

## Key Capabilities (v13.0)

| Category | Modules | Highlights |
| :--- | :--- | :--- |
| **Core Rack OS** | Overview · Cloud NAS · NetSec · Energy · System | Live node cards & workload progress, standalone Cloud NAS (`:8090`, QR/OTP folder shares), dual-layer UFW + App WAF + Canary Honeypot, electricity cost tracking & night eco-mode |
| **Storage HA (v12.2)** | NVMe SSD → SD Auto-Failover | BCM2835 HW Watchdog + RAM-locked dual-thread C daemon (`rack_ssd_guard`) + atomic online SQLite cold mirror to standby SD + one-click failback |
| **Elastic Edge AI** | Ollama Pool · Model Radar · AI Watchdog · Course Hub · Dev Studio | Cluster-wide local model auto-discovery, RTX GPU WoL & auto-yield during gaming, offline AI root-cause diagnostics & whitelisted auto-healing, PPT/PDF smart classifier |
| **Plugin Ecosystem** | Native Plugins (`P1`–`P11`) & Container Store (`P5`–`P10`) | Voice AI Notes, Subscription/Warranty Tracker, Web Clipper, Network Diagnostics, one-click OOM-safe Docker deployment (Stirling-PDF, Vaultwarden, Immich, Jellyfin, Kavita, AriaNg) |
| **Physical Hardware** | 2.8" SPI TFT Touch Console · Matter & Home Assistant | Remote screen switcher, backlight/sleep control, GPIO relay power control, IPv6 Matter Bridge |
| **Auto-OTA v2** | Fleet Rolling Upgrades | Linux SSH TOFU + Windows Pull-OTA, `SHA256` + `Ed25519` signature verification, canary rollout & automatic healthcheck rollback |

---

## Hardware Compatibility

| Platform | Role | Status |
| :--- | :--- | :---: |
| **Raspberry Pi 4 / 5** (Raspberry Pi OS 64-bit) | Master Controller / Worker / NVMe SSD Failover | Verified |
| **NVIDIA Jetson AGX Xavier / Orin / Nano** | Edge AI Ollama Node / PWM Fan Control / NAS Storage | Verified |
| **x86_64 Linux** (Debian / Ubuntu / Docker) | Master Controller / Worker / Demo Sandbox | Verified |
| **Windows 10 / 11** (NVIDIA RTX GPU) | Elastic GPU Compute Node (WoL + Auto-Yield) | Verified |

---

## Companion Fan Project (Decoupled Standalone Bot)

This repository also includes the source for **[Femme Soule Discord AI Companion](./bots/pandemonium_bot/README.md)** (an independent, 100% free unofficial fan project inspired by *Pandemonium*, featuring multi-guild SQLite isolation, 4-stage tipsiness persona, hybrid Ollama/Gemini/OpenAI routing, and standalone Docker deployment).

To export it into its own clean standalone GitHub repository:

```bash
bash scripts/export_femme_bot_repo.sh ../femme-soule-bot
```

---

## Security & Verification

Read [SECURITY.md](./SECURITY.md) for our local-first privacy commitment, Ed25519 signing architecture, SSH TOFU host-key pinning, and vulnerability disclosure SLA.

Run the full offline verification & DevSecOps suite locally:

```bash
python scripts/sync_version.py --check
python scripts/run_full_check.py --offline
python -m unittest bots.pandemonium_bot.tests.test_pandemonium_bot -v
```

---

## License & Disclaimer

- **License:** Released under the **[MIT License](./LICENSE)** — 100% local execution, zero cloud telemetry.
- **Contributing:** See **[CONTRIBUTING.md](./CONTRIBUTING.md)** and **[CHANGELOG.md](./CHANGELOG.md)**.
- **Disclaimer:** Read **[DISCLAIMER.md](./DISCLAIMER.md)** before using optional simulation/research modules.
