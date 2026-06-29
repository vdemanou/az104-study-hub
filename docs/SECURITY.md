# Security model

## Threat assumptions

The service is Internet-accessible and contains only personal study history, but compromise would still provide a foothold on the VPS. The design therefore treats the application, build pipeline, registry, and deployment path as separate trust boundaries.

## Application controls

- Single local account with Argon2id password hashing.
- Initial password and session-signing key supplied through read-only Compose secret files rather than container environment values.
- Login throttling per source address and username.
- Signed, HTTP-only, secure, SameSite=Strict session cookie.
- Per-session CSRF token on all state-changing forms.
- Trusted-host enforcement.
- No public OpenAPI or interactive documentation endpoints.
- Content Security Policy, frame denial, MIME sniffing prevention, restrictive referrer policy, and disabled browser sensors.
- Path validation on authenticated question-image delivery.
- Parameterized SQLite statements.
- No user-supplied HTML rendering.

## Container controls

- Non-root application user.
- Read-only root filesystems.
- All capabilities dropped from the application.
- Caddy receives only `NET_BIND_SERVICE`.
- `no-new-privileges` enabled.
- Internal application network.
- Memory, CPU, PID, and temporary-storage limits.
- Local Docker log driver with rotation.
- No Docker socket mounted into runtime containers.
- Only Caddy publishes host ports; the application has no host port mapping. This is intentional because Docker-published ports can bypass ordinary UFW forwarding policy.

## Host controls

The provisioning script configures:

- official Docker packages for Debian 12 or 13;
- UFW default-deny inbound policy;
- only SSH, HTTP, and HTTPS ingress;
- fail2ban for SSH;
- unattended Debian security updates;
- a locked deployment account without Docker-group membership;
- a forced SSH command;
- a narrowly scoped sudoers entry;
- root-controlled configuration and secret source files under a non-traversable `/etc/az104` directory;
- daily SQLite backups with restrictive permissions.

Review the current SSH daemon configuration separately. Recommended baseline: key-only authentication, root login disabled, password authentication disabled, and a tested emergency-access path before reloading SSH.

## Pipeline controls

The Jenkins pipeline performs:

- question-bank schema validation;
- unit tests;
- Ruff linting;
- Bandit static security checks;
- `pip-audit` dependency checks;
- Trivy repository scanning for vulnerabilities, secrets, and misconfiguration with the scanner image pinned to an immutable amd64 digest;
- runtime-image vulnerability scanning from an exported image tarball without mounting the Docker socket into the scanner;
- CycloneDX SBOM generation;
- immutable Git-SHA image tagging;
- weekly Dependabot updates for pinned Python and container dependencies;
- deployment only from `main`;
- SSH deployment through a forced command with no free-form arguments.

Credentials must be folder-scoped in Jenkins. Do not expose registry or deployment credentials to untrusted pull-request builds. The Trivy image is pinned by version, architecture, and digest because scanner infrastructure is itself part of the software-supply-chain trust boundary. Update the digest deliberately after verifying the upstream release.

## Deployment controls

The deployment command sent by Jenkins is exactly `az104`. The target wrapper rejects every other command. The root-owned deployment controller:

1. acquires an exclusive deployment lock;
2. fetches the configured Git ref from the root-owned configuration;
3. derives the full Git commit SHA;
4. pulls the image tagged with that SHA;
5. resolves and deploys the registry digest, not a mutable tag;
6. optionally verifies a Cosign signature;
7. creates a database backup;
8. waits for container health;
9. restores the previous Git revision and image reference if the deployment fails;
10. records stages and results in journald.

## Residual risks

- Source-bank candidate answers are not all manually verified. The UI labels their status; only curated questions are fully current by construction.
- A rootful Docker daemon remains a high-value host component. The restricted deployment user is not a member of the Docker group.
- The repository deploy key and GHCR read token must be protected as root-only secrets.
- `ssh-keyscan` during initial provisioning establishes first-use trust for GitHub. For stronger assurance, provision `known_hosts` from a separately verified GitHub host-key source.
- Backups on the VPS do not protect against full host loss. Export them to another system.
