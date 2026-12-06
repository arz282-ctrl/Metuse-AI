"""Durable AI runtime security: least-privilege grants, FORCE RLS, and sequence allocator.

Revision ID: 0014_ai_runtime_rls
Revises: 0013_durable_ai_runtime
Create Date: 2026-12-06 21:35:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0014_ai_runtime_rls"
down_revision: str | Sequence[str] | None = "0013_durable_ai_runtime"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_AI_RUNTIME_TABLES = (
    "ai_sessions",
    "ai_turns",
    "ai_messages",
    "ai_checkpoints",
    "ai_events",
    "ai_tool_calls",
    "ai_approvals",
    "ai_artifacts",
    "ai_provider_attempts",
)

_MUTABLE_AI_RUNTIME_TABLES = (
    "ai_sessions",
    "ai_turns",
    "ai_messages",
    "ai_checkpoints",
    "ai_tool_calls",
    "ai_approvals",
    "ai_artifacts",
    "ai_provider_attempts",
)


def upgrade() -> None:
    # 1. Revoke broad PUBLIC / Supabase anon & authenticated privileges on all 9 runtime tables
    for tbl in _AI_RUNTIME_TABLES:
        op.execute(f"REVOKE ALL ON public.{tbl} FROM PUBLIC;")

    op.execute(
        """
        DO $$
        DECLARE
            v_tbl text;
        BEGIN
            FOREACH v_tbl IN ARRAY ARRAY[
                'ai_sessions',
                'ai_turns',
                'ai_messages',
                'ai_checkpoints',
                'ai_events',
                'ai_tool_calls',
                'ai_approvals',
                'ai_artifacts',
                'ai_provider_attempts'
            ]
            LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                    EXECUTE format('REVOKE ALL ON public.%I FROM anon', v_tbl);
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    EXECUTE format('REVOKE ALL ON public.%I FROM authenticated', v_tbl);
                END IF;
            END LOOP;
        END
        $$;
        """
    )

    # 2. Least-privilege grants to metuse_app
    # Mutable runtime tables allow SELECT, INSERT, UPDATE, DELETE (gated by FORCE RLS).
    for tbl in _MUTABLE_AI_RUNTIME_TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON public.{tbl} TO metuse_app;")

    # ai_events is append-only: grant SELECT, INSERT, DELETE (for session deletion cascade)
    # and explicitly revoke UPDATE and TRUNCATE.
    op.execute("GRANT SELECT, INSERT, DELETE ON public.ai_events TO metuse_app;")
    op.execute("REVOKE UPDATE, TRUNCATE ON public.ai_events FROM metuse_app, PUBLIC;")

    # Defense-in-depth trigger blocking UPDATE on ai_events even for privileged roles.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.prevent_ai_event_update()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            RAISE EXCEPTION 'ai_events rows are append-only and cannot be updated'
                USING ERRCODE = '42501';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_ai_events_no_update
        BEFORE UPDATE ON public.ai_events
        FOR EACH ROW
        EXECUTE FUNCTION public.prevent_ai_event_update();
        """
    )

    # 3. Enable and FORCE ROW LEVEL SECURITY on all 9 runtime tables (fail-closed)
    for tbl in _AI_RUNTIME_TABLES:
        op.execute(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE public.{tbl} FORCE ROW LEVEL SECURITY;")

    for tbl in _MUTABLE_AI_RUNTIME_TABLES:
        op.execute(
            f"""
            CREATE POLICY {tbl}_tenant_isolation ON public.{tbl}
            FOR ALL TO metuse_app
            USING (workspace_id = public.current_app_workspace_id())
            WITH CHECK (workspace_id = public.current_app_workspace_id());
            """
        )

    # Separate policies on ai_events omitting FOR UPDATE to enforce append-only at RLS layer too.
    op.execute(
        """
        CREATE POLICY ai_events_tenant_select ON public.ai_events
        FOR SELECT TO metuse_app
        USING (workspace_id = public.current_app_workspace_id());
        """
    )
    op.execute(
        """
        CREATE POLICY ai_events_tenant_insert ON public.ai_events
        FOR INSERT TO metuse_app
        WITH CHECK (workspace_id = public.current_app_workspace_id());
        """
    )
    op.execute(
        """
        CREATE POLICY ai_events_tenant_delete ON public.ai_events
        FOR DELETE TO metuse_app
        USING (workspace_id = public.current_app_workspace_id());
        """
    )

    # 4. Atomic row-locked sequence allocator (fail-closed on tenant context mismatch)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.allocate_ai_session_sequence(
            p_workspace_id uuid,
            p_session_id uuid
        )
        RETURNS bigint
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_next_sequence bigint;
        BEGIN
            IF public.current_app_workspace_id() IS NULL
               OR public.current_app_workspace_id() <> p_workspace_id THEN
                RAISE EXCEPTION 'Workspace context mismatch for allocate_ai_session_sequence'
                    USING ERRCODE = '42501';
            END IF;

            SELECT s.last_sequence + 1
              INTO v_next_sequence
              FROM public.ai_sessions AS s
             WHERE s.workspace_id = p_workspace_id
               AND s.id = p_session_id
               FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'AI session % not found in workspace %',
                    p_session_id, p_workspace_id
                    USING ERRCODE = 'P0002';
            END IF;

            UPDATE public.ai_sessions
               SET last_sequence = v_next_sequence,
                   last_activity_at = now()
             WHERE workspace_id = p_workspace_id
               AND id = p_session_id;

            RETURN v_next_sequence;
        END;
        $$;
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION public.allocate_ai_session_sequence(uuid, uuid) FROM PUBLIC;"
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                EXECUTE 'REVOKE ALL ON FUNCTION '
                    || 'public.allocate_ai_session_sequence(uuid, uuid) FROM anon';
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                EXECUTE 'REVOKE ALL ON FUNCTION '
                    || 'public.allocate_ai_session_sequence(uuid, uuid) FROM authenticated';
            END IF;
        END
        $$;
        """
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.allocate_ai_session_sequence(uuid, uuid) TO metuse_app;"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.allocate_ai_session_sequence(uuid, uuid);")

    op.execute("DROP POLICY IF EXISTS ai_events_tenant_delete ON public.ai_events;")
    op.execute("DROP POLICY IF EXISTS ai_events_tenant_insert ON public.ai_events;")
    op.execute("DROP POLICY IF EXISTS ai_events_tenant_select ON public.ai_events;")
    for tbl in reversed(_MUTABLE_AI_RUNTIME_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON public.{tbl};")

    op.execute("DROP TRIGGER IF EXISTS trg_ai_events_no_update ON public.ai_events;")
    op.execute("DROP FUNCTION IF EXISTS public.prevent_ai_event_update();")

    for tbl in reversed(_AI_RUNTIME_TABLES):
        op.execute(f"ALTER TABLE public.{tbl} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE public.{tbl} DISABLE ROW LEVEL SECURITY;")
        op.execute(f"REVOKE ALL ON public.{tbl} FROM metuse_app;")
