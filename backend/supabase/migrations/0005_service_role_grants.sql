-- Tables created in the SQL editor do not automatically grant privileges
-- to the service_role used by the backend (found live: PostgREST 403
-- "permission denied for table land_records"). Grant exactly the DML the
-- API needs; RLS stays enabled with no policies, so anon/publishable keys
-- still cannot access the data.
grant usage on schema public to service_role;
grant select, insert, update, delete
  on public.land_records, public.documents, public.audit_log
  to service_role;
