"""tickets and audit_events

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-01

audit_events is append-only. The BRIEF says "the app role gets INSERT and SELECT only", but the
app currently connects as the table owner, and an owner can grant itself anything back. A
trigger that refuses UPDATE and DELETE holds for every role, so it is used here. A separate
low-privilege app role is Phase 5 (Docker hardening).

ticket_comments is not created yet: only update_ticket writes to it, and that arrives in Phase 4.
The ticket categories and statuses below are this project's own choice; the BRIEF lists none.
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE tickets (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            created_by      bigint NOT NULL REFERENCES users (id),
            summary         text NOT NULL CHECK (char_length(summary) BETWEEN 1 AND 200),
            description     text NOT NULL CHECK (char_length(description) BETWEEN 1 AND 4000),
            category        text NOT NULL CHECK (category IN (
                                'account_access', 'hardware', 'network', 'software', 'other'
                            )),
            status          text NOT NULL DEFAULT 'open' CHECK (status IN (
                                'open', 'in_progress', 'resolved', 'closed'
                            )),
            source_run_id   bigint REFERENCES runs (id),
            idempotency_key text NOT NULL
                                CHECK (char_length(idempotency_key) BETWEEN 8 AND 128),
            created_at      timestamptz NOT NULL DEFAULT now(),
            updated_at      timestamptz NOT NULL DEFAULT now(),
            UNIQUE (created_by, idempotency_key)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE audit_events (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ts          timestamptz NOT NULL DEFAULT now(),
            actor_id    bigint REFERENCES users (id),
            event_type  text NOT NULL,
            object_type text NOT NULL,
            object_id   text NOT NULL,
            detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
            request_id  text
        )
        """
    )
    op.execute(
        """
        CREATE FUNCTION audit_events_refuse_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_events_append_only
        BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION audit_events_refuse_change()
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE audit_events")
    op.execute("DROP FUNCTION audit_events_refuse_change()")
    op.execute("DROP TABLE tickets")