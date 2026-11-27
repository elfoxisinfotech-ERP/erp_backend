# Deploy

The VPS 1 files and the setup steps are not in this repository. On the computer that holds the project they are in the `vps1` folder. Follow `vps1/SETUP.md`.

This repository only builds the backend image. GitHub Actions pulls that image on VPS 1 and restarts the backend container. Caddy, Nginx, Certbot, and Compose stay in `/opt/erp` on the server.
