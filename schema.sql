CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username TEXT,
    password_hash TEXT,
    role TEXT,
    name TEXT,
    mobile TEXT,
    address TEXT,
    active TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS products (
    id SERIAL PRIMARY KEY,
    product_id TEXT,
    product_name TEXT,
    sku TEXT,
    unit TEXT,
    active TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id SERIAL PRIMARY KEY,
    timestamp TEXT,
    username TEXT,
    action TEXT,
    entity TEXT,
    record_id TEXT,
    details TEXT
);

CREATE TABLE IF NOT EXISTS beats (
    id SERIAL PRIMARY KEY,
    beat_id TEXT,
    username TEXT,
    beat_name TEXT,
    beat_days TEXT,
    active TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS outlets (
    id SERIAL PRIMARY KEY,
    outlet_id TEXT,
    username TEXT,
    beat_id TEXT,
    outlet_name TEXT,
    owner_name TEXT,
    mobile TEXT,
    address TEXT,
    active TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS sales (
    id SERIAL PRIMARY KEY,
    sale_id TEXT,
    sale_date TEXT,
    username TEXT,
    cso_name TEXT,
    beat_id TEXT,
    beat_name TEXT,
    outlet_id TEXT,
    outlet_name TEXT,
    product_id TEXT,
    product_name TEXT,
    quantity TEXT,
    created_at TEXT,
    updated_at TEXT,
    updated_by TEXT,
    status TEXT,
    sale_type TEXT,
    nil_reason TEXT,
    beat_days TEXT,
    month TEXT
);

ALTER TABLE sales ADD COLUMN IF NOT EXISTS beat_days TEXT;

DO $$
BEGIN
    ALTER TABLE beats
        ADD CONSTRAINT beats_user_beat_unique
        UNIQUE (username, beat_id);
EXCEPTION
    WHEN duplicate_object THEN NULL;
    WHEN unique_violation THEN NULL;
END $$;

DO $$
BEGIN
    ALTER TABLE outlets
        ADD CONSTRAINT outlets_user_outlet_unique
        UNIQUE (username, outlet_id);
EXCEPTION
    WHEN duplicate_object THEN NULL;
    WHEN unique_violation THEN NULL;
END $$;

CREATE INDEX IF NOT EXISTS idx_sales_username_month
    ON sales (username, month);

CREATE INDEX IF NOT EXISTS idx_sales_sale_date
    ON sales (sale_date);