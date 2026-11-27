-- Inventory V5.1: additive data-only migration. Execute ONCE on a restored TEST DB first.
-- Production: take fresh pg_dump, verify restore, then apply under maintenance window.
BEGIN;
SELECT pg_advisory_xact_lock(90261120);
CREATE TABLE IF NOT EXISTS team_members (
 id BIGSERIAL PRIMARY KEY,
 team_id BIGINT NOT NULL REFERENCES teams(id) ON DELETE RESTRICT,
 name TEXT NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 150),
 active BOOLEAN NOT NULL DEFAULT TRUE,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 UNIQUE(team_id,name), UNIQUE(id,team_id)
);
ALTER TABLE movements ADD COLUMN IF NOT EXISTS responsible_member_id BIGINT REFERENCES team_members(id) ON DELETE RESTRICT;
ALTER TABLE movements ADD COLUMN IF NOT EXISTS receiver_member_id BIGINT REFERENCES team_members(id) ON DELETE RESTRICT;
ALTER TABLE movements ADD COLUMN IF NOT EXISTS responsible_name TEXT NOT NULL DEFAULT '';
ALTER TABLE movements ADD COLUMN IF NOT EXISTS receiver_name TEXT NOT NULL DEFAULT '';
ALTER TABLE items ADD COLUMN IF NOT EXISTS min_stock_base BIGINT NOT NULL DEFAULT 0 CHECK (min_stock_base >= 0);
ALTER TABLE items ADD COLUMN IF NOT EXISTS approval_threshold_base BIGINT CHECK (approval_threshold_base > 0);
CREATE TABLE IF NOT EXISTS outgoing_requests (
 id BIGSERIAL PRIMARY KEY,
 request_key TEXT NOT NULL UNIQUE,
 item_id BIGINT NOT NULL REFERENCES items(id),
 qty_input BIGINT NOT NULL CHECK(qty_input>0),
 unit TEXT NOT NULL,
 note TEXT NOT NULL DEFAULT '',
 team_id BIGINT REFERENCES teams(id),
 responsible_member_id BIGINT REFERENCES team_members(id),
 receiver_member_id BIGINT REFERENCES team_members(id),
 responsible_name TEXT NOT NULL DEFAULT '',
 receiver_name TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
 requested_by BIGINT REFERENCES users(id), requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 decided_by BIGINT REFERENCES users(id), decided_at TIMESTAMPTZ,
 decision_note TEXT NOT NULL DEFAULT '',
 movement_id BIGINT UNIQUE REFERENCES movements(id)
);
CREATE INDEX IF NOT EXISTS ix_outgoing_requests_status ON outgoing_requests(status,requested_at DESC);
CREATE TABLE IF NOT EXISTS stocktakes (
 id BIGSERIAL PRIMARY KEY,
 name TEXT NOT NULL CHECK(length(btrim(name))>0),
 status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','posted','cancelled')),
 created_by BIGINT REFERENCES users(id), created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 posted_by BIGINT REFERENCES users(id), posted_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS stocktake_lines (
 id BIGSERIAL PRIMARY KEY,
 stocktake_id BIGINT NOT NULL REFERENCES stocktakes(id) ON DELETE RESTRICT,
 item_id BIGINT NOT NULL REFERENCES items(id),
 counted_base BIGINT NOT NULL CHECK(counted_base>=0),
 snapshot_base BIGINT NOT NULL CHECK(snapshot_base>=0),
 applied_delta BIGINT,
 UNIQUE(stocktake_id,item_id)
);
CREATE INDEX IF NOT EXISTS ix_stocktake_lines_item ON stocktake_lines(item_id);
COMMIT;
