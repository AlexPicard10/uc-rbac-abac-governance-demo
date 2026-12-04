"""20 · Governance (workspace). Executes the SQL that builds the data, the
governed tag, the grants and the ABAC policy on the SQL warehouse.

Prereq: driver/10_identity_setup.py (the ABAC policy + grants reference the roles).
Run: python driver/20_governance.py
"""
from __future__ import annotations
import os, sys
import _common as C

HERE = os.path.dirname(os.path.abspath(__file__))
SQL_DIR = os.path.join(HERE, "..", "sql")
FILES = ["00_generate_data.sql", "01_governed_tag_abac.sql", "02_ontology_metrics.sql"]

# Statements that are OK to "fail" because the object already exists (idempotency).
BENIGN = ("already exists", "already been assigned", "TAG_ALREADY_EXISTS")


def ensure_catalog_bound_here(w) -> None:
    """If the catalog already exists in the metastore but is ISOLATED to other workspaces
    (e.g. the demo workspace was deleted and recreated), bind it to THIS workspace and drop
    bindings to workspaces that no longer exist in the account."""
    from databricks.sdk.service.catalog import WorkspaceBinding, WorkspaceBindingBindingType as BT
    try:
        bindings = list(w.workspace_bindings.get_bindings(securable_type="catalog", securable_name=C.CATALOG))
    except Exception:
        return  # catalog absent (00_generate_data.sql creates it) or OPEN to all workspaces
    me_ws = w.get_workspace_id()
    bound = {b.workspace_id for b in bindings}
    if not bound or me_ws in bound:
        return
    try:
        live = {x.workspace_id for x in C.acct().workspaces.list()}
    except Exception:
        live = bound  # can't tell -> keep existing bindings, only add ours
    stale = [WorkspaceBinding(workspace_id=x, binding_type=BT.BINDING_TYPE_READ_WRITE) for x in bound - live]
    w.workspace_bindings.update_bindings(securable_type="catalog", securable_name=C.CATALOG,
        add=[WorkspaceBinding(workspace_id=me_ws, binding_type=BT.BINDING_TYPE_READ_WRITE)], remove=stale or None)
    print(f"catalog {C.CATALOG} was bound to {sorted(bound)} -> bound to this workspace {me_ws}"
          + (f" (removed stale {[s.workspace_id for s in stale]})" if stale else ""))


def main() -> int:
    w = C.ws()
    wid = C.warehouse_id(w)
    ensure_catalog_bound_here(w)
    print(f"running governance SQL on warehouse {wid}, catalog {C.CATALOG}\n")
    for fname in FILES:
        path = os.path.join(SQL_DIR, fname)
        print(f"== {fname} ==")
        for stmt in C.split_sql(path):
            ok, res = C.run_sql(w, stmt, wid)
            label = stmt.split("\n")[0][:70]
            if ok:
                print(f"  OK   {label}")
            elif any(b.lower() in str(res).lower() for b in BENIGN):
                print(f"  SKIP {label}  (already exists)")
            elif "tag policy key" in str(res).lower():
                # A just-created governed tag isn't registered for has_tag() in an ABAC
                # policy yet (governed-tag changes propagate in ~tens of seconds). Wait
                # and retry once — enough for a fresh deploy where tag + policy are close.
                import time
                print(f"  WAIT {label}  (governed-tag propagation; retry in 25s)")
                time.sleep(25)
                ok, res = C.run_sql(w, stmt, wid)
                if ok:
                    print(f"  OK   {label}  (after retry)")
                else:
                    print(f"  FAIL {label}\n       -> {res}")
                    return 1
            else:
                print(f"  FAIL {label}\n       -> {res}")
                return 1
    # The ABAC row filter reads gov.role_country_entitlements under the function
    # OWNER's rights (definer context). The owner needs an EXPLICIT USE CATALOG —
    # ownership of the schema/table is NOT enough, and metastore-admin bypass does
    # not apply in the definer context. Without this, the role's queries fail with
    # "the owner of one of the underlying resources failed an authorization check".
    me = w.current_user.me().user_name
    ok, res = C.run_sql(w, f"GRANT USE CATALOG ON CATALOG {C.CATALOG} TO `{me}`", wid)
    print(f"  {'OK  ' if ok else 'WARN'} grant USE CATALOG to row-filter owner {me}" + ("" if ok else f" -> {res}"))

    # Harden admin visibility: move catalog ownership OFF the auto-generated
    # `_workspace_admins_<catalog>_<wsid>` system group. A workspace-created catalog is
    # owned by that group, which makes EVERY workspace admin an owner -> they SEE the
    # catalog in Catalog Explorer. Reassigning ownership to the deployer means a
    # workspace-admin role with no grant + no ownership (e.g. an identity-only admin)
    # no longer sees it. (A metastore/account admin still can — by design.)
    ok, res = C.run_sql(w, f"ALTER CATALOG {C.CATALOG} OWNER TO `{me}`", wid)
    print(f"  {'OK  ' if ok else 'WARN'} catalog owner -> {me} (hides catalog from workspace admins)" + ("" if ok else f" -> {res}"))

    # quick proof the one policy is on both tables
    for t in (C.GEN_TABLE, C.HEAT_TABLE):
        ok, rows = C.run_sql(w, f"SHOW EFFECTIVE POLICIES ON TABLE {t}", wid)
        names = [r[0] for r in rows] if ok else []
        print(f"effective policies on {t}: {names}")
    print("\nGOVERNANCE: done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
