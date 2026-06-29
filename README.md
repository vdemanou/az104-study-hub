# AZ-104 Study Hub

A private, self-hosted revision application for the Microsoft AZ-104 exam. It is designed for a small Debian 12/13 VPS with 2 vCPU, 2 GB RAM, and 10 GB storage.

The application ships with:

- 28 original, current questions aligned to the AZ-104 skills measured from April 17, 2026.
- 608 questions extracted from the provided 693-page PDF.
- Automatic quarantine of visual, legacy, and weakly parsed questions.
- Study mode, 100-minute mock exam mode, and spaced repetition.
- Progress by official exam domain, personal notes, bookmarks, and JSON export.
- A hardened Docker Compose deployment behind Caddy at `az.thefountainlaw.com`.
- A Jenkins pipeline with tests, linting, dependency audit, secret/misconfiguration scanning, container vulnerability scanning, SBOM generation, immutable image tags, and restricted SSH deployment.
- Weekly Dependabot updates for Python and container dependencies.

## Architecture

- FastAPI and server-rendered Jinja templates.
- SQLite in WAL mode. This is appropriate for the current single-user requirement and removes the RAM and storage cost of PostgreSQL.
- Caddy for automatic TLS and reverse proxying.
- Two containers: application and Caddy.
- Persistent named volumes for the database and Caddy certificates.

Typical steady-state memory use is expected to remain well below the 2 GB VPS limit. Jenkins must run on another machine; do not install Jenkins on this VPS.

## Local start

```bash
cp .env.example .env
install -d -m 0700 secrets
openssl rand -hex 32 > secrets/session_secret
read -rsp 'Initial admin password: ' ADMIN_PASSWORD; echo
printf '%s\n' "$ADMIN_PASSWORD" > secrets/admin_password
unset ADMIN_PASSWORD
chmod 0444 secrets/session_secret secrets/admin_password

docker compose up -d --build
docker compose ps
```

The secret files are mounted read-only under `/run/secrets`; their values are not exposed through `docker inspect` as container environment variables.

For local HTTP testing, set `SECURE_COOKIES=false`, add `localhost` to `TRUSTED_HOSTS`, and access the application through a local reverse proxy or expose the app temporarily. Production must keep secure cookies enabled.

## Production deployment overview

1. Create DNS `A` and, where applicable, `AAAA` records for `az.thefountainlaw.com`.
2. Create a private Git repository and a private or public GHCR package.
3. Replace every `OWNER` placeholder in `Dockerfile`, `Jenkinsfile`, and deployment examples.
4. Create a read-only repository deploy key for the VPS.
5. Create a separate Jenkins SSH deployment key.
6. Run `deploy/provision-vps.sh` as root with the required environment variables.
7. Place the repository deploy private key at `/root/.ssh/az104_repo_key` with mode `0600`.
8. Log in to GHCR on the VPS with a read-only package token if the image is private.
9. Run the first deployment with `/usr/local/sbin/az104-deploy az104`.
10. Configure the Jenkins credentials and run the multibranch pipeline.

Detailed procedures are in `docs/DEPLOYMENT.md` and `docs/JENKINS.md`.

## Initial provisioning command

```bash
sudo -i
export DOMAIN='az.thefountainlaw.com'
export ACME_EMAIL='YOUR_VALID_EMAIL_ADDRESS'
export ADMIN_USERNAME='elthinker'
export ADMIN_PASSWORD='REPLACE_WITH_A_UNIQUE_LONG_PASSWORD'
export DEPLOY_PUBLIC_KEY='ssh-ed25519 AAAA... jenkins-az104'
export REPO_URL='git@github.com:OWNER/az104-study-hub.git'
export REGISTRY_IMAGE='ghcr.io/OWNER/az104-study-hub'
export SSH_PORT='22'
./deploy/provision-vps.sh
```

The script stores the initial application password and generated session key as root-controlled files under `/etc/az104`; it deliberately does not place the repository private key on the server. Copy it separately:

```bash
install -m 0600 /secure/location/az104_repo_key /root/.ssh/az104_repo_key
```

For a private GHCR image:

```bash
printf '%s' "$GHCR_READ_TOKEN" | docker login ghcr.io -u YOUR_GITHUB_USER --password-stdin
```

Then deploy:

```bash
/usr/local/sbin/az104-deploy az104
journalctl -t az104-deploy -n 100 --no-pager
```

## Question-bank policy

The source PDF contains valuable material but also old branding, deprecated commands, retired MFA provider models, Microsoft Monitoring Agent references, and questions that depend on screenshots or exhibits. The importer assigns one of four statuses:

- `curated`: original questions checked against current Microsoft documentation.
- `candidate`: machine-readable source questions that passed the initial freshness filter.
- `needs_review`: visual, incomplete, or terminology-sensitive questions excluded from normal quizzes.
- `legacy`: questions containing clearly retired technologies or commands.

Normal quizzes use only `curated` and `candidate` questions. Visual questions are disabled by default. Use the question bank to inspect all imported material.

## Administrative commands

```bash
# Display content statistics
docker exec az104-app python -m app.cli stats

# Reseed packaged questions
docker exec az104-app python -m app.cli seed

# Rotate the application password interactively
docker exec -it az104-app python -m app.cli set-password elthinker

# Validate the JSONL banks before committing
python tools/validate_bank.py data/curated_questions.jsonl data/imported_questions.jsonl

# Re-extract the provided PDF
python tools/import_pdf.py '/path/to/AZURE -104.pdf' --output data/imported_questions.jsonl
```

## Backups

A systemd timer creates a consistent SQLite backup each day and retains 14 days:

```bash
systemctl list-timers az104-backup.timer
ls -lh /opt/az104/backups
```

Restore only during a maintenance window:

```bash
sudo /usr/local/sbin/az104-restore /opt/az104/backups/az104-YYYYMMDDTHHMMSSZ.db
```

Copy backups off the VPS. A backup on the same disk is not a disaster-recovery strategy.

## Official content baseline

- AZ-104 skills measured as of April 17, 2026.
- Certification page updated April 17, 2026.
- Practice-assessment information updated April 29, 2026.
- Exam duration: 100 minutes.
- Passing score: 700 or greater.

See `data/sources.json` for the official source URLs used by the application.
