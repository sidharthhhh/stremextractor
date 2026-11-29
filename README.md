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
- **Kubernetes + GitOps**: Helm chart, Argo CD app-of-apps for k3s, and a Helm-based monitoring stack (Prometheus, Grafana, Alertmanager, Loki) with a ready-made dashboard and alerts.

---

## 🚀 Getting Started

### Option A: Docker (recommended for deployment)

```bash
docker compose up --build
```

Open `http://localhost:8000`. The image bundles FFmpeg, builds the frontend and serves it
from the backend, so there is only one origin and no CORS setup.

### Option B: Kubernetes (k3s + Argo CD + monitoring)

```bash
./deploy/scripts/setup-linux.sh                                              # Linux server/VM
powershell -ExecutionPolicy Bypass -File deploy\scripts\setup-windows.ps1   # Windows (k3s in Docker)
```

See [Deploy to k3s with Argo CD](#%EF%B8%8F-deploy-to-k3s-with-argo-cd) below.

### Option C: Local development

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
| `METRICS_PORT` | `0` | Serve Prometheus metrics on this separate port (`0` = off; the Helm chart uses `9100`). |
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

## ☸️ Deploy to k3s with Argo CD

Everything in the cluster is declared in Git and deployed by [Argo CD](https://argo-cd.readthedocs.io/).
The setup scripts only bootstrap Argo CD and a few secrets; Argo CD installs the rest.

```
deploy/
├── helm/streamextractor/            # Helm chart for the app (Deployment, Service, Ingress,
│                                    #   ServiceMonitor, PrometheusRule, Grafana dashboard)
├── argocd/
│   ├── argocd-values.yaml           # Argo CD itself (served at /argocd)
│   ├── root-app.yaml                # the single "app of apps" you apply once
│   └── apps/                        # Helm chart that renders all child Applications
├── monitoring/                      # values for the upstream monitoring Helm charts
│   ├── kube-prometheus-stack-values.yaml
│   ├── loki-values.yaml
│   └── alloy-values.yaml
└── scripts/
    ├── setup-linux.sh               # installs k3s + Helm, bootstraps Argo CD
    └── setup-windows.ps1            # k3s in Docker via k3d, bootstraps Argo CD
```

| Argo CD Application | Deploys | Namespace |
| --- | --- | --- |
| `root` | `deploy/argocd/apps`: creates all the Applications below | `argocd` |
| `argocd` | Argo CD itself (`argo/argo-cd` chart + `deploy/argocd/argocd-values.yaml`) | `argocd` |
| `kube-prometheus-stack` | Prometheus, Alertmanager, Grafana, node-exporter, kube-state-metrics | `monitoring` |
| `loki` | Log storage (single binary, filesystem) | `monitoring` |
| `alloy` | Ships every pod's logs to Loki | `monitoring` |
| `streamextractor` | The app (`deploy/helm/streamextractor`) | `streamextractor` |

Everything is served path-based through the k3s Traefik ingress, so no DNS is needed:

| URL | What |
| --- | --- |
| `http://<node-ip>/` | StreamExtractor |
| `http://<node-ip>/argocd` | Argo CD UI (user `admin`) |
| `http://<node-ip>/grafana` | Grafana (user `admin`) |

On Windows (k3d) use `http://localhost:8080` instead of `http://<node-ip>`. Both scripts print the URLs
and the generated passwords when they finish.

### Prerequisites

- **Linux**: a VM or server with at least 2 CPUs and 4 GB RAM (8 GB recommended), `curl` and `sudo`.
  The script installs k3s and Helm.
- **Windows**: [Docker Desktop](https://www.docker.com/products/docker-desktop/) running.
  The script installs `k3d`, `kubectl` and `helm` with winget if they are missing.
- The container image must be pullable from `ghcr.io/sidharthhhh/stremextractor` (see
  [Container image](#container-image)), **or** pass `--local-image` / `-LocalImage` to build it on the
  machine instead.

### Quick start

```bash
# Linux (run from a clone of this repo)
./deploy/scripts/setup-linux.sh
```

```powershell
# Windows (PowerShell, from a clone of this repo)
powershell -ExecutionPolicy Bypass -File deploy\scripts\setup-windows.ps1
```

The first run takes 5-10 minutes while images are pulled. Check progress with
`kubectl -n argocd get applications`; every Application should become `Synced` / `Healthy`.

| Linux flag | Windows flag | Description |
| --- | --- | --- |
| `--skip-k3s` | `-UseExistingCluster` | Use the cluster in your current kubeconfig instead of creating one. |
| `--repo URL` | `-RepoUrl URL` | Git repo Argo CD syncs from (default: this clone's `origin`). Set this for forks. |
| `--revision REF` | `-Revision REF` | Branch or tag to deploy (default `main`). |
| `--git-token TOKEN` | `-GitToken TOKEN` | Read token if the repo is private. |
| `--host NAME` | `-AppHost NAME` | Serve the app on one hostname instead of any host. |
| `--local-image` | `-LocalImage` | Build the image locally and load it into the cluster (no registry needed). |
| `--no-logs` | `-NoLogs` | Skip Loki and Alloy (saves about 400 MB RAM). |
| `--timeout SEC` | `-TimeoutSeconds SEC` | How long to wait for everything to become healthy (default 900). |
| | `-ClusterName`, `-HttpPort` | k3d cluster name (default `streamextractor`) and host port (default `8080`). |

Both scripts are safe to re-run: they upgrade Argo CD and re-apply the root app.

### Manual bootstrap (any cluster)

```bash
helm repo add argo https://argoproj.github.io/argo-helm
helm upgrade --install argocd argo/argo-cd -n argocd --create-namespace \
  --version 10.20.0 -f deploy/argocd/argocd-values.yaml --wait
kubectl create namespace monitoring
kubectl -n monitoring create secret generic grafana-admin \
  --from-literal=admin-user=admin --from-literal=admin-password='<choose-one>'
kubectl apply -f deploy/argocd/root-app.yaml
```

### How a release reaches the cluster

1. You push to `main`. The **CI** workflow runs backend tests, frontend lint/build, Helm lint and a Docker build.
2. When CI passes, the **Release** workflow builds a multi-arch image (`amd64` + `arm64`), pushes it to
   `ghcr.io/<owner>/stremextractor:sha-<commit>` and `:latest`, and commits the new tag into
   `deploy/helm/streamextractor/values.yaml` (with `[skip ci]`).
3. Argo CD notices the change (it polls every 3 minutes) and rolls out the new version.

Roll back by reverting the tag-bump commit, or with **History and Rollback** in the Argo CD UI.
If `main` is branch-protected, allow `github-actions[bot]` to push to it.

### Container image

GHCR packages are **private** by default. After the first Release run, either:

- make the package public: GitHub → your profile → *Packages* → `stremextractor` → *Package settings* →
  *Change visibility*, or
- create a pull secret and reference it in the chart:
  ```bash
  kubectl -n streamextractor create secret docker-registry ghcr-pull \
    --docker-server=ghcr.io --docker-username=<github-user> --docker-password=<PAT with read:packages>
  ```
  then set `imagePullSecrets: [{ name: ghcr-pull }]` in `deploy/helm/streamextractor/values.yaml`.

### Customising

Change values in Git and let Argo CD apply them. Avoid `kubectl edit`: Argo CD's self-heal
reverts manual changes.

| Want to... | Edit |
| --- | --- |
| Use a real domain / TLS | `ingress.host` and `ingress.tls` in `deploy/helm/streamextractor/values.yaml` |
| Tune job limits, file size, cleanup | `config.*` in the same file |
| Change Prometheus retention or disk size | `deploy/monitoring/kube-prometheus-stack-values.yaml` |
| Change log retention | `loki.limits_config.retention_period` in `deploy/monitoring/loki-values.yaml` |
| Disable logs or the app, or bump chart versions | `deploy/argocd/apps/values.yaml` |

### Uninstall

```bash
kubectl -n argocd delete application root   # cascades to every child app
helm -n argocd uninstall argocd
# Linux:   /usr/local/bin/k3s-uninstall.sh
# Windows: k3d cluster delete streamextractor
```

---

## 📈 Monitoring

All monitoring components come from their official Helm charts (versions pinned in
`deploy/argocd/apps/values.yaml`) and are configured only through values files.

- **Metrics**: the app exposes Prometheus metrics on port `9100` (`METRICS_PORT`), which is never
  published through the ingress. A `ServiceMonitor` registers it with Prometheus.
- **Dashboard**: Grafana → *Dashboards* → **StreamExtractor** shows uptime, active jobs, success rate,
  jobs per minute, job duration p50/p95 by format, HTTP rate and latency per route, CPU and memory,
  plus live application logs from Loki. The standard Kubernetes dashboards are included too.
- **Logs**: Grafana → *Explore* → **Loki**, e.g. `{namespace="streamextractor"}`. Logs are kept for 7 days.
- **Prometheus UI**: `kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090`,
  then open `http://localhost:9090`.

| Metric | Type | Labels |
| --- | --- | --- |
| `streamextractor_jobs_total` | counter | `format`, `result` (`completed` / `failed`) |
| `streamextractor_job_duration_seconds` | histogram | `format` |
| `streamextractor_jobs_active` | gauge | |
| `streamextractor_jobs_rejected_total` | counter | `reason` (`queue_full` / `unsafe_url`) |
| `streamextractor_ffmpeg_available` | gauge | |
| `streamextractor_http_requests_total` | counter | `method`, `route`, `status` |
| `streamextractor_http_request_duration_seconds` | histogram | `method`, `route` |

### Alerts

The chart ships a `PrometheusRule` with these alerts (visible in Grafana → *Alerting*):

| Alert | Fires when |
| --- | --- |
| `StreamExtractorDown` | No healthy app target for 5 minutes |
| `StreamExtractorFFmpegMissing` | FFmpeg is not available in the container |
| `StreamExtractorHighFailureRate` | More than 50% of jobs fail for 10 minutes (usually an outdated yt-dlp) |
| `StreamExtractorQueueSaturated` | The job queue stays full for 10 minutes (requests get HTTP 429) |
| `StreamExtractorHigh5xxRate` | More than 5% of requests return 5xx for 10 minutes |

Alertmanager has no receivers configured, so alerts are visible but not sent anywhere. To get
notifications, add a receiver under `alertmanager.config` in
`deploy/monitoring/kube-prometheus-stack-values.yaml` (a Slack example is in the file). Keep webhook
URLs in a Kubernetes Secret, not in Git.

### Troubleshooting

| Symptom | Fix |
| --- | --- |
| App pod is `ImagePullBackOff` | The GHCR package is private or not published yet. See [Container image](#container-image), or re-run the script with `--local-image` / `-LocalImage`. |
| An Application stays `OutOfSync` / `Degraded` | Open it in the Argo CD UI to see the failing resource, or run `kubectl -n argocd describe application <name>`. |
| Windows: `kubectl` can't reach the cluster after a reboot | Run `k3d cluster start streamextractor`, then re-run the setup script (it also fixes the kubeconfig address). |
| Grafana dashboard shows no app data | Use the app once; the `namespace` variable is filled from live metrics. |
| Windows (k3d): `AlertmanagerClusterCrashlooping` fires although nothing restarts | Docker Desktop's WSL2 VM shifts its boot time, so every process's `process_start_time_seconds` appears to change. It's harmless on a local test cluster and doesn't happen on real Linux nodes. |

---

## 💻 Usage

1. Open the app (`http://localhost:5173` in dev, `http://localhost:8000` with Docker).
2. Paste the URL of the video you want to download.
3. Optional: click **Show advanced options** to set start/end times, a 9:16 vertical layout or an output format.
4. Click **Extract & Download**.
5. Watch the progress bar. The file downloads automatically when it is ready, and there is a fallback link if your browser blocks it.
