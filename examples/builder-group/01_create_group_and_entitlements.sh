#!/usr/bin/env bash
# Create a NON-ADMIN "builder" group and give it the workspace entitlements needed to
# create things (clusters, pools, SQL warehouses, notebooks, jobs, dashboards...).
#
# Why a script and not SQL: SQL `CREATE GROUP` creates a *workspace-local* group, which
# is NOT compatible with Unity Catalog. UC grants need an ACCOUNT group, and workspace
# entitlements are set through SCIM (or the UI) — neither is a SQL statement.
# The UC privileges (CREATE CATALOG, ...) are then granted in SQL: 02_grant_create_privileges.sql
#
# Needs: account admin (steps 1-3) + workspace admin (step 4). Databricks CLI >= 1.0, jq.
# Usage:
#   WORKSPACE_ID=1234567890 ACCT_PROFILE=my-acct WS_PROFILE=my-ws \
#   GROUP_NAME=platform_builders MEMBER=someone@example.com \
#   bash examples/builder-group/01_create_group_and_entitlements.sh
set -euo pipefail
: "${WORKSPACE_ID:?set WORKSPACE_ID}" "${ACCT_PROFILE:?set ACCT_PROFILE}" "${WS_PROFILE:?set WS_PROFILE}"
GROUP_NAME="${GROUP_NAME:-platform_builders}"

# Workspace entitlements (SCIM values). Remove what the group should NOT have.
#   workspace-access           Data Science & Engineering UI: notebooks, jobs, pipelines, compute pages
#   databricks-sql-access      SQL editor, queries, dashboards, warehouses
#   allow-cluster-create       UNRESTRICTED cluster creation (also needed to create SQL warehouses
#                              and rate-limited serverless compute objects)
#   allow-instance-pool-create create instance pools
ENTITLEMENTS='["workspace-access","databricks-sql-access","allow-cluster-create","allow-instance-pool-create"]'

# 1) Account group (idempotent)
GID=$(databricks account groups list -p "$ACCT_PROFILE" -o json \
        --filter "displayName eq \"$GROUP_NAME\"" | jq -r '.[0].id // empty')
if [ -z "$GID" ]; then
  GID=$(databricks account groups create -p "$ACCT_PROFILE" -o json \
          --display-name "$GROUP_NAME" | jq -r '.id')
  echo "created account group $GROUP_NAME ($GID)"
else
  echo "account group exists: $GROUP_NAME ($GID)"
fi

# 2) Optional member
if [ -n "${MEMBER:-}" ]; then
  UID_=$(databricks account users list -p "$ACCT_PROFILE" -o json \
           --filter "userName eq \"$MEMBER\"" | jq -r '.[0].id // empty')
  [ -n "$UID_" ] || { echo "user not found in account: $MEMBER" >&2; exit 1; }
  databricks account groups patch "$GID" -p "$ACCT_PROFILE" --json "{
    \"schemas\": [\"urn:ietf:params:scim:api:messages:2.0:PatchOp\"],
    \"Operations\": [{\"op\": \"add\", \"path\": \"members\", \"value\": [{\"value\": \"$UID_\"}]}]}"
  echo "member added: $MEMBER"
fi

# 3) Assign the group to the workspace as USER (never ADMIN)
databricks account workspace-assignment update "$WORKSPACE_ID" "$GID" -p "$ACCT_PROFILE" \
  --json '{"permissions": ["USER"]}' >/dev/null
echo "assigned to workspace $WORKSPACE_ID as USER"

# 4) Entitlements (workspace SCIM; the federated group id == the account group id)
databricks api patch "/api/2.0/preview/scim/v2/Groups/$GID" -p "$WS_PROFILE" --json "{
  \"schemas\": [\"urn:ietf:params:scim:api:messages:2.0:PatchOp\"],
  \"Operations\": [{\"op\": \"replace\", \"path\": \"entitlements\",
                    \"value\": $(echo "$ENTITLEMENTS" | jq -c '[.[] | {value: .}]')}]}" >/dev/null
echo "entitlements set: $ENTITLEMENTS"
echo "next: run 02_grant_create_privileges.sql as a METASTORE ADMIN (group name: $GROUP_NAME)"
