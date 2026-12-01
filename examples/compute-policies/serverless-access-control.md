# Serverless limits per population — access control (GA) + rate limits (Beta)

Two native levers, both granted **per group** (here: per role group):

1. **Access control** on the built-in objects **Default Interactive Compute** (notebooks,
   Databricks Connect) and **Default Automated Compute** (jobs, pipelines) — *who* may run
   serverless at all. By default every user has `CAN_USE`.
2. **Rate-limited serverless compute** (Beta — enable *Previews → Serverless Compute Rate
   Limit*): admin-created automated objects with a size that caps each job/pipeline's executor
   autoscaling (Small ≈ 60, Medium ≈ 120, Large ≈ 240 DBU/h per workload). Grant `CAN_USE` per
   group, and remove the uncapped default so the group can't fall back to it.

`driver/60_compute_governance.py` applies this model (set `DEMO_SERVERLESS_OPEN=1` to leave the
defaults open):

| Object | Size | CAN_USE |
|---|---|---|
| `ALP Serverless - generation (Medium)` | Medium | `alp_role_generation` |
| `ALP Serverless - heating (Small)` | Small | `alp_role_heating` |
| Default Automated Compute | uncapped | admins only |
| Default Interactive Compute | — | `alp_role_generation` (notebook persona) |

### Create a rate-limited object (UI only — no SDK create)
Compute → Serverless → **Create serverless compute** → Name, Size → Create (type *Automated*).

### List objects (SDK)
```python
from databricks.sdk import WorkspaceClient
w = WorkspaceClient(profile="alp-gov")
for p in w.serverless_compute_service.list_compute_policies():   # automated (incl. rate-limited)
    print(p.display_name, p.compute_policy_id, p.as_dict()["allowed_compute_products"])
for s in w.serverless_compute_service.list():                    # interactive
    print(s.name, s.serverless_compute_id)
```

### Set CAN_USE (Permissions API — a **replace**)
`PUT /api/2.0/permissions/serverless-compute/{id}` — omit `users` (All Users) to remove broad
access; workspace `admins` keep an inherited `CAN_MANAGE`.
```json
{ "access_control_list": [
    { "group_name": "alp_role_heating", "permission_level": "CAN_USE" } ] }
```

### Use it from a job / pipeline
- **Pipeline**: `serverless_compute_id = <object id>` (Lakeflow editor → compute).
- **Job** serverless tasks: a job cluster with `serverless_compute.policy_id = <object id>` and
  `job_cluster_key` on each task (a `pipeline_task` uses the pipeline's setting instead).

### Caveats (docs)
- Caps apply **per workload**, not as a group aggregate; driver/REPL/GPU and MV/ST refresh costs
  aren't capped; actual usage can exceed the estimate.
- Interactive notebooks are **not** rate-limited (only gated + execution timeout).
- Access checks may **fail open** during a service disruption — not an absolute spend cap.
- No native **$ cap per group** for compute: budgets alert; they block only Unity Gateway (AI) spend.
