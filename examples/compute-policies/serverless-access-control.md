# Serverless compute access control (GA)

Gate **who can run serverless** by setting permissions on the built-in serverless compute
objects **Default Interactive Compute** and **Default Automated Compute**. By default every
user has `CAN_USE`; a workspace admin tightens that to specific groups.

`driver/60_compute_governance.py` does this **additively** (grants the demo role groups
`CAN_USE`, leaves All Users intact) so you can't lock yourself out. To actually restrict, run it
with `DEMO_RESTRICT_SERVERLESS=1`, or do it by hand as below.

### Find the compute object id

```python
from databricks.sdk import WorkspaceClient
w = WorkspaceClient(profile="alp-gov")
for c in w.serverless_compute_service.list():
    print(c.name, c.serverless_compute_id, c.is_default)
```

### Restrict CAN_USE to specific groups (Permissions API)

`PUT /api/2.0/permissions/serverless-compute/{serverless_compute_id}` — a **replace**; omit the
`users` (All Users) group to remove broad access. Keep an admin so you can revert.

```json
{
  "access_control_list": [
    { "group_name": "alp_role_generation",  "permission_level": "CAN_USE" },
    { "group_name": "alp_role_heating",     "permission_level": "CAN_USE" },
    { "group_name": "alp_role_cross_domain","permission_level": "CAN_USE" },
    { "user_name": "you@example.com",   "permission_level": "CAN_MANAGE" }
  ]
}
```

> Rate limits for serverless (autoscale caps on jobs/pipelines) are a separate, **Beta** control
> — see "Manage serverless compute" in the Databricks docs.
