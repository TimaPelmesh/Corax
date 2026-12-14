# Threat model

Product version: **1.5.0**. Companion: [`../SECURITY.md`](../SECURITY.md).

## Goal

Protect a **trusted local network** operations panel: inventory data, tickets, warehouse, agent credentials, and integration secrets (LDAP, Bitrix24, GLPI, SNMP, SSH/WinRM used for agent push).

## Non-goals

CORAX does **not** claim to be:

- An internet-facing SaaS or public helpdesk
- An antivirus, EDR, or malware sandbox
- A substitute for network segmentation, host hardening, or a full SIEM
- Multi-tenant isolation between hostile organizations
- High-availability / multi-node realtime (WebSockets are single-process)

If the panel is published on the public internet, this threat model is void.

## Assets

| Asset | Notes |
|-------|--------|
| Panel accounts (local + LDAP-linked) | bcrypt passwords; JWT with `token_version` revocation |
| Agent tokens | Stored as HMAC with pepper from `.env`; Windows agent seals material with DPAPI |
| Inventory / tickets / warehouse / notes | Primary business data in PostgreSQL |
| Integration secrets | Bitrix/GLPI/LDAP/SNMP/SSH/WinRM live in app config / DB; observer role must not receive SNMP community or `/h` client secrets |
| TLS private keys | Managed from Settings → HTTPS; never commit |
| Backup dumps | Compose sidecar + in-app schedule; treat as sensitive as the DB |

## Trust boundaries

```text
[Operator browser] --LAN--> [Corax app :3000]
                               |
                               +--> [Postgres] (default publish 127.0.0.1 only)
                               |
                               +--> [Windows / Linux agents] (HMAC tokens)
                               |
                               +--> [LDAP / Bitrix / GLPI / Zabbix / LLM] (outbound)
```

- **Inside the trust boundary:** office/lab LAN, admins who can reach the panel, machines that hold valid agent tokens.
- **Outside:** the public internet, untrusted guest Wi‑Fi, random BYOD without inventory enrollment.

Compromise of the **app container** implies compromise of panel sessions, agent pepper, and integration credentials in that process. There is no separate secrets sidecar.

## Actors

| Actor | Capabilities |
|-------|----------------|
| Anonymous LAN client | Login endpoints (rate-limited); public `/h` intake only with kiosk secret **or** known inventory hostname; unauthenticated `/health` without LAN IP listing |
| Observer | Read-mostly UI; stripped of SNMP community and `/h` client_secret |
| Editor | Day-to-day fleet/tickets (broad; not fine-grained capabilities yet) |
| Superuser | Settings, users, TLS, integrations |
| `llm-operator` | Server-audit / LLM control paths only (`llm_access`) |
| Directory (LDAP) user record | Not a panel operator by default (`can_access_panel` false for pure LDAP directory rows) |
| Agent | Inventory upload / audit job pull with token; Windows Assist under panel policy |
| Attacker on LAN | Credential stuffing, token theft from a host, malicious agent, abuse of mis-published Postgres port |

## Key controls (as implemented)

- Forced bootstrap password change before API use (`admin` / `admin123` on first raise)
- Cookie CSRF on mutating session calls; optional Bearer; JWT version bump on logout/password change
- Rate limits on login and agent inventory
- Security headers; HSTS only when the request is HTTPS or the peer is in `TRUSTED_PROXY_IPS`
- OpenAPI disabled in production unless `ENABLE_OPENAPI=true`
- Agent MAC/serial mismatch refuses overwrite for shared tokens
- Linux server actions are an **allowlist**, not a shell
- Notes HTML sanitized
- Non-root container user in the app image

## Typical failure modes

1. Leaving bootstrap password or lab Postgres credentials in a real LAN
2. Publishing Postgres beyond `127.0.0.1`
3. Setting `TRUSTED_PROXY_IPS` / SSO headers incorrectly (client IP / identity spoofing)
4. Committing `backend/.env`, agent ZIPs with stamped tokens, or TLS keys
5. Exposing port 3000 to the internet without reverse-proxy auth and TLS discipline

## Reporting

Private disclosure only — see [`../SECURITY.md`](../SECURITY.md). Do not file public issues with exploit details.
