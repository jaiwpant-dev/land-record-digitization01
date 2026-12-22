-- Schema v2: documents, full OCR evidence on records, and an audit log.
-- Apply after 0001_create_land_records.sql.
--
-- The application payload columns for land_records are defined once in
-- backend/api/repositories/land_records.py (RECORD_COLUMNS) and a contract
-- test keeps this migration and that list in sync.

create table if not exists public.documents (
    id uuid primary key default gen_random_uuid(),
    filename text not null,
    storage_path text,
    media_type text,
    size_bytes bigint,
    page_count integer,
    language varchar(10),
    uploaded_by text,
    created_at timestamptz not null default now()
);

alter table public.land_records add column if not exists document_id uuid references public.documents(id);
alter table public.land_records add column if not exists language varchar(10);
alter table public.land_records add column if not exists status varchar(50);
alter table public.land_records add column if not exists overall_confidence numeric(6, 2);
alter table public.land_records add column if not exists raw_ocr_text text;
alter table public.land_records add column if not exists extracted_data jsonb;
alter table public.land_records add column if not exists normalized_data jsonb;
alter table public.land_records add column if not exists record_date date;

create table if not exists public.audit_log (
    id uuid primary key default gen_random_uuid(),
    record_id uuid references public.land_records(id) on delete cascade,
    actor text,
    action varchar(50) not null,
    old_value jsonb,
    new_value jsonb,
    created_at timestamptz not null default now()
);

-- Duplicate detection support (Phase 3): same parcel identity.
create index if not exists land_records_parcel_idx
    on public.land_records (district, tehsil, village, khata_number, khasra_number);
create index if not exists land_records_status_idx
    on public.land_records (status);
create index if not exists audit_log_record_idx
    on public.audit_log (record_id, created_at desc);
