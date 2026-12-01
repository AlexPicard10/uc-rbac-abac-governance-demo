"""Shared config + helpers for the UC RBAC + ABAC demo driver.

Profiles (override via env):
  ALP_WS_PROFILE    workspace OAuth profile   (default: alp-gov)
  ALP_ACCT_PROFILE  account  OAuth profile    (default: alp-gov-acct)
  ALP_CATALOG       demo catalog              (default: alp_governance_demo)
  ALP_WAREHOUSE_ID  pro/serverless warehouse  (default: auto-detect)

All objects created by the demo carry these names so cleanup can target ONLY them.
"""
from __future__ import annotations
import os
from databricks.sdk import WorkspaceClient, AccountClient
from databricks.sdk.service.sql import StatementState

WS_PROFILE   = os.environ.get("ALP_WS_PROFILE", "alp-gov")
ACCT_PROFILE = os.environ.get("ALP_ACCT_PROFILE", "alp-gov-acct")
CATALOG      = os.environ.get("ALP_CATALOG", "alp_governance_demo")

MEMBER_GROUPS = ["alp_generation_users", "alp_heating_users", "alp_cross_domain_users"]
ROLE_GROUPS   = ["alp_role_generation", "alp_role_heating", "alp_role_cross_domain"]
# member group -> role group it may ASSUME
PAIRS = list(zip(MEMBER_GROUPS, ROLE_GROUPS))
CROSS_ROLE = "alp_role_cross_domain"

# Least-privilege WORKSPACE entitlements per role group (SCIM values) — THREE
# DISTINCT personas, so the demo contrasts what each role can even reach:
#   generation   = Data Science & Engineering + SQL. It is the "builder" role
#                  (MANAGE on the pipeline/job), so it gets `workspace-access` ->
#                  Compute + Jobs & Pipelines are enabled (no blanket
#                  `allow-cluster-create`). It also keeps `databricks-sql-access`
#                  so the SQL-editor ABAC row-filter scenario still works.
#                  NOTE (verified live): the reference workspace is serverless-only,
#                  so All-purpose compute + Policies have no UI for anyone (admin
#                  included); the per-role cluster policies exist via the API only.
#   heating      = `databricks-sql-access` only -> SQL editor + warehouses;
#                  Compute / Jobs & Pipelines are locked in the nav.
#   cross_domain = Consumer access (`workspace-consume`) -> AI/BI dashboards +
#                  Genie One only (not even the SQL editor).
ROLE_ENTITLEMENTS = {
    "alp_role_generation":   ["workspace-access", "databricks-sql-access"],
    "alp_role_heating":      ["databricks-sql-access"],
    "alp_role_cross_domain": ["workspace-consume"],
}

GEN_TABLE  = f"{CATALOG}.generation.generation_daily"
HEAT_TABLE = f"{CATALOG}.heating.heating_consumption"

# Ontology / UC-semantics layer (sql/02): sites dimension + certified metric views.
ASSET_TABLE      = f"{CATALOG}.generation.asset_reference"      # sites/asset dimension (PK site_id)
GEN_METRIC_VIEW  = f"{CATALOG}.generation.generation_metrics"   # certified KPI layer (domain 1)
HEAT_METRIC_VIEW = f"{CATALOG}.heating.heating_metrics"         # certified KPI layer (domain 2)
CERT_TAG         = "system.certification_status"               # value 'certified' = trusted asset
# metric view -> roles granted SELECT (the base-table ABAC geo filter still applies per role)
METRIC_VIEW_ROLES = {
    GEN_METRIC_VIEW:  ["alp_role_generation", "alp_role_cross_domain"],
    HEAT_METRIC_VIEW: ["alp_role_heating", "alp_role_cross_domain"],
}
# AI/BI dashboard built on the metric views (driver/50_dashboard.py)
DASHBOARD_NAME = "ALP Energy KPIs (Governed)"

# Two single-domain Genie spaces (clean, no cross-table access warnings). The
# cross-domain scenario is run with Genie One (workspace "Ask Genie"), which also
# runs as the active role and enforces the ABAC FR filter.
GENIE_SPACES = [
    {"title": "ALP Generation Operations (Domain 1)", "table": GEN_TABLE,
     "metric_view": GEN_METRIC_VIEW,
     "roles": ["alp_role_generation", "alp_role_cross_domain"]},
    {"title": "ALP District Heating (Domain 2)", "table": HEAT_TABLE,
     "metric_view": HEAT_METRIC_VIEW,
     "roles": ["alp_role_heating", "alp_role_cross_domain"]},
]
# Older single combined space to remove if present (superseded by the two above).
LEGACY_GENIE_TITLES = ["ALP Governance Demo - Generation & Heating"]

# Unity Catalog "Discover" domains (Beta). A domain is backed by a governed tag;
# assets join a domain by carrying that tag (empty value = membership). The title
# shown in Discover is the tag_key's leaf segment.
DOMAIN_PARENT_TAG = "ALP Energy Operations"
DOMAIN_GEN_TAG    = f"{DOMAIN_PARENT_TAG}/Renewable Generation"
DOMAIN_HEAT_TAG   = f"{DOMAIN_PARENT_TAG}/District Heating"
DOMAIN_TAGS       = [DOMAIN_PARENT_TAG, DOMAIN_GEN_TAG, DOMAIN_HEAT_TAG]
# Which securables carry each subdomain tag: schema + fact table + sites dimension +
# the certified metric view. Metric views are VIEWs, so they use ALTER VIEW ... SET TAGS
# (ALTER TABLE would error on a view) — hence the explicit securable kind per asset.
DOMAIN_ASSETS = {
    DOMAIN_GEN_TAG:  [("SCHEMA", "generation"),
                      ("TABLE",  "generation.generation_daily"),
                      ("TABLE",  "generation.asset_reference"),
                      ("VIEW",   "generation.generation_metrics")],
    DOMAIN_HEAT_TAG: [("SCHEMA", "heating"),
                      ("TABLE",  "heating.heating_consumption"),
                      ("VIEW",   "heating.heating_metrics")],
}
# Shared reference table — tagged into BOTH subdomains (appears in each as a shared asset).
SHARED_TABLE = "shared.country_reference"

# UC Discover "Pages" (knowledge API /api/2.0/knowledge/pages): governed business-rule
# definitions attached to a domain, inheriting its access. Titles per domain for
# idempotency + cleanup; full markdown bodies live in 35_discover_domains.py.
PAGES_BY_DOMAIN = {
    DOMAIN_PARENT_TAG: ["Geo access rule — cross-domain sees FR + BE only"],
    DOMAIN_GEN_TAG:    ["Renewable generation metrics"],
    DOMAIN_HEAT_TAG:   ["District-heating consumption metrics"],
}
GOVERNED_TAG = "alp_country"
POLICY_NAME  = "alp_country_row_filter"
CONFIDENTIAL_TAG = "alp_confidential"            # marks columns masked by ABAC
MASK_POLICY_NAME = "alp_mask_confidential"       # tag-driven column-mask policy

# Row-filter entitlement (mapping) table, keyed on the assumed role (session_user()).
# 'ALL' = every country. Best practice: per-role row filters keyed on the assumed role.
ENTITLEMENT_TABLE = "gov.role_country_entitlements"
ROLE_COUNTRY_ENTITLEMENTS = {
    "alp_role_generation":   ["ALL"],
    "alp_role_heating":      ["ALL"],
    "alp_role_cross_domain": ["FR", "BE"],
}

# --- Compute & cost governance (driver/60_compute_governance.py) -------------
# Complementary to the UC *data* governance above: restrict/limit serverless and
# auto-tag compute for cost attribution. Attribution is PER ROLE: one cluster policy
# (+ one serverless budget policy) per role group, each stamping a distinct `alp_role`
# value, scoped (CAN_USE) to that role group only. All tags carry the `alp` trigram so
# they are trivial to find in the UI and in system.billing.usage.custom_tags.
#
# Common tags stamped on EVERY demo compute (classic via cluster policy, serverless via
# budget policy) -> surface in system.billing.usage.custom_tags.
COMPUTE_TAGS = {"alp_cost_center": "alp-governance-demo", "alp_managed_by": "alp-uc-governance-demo"}
# Per-role dimension: the tag key + the value stamped for each role group.
COMPUTE_ROLE_TAG_KEY = "alp_role"
COMPUTE_ROLE_TAG_VALUES = {
    "alp_role_generation":   "generation",
    "alp_role_heating":      "heating",
    "alp_role_cross_domain": "cross_domain",
}
# One policy per role. Names carry "ALP ... - <role>" so they sort together + are easy to find.
COMPUTE_POLICY_PREFIX   = "ALP Governance Demo Compute"
SERVERLESS_USAGE_PREFIX = "ALP Governance Demo Serverless"


def compute_policy_name(role: str) -> str:
    return f"{COMPUTE_POLICY_PREFIX} - {COMPUTE_ROLE_TAG_VALUES[role]}"


def serverless_usage_policy_name(role: str) -> str:
    return f"{SERVERLESS_USAGE_PREFIX} - {COMPUTE_ROLE_TAG_VALUES[role]}"


# Serverless RATE-LIMITED compute (Beta "Serverless Compute Rate Limit"): one admin-sized
# automated serverless compute object per role that runs jobs/pipelines. It caps each
# workload's executor autoscaling (Small ~60 / Medium ~120 DBU/h). Created in the UI
# (Compute > Serverless > Create serverless compute — no SDK create); driver/60 finds them
# by name and scopes CAN_USE. cross_domain is a Consumer (no jobs) -> no object.
SERVERLESS_RATE_LIMITED = {
    "alp_role_generation": ("ALP Serverless - generation (Medium)", "T_SHIRT_SIZE_MEDIUM"),
    "alp_role_heating":    ("ALP Serverless - heating (Small)",     "T_SHIRT_SIZE_SMALL"),
}
# Who may use the UNCAPPED built-in serverless objects (admins keep implicit CAN_MANAGE):
#   Default Automated  -> nobody but admins (roles must go through their capped object)
#   Default Interactive -> only the role that has notebooks (workspace-access persona)
# Per-role BUDGETS (account console > Usage > Budgets): monthly list-price USD threshold on
# usage tagged alp_role=<role> in this workspace -> e-mail alert to the deployer. Budgets
# ALERT, they do not block compute (block exists only for Unity Gateway budgets).
BUDGET_PREFIX = "ALP Governance Demo Budget"
BUDGET_MONTHLY_USD = {"alp_role_generation": 100, "alp_role_heating": 50, "alp_role_cross_domain": 25}


def budget_name(role: str) -> str:
    return f"{BUDGET_PREFIX} - {COMPUTE_ROLE_TAG_VALUES[role]}"


SERVERLESS_DEFAULT_AUTOMATED_USERS = []
SERVERLESS_DEFAULT_INTERACTIVE_USERS = ["alp_role_generation"]


def compute_tags_for_role(role: str) -> dict:
    """Common tags + the per-role alp_role tag (dict key->value)."""
    return {**COMPUTE_TAGS, COMPUTE_ROLE_TAG_KEY: COMPUTE_ROLE_TAG_VALUES[role]}


# Legacy single-policy names from the earlier flat-tag version — removed on redeploy + cleanup.
LEGACY_COMPUTE_POLICY_NAMES   = ["Governance Demo Compute Policy"]
LEGACY_SERVERLESS_USAGE_NAMES = ["Governance Demo Serverless Usage"]

# --- Data engineering assets (driver/70_dataeng_assets.py) -------------------
# A Lakeflow pipeline + a Job over the demo data, to DEMONSTRATE RBAC on workflow/
# compute securables. Reuse the existing role groups with DIFFERENTIATED rights so
# the demo shows "who can view / run / manage a pipeline & job". Names carry `alp`.
DATAENG_SCHEMA        = "dataeng"            # pipeline output schema (inside the demo catalog)
DATAENG_WS_DIR        = "alp_dataeng"        # workspace folder (under the user's home) for the source
DATAENG_PIPELINE_NAME = "ALP DataEng Pipeline"
DATAENG_JOB_NAME      = "ALP DataEng Job"
# Semantic right per role -> mapped to the right job/pipeline ACL level in driver/70.
DATAENG_ROLE_LEVEL = {
    "alp_role_generation":   "MANAGE",   # owns the data-eng flow of its domain: full control
    "alp_role_heating":      "RUN",      # may trigger runs, not edit
    "alp_role_cross_domain": "VIEW",     # consumer: read-only visibility
}


def ws() -> WorkspaceClient:
    return WorkspaceClient(profile=WS_PROFILE)


def acct() -> AccountClient:
    return AccountClient(profile=ACCT_PROFILE)


def warehouse_id(w: WorkspaceClient) -> str:
    """Return ALP_WAREHOUSE_ID if set, else the first pro/serverless warehouse."""
    wid = os.environ.get("ALP_WAREHOUSE_ID")
    if wid:
        return wid
    best = None
    for wh in w.warehouses.list():
        if wh.enable_serverless_compute:
            return wh.id
        best = best or wh.id
    if not best:
        raise SystemExit("No SQL warehouse found. Set ALP_WAREHOUSE_ID.")
    return best


def run_sql(w: WorkspaceClient, sql: str, wid: str, catalog: str | None = CATALOG):
    """Execute one statement; return (ok: bool, rows_or_error)."""
    r = w.statement_execution.execute_statement(
        warehouse_id=wid, statement=sql, catalog=catalog, wait_timeout="50s")
    if r.status.state != StatementState.SUCCEEDED:
        return False, (r.status.error.message if r.status and r.status.error else str(r.status.state))
    rows = r.result.data_array if (r.result and r.result.data_array) else []
    return True, rows


def split_sql(path: str) -> list[str]:
    """Split a .sql file into individual statements. Drops full-line `--` comments,
    then splits on a `;` that ends a line (optionally followed by spaces and/or an
    inline `-- comment`) — so `... VALUES (...);  -- note` still terminates cleanly.
    `$$...$$` metric-view bodies stay intact as long as they contain no `;`."""
    import re
    text = open(path, "r", encoding="utf-8").read()
    # strip full-line comments
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("--")]
    body = "\n".join(lines)
    return [s.strip() for s in re.split(r";[ \t]*(?:--[^\n]*)?(?:\n|$)", body) if s.strip()]


def group_id(a: AccountClient, name: str) -> str | None:
    for g in a.groups.list(attributes="id,displayName"):
        if g.display_name == name:
            return g.id
    return None


def knowledge_pages(w: WorkspaceClient, domains: set[str] | None = None):
    """Yield UC Discover Pages. The server-side `domain` filter is ignored, so we
    paginate and filter client-side to the given 'domains/{id}' resource names."""
    token = None
    while True:
        q = {"page_size": "100"}
        if token:
            q["page_token"] = token
        r = w.api_client.do("GET", "/api/2.0/knowledge/pages", query=q)
        batch = r.get("pages") or []
        for p in batch:
            if domains is None or p.get("domain") in domains:
                yield p
        token = r.get("next_page_token")
        if not token or not batch:
            break
