# PhotoNest

Make a zoom-through video from your photos: each photo hides inside a spot of the next one.

- **Frontend:** React and Vite (`frontend/`). A canvas preview matches the exported video frame for frame.
- **Backend:** FastAPI (`backend/`). It checks requests, takes photo uploads, enforces the daily limits, and renders videos with OpenCV and ffmpeg in a background worker.
- **Admin:** the `/user` page lists who made videos, with the first photo of each. It needs `PHOTONEST_ADMIN_TOKEN`.

## Run it locally

Needs Python 3.10+, Node 18+, and ffmpeg on PATH.

Backend:

    cd backend
    python3 -m venv .venv                 # once; Ubuntu/Debian block pip outside a venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/uvicorn main:app --reload --port 8000

Frontend (second terminal):

    cd frontend
    npm install
    npm run dev

Open http://localhost:5173. Locally everything is stored in `backend/data/` and needs no setup.

To try the `/user` page locally, start the backend with an admin key, then open http://localhost:5173/user:

    PHOTONEST_ADMIN_TOKEN=some-key .venv/bin/uvicorn main:app --reload --port 8000

## Tests

    cd backend
    .venv/bin/pip install -r requirements-dev.txt
    .venv/bin/pytest

The tests cover:

- API validation, limits, uploads, the full render flow, and the admin page
- rendering
- cleanup and restart recovery
- a parity check that the browser preview (`frontend/src/zoom.ts`) matches `render.py`. It needs Node.

## Deploy

The backend runs on one EC2 server with Docker. Caddy sits in front and gets a free HTTPS certificate on its own. The frontend goes on Vercel.

The server's address is `<ip-with-dashes>.sslip.io`, for example `3-104-204-108.sslip.io`, so you don't need to buy a domain. There is no CI/CD: you update by pushing to GitHub and re-running `setup.sh` on the server.

Deploy the backend first, then the frontend.

### 1. Launch the server

In the AWS console, go to EC2 and choose **Launch instance**:

| Setting | Value |
|---|---|
| Name | `photonest` |
| Image (AMI) | Ubuntu Server 24.04 LTS, 64-bit (x86) |
| Instance type | `t3.small` (2 vCPU, 2 GB) |
| Key pair | create one and keep the `.pem` file, or connect in the browser instead (step 3) |
| Security group, inbound | SSH 22 from **My IP**; HTTP 80 from anywhere (needed for the certificate); HTTPS 443 from anywhere |
| Storage | 20 GB, **gp3** |

To use **EC2 Instance Connect** (a terminal in the browser), also allow SSH 22 from the prefix list `com.amazonaws.<region>.ec2-instance-connect`.

### 2. Give it an Elastic IP

Open **EC2 → Elastic IPs → Allocate**, then choose **Actions → Associate** and pick the instance. The address, and with it the `sslip.io` domain, then stays the same through stops and reboots.

### 3. Install

Connect with **Instances → Connect → EC2 Instance Connect** (username `ubuntu`), or with `ssh -i photonest.pem ubuntu@<elastic-ip>`. Then run:

```sh
curl -fsSL https://raw.githubusercontent.com/sidxhdev/photonest/main/deploy/aws/setup.sh -o setup.sh
sudo bash setup.sh
```

The script does the following:

- adds 2 GB of swap and installs Docker and git
- clones the repo to `/opt/photonest`
- creates `/opt/photonest/deploy/aws/.env` with random secrets
- builds and starts everything

The first build takes a few minutes. At the end it prints:

- the **backend URL** and a **health-check URL**, which should show `{"ok":true}`
- the new secrets, **once only**. `PHOTONEST_ADMIN_TOKEN` is the key for the `/user` page.

Options go between `sudo` and `bash`:

- `sudo DOMAIN=api.example.com bash setup.sh` uses your own domain. Its DNS A record must point at the Elastic IP.
- `sudo REPO=https://github.com/you/fork.git bash setup.sh` uses another repo.

### 4. Frontend on Vercel

1. Import the repo in Vercel and set **Root Directory** to `frontend`.
2. Add the environment variable `VITE_API_URL` = the backend URL from step 3, for example `https://3-104-204-108.sslip.io`.
3. Deploy.
4. On the server, allow the site's address (several are comma-separated):

   ```sh
   sudo bash /opt/photonest/deploy/aws/setup.sh https://photonest.vercel.app,https://photonest.example.com
   ```

5. Open the site and make a video. Then open `/user` on the site and enter the admin key.

### Update later

Push to GitHub, then on the server run:

```sh
sudo bash /opt/photonest/deploy/aws/setup.sh
```

This pulls the code, rebuilds and restarts. It keeps:

- the allowed sites, the secrets and the domain
- any lines you added to `.env`
- all data: videos, the user list and first photos live in the `photonest-data` volume

Videos that were waiting or rendering start again after the restart. Vercel redeploys the frontend on its own when you push.

**Settings:** edit `/opt/photonest/deploy/aws/.env`, for example to choose your own admin key or add `PHOTONEST_RENDERS_PER_EMAIL=10`, then re-run `setup.sh`. Never commit `.env`; this repo is public.

### Useful commands

Run these in `/opt/photonest/deploy/aws`:

| What | Command |
|---|---|
| Status | `sudo docker compose ps` |
| Live logs | `sudo docker compose logs -f` (or `logs -f api`, `logs -f caddy`) |
| Restart | `sudo docker compose restart` |
| Stop / start | `sudo docker compose down` / `sudo docker compose up -d` (data is kept) |
| Disk space | `df -h /` |

To back up the user list and first photos, run this in `/opt/photonest/deploy/aws`. Videos are deleted after 7 days anyway.

```sh
sudo docker compose exec api python -c "import sqlite3; sqlite3.connect('/app/data/jobs.sqlite3').backup(sqlite3.connect('/app/data/backup.sqlite3'))"
sudo docker run --rm -v photonest_photonest-data:/data -v "$PWD":/out alpine tar czf /out/backup-$(date +%F).tgz -C /data backup.sqlite3 objects/firsts
```

### Cost

| Item | us-east-1 | Sydney |
|---|---|---|
| t3.small, running all month | ≈ $15 | ≈ $19 |
| 20 GB gp3 | ≈ $1.60 | ≈ $1.90 |
| Elastic IP (public IPv4) | ≈ $3.60 | ≈ $3.60 |
| **Total** | **≈ $20 a month** | **≈ $25 a month** |

Data transfer up to 100 GB a month is free. Vercel Hobby is free for personal, non-commercial use.

- **Stop** the instance when you don't need it. You then pay only for the disk and the Elastic IP (about $5.50 a month), and the address stays the same.
- **Terminate** it to stop paying for the server and the disk.
- After terminating, **release the Elastic IP** (Elastic IPs → Actions → Release). Otherwise it keeps costing about $3.60 a month.

## Limits and data

Settings in `backend/config.py`:

- 2–15 photos, each at most 20 MB.
- 5 videos per email per day, and 20 per network per day.
- Photos are deleted once the video is made (or after 1 day if never rendered). Videos are deleted after 7 days.
- Name, email and each video's first photo are kept for the `/user` page until deleted there.
