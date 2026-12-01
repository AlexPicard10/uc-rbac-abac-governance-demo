"""90 · Cleanup — removes ONLY demo-created objects, in dependency order.
Leaves the catalog itself (it pre-existed) unless ALP_DROP_CATALOG=1.

Run: python driver/90_cleanup.py --yes
"""
from __future__ import annotations
import os, sys
import _common as C


def main() -> int:
    if "--yes" not in sys.argv:
        print("Refusing to delete without --yes. Re-run: python driver/90_cleanup.py --yes")
        return 2
    w = C.ws(); a = C.acct(); wid = C.warehouse_id(w)

    # 0) AI/BI dashboard -> trash (a workspace object; NOT removed by DROP SCHEMA CASCADE,
    #    unlike the metric views + asset_reference which live in the demo schemas).
    try:
        for d in w.lakeview.list():
            if d.display_name == C.DASHBOARD_NAME and (d.lifecycle_state is None or getattr(d.lifecycle_state, "value", "") != "TRASHED"):
                w.lakeview.trash(d.dashboard_id); print(f"trashed dashboard: {C.DASHBOARD_NAME} ({d.dashboard_id})")
    except Exception as e:
        print("dashboard cleanup:", repr(e)[:120])

    # 1) Genie spaces -> trash (both domain spaces + any legacy combined space)
    demo_titles = {s["title"] for s in C.GENIE_SPACES} | set(C.LEGACY_GENIE_TITLES)
    try:
        for s in (getattr(w.genie.list_spaces(), "spaces", None) or []):
            if (s.title or "") in demo_titles:
                w.genie.trash_space(space_id=s.space_id); print(f"trashed Genie space: {s.title} ({s.space_id})")
    except Exception as e:
        print("genie cleanup:", repr(e)[:120])

    # 1b) Compute governance (optional module): delete the per-role cluster policies +
    #     serverless usage policies (plus any legacy single-policy names). The
    #     serverless-compute CAN_USE grants to the role groups fall away when the role
    #     groups are deleted below; the built-in Default compute objects are left intact.
    cp_names = {C.compute_policy_name(r) for r in C.ROLE_GROUPS} | set(C.LEGACY_COMPUTE_POLICY_NAMES)
    try:
        for p in w.cluster_policies.list():
            if p.name in cp_names:
                w.cluster_policies.delete(policy_id=p.policy_id); print(f"deleted compute policy: {p.name}")
    except Exception as e:
        print("compute policy cleanup:", repr(e)[:120])
    bp_names = {C.serverless_usage_policy_name(r) for r in C.ROLE_GROUPS} | set(C.LEGACY_SERVERLESS_USAGE_NAMES)
    try:  # SDK list is paginated (shared accounts hold many policies)
        for p in a.budget_policy.list():
            if p.policy_name in bp_names:
                a.budget_policy.delete(policy_id=p.policy_id)
                print(f"deleted serverless usage policy: {p.policy_name}")
    except Exception as e:
        print("serverless usage policy cleanup:", repr(e)[:120])
    # Re-open the built-in serverless objects to All Users (driver/60 gated them). The
    # per-role rate-limited objects have no SDK delete: remove them in the UI
    # (Compute > Serverless) — their grants fall away with the role groups below.
    from databricks.sdk.service import iam
    open_acl = [iam.AccessControlRequest(group_name="users", permission_level=iam.PermissionLevel.CAN_USE)]
    try:
        svc = w.serverless_compute_service
        ids = [p.compute_policy_id for p in svc.list_compute_policies() if p.display_name == "Default Automated Compute"]
        ids += [s.serverless_compute_id for s in svc.list() if s.name == "Default Interactive Compute"]
        for cid in ids:
            w.permissions.set(request_object_type="serverless-compute", request_object_id=cid, access_control_list=open_acl)
        print("default serverless compute re-opened to All Users")
        for name, _ in C.SERVERLESS_RATE_LIMITED.values():
            print(f"  (manual) delete rate-limited serverless compute in the UI: {name}")
    except Exception as e:
        print("serverless access cleanup:", repr(e)[:120])

    # 1c) Data-eng assets (optional module): delete the Job + pipeline by name. The
    #     dataeng schema (holding the pipeline's materialized view) is dropped with the
    #     other schemas below. Source notebook folder is left in the user's home.
    try:
        for j in w.jobs.list(name=C.DATAENG_JOB_NAME):
            if (j.settings and j.settings.name) == C.DATAENG_JOB_NAME:
                w.jobs.delete(job_id=j.job_id); print(f"deleted job: {C.DATAENG_JOB_NAME} ({j.job_id})")
    except Exception as e:
        print("dataeng job cleanup:", repr(e)[:120])
    try:
        for p in w.pipelines.list_pipelines(filter=f"name LIKE '{C.DATAENG_PIPELINE_NAME}'"):
            if p.name == C.DATAENG_PIPELINE_NAME:
                w.pipelines.delete(pipeline_id=p.pipeline_id); print(f"deleted pipeline: {p.name} ({p.pipeline_id})")
    except Exception as e:
        print("dataeng pipeline cleanup:", repr(e)[:120])

    # 2) Discover Pages -> delete (they live in our domains; remove before the domains)
    try:
        my_res = {f"domains/{d.domain_id}" for d in w.domains.list_domains() if d.tag_key in C.DOMAIN_TAGS}
        for p in C.knowledge_pages(w, my_res):
            w.api_client.do("DELETE", f"/api/2.0/knowledge/{p.get('name')}")
            print(f"deleted page: {p.get('display_name')}")
    except Exception as e:
        print("page cleanup:", repr(e)[:120])

    # 3) Discover domains -> delete (children before parent, before dropping their tags)
    try:
        by_tag = {d.tag_key: d for d in w.domains.list_domains()}
        for key in [C.DOMAIN_GEN_TAG, C.DOMAIN_HEAT_TAG, C.DOMAIN_PARENT_TAG]:
            d = by_tag.get(key)
            if d:
                w.domains.delete_domain(name=d.name); print(f"deleted domain: {key}")
    except Exception as e:
        print("domain cleanup:", repr(e)[:120])

    # 3) ABAC policies -> schemas (CASCADE drops tables/UDF + every column/asset tag
    #    assignment) -> governed tags LAST, once nothing references them.
    #    NOTE: DROP POLICY / DROP GOVERNED TAG do NOT accept IF EXISTS; on an already
    #    clean workspace the "not found" is harmless — the loop prints ERR and continues.
    steps = [
        f"DROP POLICY {C.POLICY_NAME} ON CATALOG {C.CATALOG}",
        f"DROP POLICY {C.MASK_POLICY_NAME} ON CATALOG {C.CATALOG}",
        f"DROP SCHEMA IF EXISTS {C.CATALOG}.generation CASCADE",
        f"DROP SCHEMA IF EXISTS {C.CATALOG}.heating CASCADE",
        f"DROP SCHEMA IF EXISTS {C.CATALOG}.shared CASCADE",
        f"DROP SCHEMA IF EXISTS {C.CATALOG}.gov CASCADE",
        f"DROP SCHEMA IF EXISTS {C.CATALOG}.{C.DATAENG_SCHEMA} CASCADE",
        f"DROP GOVERNED TAG {C.GOVERNED_TAG}",
        f"DROP GOVERNED TAG {C.CONFIDENTIAL_TAG}",
    ] + [f"DROP GOVERNED TAG `{t}`" for t in C.DOMAIN_TAGS]
    if os.environ.get("ALP_DROP_CATALOG") == "1":
        steps.append(f"DROP CATALOG IF EXISTS {C.CATALOG} CASCADE")
    for s in steps:
        ok, res = C.run_sql(w, s, wid, catalog=None)
        print(f"  {'OK' if ok else 'ERR'}  {s}" + ("" if ok else f" -> {res}"))

    # 5) Delete the 6 account groups (removes assumer rules, membership, ACLs, assignments)
    for name in C.MEMBER_GROUPS + C.ROLE_GROUPS:
        gid = C.group_id(a, name)
        if gid:
            try:
                a.groups.delete(id=gid); print(f"deleted group {name}")
            except Exception as e:
                print(f"group delete {name}: {repr(e)[:120]}")
        else:
            print(f"group absent {name}")

    print("\nCLEANUP: done. (Warehouse, workspace, and the catalog itself were left intact.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
