# VPS 1 setup

VPS 1 runs the backend and the frontend. VPS 2 (`103.180.237.83`) already runs Postgres 18 and Garage. Allowing VPS 1 to reach those ports comes later. Do the steps below in order.

Caddy is the public server. It gets the HTTPS certificate and forwards the site to Nginx. Nginx sends `/api` to the backend container and every other path to the frontend container. The browser keeps calling `/api` on the same site, which is what the frontend already does in development.

Images:

- `ghcr.io/elfoxisinfotech-erp/erp_backend:latest`
- `ghcr.io/elfoxisinfotech-erp/erp_frontend:latest`

Repos:

- `git@github-friend:elfoxisinfotech-ERP/erp_backend.git`
- `git@github-friend:elfoxisinfotech-ERP/erp_frontend.git`

## 1. Update the server

SSH in as root. This assumes SSH is on port 22. Keep this session open until a second login works.

```bash
apt update && apt upgrade -y
apt install -y ca-certificates curl
```

If the upgrade says a new kernel is waiting, run `reboot`, wait, and SSH back in before continuing.

## 2. Install Docker

```bash
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}") stable" | tee /etc/apt/sources.list.d/docker.list
apt update
apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
```

Check:

```bash
docker --version && docker compose version
```

## 3. Create the deploy user

GitHub Actions logs in as this user. It is not root.

```bash
adduser --disabled-password --gecos "" deploy
usermod -aG docker deploy
```

## 4. Create the SSH key for GitHub Actions

On your own computer, not on the server:

```bash
ssh-keygen -t ed25519 -C "github-actions-vps1" -f ~/.ssh/erp_vps1_deploy
```

Press Enter through the passphrase prompts. Two files appear: `erp_vps1_deploy` (private) and `erp_vps1_deploy.pub` (public).

Back on VPS 1, as root:

```bash
install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
nano /home/deploy/.ssh/authorized_keys
```

Paste the single line from `erp_vps1_deploy.pub`. Save the file, then:

```bash
chown deploy:deploy /home/deploy/.ssh/authorized_keys
chmod 600 /home/deploy/.ssh/authorized_keys
```

From your computer, confirm the new user can log in:

```bash
ssh -i ~/.ssh/erp_vps1_deploy deploy@VPS1_IP
docker ps
```

`docker ps` should print a header and no permission error. Leave that session.

## 5. Open the web ports

Still as root, in the original session:

```bash
apt install -y ufw
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
```

From your computer, `ssh -i ~/.ssh/erp_vps1_deploy deploy@VPS1_IP` must still work.

## 6. Create the app folder

On VPS 1 as root:

```bash
install -d -m 755 -o deploy -g deploy /opt/erp
```

Copy the stack from the backend repo. On your computer, after the repo is on disk:

```bash
scp -i ~/.ssh/erp_vps1_deploy \
  deploy/docker-compose.yml deploy/Caddyfile deploy/nginx.conf deploy/remote.sh \
  deploy@VPS1_IP:/opt/erp/
```

Run those two copies from the `erp_backend` directory. The second one is the settings file:

```bash
scp -i ~/.ssh/erp_vps1_deploy .env.example deploy@VPS1_IP:/opt/erp/.env
ssh -i ~/.ssh/erp_vps1_deploy deploy@VPS1_IP chmod 755 /opt/erp/remote.sh
```

On the server, edit `/opt/erp/.env`:

```bash
nano /opt/erp/.env
```

Set `DOMAIN` to the real hostname and `ACME_EMAIL` to a mailbox you read. Point that hostname's A record at VPS 1 before the first start, or Caddy cannot get a certificate.

Leave the database passwords as placeholders until you allow VPS 1's address on VPS 2. Generate the JWT secret on the server:

```bash
openssl rand -hex 32
```

Put that value in `JWT_SECRET`. Set `FRONTEND_URL` and `CORS_ALLOWED_ORIGINS` to `https://` plus the same domain. Set `COOKIE_SECURE=true`.

Lock the file:

```bash
chmod 600 /opt/erp/.env
```

## 7. Add the GitHub secrets

On both repositories, `erp_backend` and `erp_frontend`, open Settings, then Secrets and variables, then Actions, then New repository secret. Add the same three secrets to each repo:

| Name | Value |
| --- | --- |
| `SSH_HOST` | VPS 1 public IP |
| `SSH_USER` | `deploy` |
| `SSH_KEY` | the full text of `~/.ssh/erp_vps1_deploy`, including the BEGIN and END lines |

`SSH_PORT` is optional. Add it only if SSH is not on port 22.

In each repo, Settings, then Actions, then General, set workflow permissions to read and write.

## 8. What a deploy does

A push to `main` builds the image and stores it in GitHub Container Registry. If `SSH_HOST` is set, the action then:

1. logs into the registry from VPS 1
2. pulls the new backend and frontend images
3. starts Caddy, Nginx, and the new containers
4. deletes images that no container is using
5. clears the Docker build cache

The backend workflow also copies `docker-compose.yml`, `Caddyfile`, `nginx.conf`, and `remote.sh` into `/opt/erp` before it restarts.

Until `SSH_HOST` exists, the workflow only builds and pushes the image. After the secrets are saved, open Actions and run the latest workflow again.

## 9. First start, before the database is open

You can start Caddy and the site shell once `.env` has a domain and the images exist:

```bash
cd /opt/erp
docker compose up -d
```

The backend container stays unhealthy until VPS 2 accepts this server. That is expected today.

When you are ready, on VPS 2:

```bash
bash /opt/erp-data/open-for.sh VPS1_PUBLIC_IP
```

Copy the values from VPS 2's `/opt/erp-data/app.env` into VPS 1's `/opt/erp/.env` (`POSTGRES_*` and `GARAGE_*`). Then:

```bash
cd /opt/erp
docker compose up -d --force-recreate backend
```

## 10. Checks

```bash
docker compose ps
docker compose logs backend --tail 50
```

Open `https://DOMAIN`. The login page is the frontend. `https://DOMAIN/api/health` is the backend.
