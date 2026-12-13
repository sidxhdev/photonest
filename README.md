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

See [DEPLOY.md](DEPLOY.md): the frontend on Vercel, the backend on one EC2 server with Docker and Caddy (`deploy/`). About $20 a month.

## Limits and data

Settings in `backend/config.py`:

- 2–15 photos, each at most 20 MB.
- 5 videos per email per day, and 20 per network per day.
- Photos are deleted once the video is made (or after 1 day if never rendered). Videos are deleted after 7 days.
- Name, email and each video's first photo are kept for the `/user` page until deleted there.
