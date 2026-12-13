# PhotoNest

Needs Python 3.10+, Node 18+, and ffmpeg on PATH.

Backend:

    cd backend
    pip install -r requirements.txt
    uvicorn main:app --reload --port 8000

Frontend (second terminal):

    cd frontend
    npm install
    npm run dev

Open http://localhost:5173

Flow: React uploads photos, spot positions, durations and timed text -> FastAPI queues a job -> OpenCV draws frames
-> ffmpeg makes the MP4 -> React polls progress and plays it.

Before going public: add login, a real job queue (Celery/RQ + Redis), object storage,
rate limits, a request size limit, and automatic deletion of uploaded photos.
