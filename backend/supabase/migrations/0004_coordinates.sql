-- Schema v4: GIS coordinates for cadastral map display.
-- Apply after 0003_review_workflow.sql.

alter table public.land_records add column if not exists latitude numeric(10, 7);
alter table public.land_records add column if not exists longitude numeric(10, 7);
