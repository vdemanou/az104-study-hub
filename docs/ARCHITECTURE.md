# Architecture

## Decision summary

The target is a single user on a 2 GB RAM, 2 vCPU, 10 GB Debian VPS. A PostgreSQL and JavaScript SPA stack would work, but would consume more RAM, disk, operational effort, and attack surface than the current requirement justifies. The selected design is FastAPI, server-rendered HTML, SQLite, and Caddy.

## Runtime components

### Application container

The application container:

- runs as UID/GID `10001`;
- has a read-only root filesystem;
- has every Linux capability removed;
- uses `no-new-privileges`;
- receives only a persistent `/data` volume, read-only secret mounts, and a 64 MB temporary filesystem;
- is not published on the host network;
- exposes port 8000 only to the internal Docker network;
- has explicit CPU, memory, PID, and health-check limits.

### Caddy container

Caddy is the only Internet-facing container. It:

- publishes ports 80 and 443;
- obtains and renews the TLS certificate;
- redirects HTTP to HTTPS automatically;
- sets transport and browser-security headers;
- removes its server header;
- writes structured JSON logs to stdout;
- connects to an internal application network and a separate egress-capable edge network.

### Database

SQLite uses WAL mode, foreign keys, normal synchronous mode, and a 30-second busy timeout. This is sufficient for one interactive user. Replace SQLite with PostgreSQL only when multi-user concurrency, horizontal scaling, or external reporting becomes a real requirement.

## Data flow

1. The browser connects to Caddy over TLS.
2. Caddy proxies the request to the application container.
3. The application validates the host, session cookie, CSRF token, and authentication state.
4. Application state is stored in `/data/az104.db`.
5. Caddy and Docker logs remain outside the application database.

## Content flow

1. `tools/import_pdf.py` extracts the provided PDF into normalized JSON Lines.
2. Heuristics assign a domain, type, stale flags, and review status.
3. `tools/validate_bank.py` rejects structural errors.
4. At startup, the application idempotently loads packaged question banks into SQLite.
5. Only `curated` and `candidate` machine-grade questions enter normal quizzes.
6. `needs_review`, `legacy`, and visual questions remain available for manual inspection in the bank.

## Capacity

The Compose limits reserve less than 1 GB for the application and Caddy combined. Docker, the kernel, SSH, fail2ban, unattended upgrades, and filesystem cache have the remaining memory. Do not run Jenkins, PostgreSQL, or a vulnerability scanner continuously on this VPS.
