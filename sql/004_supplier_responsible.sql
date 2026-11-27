-- V5.1 supplier-driven responsible party. Apply only to TEST before production.
-- Additive and idempotent; historical requests retain their original responsible_name.
BEGIN;
SELECT pg_advisory_xact_lock(90261121);
ALTER TABLE outgoing_requests
  ADD COLUMN IF NOT EXISTS supplier_id BIGINT REFERENCES suppliers(id) ON DELETE RESTRICT;
CREATE INDEX IF NOT EXISTS ix_outgoing_requests_supplier ON outgoing_requests(supplier_id);
COMMIT;
