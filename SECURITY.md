# RadioScribe security and deployment baseline

## Supported boundary

RadioScribe 2.8 is designed for one workstation or a trusted on-premises LAN. It is not approved for direct public-internet exposure, life-safety dispatch, CJIS data, or evidentiary records. Put remote access behind a maintained TLS reverse proxy or VPN and enable RadioScribe authentication.

Report suspected vulnerabilities privately to the repository owner/maintainer rather than opening a public issue. Include the version, deployment shape, and reproduction steps, but no real credentials, recordings, or personnel data.

## Threat model

| Threat | Baseline control | Remaining operator responsibility |
|---|---|---|
| LAN eavesdropping or an untrusted client | Loopback is the default; non-loopback without auth emits a critical warning; cookies are HttpOnly/SameSite | Enable auth and use TLS/VPN for any network that is not fully trusted |
| Forged proxy headers | Forwarded headers are ignored by default; `trusted_proxy_hops` must be explicitly nonzero | Firewall the Waitress port so only the configured proxy can reach it |
| Browser attacks | CSRF checks, CSP, frame denial, MIME sniffing protection, same-origin referrer policy | Keep browsers and the reverse proxy patched |
| Credential theft | Password hashing, masked Preferences inputs, environment secret references, secure cookies under HTTPS | Restrict config/data permissions and use unique credentials |
| Stale authorization | Account password, role, personnel access, enablement, or deletion changes invalidate versioned sessions on their next request | Rotate the Flask signing secret after suspected theft |
| Malicious audio filenames/local file access | Existing routes resolve database-owned paths and route mutations require elevated roles | Give the service account access only to RadioScribe recording/data folders; do not point it at broad shares |
| Denial of service | Waitress replaces the development server; request bodies default to 1 MiB; login/registration throttles exist | Do not expose the app directly to the internet; set proxy connection/body/time limits |

Audio decoding and transcription remain resource-intensive. Request-size limits do not prevent a hostile party who can write directly into the watched recordings folder from exhausting CPU/disk; OS permissions are the security boundary for that folder.

## Deployment checklist

1. Install from pinned dependencies and run `python -m pytest` and `python -m pip_audit`.
2. Leave `dashboard.host: 127.0.0.1` for local use. For a trusted LAN, enable auth before selecting `0.0.0.0` or a LAN address.
3. Create an admin with `python webapp.py --create-user NAME --role admin`, then enable `auth.enabled`.
4. For a reverse proxy, terminate TLS there, make the Waitress port reachable only from that proxy, and set `dashboard.trusted_proxy_hops` to the exact proxy count (normally `1`). Never set it for a directly reachable server.
5. Store secrets in service-level environment variables where possible: `RADIOSCRIBE_SECRET_KEY` (32+ characters), `RADIOSCRIBE_TELEGRAM_BOT_TOKEN`, and `RADIOSCRIBE_SMTP_PASSWORD`.
6. Restrict the service identity and permissions on `config.yaml`, `secret_key`, `users.json`, the database, logs, and recordings. Do not include those files in support bundles.
7. Confirm the browser shows HTTPS before logging in remotely. Back up configuration and data, then test restoration.

## Credential rotation

- Account password/role/access change: perform the change in Preferences. Existing versioned sessions are rejected on their next request.
- Flask signing key: stop the dashboard, replace `RADIOSCRIBE_SECRET_KEY` (or delete and regenerate the local `secret_key` file), then restart. This signs out every browser.
- Telegram/SMTP secret: replace the environment value and restart both dashboard and live watcher. If stored in YAML, enter the replacement in Preferences; the current value is never returned to the browser.
- After suspected disclosure, also revoke the credential at its provider and inspect logs for unusual access. Normal logs must not contain secret values.

## Current limitations

Rate-limit state and accounts still use process-local/JSON storage. This baseline supports a single Waitress process; distributed/multi-instance serving and compliance-grade audit storage require an explicit deployment decision and are not supported yet.
