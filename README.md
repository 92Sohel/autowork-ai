# AutoWork AI — Autonomous Remote Work & Freelancing Agent

AutoWork AI is a modular, production-oriented, cloud-ready autonomous remote employment and freelancing assistant powered by **Ollama** (no mandatory OpenAI API), **FastAPI**, **SQLAlchemy** (SQLite dev / PostgreSQL prod), **Celery/Redis** (optional cloud worker), and **Playwright**.

> **Remote-Only Mandate:** AutoWork AI enforces deterministic hard rejection of hybrid, on-site, relocation-required, and non-India-eligible listings. Geographic eligibility prioritizes **India**, **Worldwide**, and **APAC** remote opportunities.

---

## Core Architecture

- **`backend/`** — Python 3.12 + FastAPI + SQLAlchemy 2.0 + Pydantic v2 + APScheduler + Celery + Playwright
  - `app/services/resume_parser.py` — Multi-format parser (PDF, DOCX, DOC, TXT) with grounded Ollama enrichment
  - `app/services/resume_intelligence.py` — Career tracks, cross-resume conflict detector, compatibility matrix, searchable skills DB
  - `app/services/ollama_service.py` — Configurable Ollama client with health monitoring & Pydantic-validated JSON outputs
  - `app/services/eligibility.py` — Strict deterministic remote-only & India eligibility engine
  - `app/services/matching_engine.py` — Configurable weighted scoring across **every uploaded resume** per job
  - `app/services/discovery/` — Modular platform adapters (`remotive`, `remoteok`, `jobicy`, `himalayas`, `workingnomads`, `weworkremotely`, `jobspresso`) + honest catalog of 50+ platforms
  - `app/services/document_generator.py` — Resume-isolated cover letters, freelance proposals & verified Q&A
  - `app/services/browser_automation.py` — Playwright form-filler with CAPTCHA/legal/paid-credit safety halts & verified submissions
  - `app/services/scheduler.py` & `app/celery_app.py` — Persistent task queue, crash recovery, exponential backoff retries
  - `app/static/` — Instantly runnable zero-build 14-page SaaS Dashboard served by FastAPI
- **`frontend/`** — Decoupled React + TypeScript (Vite) starter + Nginx Docker proxy
- **`docker-compose.yml`** — Always-on cloud deployment stack (PostgreSQL, Redis, FastAPI, Celery Worker, Celery Beat, optional Ollama container, Nginx)

---

## Quick Start (Local Development)

1. Copy `.env.example` to `.env` and change `SECRET_KEY`, `DEFAULT_ADMIN_EMAIL`, and `DEFAULT_ADMIN_PASSWORD`.
2. Ensure Python 3.12 venv is installed in `backend\.venv`:
   ```powershell
   uv venv backend\.venv --python 3.12
   uv pip install --python backend\.venv\Scripts\python.exe -r backend\requirements.txt
   backend\.venv\Scripts\playwright.exe install chromium
   ```
3. Start the backend server:
   ```powershell
   cd backend
   .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
4. Open **http://127.0.0.1:8000** and sign in with the credentials from `.env` (`admin@autowork.local` / `ChangeMe123!`).

---

## Ollama Setup (Local & Cloud)

AutoWork AI **never hardcodes a model name**.

### Local Development
```powershell
ollama serve
ollama list               # e.g. llama3.2:latest, qwen2.5, gemma2, deepseek-r1
```
Open **Ollama Configuration** in the dashboard, verify URL `http://localhost:11434`, choose an installed model, and click **Run Live Generation Test**.

### Always-On Cloud Production (Laptop Off)
Run Ollama on your cloud VPS/GPU instance (or use the `--profile with-ollama` container in `docker-compose.yml`), restrict access via firewall/private network/reverse-proxy auth, and set:
```env
OLLAMA_BASE_URL=http://ollama:11434
OLLAMA_MODEL=llama3.2:latest
```
If cloud Ollama temporarily disconnects, non-AI operations (resume extraction, eligibility checks, matching, tracking, scheduling) continue safely and AI tasks retry/fallback transparently — AutoWork AI never pretends Ollama is connected.

---

## Cloud Deployment (Docker Compose — Runs 24/7 Without Your Laptop)

```bash
cp .env.example .env
# Edit .env with strong SECRET_KEY, POSTGRES_PASSWORD, DEFAULT_ADMIN_PASSWORD, OLLAMA_BASE_URL
docker compose up -d --build
# To also host Ollama in Docker:
docker compose --profile with-ollama up -d --build
```

Services launched:
- `postgres` — Persistent PostgreSQL 16 database
- `redis` — Broker & result backend
- `backend` — FastAPI API & dashboard (port 8000)
- `celery_worker` — Background discovery, matching & Playwright workers
- `celery_beat` — Scheduled periodic runs (2h / 4h / 8h / 24h)
- `frontend` — Nginx reverse proxy (port 80; place TLS/HTTPS via Caddy, Traefik, or Cloudflare in front!)

---

## Backup & Recovery

- **Export metadata:** `GET /api/system/export` (or Dashboard → Cloud Server Status → Export Data)
- **PostgreSQL backup:** `docker exec <postgres_container> pg_dump -U autowork autowork > backup.sql`
- **Resumes backup:** Archive the `app_data` Docker volume (`/app/data/uploads`).
- **Task recovery:** On server restart, unfinished `running` tasks in `AutomationTask` are automatically re-queued safely without duplicating submitted applications.
- **GDPR / Personal data wipe:** `DELETE /api/system/personal-data?confirm=DELETE_MY_DATA`

---

## Troubleshooting

- **Ollama shows Disconnected:** Confirm `ollama serve` is running and reachable from the backend host/container. In Docker on Linux/Windows, use `http://host.docker.internal:11434` instead of `localhost`.
- **Playwright executable missing:** Run `backend\.venv\Scripts\playwright.exe install chromium` locally (already baked into `backend/Dockerfile`).
- **Legacy binary `.doc` warning:** Convert older Word 97-2003 `.doc` files to `.docx` or `.pdf` for highest extraction fidelity.
- **Manual-only platforms (LinkedIn, Upwork, Fiverr, Outlier, etc.):** These platforms restrict automated scraping/submission or require paid credits/CAPTCHA/ID verification. Use the **+ Manual Import** modal to score & draft tailored applications safely.
