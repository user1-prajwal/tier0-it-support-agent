"""tool invocations, approvals, ticket comments and the simulated IT systems

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-04

The safety rules of BRIEF section 8 are enforced here as well as in code, so a bug in Python
cannot break them. The application still checks each rule first and gives a clear error.

  * Self-approval is impossible: a CHECK forbids decided_by = requested_by, and requested_by is
    tied to the run's real owner by a foreign key, so it cannot be faked.
  * An approval is bound to its invocation: a composite foreign key ties each approval to the
    invocation's run, tool and args_hash, so it cannot point at different arguments.
  * Terminal states are final: triggers refuse any change that leaves REJECTED, EXPIRED,
    SUCCEEDED, FAILED or UNCERTAIN, and refuse edits to the proposed tool and arguments.

The three sim_ tables are the SIMULATED corporate directory that tools act on. They have no
foreign key to users, groups, user_groups or document_acl, so nothing a tool does can change
what anyone may read in Tier0 (BRIEF section 7). The names and statuses in the CHECK lists match
app/policy/tools.py and app/policy/plans.py, and a test fails if they drift apart.

No colons directly in front of a word anywhere below: Alembic would read them as bind values.
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A foreign key target, so that approvals.requested_by must be the run's real owner.
    op.execute("ALTER TABLE runs ADD CONSTRAINT runs_id_user_id_key UNIQUE (id, user_id)")

    op.execute(
        """
        CREATE TABLE tool_invocations (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_id          bigint NOT NULL UNIQUE REFERENCES runs (id),
            tool            text NOT NULL CHECK (tool IN (
                                'check_service_status', 'get_account_status', 'create_ticket',
                                'update_ticket', 'unlock_account', 'request_group_access'
                            )),
            args            jsonb NOT NULL,
            args_hash       text NOT NULL CHECK (char_length(args_hash) = 64),
            idempotency_key text NOT NULL UNIQUE CHECK (char_length(idempotency_key) = 64),
            status          text NOT NULL DEFAULT 'PROPOSED' CHECK (status IN (
                                'PROPOSED', 'APPROVED', 'EXECUTING', 'SUCCEEDED', 'FAILED',
                                'UNCERTAIN', 'REJECTED', 'EXPIRED'
                            )),
            result          jsonb,
            error           text,
            created_at      timestamptz NOT NULL DEFAULT now(),
            started_at      timestamptz,
            finished_at     timestamptz,
            UNIQUE (id, run_id, tool, args_hash)
        )
        """
    )
    op.execute(
        """
        CREATE FUNCTION tool_invocations_check_change() RETURNS trigger AS $$
        BEGIN
            IF NEW.run_id <> OLD.run_id OR NEW.tool <> OLD.tool
               OR NEW.args IS DISTINCT FROM OLD.args OR NEW.args_hash <> OLD.args_hash
               OR NEW.idempotency_key <> OLD.idempotency_key THEN
                RAISE EXCEPTION 'tool_invocations - the proposed action is immutable';
            END IF;
            IF OLD.status = NEW.status AND OLD.status IN ('PROPOSED', 'APPROVED', 'EXECUTING') THEN
                RETURN NEW;
            END IF;
            IF (OLD.status, NEW.status) IN (
                ('PROPOSED', 'APPROVED'), ('PROPOSED', 'EXECUTING'), ('PROPOSED', 'REJECTED'),
                ('PROPOSED', 'EXPIRED'), ('APPROVED', 'EXECUTING'), ('EXECUTING', 'SUCCEEDED'),
                ('EXECUTING', 'FAILED'), ('EXECUTING', 'UNCERTAIN')
            ) THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'tool_invocations - % to % is not allowed', OLD.status, NEW.status;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER tool_invocations_state_machine
        BEFORE UPDATE ON tool_invocations
        FOR EACH ROW EXECUTE FUNCTION tool_invocations_check_change()
        """
    )

    op.execute(
        """
        CREATE TABLE approvals (
            id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_id        bigint NOT NULL,
            invocation_id bigint NOT NULL UNIQUE,
            requested_by  bigint NOT NULL,
            tool          text NOT NULL CHECK (tool IN ('unlock_account', 'request_group_access')),
            args_hash     text NOT NULL CHECK (char_length(args_hash) = 64),
            required_role text NOT NULL CHECK (required_role IN (
                              'employee', 'helpdesk', 'security_admin', 'hr'
                          )),
            status        text NOT NULL DEFAULT 'PENDING' CHECK (status IN (
                              'PENDING', 'APPROVED', 'REJECTED', 'EXPIRED'
                          )),
            decided_by    bigint REFERENCES users (id),
            decided_at    timestamptz,
            decision_note text CHECK (char_length(decision_note) <= 500),
            created_at    timestamptz NOT NULL DEFAULT now(),
            expires_at    timestamptz NOT NULL,
            CONSTRAINT approvals_invocation_fk FOREIGN KEY (invocation_id, run_id, tool, args_hash)
                REFERENCES tool_invocations (id, run_id, tool, args_hash),
            CONSTRAINT approvals_requester_fk FOREIGN KEY (run_id, requested_by)
                REFERENCES runs (id, user_id),
            CONSTRAINT approvals_no_self_decision
                CHECK (decided_by IS NULL OR decided_by <> requested_by),
            CONSTRAINT approvals_decider_matches_status
                CHECK ((status IN ('APPROVED', 'REJECTED')) = (decided_by IS NOT NULL)),
            CONSTRAINT approvals_decided_at_matches_status
                CHECK ((status = 'PENDING') = (decided_at IS NULL)),
            CONSTRAINT approvals_expiry_after_creation CHECK (expires_at > created_at)
        )
        """
    )
    # The inbox lists pending approvals for a role, and the expiry sweep scans pending ones.
    op.execute(
        "CREATE INDEX approvals_pending_idx ON approvals (required_role, expires_at) "
        "WHERE status = 'PENDING'"
    )
    op.execute(
        """
        CREATE FUNCTION approvals_check_change() RETURNS trigger AS $$
        BEGIN
            IF OLD.status <> 'PENDING' OR NEW.status NOT IN ('APPROVED', 'REJECTED', 'EXPIRED') THEN
                RAISE EXCEPTION 'approvals - % to % is not allowed', OLD.status, NEW.status;
            END IF;
            IF NEW.run_id <> OLD.run_id OR NEW.invocation_id <> OLD.invocation_id
               OR NEW.requested_by <> OLD.requested_by OR NEW.tool <> OLD.tool
               OR NEW.args_hash <> OLD.args_hash OR NEW.required_role <> OLD.required_role
               OR NEW.created_at <> OLD.created_at OR NEW.expires_at <> OLD.expires_at THEN
                RAISE EXCEPTION 'approvals - a decision may only set status, decider, time, note';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER approvals_state_machine
        BEFORE UPDATE ON approvals
        FOR EACH ROW EXECUTE FUNCTION approvals_check_change()
        """
    )

    op.execute(
        """
        CREATE TABLE ticket_comments (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ticket_id       bigint NOT NULL REFERENCES tickets (id),
            author_id       bigint NOT NULL REFERENCES users (id),
            body            text NOT NULL CHECK (char_length(btrim(body)) BETWEEN 1 AND 2000),
            idempotency_key text NOT NULL
                                CHECK (char_length(idempotency_key) BETWEEN 8 AND 128),
            created_at      timestamptz NOT NULL DEFAULT now(),
            UNIQUE (author_id, idempotency_key)
        )
        """
    )
    op.execute("CREATE INDEX ticket_comments_ticket_idx ON ticket_comments (ticket_id)")

    op.execute(
        """
        CREATE TABLE sim_accounts (
            username   text PRIMARY KEY CHECK (username ~ '^[a-z0-9][a-z0-9._-]{0,63}$'),
            locked     boolean NOT NULL DEFAULT false,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE sim_services (
            name       text PRIMARY KEY CHECK (name ~ '^[a-z0-9][a-z0-9._-]{0,63}$'),
            status     text NOT NULL CHECK (status IN ('operational', 'degraded', 'outage')),
            note       text,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE sim_group_memberships (
            username   text NOT NULL REFERENCES sim_accounts (username) ON DELETE CASCADE,
            sim_group  text NOT NULL CHECK (sim_group IN (
                           'vpn-users', 'build-readonly', 'shared-mailbox-sales'
                       )),
            granted_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (username, sim_group)
        )
        """
    )
    for table, what in (
        ("sim_accounts", "accounts and whether each is locked"),
        ("sim_services", "services and their status"),
        ("sim_group_memberships", "group memberships. Granting one changes nothing in Tier0"),
    ):
        op.execute(
            f"COMMENT ON TABLE {table} IS 'SIMULATED corporate directory - {what}. "
            f"Not linked to users, groups or document_acl.'"
        )


def downgrade() -> None:
    op.execute("DROP TABLE sim_group_memberships")
    op.execute("DROP TABLE sim_services")
    op.execute("DROP TABLE sim_accounts")
    op.execute("DROP TABLE ticket_comments")
    op.execute("DROP TABLE approvals")
    op.execute("DROP FUNCTION approvals_check_change()")
    op.execute("DROP TABLE tool_invocations")
    op.execute("DROP FUNCTION tool_invocations_check_change()")
    op.execute("ALTER TABLE runs DROP CONSTRAINT runs_id_user_id_key")