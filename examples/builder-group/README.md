# A non-admin "builder" group that can create things

"Create" rights on Databricks live in **three different places**, managed by different admins
and with different tools. None of them requires making the group a workspace admin.

| Layer | What it controls | Where it is managed | Tool | Who can grant |
|---|---|---|---|---|
| **Account group** | the identity itself | Account console → User management → Groups | CLI / SDK / SCIM (**not** SQL) | account admin |
| **Workspace entitlements** | which *surfaces* the group can use: notebooks/jobs UI, SQL, **cluster / pool creation** | Workspace → Settings → Identity and access → Groups → *group* → Entitlements | UI or workspace SCIM | workspace admin |
| **Unity Catalog privileges** | which *data securables* it can create: catalogs, connections, credentials, external locations, shares… | Catalog Explorer → metastore → Permissions | **SQL `GRANT … ON METASTORE`** | metastore admin |
| Object ACLs | use of a *specific* thing: a cluster policy, a warehouse, a serverless compute object, a usage policy | the object's Permissions dialog | UI / Permissions API | its manager |

> **Trap:** SQL `CREATE GROUP` exists, but it creates a **workspace-local** group — *"not
> compatible with Unity Catalog"* (docs). Always use an **account** group.

## Run
```bash
# 1) account group + workspace assignment (USER) + entitlements  — account + workspace admin
WORKSPACE_ID=<id> ACCT_PROFILE=<acct-profile> WS_PROFILE=<ws-profile> \
GROUP_NAME=platform_builders MEMBER=someone@example.com \
bash examples/builder-group/01_create_group_and_entitlements.sh
```
```sql
-- 2) Unity Catalog create privileges — metastore admin, in the SQL editor
-- examples/builder-group/02_grant_create_privileges.sql
```

## Notes
- **Ownership does the rest:** the creator owns what it creates, so `CREATE CATALOG` is enough
  to build and govern its own catalogs → schemas → tables. Use step 2 of the SQL only to let it
  build inside a catalog it doesn't own.
- `allow-cluster-create` = **unrestricted** cluster creation (also needed to create SQL warehouses
  and rate-limited serverless compute). For a tighter setup, drop it and grant `CAN_USE` on a
  **cluster policy** instead (policy-scoped creation), and cap serverless with per-group objects
  (see `driver/60_compute_governance.py`).
- Kept with platform admins on purpose: `MANAGE ALLOWLIST`, `SET SHARE PERMISSION`, the workspace
  **admin** role, and account admin.
- Not run yet as a whole on a live workspace; the CLI syntax and privilege names were checked
  against the CLI help and the docs (privileges page, `CREATE GROUP` page).
