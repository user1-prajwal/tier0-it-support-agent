"""run_steps: the trace of what each run did, step by step

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-01

`trust_class` is not in the BRIEF's section 7 column list. Section 10 says every run_steps row
stores the provider and its trust class so it is auditable what left the machine, so the
column is added here.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE run_steps (
            id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_id         bigint NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
            seq            integer NOT NULL,
            step_type      text NOT NULL,
            input_summary  text,
            output_summary text,
            latency_ms     double precision,
            tokens_in      integer,
            tokens_out     integer,
            provider       text,
            model          text,
            trust_class    text,
            cached         boolean NOT NULL DEFAULT false,
            error          text,
            created_at     timestamptz NOT NULL DEFAULT now(),
            UNIQUE (run_id, seq)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE run_steps")