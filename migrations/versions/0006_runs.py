"""runs: one row per POST /chat request, unique per (user, Idempotency-Key)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01

`result` is not in the BRIEF's column list. It is added because the brief's own replay rule
says a replay returns "the original run (same run_id, current status and stored result)", and
there is nowhere else to keep the stored answer: run_steps summaries never hold full text.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE runs (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id         bigint NOT NULL REFERENCES users (id),
            kind            text NOT NULL DEFAULT 'chat',
            question        text NOT NULL,
            status          text NOT NULL DEFAULT 'RUNNING' CHECK (status IN (
                                'RUNNING', 'AWAITING_APPROVAL', 'SUCCEEDED', 'FAILED', 'ABSTAINED'
                            )),
            outcome         text,
            request_id      text,
            idempotency_key text NOT NULL
                                CHECK (char_length(idempotency_key) BETWEEN 8 AND 128),
            request_hash    text NOT NULL,
            result          jsonb,
            provider        text,
            model           text,
            total_tokens    integer,
            started_at      timestamptz NOT NULL DEFAULT now(),
            finished_at     timestamptz,
            UNIQUE (user_id, idempotency_key)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE runs")