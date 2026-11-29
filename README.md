# StreamExtractor - Local Video Downloader

**StreamExtractor** is a modern, fast, and local web application that allows you to paste a video URL from supported social media platforms (YouTube, Twitter/X, TikTok, Instagram, etc.) and download the processed video directly to your local system.

It features a premium React UI with glassmorphism design and a powerful Python backend using FastAPI, `yt-dlp`, and `FFmpeg`.

> ⭐ **If you find this project useful, please consider giving it a star on GitHub!** It helps others discover the project and motivates continued development. [Star this repo →](https://github.com/sidharthhhh/stremextractor)

---

## 🌟 Features
- **Wide Platform Support**: Powered by `yt-dlp` to support hundreds of websites.
- **Optional Processing**: Trim by start/end time, convert to a 9:16 Shorts/Reels layout, or export as MP4, H.264 MP4, WebM, MP3 or WAV using `FFmpeg`.
- **Efficient Pipeline**: Audio-only exports skip the video download, MP4-native streams are preferred for cheap remuxing, and plain MP4 trims use stream copy (no re-encode).
- **Live Progress Tracking**: A single progress bar across download and FFmpeg processing, with clear error messages when something fails.
- **Local Privacy**: Files are deleted right after you download them; uncollected files and stale jobs are swept automatically.
- **Production Ready**: Bounded job queue, SSRF protection, input validation, health checks, structured logging, tests, CI and a single-container Docker image.

---

## 🚀 Getting Started

### Option A: Docker (recommended for deployment)

```bash
docker compose up --build
```

Open `http://localhost:8000`. The image bundles FFmpeg, builds the frontend and serves it
from the backend, so there is only one origin and no CORS setup.

### Option B: Local development

#### Prerequisites
1. **Node.js** (v18 or higher) for the React frontend.
2. **Python** (3.10 or higher) for the FastAPI backend.
3. **FFmpeg** installed and on your `PATH`.
   - *Windows*: `choco install ffmpeg` or download from [gyan.dev](https://www.gyan.dev/ffmpeg/builds/).
   - *Mac*: `brew install ffmpeg`
   - *Linux*: `sudo apt install ffmpeg`

#### 1. Start the backend

From the repository root:

```bash
python -m venv backend/venv
source backend/venv/bin/activate      # Windows: backend\venv\Scripts\activate

pip install -r backend/requirements.txt
cp backend/.env.example backend/.env  # optional, defaults work for local dev

python -m uvicorn backend.main:app --reload --port 8000
```

#### 2. Start the frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. The Vite dev server proxies `/api` to the backend on
port 8000, so no frontend `.env` is required.

#### Running the tests

```bash
pip install -r backend/requirements-dev.txt
python -m pytest backend/tests -q      # FFmpeg integration tests run when ffmpeg is installed

cd frontend && npm run lint && npm run build
```

---

## ⚙️ Configuration (Environment Variables)

Copy the `.env.example` files and override values per environment. **Never commit real
`.env` files**; they are gitignored.

### Backend (`backend/.env` or real environment variables)

| Variable | Default | Description |
| --- | --- | --- |
| `HOST` / `PORT` | `0.0.0.0` / `8000` | Bind address and port. |
| `RELOAD` | `false` | Auto-reload on code changes (local dev only). |
| `DEBUG` | `false` | Exposes `/api/debug/tasks` and `/api/docs`. Keep `false` in production. |
| `LOG_LEVEL` | `INFO` | Python log level. |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Allowed origins for split deployments. Empty disables CORS. |
| `STATIC_DIR` | _unset_ | Serve the built frontend from this directory at `/`. |
| `TEMP_DIR` | `backend/temp` | Working directory for downloads. **Wiped on startup.** |
| `MAX_CONCURRENT_JOBS` | `2` | Downloads/encodes running in parallel. |
| `MAX_QUEUED_JOBS` | `20` | Pending + running jobs before the API returns `429`. |
| `MAX_FILESIZE_MB` | `2048` | Reject larger downloads (`0` = unlimited). |
| `FFMPEG_TIMEOUT_SECONDS` | `1800` | Hard limit for one FFmpeg run. |
| `ALLOW_PRIVATE_URLS` | `false` | Allow URLs resolving to private/loopback IPs (disables the SSRF guard). |
| `FILE_CLEANUP_DELAY` | `60` | Seconds to keep a file after it has been served (the retry link works during this window). |
| `TASK_TTL_SECONDS` | `3600` | Finished jobs and uncollected files are removed after this. |
| `CLEANUP_INTERVAL_SECONDS` | `60` | How often the cleanup sweeper runs. |

### Frontend (`frontend/.env`, build time)

| Variable | Default | Description |
| --- | --- | --- |
| `VITE_API_BASE_URL` | `/api` | API base URL. Only set it when the frontend and backend live on different origins. |
| `VITE_DEV_API_PROXY` | `http://127.0.0.1:8000` | Dev server only: where `/api` is proxied. |

### API

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/api/download` | Start a job: `{ url, startTime?, endTime?, isVertical?, format? }`. Returns `202 { task_id }`. |
| `GET` | `/api/status/{task_id}` | `{ status, progress, title, error }`. |
| `GET` | `/api/file/{task_id}` | Download the result once `status == "completed"` (single use). |
| `GET` | `/api/health` | Liveness check plus FFmpeg availability. |

Times accept seconds (`90`, `1.5`), `MM:SS` or `HH:MM:SS(.ms)`. Formats: `mp4`, `mp4_h264`, `webm`, `mp3`, `wav`.

### Production notes

- Run a **single worker process**. Job state lives in memory, so status polling must hit the
  same process. Scale with `MAX_CONCURRENT_JOBS` rather than `--workers`.
- Put the service behind a reverse proxy with TLS. The Docker image already trusts
  `X-Forwarded-*` headers.
- Keep `DEBUG=false` and `ALLOW_PRIVATE_URLS=false` on anything reachable from the internet.
- Keep `yt-dlp` up to date (`pip install -U yt-dlp`, or rebuild the image), because sites change often.

---

## 💻 Usage

1. Open the app (`http://localhost:5173` in dev, `http://localhost:8000` with Docker).
2. Paste the URL of the video you want to download.
3. Optional: click **Show advanced options** to set start/end times, a 9:16 vertical layout or an output format.
4. Click **Extract & Download**.
5. Watch the progress bar. The file downloads automatically when it is ready, and there is a fallback link if your browser blocks it.
