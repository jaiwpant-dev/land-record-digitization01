# Deployment: Vercel (frontend) + Render (backend) + Supabase (database)

Free-tier friendly setup. Accounts are yours; secrets go only into each
platform's environment settings, never into the repo or chat.

Order matters: Supabase first (backend needs its keys), Render second
(frontend needs its URL), Vercel last, then one CORS update.

## 1. Supabase (database)

1. Create a project at supabase.com (free tier is fine).
2. Open **SQL Editor** and run the four migrations in order, one file at a
   time, from `backend/supabase/migrations/`:
   `0001_create_land_records.sql`, `0002_schema_v2.sql`,
   `0003_review_workflow.sql`, `0004_coordinates.sql`.
3. From **Project Settings → API**, copy:
   - Project URL → `SUPABASE_URL`
   - `service_role` key → `SUPABASE_SERVICE_ROLE_KEY`
     (server-only secret; it bypasses row-level security, so it must only
     ever live in Render's env settings — never in frontend code.)

## 2. Render (backend API)

1. Render dashboard → **New → Blueprint** → connect this GitHub repo.
   `render.yaml` defines the Docker web service (`land-record-api`) with
   health check `/health`.
2. When prompted for the `sync: false` env vars, enter:
   - `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` (from step 1)
   - `LAND_RECORD_API_KEYS` — invent long random keys, format
     `key:role:actor,...`, e.g.
     `view-<random>:viewer,off-<random>:officer:asha,adm-<random>:admin`
   - `LAND_RECORD_API_CORS_ORIGINS` — leave a placeholder for now; you
     will set the real Vercel URL in step 4.
   `LAND_RECORD_REQUIRE_AUTH=1` and `LAND_RECORD_DISABLE_DOCS=1` are
   already set by the blueprint.
3. Deploy and note the service URL, e.g.
   `https://land-record-api.onrender.com`. Check `GET /health` returns
   `{"status":"ok"}` (free tier cold start can take ~a minute).

## 3. Vercel (frontend)

1. In `frontend/js/config.js`, replace the `http://127.0.0.1:8000`
   fallback with your Render URL, commit, and push. (Or, for a quick
   test without committing, set `localStorage.landRecordApiBase` in the
   browser console on the deployed site.)
2. Vercel → **Add New → Project** → import this repo. `vercel.json`
   already points the output at `frontend/` with security headers; no
   build command is needed.
3. Deploy and note the site URL, e.g. `https://your-app.vercel.app`.

## 4. Connect CORS

Back in Render → service → **Environment**, set
`LAND_RECORD_API_CORS_ORIGINS=https://your-app.vercel.app` and redeploy.
Without this the browser will block API calls from the frontend.

## 5. Verify

- Open the Vercel site, go to **Settings**, paste your officer API key.
- Upload `backend/sample_documents/sample_land_record.png` (English):
  expect status complete, confidence ~90.
- Upload it again: expect a duplicate flag routed to review.
- Approve it in the review workspace; check the audit trail.
- `GET https://<render-url>/api/v1/stats` without a key must return 401.

## Free-tier caveats (honest)

- Render free services sleep when idle; the first request after sleep is
  slow. Fine for demos, not for production traffic.
- Records persist in Supabase, but retained original documents are stored
  on the backend's local disk, which is ephemeral on Render free tier —
  originals can disappear on restart/redeploy while records remain.
  Durable document storage (Supabase Storage) is future work.
- Rate limits are in-memory per instance; fine for a single instance.

## Local alternative

`docker compose up --build` runs backend (8000) + frontend (5500) with a
persistent volume; set the same env vars in a local `.env` file.
