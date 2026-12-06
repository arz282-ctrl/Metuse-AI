-- =============================================================================
-- Metuse AI Durable Runtime RLS & Security Verification Test Suite
-- =============================================================================
-- Execute against a migrated database (through 0014_ai_runtime_rls) using:
--   psql -v ON_ERROR_STOP=1 -f database/tests/ai_runtime_rls.sql
--
-- Runs inside a transaction and rolls back cleanly at the end.
-- =============================================================================

BEGIN;

-- -----------------------------------------------------------------------------
-- 0. Verify FORCE ROW LEVEL SECURITY and revoked PUBLIC privileges on all 9 tables
-- -----------------------------------------------------------------------------
DO $$
DECLARE
    v_tbl text;
    v_rls boolean;
    v_force boolean;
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
        SELECT c.relrowsecurity, c.relforcerowsecurity
          INTO v_rls, v_force
          FROM pg_class AS c
          JOIN pg_namespace AS n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND c.relname = v_tbl;

        IF NOT COALESCE(v_rls, false) OR NOT COALESCE(v_force, false) THEN
            RAISE EXCEPTION 'Expected ENABLE + FORCE RLS on public.%, got rls=%, force=%',
                v_tbl, v_rls, v_force;
        END IF;

        IF has_table_privilege('public', format('public.%I', v_tbl), 'SELECT') THEN
            RAISE EXCEPTION 'PUBLIC must not have SELECT privilege on public.%', v_tbl;
        END IF;
    END LOOP;
END
$$;

-- -----------------------------------------------------------------------------
-- 1. Seed two isolated tenants (Workspace A + Workspace B) as migration owner
-- -----------------------------------------------------------------------------
CREATE TEMP TABLE _rls_test_ids (
    key text PRIMARY KEY,
    val uuid NOT NULL
);

DO $$
DECLARE
    v_role_id uuid;
    v_user_a uuid := gen_random_uuid();
    v_user_b uuid := gen_random_uuid();
    v_ws_a uuid := gen_random_uuid();
    v_ws_b uuid := gen_random_uuid();
BEGIN
    INSERT INTO public.roles (name, scope, description, permissions)
    VALUES ('agency_owner', 'workspace', 'Agency owner', '["*"]'::jsonb)
    ON CONFLICT (name) DO NOTHING;

    SELECT id INTO v_role_id FROM public.roles WHERE name = 'agency_owner';

    INSERT INTO public.users (id, email, full_name)
    VALUES
        (v_user_a, 'rls-owner-a-' || v_user_a::text || '@example.test', 'Owner A'),
        (v_user_b, 'rls-owner-b-' || v_user_b::text || '@example.test', 'Owner B');

    INSERT INTO public.workspaces (id, name, slug, workspace_type, created_by_user_id)
    VALUES
        (v_ws_a, 'Workspace A', 'rls-ws-a-' || substr(v_ws_a::text, 1, 8), 'agency', v_user_a),
        (v_ws_b, 'Workspace B', 'rls-ws-b-' || substr(v_ws_b::text, 1, 8), 'agency', v_user_b);

    INSERT INTO public.workspace_memberships (workspace_id, user_id, role_id, status)
    VALUES
        (v_ws_a, v_user_a, v_role_id, 'active'),
        (v_ws_b, v_user_b, v_role_id, 'active');

    INSERT INTO _rls_test_ids (key, val)
    VALUES
        ('user_a', v_user_a),
        ('user_b', v_user_b),
        ('ws_a', v_ws_a),
        ('ws_b', v_ws_b);
END
$$;

-- Allow metuse_app to read the temp fixture table inside this transaction
GRANT SELECT, INSERT ON _rls_test_ids TO metuse_app;

-- -----------------------------------------------------------------------------
-- 2. Positive test: Workspace A member (as metuse_app) can CRUD all 9 runtime tables
--    and allocate monotonic session sequences under FOR UPDATE row lock
-- -----------------------------------------------------------------------------
SET LOCAL ROLE metuse_app;

DO $$
DECLARE
    v_ws_a uuid;
    v_user_a uuid;
    v_session_a uuid := gen_random_uuid();
    v_turn_a uuid := gen_random_uuid();
    v_msg_a uuid := gen_random_uuid();
    v_ckpt_a uuid := gen_random_uuid();
    v_event_a uuid := gen_random_uuid();
    v_tool_a uuid := gen_random_uuid();
    v_approval_a uuid := gen_random_uuid();
    v_artifact_a uuid := gen_random_uuid();
    v_attempt_a uuid := gen_random_uuid();
    v_seq1 bigint;
    v_seq2 bigint;
    v_seq3 bigint;
    v_last_seq bigint;
    v_count integer;
BEGIN
    SELECT val INTO v_ws_a FROM _rls_test_ids WHERE key = 'ws_a';
    SELECT val INTO v_user_a FROM _rls_test_ids WHERE key = 'user_a';

    PERFORM set_config('app.current_workspace_id', v_ws_a::text, true);
    PERFORM set_config('app.current_user_id', v_user_a::text, true);

    INSERT INTO public.ai_sessions (
        id, workspace_id, created_by_user_id, title, persona_id, persona_version
    ) VALUES (
        v_session_a, v_ws_a, v_user_a, 'Workspace A Session', 'musel', '1.0.0'
    );

    -- Verify atomic monotonic sequence allocator
    v_seq1 := public.allocate_ai_session_sequence(v_ws_a, v_session_a);
    v_seq2 := public.allocate_ai_session_sequence(v_ws_a, v_session_a);
    v_seq3 := public.allocate_ai_session_sequence(v_ws_a, v_session_a);

    IF v_seq1 <> 1 OR v_seq2 <> 2 OR v_seq3 <> 3 THEN
        RAISE EXCEPTION 'Expected monotonic sequences (1, 2, 3), got (%, %, %)',
            v_seq1, v_seq2, v_seq3;
    END IF;

    SELECT last_sequence INTO v_last_seq FROM public.ai_sessions WHERE id = v_session_a;
    IF v_last_seq <> 3 THEN
        RAISE EXCEPTION 'Expected ai_sessions.last_sequence = 3, got %', v_last_seq;
    END IF;

    -- Non-existent session raises P0002
    BEGIN
        PERFORM public.allocate_ai_session_sequence(v_ws_a, gen_random_uuid());
        RAISE EXCEPTION 'Expected P0002 for missing session_id';
    EXCEPTION
        WHEN no_data_found THEN
            NULL;
    END;

    INSERT INTO public.ai_turns (
        id, session_id, workspace_id, turn_number, idempotency_key,
        client_message, input_sha256, status, runtime_kind
    ) VALUES (
        v_turn_a, v_session_a, v_ws_a, 1, 'idem-turn-a-1',
        '{"text":"hello"}'::jsonb, repeat('a', 64), 'running', 'muse'
    );

    INSERT INTO public.ai_messages (
        id, session_id, turn_id, workspace_id, ordinal, role,
        content, content_sha256, visibility, redaction_status
    ) VALUES (
        v_msg_a, v_session_a, v_turn_a, v_ws_a, 1, 'user',
        '{"text":"hello"}'::jsonb, repeat('b', 64), 'user', 'clean'
    );

    INSERT INTO public.ai_checkpoints (
        id, session_id, turn_id, workspace_id, sequence, checkpoint_type,
        state, state_sha256, schema_version
    ) VALUES (
        v_ckpt_a, v_session_a, v_turn_a, v_ws_a, v_seq1, 'turn_start',
        '{"step":"init"}'::jsonb, repeat('c', 64), '1.0.0'
    );

    INSERT INTO public.ai_events (
        id, session_id, turn_id, workspace_id, sequence, event_type,
        payload, payload_sha256, visibility, source
    ) VALUES (
        v_event_a, v_session_a, v_turn_a, v_ws_a, v_seq1, 'turn_started',
        '{"ok":true}'::jsonb, repeat('d', 64), 'user', 'workflow'
    );

    INSERT INTO public.ai_tool_calls (
        id, session_id, turn_id, workspace_id, tool_name, tool_version,
        requested_scope, input, input_sha256, status, idempotency_key
    ) VALUES (
        v_tool_a, v_session_a, v_turn_a, v_ws_a, 'meta.publish_post', '1.0.0',
        '{"channel":"instagram"}'::jsonb, '{"caption":"launch"}'::jsonb,
        repeat('e', 64), 'requested', 'idem-tool-a-1'
    );

    INSERT INTO public.ai_approvals (
        id, workspace_id, session_id, turn_id, tool_call_id, approval_type,
        requested_by_user_id, required_permission, scope, subject_sha256,
        status, expires_at
    ) VALUES (
        v_approval_a, v_ws_a, v_session_a, v_turn_a, v_tool_a, 'publish',
        v_user_a, 'publishing:approve', '{"channel":"instagram"}'::jsonb,
        repeat('f', 64), 'pending', now() + interval '1 hour'
    );

    INSERT INTO public.ai_artifacts (
        id, workspace_id, session_id, turn_id, artifact_type,
        schema_id, schema_version, data, content_sha256, status
    ) VALUES (
        v_artifact_a, v_ws_a, v_session_a, v_turn_a, 'research_brief',
        'metuse.research_brief', '1.0.0', '{"summary":"ok"}'::jsonb,
        repeat('1', 64), 'validated'
    );

    INSERT INTO public.ai_provider_attempts (
        id, workspace_id, session_id, turn_id, provider, model, capability,
        attempt_number, status, request_sha256, latency_ms
    ) VALUES (
        v_attempt_a, v_ws_a, v_session_a, v_turn_a, 'openai', 'gpt-4.1', 'reasoning',
        1, 'succeeded', repeat('2', 64), 250
    );

    -- Owner in Workspace A can update mutable tables
    UPDATE public.ai_sessions SET title = 'Workspace A Session Updated' WHERE id = v_session_a;
    SELECT count(*) INTO v_count FROM public.ai_sessions WHERE title = 'Workspace A Session Updated';
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'Workspace A owner failed to update own ai_session';
    END IF;

    -- Save Workspace A entity IDs for cross-tenant negative assertions
    INSERT INTO _rls_test_ids (key, val)
    VALUES
        ('session_a', v_session_a),
        ('turn_a', v_turn_a),
        ('event_a', v_event_a),
        ('tool_a', v_tool_a),
        ('approval_a', v_approval_a);

    -- -------------------------------------------------------------------------
    -- 3. Append-only test: ai_events MUST reject UPDATE by metuse_app
    -- -------------------------------------------------------------------------
    BEGIN
        UPDATE public.ai_events
           SET event_type = 'tampered'
         WHERE id = v_event_a;
        RAISE EXCEPTION 'Expected UPDATE on public.ai_events by metuse_app to fail';
    EXCEPTION
        WHEN insufficient_privilege THEN
            NULL;
    END;
END
$$;

-- -----------------------------------------------------------------------------
-- 4. Negative cross-tenant test: Workspace B user cannot read, insert, update,
--    resolve approvals, or allocate sequences for Workspace A
-- -----------------------------------------------------------------------------
DO $$
DECLARE
    v_ws_a uuid;
    v_ws_b uuid;
    v_user_b uuid;
    v_session_a uuid;
    v_turn_a uuid;
    v_tool_a uuid;
    v_approval_a uuid;
    v_tbl text;
    v_count integer;
    v_rows integer;
BEGIN
    SELECT val INTO v_ws_a FROM _rls_test_ids WHERE key = 'ws_a';
    SELECT val INTO v_ws_b FROM _rls_test_ids WHERE key = 'ws_b';
    SELECT val INTO v_user_b FROM _rls_test_ids WHERE key = 'user_b';
    SELECT val INTO v_session_a FROM _rls_test_ids WHERE key = 'session_a';
    SELECT val INTO v_turn_a FROM _rls_test_ids WHERE key = 'turn_a';
    SELECT val INTO v_tool_a FROM _rls_test_ids WHERE key = 'tool_a';
    SELECT val INTO v_approval_a FROM _rls_test_ids WHERE key = 'approval_a';

    PERFORM set_config('app.current_workspace_id', v_ws_b::text, true);
    PERFORM set_config('app.current_user_id', v_user_b::text, true);

    -- 4a. Zero Workspace A rows visible across all 9 runtime tables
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
        EXECUTE format('SELECT count(*) FROM public.%I', v_tbl) INTO v_count;
        IF v_count <> 0 THEN
            RAISE EXCEPTION 'Cross-tenant leak: Workspace B saw % rows in public.%', v_count, v_tbl;
        END IF;
    END LOOP;

    -- 4b. Cross-tenant INSERTs into Workspace A must fail RLS WITH CHECK (42501)
    BEGIN
        INSERT INTO public.ai_sessions (workspace_id, created_by_user_id, title)
        VALUES (v_ws_a, v_user_b, 'Forged A Session');
        RAISE EXCEPTION 'Workspace B was allowed to INSERT into Workspace A ai_sessions';
    EXCEPTION
        WHEN insufficient_privilege THEN
            NULL;
    END;

    BEGIN
        INSERT INTO public.ai_events (
            session_id, turn_id, workspace_id, sequence, event_type,
            payload, payload_sha256, visibility, source
        ) VALUES (
            v_session_a, v_turn_a, v_ws_a, 99, 'forged',
            '{}'::jsonb, repeat('0', 64), 'user', 'api'
        );
        RAISE EXCEPTION 'Workspace B was allowed to INSERT into Workspace A ai_events';
    EXCEPTION
        WHEN insufficient_privilege THEN
            NULL;
    END;

    BEGIN
        INSERT INTO public.ai_checkpoints (
            session_id, turn_id, workspace_id, sequence, checkpoint_type,
            state, state_sha256, schema_version
        ) VALUES (
            v_session_a, v_turn_a, v_ws_a, 99, 'manual',
            '{}'::jsonb, repeat('0', 64), '1.0.0'
        );
        RAISE EXCEPTION 'Workspace B was allowed to INSERT into Workspace A ai_checkpoints';
    EXCEPTION
        WHEN insufficient_privilege THEN
            NULL;
    END;

    BEGIN
        INSERT INTO public.ai_tool_calls (
            session_id, turn_id, workspace_id, tool_name, tool_version,
            requested_scope, input, input_sha256, status, idempotency_key
        ) VALUES (
            v_session_a, v_turn_a, v_ws_a, 'meta.publish_post', '1.0.0',
            '{}'::jsonb, '{}'::jsonb, repeat('0', 64), 'requested', 'forged-tool-b'
        );
        RAISE EXCEPTION 'Workspace B was allowed to INSERT into Workspace A ai_tool_calls';
    EXCEPTION
        WHEN insufficient_privilege THEN
            NULL;
    END;

    BEGIN
        INSERT INTO public.ai_approvals (
            workspace_id, session_id, turn_id, tool_call_id, approval_type,
            required_permission, scope, subject_sha256, status, expires_at
        ) VALUES (
            v_ws_a, v_session_a, v_turn_a, v_tool_a, 'publish',
            'publishing:approve', '{}'::jsonb, repeat('0', 64), 'approved',
            now() + interval '1 hour'
        );
        RAISE EXCEPTION 'Workspace B was allowed to INSERT into Workspace A ai_approvals';
    EXCEPTION
        WHEN insufficient_privilege THEN
            NULL;
    END;

    -- 4c. Cross-tenant UPDATE / approval resolution must affect 0 rows
    UPDATE public.ai_sessions SET title = 'Hijacked' WHERE id = v_session_a;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 0 THEN
        RAISE EXCEPTION 'Workspace B updated % rows in Workspace A ai_sessions', v_rows;
    END IF;

    UPDATE public.ai_approvals
       SET status = 'approved', reviewed_by_user_id = v_user_b, decided_at = now()
     WHERE id = v_approval_a;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 0 THEN
        RAISE EXCEPTION 'Workspace B resolved % rows in Workspace A ai_approvals', v_rows;
    END IF;

    UPDATE public.ai_tool_calls SET status = 'approved' WHERE id = v_tool_a;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 0 THEN
        RAISE EXCEPTION 'Workspace B updated % rows in Workspace A ai_tool_calls', v_rows;
    END IF;

    -- 4d. Cross-tenant DELETE must affect 0 rows
    DELETE FROM public.ai_sessions WHERE id = v_session_a;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 0 THEN
        RAISE EXCEPTION 'Workspace B deleted % rows in Workspace A ai_sessions', v_rows;
    END IF;

    -- 4e. Cross-tenant sequence allocation must fail closed with 42501
    BEGIN
        PERFORM public.allocate_ai_session_sequence(v_ws_a, v_session_a);
        RAISE EXCEPTION 'Workspace B was allowed to allocate sequence for Workspace A session';
    EXCEPTION
        WHEN insufficient_privilege THEN
            NULL;
    END;
END
$$;

-- -----------------------------------------------------------------------------
-- 5. Fail-closed anonymous / unset GUC test: 0 rows visible, inserts & RPC fail
-- -----------------------------------------------------------------------------
DO $$
DECLARE
    v_ws_a uuid;
    v_user_a uuid;
    v_session_a uuid;
    v_tbl text;
    v_count integer;
BEGIN
    SELECT val INTO v_ws_a FROM _rls_test_ids WHERE key = 'ws_a';
    SELECT val INTO v_user_a FROM _rls_test_ids WHERE key = 'user_a';
    SELECT val INTO v_session_a FROM _rls_test_ids WHERE key = 'session_a';

    PERFORM set_config('app.current_workspace_id', '', true);
    PERFORM set_config('app.current_user_id', '', true);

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
        EXECUTE format('SELECT count(*) FROM public.%I', v_tbl) INTO v_count;
        IF v_count <> 0 THEN
            RAISE EXCEPTION 'Fail-open leak: unset GUC saw % rows in public.%', v_count, v_tbl;
        END IF;
    END LOOP;

    BEGIN
        INSERT INTO public.ai_sessions (workspace_id, created_by_user_id, title)
        VALUES (v_ws_a, v_user_a, 'Unauthenticated Insert');
        RAISE EXCEPTION 'Unset GUC was allowed to INSERT into ai_sessions';
    EXCEPTION
        WHEN insufficient_privilege THEN
            NULL;
    END;

    BEGIN
        PERFORM public.allocate_ai_session_sequence(v_ws_a, v_session_a);
        RAISE EXCEPTION 'Unset GUC was allowed to call allocate_ai_session_sequence';
    EXCEPTION
        WHEN insufficient_privilege THEN
            NULL;
    END;
END
$$;

RESET ROLE;

ROLLBACK;
