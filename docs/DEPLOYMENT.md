# Debian 12/13 deployment

## 1. DNS

Create an `A` record for `az.thefountainlaw.com` pointing to the VPS public IPv4 address. Create an `AAAA` record only when IPv6 is correctly routed and allowed through the firewall. Wait for public DNS resolution before the first Caddy start.

Verify:

```bash
dig +short A az.thefountainlaw.com
dig +short AAAA az.thefountainlaw.com
```

## 2. Repository and registry

Push this directory to a Git repository. Replace `OWNER` in:

```bash
grep -R "OWNER" -n Dockerfile Jenkinsfile deploy README.md docs
```

Configure GHCR or another OCI registry. Jenkins needs push permission. The VPS needs only pull permission.

## 3. Keys

Use separate keys:

- Jenkins deployment key: Jenkins to the VPS `deploy` account.
- Repository deploy key: VPS root to the Git repository, read-only.

Generate the Jenkins key outside the VPS:

```bash
ssh-keygen -t ed25519 -a 100 -f az104_jenkins -C jenkins-az104
```

Generate the repository key for the VPS:

```bash
ssh-keygen -t ed25519 -a 100 -f az104_repo -C az104-vps-readonly
```

Add `az104_repo.pub` to the Git repository as a read-only deploy key.

## 4. Provision the VPS

Copy the repository directory to a temporary administrative path and run:

```bash
sudo -i
cd /path/to/az104-study-hub

export DOMAIN='az.thefountainlaw.com'
export ACME_EMAIL='YOUR_VALID_EMAIL_ADDRESS'
export ADMIN_USERNAME='elthinker'
export ADMIN_PASSWORD='REPLACE_WITH_A_UNIQUE_LONG_PASSWORD'
export DEPLOY_PUBLIC_KEY="$(cat /secure/path/az104_jenkins.pub)"
export REPO_URL='git@github.com:OWNER/az104-study-hub.git'
export REGISTRY_IMAGE='ghcr.io/OWNER/az104-study-hub'
export SSH_PORT='22'
./deploy/provision-vps.sh
```

The provisioner creates `/etc/az104/session_secret` and `/etc/az104/admin_password`, then mounts them read-only into the application. Install the separate read-only repository key:

```bash
install -m 0600 /secure/path/az104_repo /root/.ssh/az104_repo_key
```

For a private GHCR package, authenticate once as root with a read-only classic PAT or fine-grained token that can pull the package:

```bash
printf '%s' "$GHCR_READ_TOKEN" | docker login ghcr.io -u YOUR_GITHUB_USER --password-stdin
```

## 5. First image

The target deployment expects an image named:

```text
ghcr.io/OWNER/az104-study-hub:sha-<full-40-character-git-sha>
```

Run Jenkins once or build and push the first image manually from a trusted build machine.

## 6. First deployment

```bash
sudo /usr/local/sbin/az104-deploy az104
sudo systemctl start az104.service
```

Verify:

```bash
docker compose -p az104-study-hub \
  --env-file /etc/az104/app.env \
  --env-file /opt/az104/.env.runtime \
  -f /opt/az104/repo/compose.yaml ps

curl -I https://az.thefountainlaw.com
journalctl -t az104-deploy -n 100 --no-pager
docker logs --tail=100 az104-caddy
```

## 7. Firewall and SSH check

Before closing the current administrative session, open a second terminal and verify SSH access. Then inspect:

```bash
ufw status verbose
fail2ban-client status sshd
ss -lntup
```

Expected public listeners are SSH, TCP 80, TCP 443, and UDP 443 if HTTP/3 is enabled.

## 8. Backup check

```bash
systemctl list-timers az104-backup.timer
systemctl start az104-backup.service
ls -lh /opt/az104/backups
```

## 9. Upgrade and rollback

Every successful Jenkins deployment produces a new immutable image and calls the forced command. The deploy controller backs up the database and retains the previous image reference. On failed health checks, it restores the previous Git revision and immutable image reference automatically.

Manual rollback:

```bash
cat /opt/az104/.env.runtime
# Replace APP_IMAGE with a previously known digest, then:
systemctl reload az104.service
```
