"""70 · Data engineering assets (OPTIONAL) — demonstrate RBAC on a Lakeflow
pipeline + a Job.

Creates (idempotent):
  * schema  <catalog>.dataeng
  * a SQL source notebook (alp_generation_rollup) in the workspace
  * a serverless Lakeflow pipeline (ALP DataEng Pipeline) publishing a materialized
    view alp_generation_rollup into <catalog>.dataeng
  * a Job (ALP DataEng Job) with a single pipeline_task that runs the pipeline

Then sets DIFFERENTIATED per-role permissions on BOTH the pipeline and the job, so
the demo shows who can VIEW / RUN / MANAGE each (reusing the existing role groups):
  alp_role_generation   -> CAN_MANAGE (pipeline) / CAN_MANAGE    (job)
  alp_role_heating      -> CAN_RUN    (pipeline) / CAN_MANAGE_RUN (job)
  alp_role_cross_domain -> CAN_VIEW   (pipeline) / CAN_VIEW       (job)

Objects are CREATED, not run. Safe to re-run.

Run: python driver/70_dataeng_assets.py
"""
from __future__ import annotations
import sys
import _common as C
from databricks.sdk.service import workspace as WS
from databricks.sdk.service import pipelines as P
from databricks.sdk.service import jobs as J

PIPELINE_LEVEL = {"MANAGE": P.PipelinePermissionLevel.CAN_MANAGE,
                  "RUN":    P.PipelinePermissionLevel.CAN_RUN,
                  "VIEW":   P.PipelinePermissionLevel.CAN_VIEW}
JOB_LEVEL = {"MANAGE": J.JobPermissionLevel.CAN_MANAGE,
             "RUN":    J.JobPermissionLevel.CAN_MANAGE_RUN,
             "VIEW":   J.JobPermissionLevel.CAN_VIEW}

SOURCE_SQL = """-- Databricks notebook source
-- ALP data-eng demo (synthetic). A Lakeflow materialized view that rolls up the
-- governed generation fact by country & asset type. It reads the SAME governed base
-- table, so the pipeline output inherits Unity Catalog governance.
CREATE MATERIALIZED VIEW alp_generation_rollup
COMMENT 'ALP data-eng demo: synthetic generation rollup by country & asset type.'
AS SELECT country_code, asset_type,
          sum(generation_mwh)            AS total_mwh,
          round(avg(availability_pct),1) AS avg_availability_pct,
          count(*)                       AS readings
   FROM {catalog}.generation.generation_daily
   GROUP BY country_code, asset_type;
"""


def ensure_schema(w, wid) -> None:
    ok, err = C.run_sql(w, f"CREATE SCHEMA IF NOT EXISTS {C.CATALOG}.{C.DATAENG_SCHEMA} "
                           "COMMENT 'ALP data-eng demo outputs (Lakeflow pipeline)'", wid, catalog=None)
    print(f"schema {C.CATALOG}.{C.DATAENG_SCHEMA}: {'OK' if ok else 'ERR ' + str(err)}")


def ensure_source(w) -> str:
    me = w.current_user.me().user_name
    folder = f"/Users/{me}/{C.DATAENG_WS_DIR}"
    w.workspace.mkdirs(folder)
    nb_path = f"{folder}/alp_generation_rollup"
    w.workspace.upload(nb_path, SOURCE_SQL.format(catalog=C.CATALOG).encode("utf-8"),
                       language=WS.Language.SQL, format=WS.ImportFormat.SOURCE, overwrite=True)
    print(f"source notebook: {nb_path}")
    return nb_path


def ensure_pipeline(w, nb_path: str) -> str:
    name = C.DATAENG_PIPELINE_NAME
    existing = next((p for p in w.pipelines.list_pipelines(filter=f"name LIKE '{name}'")
                     if p.name == name), None)
    lib = [P.PipelineLibrary(notebook=P.NotebookLibrary(path=nb_path))]
    if existing:
        pid = existing.pipeline_id
        # update() REPLACES the spec: carry over the compute cap + usage policy that
        # driver/60 attaches, otherwise re-running this driver silently drops them
        cur = w.pipelines.get(pid).spec
        w.pipelines.update(pipeline_id=pid, name=name, serverless=True, catalog=C.CATALOG,
                           schema=C.DATAENG_SCHEMA, libraries=lib, development=True, continuous=False,
                           serverless_compute_id=cur.serverless_compute_id, usage_policy_id=cur.usage_policy_id)
        print(f"pipeline updated: {name} ({pid})")
    else:
        pid = w.pipelines.create(name=name, serverless=True, catalog=C.CATALOG,
                                 schema=C.DATAENG_SCHEMA, libraries=lib, development=True,
                                 continuous=False).pipeline_id
        print(f"pipeline created: {name} ({pid})")
    # update_permissions is ADDITIVE (merges) — it keeps the creator's IS_OWNER, unlike
    # set_permissions which replaces the whole ACL and demands exactly one owner.
    acl = [P.PipelineAccessControlRequest(group_name=r, permission_level=PIPELINE_LEVEL[lvl])
           for r, lvl in C.DATAENG_ROLE_LEVEL.items()]
    w.pipelines.update_permissions(pipeline_id=pid, access_control_list=acl)
    print("  pipeline ACL:", {r: PIPELINE_LEVEL[lvl].value for r, lvl in C.DATAENG_ROLE_LEVEL.items()})
    release_orphaned_mv(w, pid)
    return pid


def release_orphaned_mv(w, pid: str) -> None:
    """A table can be managed by only one pipeline. If the output MV still belongs to
    another pipeline (e.g. the workspace was recreated and the old pipeline is gone),
    drop it so this pipeline recreates it on its next run (the data is derived)."""
    fq = f"{C.CATALOG}.{C.DATAENG_SCHEMA}.alp_generation_rollup"
    try:
        owner_pid = w.tables.get(fq).pipeline_id
    except Exception:
        return  # not created yet
    if owner_pid and owner_pid != pid:
        ok, err = C.run_sql(w, f"DROP MATERIALIZED VIEW IF EXISTS {fq}", C.warehouse_id(w))
        print(f"  {fq} was managed by another pipeline ({owner_pid}) -> "
              + ("dropped; the next run recreates it" if ok else f"DROP failed: {err}"))


def ensure_job(w, pid: str) -> int:
    name = C.DATAENG_JOB_NAME
    task = J.Task(task_key="refresh_rollup", pipeline_task=J.PipelineTask(pipeline_id=pid))
    existing = next((j for j in w.jobs.list(name=name) if (j.settings and j.settings.name) == name), None)
    if existing:
        jid = existing.job_id
        # reset() replaces settings: keep driver/60's policy. The API echoes it back under the
        # legacy name settings.budget_policy_id (settings.usage_policy_id comes back empty).
        cs = w.jobs.get(jid).settings
        keep = cs.usage_policy_id or cs.budget_policy_id
        w.jobs.reset(job_id=jid, new_settings=J.JobSettings(name=name, tasks=[task], max_concurrent_runs=1,
                                                            usage_policy_id=keep))
        print(f"job updated: {name} ({jid})")
    else:
        jid = w.jobs.create(name=name, tasks=[task], max_concurrent_runs=1).job_id
        print(f"job created: {name} ({jid})")
    acl = [J.JobAccessControlRequest(group_name=r, permission_level=JOB_LEVEL[lvl])
           for r, lvl in C.DATAENG_ROLE_LEVEL.items()]
    w.jobs.update_permissions(job_id=jid, access_control_list=acl)   # additive; keeps IS_OWNER
    print("  job ACL:", {r: JOB_LEVEL[lvl].value for r, lvl in C.DATAENG_ROLE_LEVEL.items()})
    return jid


def main() -> int:
    w = C.ws(); wid = C.warehouse_id(w)
    ensure_schema(w, wid)
    nb = ensure_source(w)
    pid = ensure_pipeline(w, nb)
    ensure_job(w, pid)
    print("\nDATAENG ASSETS: done. Pipeline + Job created (not run) with differentiated per-role "
          "RBAC — alp_role_generation MANAGE, alp_role_heating RUN, alp_role_cross_domain VIEW.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
