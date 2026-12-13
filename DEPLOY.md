# Deploying PhotoNest

- **Frontend:** Vercel (free Hobby plan).
- **Backend:** one small EC2 server running Docker. The API also renders the videos. Caddy in front of it handles HTTPS.
- **Data on the server:** photos, videos, the jobs database and the user list live on the server's disk, in a Docker volume.

Allow about 30 minutes. You need:

- an AWS account
- a Vercel account
- your GitHub repo with the latest code pushed
- access to your domain's DNS settings

In this guide `api.example.com` is the API's address and `example.com` is your domain. Replace both with your own.

## Monthly cost (us-east-1)

| Item | About |
|---|---|
| EC2 t3.small (2 vCPU, 2 GB), on demand | $15 |
| 20 GB gp3 disk | $1.60 |
| Public IPv4 address (Elastic IP) | $3.60 |
| Data transfer (first 100 GB a month is free) | $0 |
| Vercel Hobby | $0 |
| **Total** | **≈ $20** |

A t3.micro (1 GB) costs about $8 less and works if you add swap (step 2), but renders are slower.

Vercel's Hobby plan is for personal, non-commercial use. Use Pro if PhotoNest is a business.

## 1. Create the server

In the AWS console, go to EC2 (region us-east-1) and choose **Launch instance**:

- **Image:** Ubuntu Server 24.04 LTS (x86_64)
- **Type:** t3.small
- **Key pair:** create one and keep the `.pem` file safe
- **Network:** create a security group that allows:
  - SSH (22) from **My IP** only
  - HTTP (80) from anywhere (needed for the HTTPS certificate)
  - HTTPS (443) from anywhere
- **Storage:** 20 GB gp3

Then open **Elastic IPs**, choose **Allocate**, and **Associate** the address with the instance. This keeps the address the same across reboots.

## 2. Install Docker

```sh
ssh -i photonest.pem ubuntu@YOUR_ELASTIC_IP

sudo apt update && sudo apt -y upgrade
sudo apt -y install docker.io docker-compose-v2 git
sudo usermod -aG docker ubuntu
exit   # log out and back in so the group change applies
```

Only on a t3.micro, add 2 GB of swap:

```sh
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## 3. Point the API's DNS at the server

At your DNS provider, add this record:

| Type | Name | Value |
|---|---|---|
| A | `api` | YOUR_ELASTIC_IP |

Check that it works. This should print your Elastic IP:

```sh
dig +short api.example.com
```

## 4. Start the backend

```sh
ssh -i photonest.pem ubuntu@YOUR_ELASTIC_IP
git clone https://github.com/YOUR_USER/photonest.git    # a private repo needs a GitHub token or deploy key
cd photonest/deploy
cp .env.example .env
openssl rand -hex 32    # run twice: one value for PHOTONEST_SECRET, one for PHOTONEST_ADMIN_TOKEN
nano .env
```

Fill in `.env`:

- `API_DOMAIN`: for example `api.example.com`
- `PHOTONEST_SECRET` and `PHOTONEST_ADMIN_TOKEN`: the two random values
- `PHOTONEST_CORS_ORIGINS`: your frontend address(es). Use your Vercel URL from step 5; you can add it after step 5 and restart. Add your own domain too if the frontend has one.

Then start everything:

```sh
docker compose up -d --build    # the first build takes a few minutes
docker compose logs -f          # wait for Caddy's "certificate obtained successfully", then Ctrl+C
curl https://api.example.com/api/health    # {"ok":true}
```

## 5. Deploy the frontend on Vercel

1. In Vercel, choose **Add New → Project** and import your GitHub repo.
2. Set **Root Directory** to `frontend`. Vercel detects Vite; `frontend/vercel.json` sets the rest.
3. Under **Environment Variables**, add `VITE_API_URL` = `https://api.example.com` (no trailing slash).
4. Choose **Deploy**, and note the URL, for example `https://photonest.vercel.app`.
5. Optional: add your own domain under **Settings → Domains**.

Put the Vercel URL (and your own domain, if any) in `PHOTONEST_CORS_ORIGINS` on the server, then apply it:

```sh
cd ~/photonest/deploy && docker compose up -d
```

## 6. Check it works

1. Open the Vercel URL, add a few photos and choose **Export**. Enter a name and email. The video should render and play.
2. Open `https://YOUR-VERCEL-URL/user` and enter `PHOTONEST_ADMIN_TOKEN`. You should see yourself and the video's first photo.

If the browser says it can't reach the server, check these:

- `VITE_API_URL` is correct (then redeploy on Vercel).
- `PHOTONEST_CORS_ORIGINS` exactly matches the address in the browser bar: https, no trailing slash.
- `docker compose logs api` on the server.

## Everyday tasks

**Update to the latest code**

```sh
cd ~/photonest && git pull && cd deploy && docker compose up -d --build
```

Videos that were waiting or rendering start again after the restart. A Vercel deploy happens on its own when you push.

**Logs:** `docker compose logs -f api`

**Back up the user list and first photos.** These are kept until you delete them; videos are deleted after 7 days anyway:

```sh
cd ~/photonest/deploy
docker compose exec api python -c "import sqlite3; sqlite3.connect('/app/data/jobs.sqlite3').backup(sqlite3.connect('/app/data/backup.sqlite3'))"
docker run --rm -v photonest_photonest-data:/data -v "$PWD":/out alpine \
  tar czf /out/photonest-backup-$(date +%F).tgz -C /data backup.sqlite3 objects/firsts
```

Copy the `.tgz` somewhere off the server, for example with `scp`. For automatic backups, turn on EBS snapshots with Amazon Data Lifecycle Manager (about $0.05 per GB a month).

**Disk space:** `df -h /`. Old videos and abandoned uploads are deleted every hour, so space stays roughly flat. First photos are the only thing that grows: about 1–5 MB per video.

**Change the admin key:** edit `PHOTONEST_ADMIN_TOKEN` in `.env`, then run `docker compose up -d`.

**Delete a person's details** (if someone asks): on `/user`, open the person and choose **Delete this person**.

**Shut it all down:**

1. On the server, run `docker compose down -v`. This deletes all data.
2. Terminate the instance.
3. Release the Elastic IP. It keeps costing money while it's unattached.
4. Delete the DNS record.

## Privacy

PhotoNest keeps each person's name, email and the first photo of each video until you delete them. The export dialog tells users this. If you have users in the EU or UK, or a public audience, add a short privacy policy page saying:

- what is kept
- why it is kept
- how to ask for deletion
