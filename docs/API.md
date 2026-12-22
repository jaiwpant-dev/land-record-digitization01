# Land Record API

Base URL (local): `http://127.0.0.1:8000` · Interactive docs: `/docs` ·
OpenAPI: `/openapi.json`

## Auth

When `LAND_RECORD_API_KEYS` is configured, send `X-API-Key: <key>`.
Roles: `viewer` (read) < `officer` (upload/review) < `admin` (delete).
Without configured keys the API runs in open demo mode unless
`LAND_RECORD_REQUIRE_AUTH=1`, which fails closed (503) until keys are set.
Per-IP rate limits apply (300/min general, 30/min uploads; 429 with
`Retry-After`). `LAND_RECORD_DISABLE_DOCS=1` hides `/docs` and OpenAPI.

## Endpoints

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/health` | — | Liveness |
| POST | `/api/v1/records/process` | officer | Upload document (`document`, `language=eng\|hin\|ben\|auto`), OCR + persist |
| POST | `/api/v1/records` | officer | Create record directly |
| GET | `/api/v1/records?limit=&offset=` | viewer | List records |
| GET | `/api/v1/records/{id}` | viewer | One record (fields, confidence, raw OCR, document URL) |
| PATCH | `/api/v1/records/{id}` | officer | Partial update |
| DELETE | `/api/v1/records/{id}` | admin | Delete |
| POST | `/api/v1/records/{id}/review` | officer | `{action: approve\|reject, corrections: {...}, note}` |
| GET | `/api/v1/records/{id}/audit` | viewer | Audit trail |
| GET | `/api/v1/stats` | viewer | Counts by status/language/district, confidence buckets |
| GET | `/api/v1/export?format=csv\|json` | viewer | Bulk export for LRMS/DILRMP-style integration |
| GET | `/api/v1/documents/{filename}` | viewer | Retained original document |

## Processing responses

`201` verified · `422` needs review (validation/confidence/missing
fields/duplicate — see `pipeline.review_reasons`) · `400` bad upload or
language · `413` over 20 MiB · `502` OCR engine failure. Every attempt is
persisted with its original document, including failures.

## Example

```bash
curl -H "X-API-Key: $OFFICER_KEY" \
  -F "document=@record.pdf" -F "language=auto" \
  http://127.0.0.1:8000/api/v1/records/process
```
