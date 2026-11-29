"""Sprint A schema: global Meta webhook asset-to-workspace routing helper (RLS-safe).

Revision ID: 0012_sprint_a_global_meta_webhook_routing
Revises: 0011_phase8b_persistent_secret_vault
Create Date: 2026-11-29 20:50:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0012_sprint_a_global_meta_webhook_routing"
down_revision: str | Sequence[str] | None = "0011_phase8b_persistent_secret_vault"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_meta_connected_assets_external_id",
        "meta_connected_assets",
        ["external_asset_id"],
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.lookup_meta_asset_workspaces(
            p_external_asset_ids text[]
        )
        RETURNS TABLE (workspace_id uuid)
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT DISTINCT mca.workspace_id
            FROM public.meta_connected_assets AS mca
            WHERE mca.external_asset_id = ANY(p_external_asset_ids)
              AND mca.status = 'active';
        $$;
        """
    )
    op.execute("REVOKE ALL ON FUNCTION public.lookup_meta_asset_workspaces(text[]) FROM PUBLIC;")
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.lookup_meta_asset_workspaces(text[]) TO metuse_app;"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.lookup_meta_asset_workspaces(text[]);")
    op.drop_index("ix_meta_connected_assets_external_id", table_name="meta_connected_assets")
