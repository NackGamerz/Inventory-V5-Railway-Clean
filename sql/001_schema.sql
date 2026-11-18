CREATE TABLE IF NOT EXISTS users (
 id BIGSERIAL PRIMARY KEY, username TEXT NOT NULL UNIQUE,
 password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('Developer','Admin','Manajemen')),
 active BOOLEAN NOT NULL DEFAULT TRUE, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expires_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS categories (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS suppliers (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE, phone TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS teams (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS items (
 id BIGSERIAL PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
 category_id BIGINT REFERENCES categories(id), base_unit TEXT NOT NULL DEFAULT 'Pcs',
 display_unit TEXT NOT NULL DEFAULT 'Pcs', pack_name TEXT,
 pack_qty INTEGER, box_name TEXT, box_packs INTEGER,
 stock_base BIGINT NOT NULL DEFAULT 0 CHECK(stock_base>=0),
 active BOOLEAN NOT NULL DEFAULT TRUE, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 CHECK(pack_qty IS NULL OR pack_qty>0), CHECK(box_packs IS NULL OR box_packs>0)
);
CREATE TABLE IF NOT EXISTS movements (
 id BIGSERIAL PRIMARY KEY, request_key TEXT NOT NULL UNIQUE,
 item_id BIGINT NOT NULL REFERENCES items(id), direction TEXT NOT NULL CHECK(direction IN ('in','out')),
 qty_input BIGINT NOT NULL CHECK(qty_input>0), unit TEXT NOT NULL,
 qty_base BIGINT NOT NULL CHECK(qty_base>0), note TEXT NOT NULL DEFAULT '',
 supplier_id BIGINT REFERENCES suppliers(id), team_id BIGINT REFERENCES teams(id),
 wishlist_id BIGINT,
 created_by BIGINT REFERENCES users(id), created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 cancelled_at TIMESTAMPTZ, cancelled_by BIGINT REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS ix_movements_item_active ON movements(item_id,created_at DESC) WHERE cancelled_at IS NULL;
CREATE TABLE IF NOT EXISTS wishlists (
 id BIGSERIAL PRIMARY KEY, week_start DATE NOT NULL, name TEXT NOT NULL,
 item_id BIGINT REFERENCES items(id), qty_planned BIGINT NOT NULL CHECK(qty_planned>0),
 unit TEXT NOT NULL, archived BOOLEAN NOT NULL DEFAULT FALSE,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), created_by BIGINT REFERENCES users(id)
);
ALTER TABLE movements ADD CONSTRAINT movements_wishlist_fk FOREIGN KEY (wishlist_id) REFERENCES wishlists(id);
CREATE INDEX IF NOT EXISTS ix_wishlist_week ON wishlists(week_start,archived);
CREATE TABLE IF NOT EXISTS audit_logs (
 id BIGSERIAL PRIMARY KEY, actor_id BIGINT REFERENCES users(id), action TEXT NOT NULL,
 details JSONB NOT NULL DEFAULT '{}'::jsonb, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_audit_recent ON audit_logs(created_at DESC);
