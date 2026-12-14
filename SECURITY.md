# Security policy

CORAX **1.5.0** is meant for a **trusted LAN** (office, lab, school). **Do not expose the panel to the public internet.**

Full model: [`docs/threat-model.md`](docs/threat-model.md). Config reference: [`docs/config.md`](docs/config.md).

## Reporting a vulnerability

Please **do not** open a public issue with exploit details.

Email the maintainer from the GitHub profile, or open a private security advisory on GitHub:  
https://github.com/TimaPelmesh/Corax/security/advisories/new

Include the affected version (see the latest release tag / `CHANGELOG.md`), what you observed, and how to reproduce it on a local Docker stack (`npm run docker:up`).

## First-run defaults (not production secrets)

A fresh `npm run docker:up` creates `backend/.env` with strong random `SECRET_KEY` / agent pepper values. The **bootstrap panel login** is still:

- username: `admin`
- password: `admin123`

The UI **requires** a password change before the rest of the API works. Change it on first login. Lab Postgres (`inventory` / `inventory` on `127.0.0.1:5433`) is for local Docker only — override for any real deployment.

Never commit `backend/.env`, agent ZIPs with stamped tokens, `agent_env.bat` / `agent_env.sh`, or TLS private keys.

## What this release does

### Panel

- Passwords hashed with bcrypt; panel JWT is versioned — logout and password change revoke previous sessions
- CSRF on cookie-authenticated mutations; rate limits on login and agent inventory
- Security headers (HSTS when HTTPS is on, only if the request is HTTPS or the peer is in `TRUSTED_PROXY_IPS`)
- OpenAPI docs off in production unless `ENABLE_OPENAPI=true`
- Password-change gate blocks the API until bootstrap `admin` password is replaced
- Notes HTML is sanitized; unauthenticated `/api/v1/health` does not list LAN IPs
- Roles: observer / editor / superuser / directory / `llm-operator` (narrow server-audit access)

### Intake and agents

- `/h` intake: kiosk secret **or** a hostname that already exists in inventory (X-Forwarded-For / SSO headers ignored unless `TRUSTED_PROXY_IPS` is set)
- Agent tokens stored as HMAC (pepper in `.env`); shared `AGENT_TOKEN` cannot overwrite an existing PC when MAC/serial disagree
- Observer role does not receive SNMP community or `/h` client_secret
- Linux audit/control jobs are allowlisted (units/paths) — not a free shell
- Windows remote install path may use WinRM libraries inside the **same** app process; treat host compromise accordingly

### Agent (C++, Windows) — credential storage and hardening

- The panel-generated `.zip` ships a one-time `agent.provision.json`. On first launch it is protected with **Windows DPAPI `LocalMachine`**, written back as hidden `agent.cred`, and the provisioning file is overwritten with zeros and deleted. No plaintext token stays on disk.
- HTTPS uploads: **TLS 1.2 is the enforced minimum** and certificate validation is never disabled (see `agent/cpp/src/http.cpp`). An unpatched host must be updated instead of falling back to older TLS.
- Every launch runs behind a **process-wide crash handler** — SEH exceptions in WMI providers, schannel, or DPAPI are translated to `std::runtime_error` and produce a `corax-agent-crash-<ts>.dmp` next to the EXE plus a readable line in `corax-agent.log` (module + offset).

## What this release does **not** claim

- Protection against a hostile network or internet exposure
- Fine-grained capability RBAC beyond the current role strings (editor remains broad)
- Process isolation between helpdesk features and privileged remote-install libraries
- Multi-instance realtime (Assist / live maps require one worker)
- Formal third-party audit or CVE SLA

## Operational checklist (first hour)

1. Change bootstrap admin password
2. Confirm Postgres publish stays on localhost (or disable publish)
3. Set `CORAX_ADVERTISE_HOST` / `CORS_ORIGINS` for your LAN only
4. Prefer HTTPS from Settings → HTTPS before enrolling agents at scale
5. Leave `TRUSTED_PROXY_IPS` empty unless you knowingly terminate TLS on a trusted reverse proxy
6. Take a DB backup before `./update.sh` or `docker:rebuild`

See also [`GETTING_STARTED.md`](GETTING_STARTED.md), [`docs/docker.md`](docs/docker.md), [`docs/architecture.md`](docs/architecture.md), [`CHANGELOG.md`](CHANGELOG.md).
