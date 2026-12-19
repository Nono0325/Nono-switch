# Security Policy — Rack Master

## 1. Local-First Privacy Commitment
Rack Master operates **100% locally** inside your private network. There is **no cloud telemetry, no phone-home tracking, and no mandatory external account**.

## 2. Built-In Security Architecture (v12.0+)
- **Asymmetric Ed25519 Offline Licensing (`RMPRO2-`)**: Only the Ed25519 public key is embedded in the distribution; private issuance keys never enter source control.
- **Ed25519 OTA Code Signing**: All node agent updates are SHA256-verified, syntax-checked (`py_compile`), and Ed25519-signed before deployment, with automatic 15-second healthcheck rollback.
- **SSH TOFU Host Key Pinning**: All remote SSH management connections pin each node's SHA256 host key fingerprint on first use and immediately reject mismatched keys to prevent LAN MITM attacks.
- **Safe Stdin Sudo**: Privileged commands never interpolate credentials into shell strings (`echo <pw> | sudo -S` is prohibited).
- **Encrypted Credential Vault**: Device credentials and tokens are stored encrypted (Fernet AES + HMAC) in SQLite WAL with optional external `RACKMASTER_MASTER_KEY` injection.
- **Web & NAS Hardening**: Strict OWASP headers (`CSP`, `HSTS`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy`), JWT `HttpOnly` sessions, TOTP 2FA, RBAC, and application-layer WAF rate limiting.

## 3. Supported Versions
| Version | Security Updates |
| :--- | :--- |
| `13.x` | Supported (Active Public Release) |
| `12.x` | Critical security fixes only |
| `< 12.0` | End of life — please upgrade |

## 4. Reporting a Vulnerability
Please **do not** open public GitHub issues for security vulnerabilities.
1. Use GitHub Security Advisories (**Security → Advisories → Report a vulnerability**) on this repository.
2. Include reproduction steps, affected component/version, and impact assessment.
3. Response SLA: Initial acknowledgement within **72 hours**, triage & remediation plan within **7 days**.
