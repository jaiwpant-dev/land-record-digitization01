# Intelligent Land Record Digitization & Validation System

SIH26018 — OCR-based digitization of scanned land records (English / Hindi /
Bengali), with structured field extraction, validation, and confidence
scoring. This README describes what the code actually does today; the
[rebuild plan](https://github.com/jaiwpant-dev/land-record-digitization01)
phases describe where it is going.

## Architecture

One backend, one frontend.

```
frontend/   Static pages (single UI layer: js/portal.js)
backend/
  api/      FastAPI app — the only backend
    routes/       /health, /api/v1/records/*
    services/     record CRUD + document processing bridge
    repositories/ Supabase/PostgREST adapter
    schemas/      request/response models
  app/
    services/     OCR pipeline layers (see below)
    tessdata/     bundled Hindi/Bengali Tesseract data
  benchmarks/     ground-truth OCR benchmarks + reports
  tests/          unittest suite
  supabase/       SQL migrations
```

### OCR pipeline

```
document ingestion → CV preprocessing → Tesseract OCR (text + word confidence)
→ field extraction → normalization → validation → field confidence
```

- Ingestion accepts JPG/JPEG/PNG/PDF up to 20 MiB (PDF max 20 pages,
  images max 50 megapixels) and verifies the file signature matches the
  extension. PDFs are rendered page by page; the best-scoring page becomes
  the record and all pages' raw text is retained.
- Extraction is partial-friendly: nine core fields (Owner Name, Father
  Name, District, Tehsil, Village, Khata No, Khasra No, Area, Land Type)
  plus optional Survey/Mutation/Registration numbers, with English, Hindi,
  and Bengali label aliases. Missing fields route the record to review
  with the extracted fields intact instead of failing the document.
- Regional area units (bigha, katha, guntha, kanal, marla, cent, decimal)
  are accepted; standard units also get an approximate hectare equivalent
  (bigha/katha vary by state, so no conversion is invented for them).
  Plain khata numbers and Devanagari/Bengali digits are normalized.
- Language can be `eng`, `hin`, `ben`, or `auto` (tries each, keeps the
  best extraction). OCR runs in a single Tesseract pass.
- Original values and raw OCR text are preserved; nothing is silently
  repaired. Invalid data comes back as a structured `needs_review` /
  `failed` result with the stage that failed.
- Field confidence is explainable: character-weighted Tesseract word
  confidence × token coverage × validation multiplier, bounded 0–100.

## Run it

### Docker (recommended)

```bash
docker compose up --build
# backend:  http://localhost:8000/health
# frontend: http://localhost:5500
```

The backend image installs the Tesseract engine plus Hindi/Bengali language
packs — `pytesseract` alone is only a wrapper and OCR fails without the
binary.

### Local Python

```bash
# 1. Install Tesseract with Hindi/Bengali packs (OS package manager), e.g.
#    sudo apt install tesseract-ocr tesseract-ocr-hin tesseract-ocr-ben
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn api.main:app --reload --port 8000
```

Frontend is static: serve `frontend/` with any static server, e.g.
`python -m http.server 5500 --directory frontend`.

## API

| Endpoint | What it does |
|---|---|
| `GET /health` | Liveness check |
| `POST /api/v1/records/process` | Upload a document (`document` file + optional `language`: `eng`/`hin`/`ben`/`auto`), run OCR, persist the record. Returns `{pipeline, record, persistence_error}` |
| `POST /api/v1/records` | Create a record directly |
| `GET /api/v1/records` | List records (`limit`, `offset`) |
| `GET /api/v1/records/{id}` | Get one record |
| `PATCH /api/v1/records/{id}` | Update record fields |
| `DELETE /api/v1/records/{id}` | Delete a record |
| `GET /api/v1/stats` | Real counts by status/language + average confidence |
| `GET /api/v1/documents/{filename}` | Retained original document (for review) |
| `POST /api/v1/records/{id}/review` | Officer review: field corrections + approve/reject |
| `GET /api/v1/records/{id}/audit` | Audit trail for one record |
| `GET /api/v1/export?format=csv\|json` | Bulk export for downstream integration |

Status codes for processing: `201` processed + saved, `200` processed but
not saved (database unavailable — the OCR result is still returned),
`422` needs review (validation failed or confidence below 60/unavailable —
low-confidence records are never marked valid), `400` bad upload/language,
`413` too large, `502` OCR engine failure. Every attempt, including
failures, is persisted with its original document for review.

## Persistence

Out of the box the backend uses a local SQLite database
(`backend/data/land_records.db`) and stores original documents under
`backend/data/documents/`, so the full upload → OCR → save → review flow
works with zero configuration. Override locations with
`LAND_RECORD_DB_PATH` and `LAND_RECORD_DOCUMENT_DIR`.

For production, apply both migrations in `backend/supabase/migrations/`
(`0001` then `0002_schema_v2.sql`) to your Supabase project, then set:

```bash
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=<server-only key, never commit>
LAND_RECORD_API_CORS_ORIGINS=http://localhost:5500
```

When Supabase variables are set they take over from SQLite. The code writes
exactly the schema-v2 columns (`RECORD_COLUMNS` in
`api/repositories/land_records.py`); a contract test keeps that list in sync
with the migrations so fields can never be silently dropped again.

## Duplicate detection, review, audit, RBAC

- Uploading a parcel whose district/tehsil/village/khata/khasra match an
  existing record flags it `duplicate_suspected`, links `duplicate_of`,
  and routes it to review instead of double-counting.
- Officers correct fields and approve/reject from the record detail page;
  corrections (old → new), reviewer, and timestamp are stored, and every
  action lands in the audit trail (`processed`, `approved`, `rejected`,
  `deleted`).
- Access control is API-key based: set
  `LAND_RECORD_API_KEYS=key:role:actor,...` with roles `viewer` (read),
  `officer` (upload/review), `admin` (delete), and send `X-API-Key`.
  Without keys the API runs in open demo mode (with a loud startup
  warning) — set keys before any real deployment, plus
  `LAND_RECORD_REQUIRE_AUTH=1` so a deploy that forgets its keys fails
  closed instead of open. Supabase Auth integration is future work.
- Hardening: per-IP rate limits (300/min general, 30/min uploads;
  `LAND_RECORD_RATE_LIMIT_PER_MINUTE` /
  `LAND_RECORD_UPLOAD_RATE_LIMIT_PER_MINUTE`, 0 disables), security
  headers (`nosniff`, `X-Frame-Options: DENY`, API `Cache-Control:
  no-store`), `LAND_RECORD_DISABLE_DOCS=1` hides `/docs` + OpenAPI, and
  the Docker image runs as a non-root user.

## Frontend status (honest)

The frontend is connected to the real API (`frontend/js/config.js` sets
`API_BASE`): upload, records, record detail with the original document,
review queue, dashboard and analytics all show live backend data, with
honest empty/error states. The record detail page is the review workspace
(editable fields including GIS coordinates, approve/reject, audit trail);
the map page plots records that have coordinates on OpenStreetMap, and
analytics shows district/confidence breakdowns from real stats.

## Deployment

```bash
# 1. Configure .env (Supabase and/or RBAC keys, CORS origins)
# 2. Build and run
docker compose up --build -d
# backend :8000 (healthcheck on /health), frontend :5500
# SQLite DB + retained documents persist in the land-record-data volume
```

Full API reference: [docs/API.md](docs/API.md). Before a real deployment:
set `LAND_RECORD_API_KEYS` with `LAND_RECORD_REQUIRE_AUTH=1` and
`LAND_RECORD_DISABLE_DOCS=1`, restrict `LAND_RECORD_API_CORS_ORIGINS`,
terminate HTTPS at your platform/reverse proxy, and apply all four
Supabase migrations if using Supabase. Note: the backend container now
runs as non-root (uid 10001); an existing `land-record-data` volume
created by the old root image may need `chown -R 10001:10001` on its
contents.

## Tests & benchmarks

```bash
cd backend
python -m unittest discover -s tests
```

Benchmarks live in `backend/benchmarks/` with reports in `backend/reports/`.
Headline numbers: 100% field extraction on 4 synthetic documents; ~48.6%
character error rate on real noisy forms (FUNSD); Hindi word benchmark is
weak. Synthetic results are a baseline, not a production accuracy claim.
