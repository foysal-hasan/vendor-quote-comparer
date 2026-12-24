"""Vendor quote comparer: comparisons and quotes, each visible only to its organization."""

from alembic import op

revision = "vendor_quote_comparer_01"
down_revision = "0001"

TABLES = ("vendor_quote_comparisons", "vendor_quote_quotes")


def upgrade() -> None:
    op.execute("""
    CREATE TABLE vendor_quote_comparisons (
        id uuid PRIMARY KEY DEFAULT uuidv7(),
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        name text NOT NULL,
        currency text NOT NULL,
        needs jsonb NOT NULL,
        settings jsonb NOT NULL,
        version int NOT NULL DEFAULT 1,
        settings_by text,
        created_by text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ON vendor_quote_comparisons (org_id, id DESC);
    CREATE TABLE vendor_quote_quotes (
        id uuid PRIMARY KEY DEFAULT uuidv7(),
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        comparison_id uuid NOT NULL REFERENCES vendor_quote_comparisons ON DELETE CASCADE,
        vendor text NOT NULL,
        body text NOT NULL,
        use_ai boolean NOT NULL,
        status text NOT NULL DEFAULT 'reading' CHECK (status IN ('reading', 'ready', 'failed')),
        run int NOT NULL DEFAULT 1,
        reading jsonb,
        error text,
        updated_by text NOT NULL,
        updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE UNIQUE INDEX ON vendor_quote_quotes (comparison_id, lower(vendor));
    CREATE INDEX ON vendor_quote_quotes (org_id, comparison_id, id);
    """)
    for table in TABLES:
        op.execute(f"""
        ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
        CREATE POLICY own_organization ON {table} TO app
            USING (org_id = nullif(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = nullif(current_setting('app.org_id', true), '')::uuid);
        """)


def downgrade() -> None:
    op.execute(f"DROP TABLE {', '.join(reversed(TABLES))}")
