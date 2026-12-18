# Operating Relay

## Upgrading from 2.0 or 2.1

Keep each application in its own directory. Run the old version’s backup command below, stop the old instance and verify the backup on a fresh path. The 2.2 application reads the existing 2.0 and 2.1 account and data tables directly and creates any missing indexes at startup. Point DB_PATH at the restored copy before starting the new instance. Backups exclude demo accounts and sessions, so sign in again or issue a fresh API token. Verify the application data before switching traffic. Keep the old database and installation for rollback.

## Scope and deployment

This release targets one Linux host with Python 3.12, local SQLite storage, one application process and one dedicated origin. Keep a database and volume per application. Avoid network filesystems and replicas sharing a database. Use a different directory for this release from the original workspace-key version. The prior records table is not imported automatically. Back up the original database and retain the old installation separately until any existing records have been transferred and checked.

The demo command is for local evaluation. For an isolated container demo use `ALLOW_DEMO=1 SECURE_COOKIE=0 docker compose up --build` on localhost. For hosted use, keep ALLOW_DEMO disabled, leave secure cookies enabled and set PUBLIC_ORIGIN to the exact HTTPS origin, with no path. Place a TLS reverse proxy in front of 127.0.0.1:8101. Preserve the Host and Origin headers and support WebSocket upgrades. Forward JSON with a Content-Length. Limit incoming bodies to 1,800,000 bytes. Apply per-client throttles at the edge. The process has per-account API and login limits, and the proxy can cause inbound logins to share one IP allowance. Configure the proxy to avoid logging credentials or request bodies.

```bash
docker compose build
docker compose run --rm app python manage.py add shishir
docker compose up -d
docker compose ps
```

The image runs as UID 10001. Compose drops capabilities, caps memory and processes, and mounts a persistent named volume at /data. The Compose port is bound to loopback. Store provider secrets and METRICS_KEY outside the repository. A read-only system requires a writable /tmp and data directory. Use the supplied requirements.lock for repeatable Linux installs. Review upstream advisories and rebuild regularly.

## Identity and recovery

Administer accounts from a trusted shell. Passwords are Argon2id hashes. Sessions use HttpOnly SameSite=Strict cookies, last 12 hours for persistent accounts, and store server-side token digests. Use separate hosts for separate services. Access to the database, backups, configuration or administrator shell is privileged. Data is stored in plain SQLite. Use encrypted disks and encrypted, access-controlled backups. Never share a demo cookie or API key.

```bash
python manage.py revoke shishir
python manage.py reset shishir
python manage.py purge
python manage.py backup snapshot-01.db
```

Revoke ends sessions. Reset changes the password interactively and revokes tokens. Schedule purge at least hourly using the same DB_PATH and environment as the running app. Backup requires a new file. It copies a consistent SQLite snapshot, checks integrity, then removes demo accounts and sessions. Treat the backup as sensitive. Keep it outside any served directory. The default database is state.db next to app.py. Inside the container use /data/state.db.

Restore to a fresh path and start a separate local instance with `DB_PATH=/absolute/path/to/restored.db python manage.py run --port 8999`. Verify a persistent user, inspect the expected application records and check /health. Stop the old process before switching DB_PATH. Keep the previous path for rollback. Do not detach an active database from its WAL files. Back up before every change.

## Monitoring and sign-off

GET /health checks database readability. For aggregate HTTP status counters and total execution milliseconds, set a random METRICS_KEY of 24 or more characters and send it as a Bearer token to GET /metrics. Server-Timing and X-Request-ID support request tracing. Counters are process-local and reset on restart. Logs record request IDs, HTTP status and elapsed time. Monitor server exceptions, disk use, latency and rejected requests.

Before public traffic, run the test workflow on the target architecture, verify the built container, check HTTPS and cookies, test backup restoration, measure realistic peak load, review dependency and access-control risks, and agree on retention and support procedures. Tests here cover a single instance with synthetic data. This archive contains source and configuration only. No public service or hosted account has been created.

## HTTPS deployment kit

Define RELAY_DOMAIN as the dedicated DNS hostname (without scheme or path) in your shell environment or untracked .env. Configure host Caddy with the supplied Caddyfile and the same variable. The proxy targets the app on loopback port 8101. Use DNS and TLS on the deployment host.

```bash
docker compose -f compose.yaml -f compose.live.yaml build
docker compose -f compose.yaml -f compose.live.yaml run --rm app python manage.py add shishir
docker compose -f compose.yaml -f compose.live.yaml up -d
python verify_live.py https://your-domain.example --login shishir
```

Before public traffic, verify the hostname, inspect certificate trust and test the application using a dedicated test account. The live override forces secure cookies, disables demo mode, and requires the configured hostname. Test the container in isolation with `bash docker_smoke.sh`.
