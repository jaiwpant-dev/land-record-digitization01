-- Schema v3: duplicate detection + human review workflow.
-- Apply after 0002_schema_v2.sql.

alter table public.land_records add column if not exists duplicate_of uuid references public.land_records(id);
alter table public.land_records add column if not exists reviewed_by text;
alter table public.land_records add column if not exists reviewed_at timestamptz;
alter table public.land_records add column if not exists corrections jsonb;

create index if not exists land_records_duplicate_idx
    on public.land_records (duplicate_of);
