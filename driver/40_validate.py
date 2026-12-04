"""40 · Validate. Automated metadata/evidence checks (run as admin — no role
tokens needed), then prints the interactive per-role outcome runbook.

Run: python driver/40_validate.py
"""
from __future__ import annotations
import json
import sys
import _common as C

ASSUMER = "roles/group.assumer"
results = []


def check(name, cond, detail=""):
    results.append((bool(cond), name, detail))
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


def main() -> int:
    w = C.ws(); a = C.acct(); wid = C.warehouse_id(w); acc = a.config.account_id
    print("== Identity ==")
    names = {g.display_name for g in a.groups.list(attributes="id,displayName")}
    for g in C.MEMBER_GROUPS + C.ROLE_GROUPS:
        check(f"group exists: {g}", g in names)
    for member, role in C.PAIRS:
        rid = C.group_id(a, role)
        rs = a.access_control.get_rule_set(name=f"accounts/{acc}/groups/{rid}/ruleSets/default", etag="")
        wired = any(x.role == ASSUMER and f"groups/{member}" in (x.principals or []) for x in (rs.grant_rules or []))
        check(f"ASSUME wired: {member} -> {role}", wired)

    # least-privilege workspace entitlement per role (SQL access vs Consumer access)
    wscim = {g.get("displayName"): [e.get("value") for e in g.get("entitlements", [])]
             for g in w.api_client.do("GET", "/api/2.0/preview/scim/v2/Groups",
                                      query={"count": "500"}).get("Resources", [])}
    for role in C.ROLE_GROUPS:
        check(f"{role} entitlement = {C.ROLE_ENTITLEMENTS[role]}",
              set(wscim.get(role, [])) == set(C.ROLE_ENTITLEMENTS[role]))

    print("== Governance ==")
    ok, rows = C.run_sql(w, "SELECT schema_name, table_name FROM "
                            f"{C.CATALOG}.information_schema.column_tags WHERE tag_name='{C.GOVERNED_TAG}'", wid)
    tagged = {f"{r[0]}.{r[1]}" for r in rows} if ok else set()
    check("governed tag on generation.country_code", "generation.generation_daily" in tagged)
    check("governed tag on heating.country_code", "heating.heating_consumption" in tagged)
    for t in (C.GEN_TABLE, C.HEAT_TABLE):
        ok, rows = C.run_sql(w, f"SHOW EFFECTIVE POLICIES ON TABLE {t}", wid)
        has = ok and any(r[0] == C.POLICY_NAME for r in rows)
        check(f"ABAC row filter effective on {t.split('.')[-1]}", has)
    # entitlement (mapping) table keyed on the assumed role: exists + expected rows
    ok, rows = C.run_sql(w, f"SELECT role_name, country_code FROM {C.CATALOG}.{C.ENTITLEMENT_TABLE}", wid)
    got = {(r[0], r[1]) for r in rows} if ok else set()
    want = {(role, c) for role, cs in C.ROLE_COUNTRY_ENTITLEMENTS.items() for c in cs}
    check("entitlement table has expected per-role rows", got == want, "" if got == want else f"got={sorted(got)}")
    # the row-filter function owner needs EXPLICIT USE CATALOG (definer-context lookup of the table)
    me = w.current_user.me().user_name
    ok, rows = C.run_sql(w, f"SHOW GRANTS `{me}` ON CATALOG {C.CATALOG}", wid)
    check("row-filter owner has explicit USE CATALOG (definer lookup)",
          ok and any(r[0] == me and r[1] == "USE CATALOG" for r in rows))
    ok, rows = C.run_sql(w, f"SHOW EFFECTIVE POLICIES ON TABLE {C.GEN_TABLE}", wid)
    check("ABAC column mask effective on generation_daily", ok and any(r[0] == C.MASK_POLICY_NAME for r in rows))
    ok, rows = C.run_sql(w, f"SELECT column_name FROM {C.CATALOG}.information_schema.column_tags "
                            f"WHERE tag_name='{C.CONFIDENTIAL_TAG}'", wid)
    check("confidential tag on site_name", ok and any(r[0] == 'site_name' for r in rows))
    # catalog ownership hardening: owner must NOT be the `_workspace_admins_*` system group
    # (which would make every workspace admin see the catalog). driver/20 reassigns it.
    ok, rows = C.run_sql(w, "SELECT catalog_owner FROM system.information_schema.catalogs "
                            f"WHERE catalog_name='{C.CATALOG}'", wid)
    owner = rows[0][0] if ok and rows else ""
    check("catalog not owned by _workspace_admins_ system group (hidden from workspace admins)",
          bool(owner) and not owner.startswith("_workspace_admins_"), owner)
    # entitlement table is protected by LEAST PRIVILEGE (roles have no grant on it; they
    # reach it only via the definer-rights filter) — NOT by a row filter. It must carry NO
    # row filter: the geo filter READS it, so giving it RLS makes a nested chain
    # (generation_daily filter -> reads role_country_entitlements filter) that UC rejects for
    # the 3 targeted roles (UNSUPPORTED_NESTED_ROW_OR_COLUMN_ACCESS_POLICY, 0A000) — breaking
    # every role's SELECT. Invisible to an admin query, so guard it here explicitly.
    ok, rows = C.run_sql(w, f"SELECT filter_name FROM {C.CATALOG}.information_schema.row_filters "
                            "WHERE table_schema='gov' AND table_name='role_country_entitlements'", wid)
    check("entitlement table has NO row filter (avoids unsupported nested RLS)",
          ok and len(rows) == 0, "" if (ok and len(rows) == 0) else str(rows))
    ok, rows = C.run_sql(w, f"SHOW GRANTS ON TABLE {C.CATALOG}.{C.ENTITLEMENT_TABLE}", wid)
    role_grants = {(r[0], r[1]) for r in rows if r[0] in C.ROLE_GROUPS} if ok else set()
    check("entitlement table not granted to role groups (reached only via definer-rights filter)",
          ok and not role_grants, str(sorted(role_grants)))

    print("== Grants (least privilege) ==")
    def grantees(table):
        ok, rows = C.run_sql(w, f"SHOW GRANTS ON TABLE {table}", wid)
        return {(r[0], r[1]) for r in rows} if ok else set()  # (principal, action)
    g_gen, g_heat = grantees(C.GEN_TABLE), grantees(C.HEAT_TABLE)
    check("alp_role_generation SELECT on generation", ("alp_role_generation", "SELECT") in g_gen)
    check("alp_role_heating SELECT on heating", ("alp_role_heating", "SELECT") in g_heat)
    check("alp_role_cross_domain SELECT on both",
          ("alp_role_cross_domain", "SELECT") in g_gen and ("alp_role_cross_domain", "SELECT") in g_heat)
    check("member groups have NO direct SELECT on generation",
          not any(p in C.MEMBER_GROUPS and act == "SELECT" for p, act in g_gen))

    print("== Genie (two single-domain spaces) ==")
    spaces = {(s.title or ""): s.space_id for s in (getattr(w.genie.list_spaces(), "spaces", None) or [])}
    for spec in C.GENIE_SPACES:
        sid = spaces.get(spec["title"])
        check(f"Genie space exists: {spec['title']}", sid is not None, sid or "")
        if sid:
            acl = w.api_client.do("GET", f"/api/2.0/permissions/genie/{sid}")
            runners = {x.get("group_name") for x in acl.get("access_control_list", [])
                       if any(p.get("permission_level") == "CAN_RUN" for p in x.get("all_permissions", []))}
            check(f"CAN_RUN = {spec['roles']} on '{spec['title']}'", set(spec["roles"]) == runners & set(C.ROLE_GROUPS))

    print("== Discover domains ==")
    dom_tags = {d.tag_key for d in w.domains.list_domains()}
    for t in C.DOMAIN_TAGS:
        check(f"domain exists: {t}", t in dom_tags)
    ok, rows = C.run_sql(w, "SELECT table_name, tag_name FROM "
        f"{C.CATALOG}.information_schema.table_tags WHERE tag_name LIKE 'ALP Energy%'", wid)
    asset_tags = {(r[0], r[1]) for r in rows} if ok else set()
    # every TABLE/VIEW asset (fact tables, sites dimension, certified metric views)
    # carries its subdomain tag — so new assets can't silently miss the domain mapping
    for tag, assets in C.DOMAIN_ASSETS.items():
        for kind, name in assets:
            if kind == "SCHEMA":
                continue
            leaf = name.split(".")[-1]
            check(f"{leaf} assigned to its domain", (leaf, tag) in asset_tags)

    print("== Shared asset + Pages ==")
    g_shared = grantees(f"{C.CATALOG}.{C.SHARED_TABLE}")
    check("shared country_reference SELECT for all 3 roles",
          all((r, "SELECT") in g_shared for r in C.ROLE_GROUPS))
    ok, rows = C.run_sql(w, "SELECT DISTINCT tag_name FROM "
        f"{C.CATALOG}.information_schema.table_tags WHERE table_name='country_reference'", wid)
    stags = {r[0] for r in rows} if ok else set()
    check("shared table tagged into BOTH subdomains", {C.DOMAIN_GEN_TAG, C.DOMAIN_HEAT_TAG} <= stags)

    my_res = {f"domains/{d.domain_id}" for d in w.domains.list_domains() if d.tag_key in C.DOMAIN_TAGS}
    pages = list(C.knowledge_pages(w, my_res))
    pub = {p.get("display_name") for p in pages if p.get("state") == "PUBLISHED"}
    for titles in C.PAGES_BY_DOMAIN.values():
        for t in titles:
            check(f"page published: {t}", t in pub)
    check("no duplicate pages", len(pages) == sum(len(v) for v in C.PAGES_BY_DOMAIN.values()))

    print("== Ontology: sites dimension, PK/FK, comments ==")
    ok, rows = C.run_sql(w, f"SELECT count(*) FROM {C.ASSET_TABLE}", wid)
    check("asset_reference has 8 sites", ok and rows and int(rows[0][0]) == 8, str(rows[0][0]) if ok and rows else "")
    ok, rows = C.run_sql(w, f"SELECT constraint_type, count(*) FROM {C.CATALOG}.information_schema.table_constraints "
                            "WHERE constraint_type IN ('PRIMARY KEY','FOREIGN KEY') GROUP BY constraint_type", wid)
    ct = {r[0]: int(r[1]) for r in rows} if ok else {}
    check("2 RELY primary keys (country_reference, asset_reference)", ct.get("PRIMARY KEY", 0) >= 2, str(ct))
    check("3 RELY foreign keys (country x2, site_id)", ct.get("FOREIGN KEY", 0) >= 3, str(ct))
    ok, rows = C.run_sql(w, f"SELECT count(*) FROM {C.CATALOG}.information_schema.columns "
                            "WHERE table_schema='generation' AND table_name='generation_daily' "
                            "AND comment IS NOT NULL AND comment <> ''", wid)
    check("generation_daily columns are commented", ok and rows and int(rows[0][0]) >= 7, str(rows[0][0]) if ok and rows else "")

    print("== Ontology: certified metric views ==")
    for mv in (C.GEN_METRIC_VIEW, C.HEAT_METRIC_VIEW):
        schema, short = mv.split(".")[1], mv.split(".")[2]
        meas = "`Total Generation MWh`" if schema == "generation" else "`Total Consumption MWh`"
        ok, rows = C.run_sql(w, f"SELECT MEASURE({meas}) FROM {mv}", wid)
        check(f"metric view queryable via MEASURE(): {short}", ok and len(rows) > 0)
        ok, rows = C.run_sql(w, f"SELECT tag_value FROM {C.CATALOG}.information_schema.table_tags "
                                f"WHERE schema_name='{schema}' AND table_name='{short}' AND tag_name='{C.CERT_TAG}'", wid)
        check(f"metric view certified: {short}", ok and any(r[0] == 'certified' for r in rows))
        ok, rows = C.run_sql(w, f"SHOW GRANTS ON VIEW {mv}", wid)
        g = {(r[0], r[1]) for r in rows} if ok else set()
        check(f"SELECT granted to {C.METRIC_VIEW_ROLES[mv]} on {short}",
              all((r, "SELECT") in g for r in C.METRIC_VIEW_ROLES[mv]))

    print("== AI/BI dashboard (on the certified metric views) ==")
    try:
        names = {d.display_name for d in w.lakeview.list()
                 if d.lifecycle_state is None or getattr(d.lifecycle_state, "value", "") != "TRASHED"}
        check(f"dashboard exists: {C.DASHBOARD_NAME}", C.DASHBOARD_NAME in names)
    except Exception as e:
        check(f"dashboard exists: {C.DASHBOARD_NAME}", False, repr(e)[:80])

    print("== Compute governance (optional; run driver/60_compute_governance.py) ==")
    try:
        pols = {p.name: p.policy_id for p in w.cluster_policies.list()}
    except Exception as e:
        pols = {}; print(f"  [INFO] cluster policies unreadable: {repr(e)[:80]}")
    if not any(C.compute_policy_name(r) in pols for r in C.ROLE_GROUPS):
        print("  [INFO] compute-governance module not deployed (optional) — skipping its checks.")
    else:
        # one cluster policy per role: exists + CAN_USE scoped to THAT role only + carries alp_role tag
        for role in C.ROLE_GROUPS:
            name = C.compute_policy_name(role); pid = pols.get(name)
            check(f"compute policy exists: {name}", pid is not None, pid or "")
            if not pid:
                continue
            acl = w.api_client.do("GET", f"/api/2.0/permissions/cluster-policies/{pid}")
            cp_runners = {x.get("group_name") for x in acl.get("access_control_list", [])
                          if any(p.get("permission_level") == "CAN_USE" for p in x.get("all_permissions", []))}
            # `admins` (workspace admins) always has implicit CAN_USE — expected. The scope
            # we enforce: this role IS granted and NO OTHER demo role is (so tagging stays per-role).
            other_roles = set(C.ROLE_GROUPS) - {role}
            check(f"compute policy CAN_USE scoped to {role} (not other demo roles)",
                  role in cp_runners and not (other_roles & cp_runners), str(sorted(cp_runners)))
            defn = json.loads(w.cluster_policies.get(policy_id=pid).definition or "{}")
            want_tag = C.COMPUTE_ROLE_TAG_VALUES[role]
            check(f"compute policy stamps {C.COMPUTE_ROLE_TAG_KEY}={want_tag}",
                  defn.get(f"custom_tags.{C.COMPUTE_ROLE_TAG_KEY}", {}).get("value") == want_tag)
        # serverless usage policies (Preview) — exist, carry alp_role, assigned to THAT role
        try:
            by_name = {p.policy_name: p for p in a.budget_policy.list()}
            for role in C.ROLE_GROUPS:
                nm = C.serverless_usage_policy_name(role); p = by_name.get(nm)
                check(f"serverless usage policy exists: {nm}", p is not None, p.policy_id if p else "")
                if not p:
                    continue
                tags = {t.key: t.value for t in (p.custom_tags or [])}
                check(f"usage policy tags {C.COMPUTE_ROLE_TAG_KEY}={C.COMPUTE_ROLE_TAG_VALUES[role]}",
                      tags.get(C.COMPUTE_ROLE_TAG_KEY) == C.COMPUTE_ROLE_TAG_VALUES[role], str(tags))
                rs = a.access_control.get_rule_set(
                    name=f"accounts/{acc}/budgetPolicies/{p.policy_id}/ruleSets/default", etag="")
                users = {pr for r in (rs.grant_rules or []) if r.role == "roles/budgetPolicy.user" for pr in r.principals}
                check(f"usage policy assigned to {role} only", users == {f"groups/{role}"}, str(sorted(users)))
        except Exception as e:
            print(f"  [INFO] serverless usage policy check skipped: {repr(e)[:80]}")
        # per-role budgets (account; alerting) — informational: a shared account can hit the
        # 1,000-active-budgets ceiling, so a missing budget is reported, not failed
        try:
            names = {x.display_name for x in a.budgets.list()}
            for role in C.ROLE_GROUPS:
                nm = C.budget_name(role); ok_b = nm in names
                print(f"  [{'PASS' if ok_b else 'INFO'}] budget alert present: {nm}"
                      + ("" if ok_b else "  (not counted — e.g. account budget limit reached)"))
        except Exception as e:
            print(f"  [INFO] budget check skipped: {repr(e)[:80]}")
        # serverless limits — per-role rate-limited objects (Beta) + gated defaults (GA)
        def _runners(cid):
            sacl = w.api_client.do("GET", f"/api/2.0/permissions/serverless-compute/{cid}")
            return {x.get("group_name") for x in sacl.get("access_control_list", [])
                    if x.get("group_name") != "admins"
                    and any(p.get("permission_level") in ("CAN_USE", "CAN_MANAGE") for p in x.get("all_permissions", []))}
        try:
            svc = w.serverless_compute_service
            automated = {p.display_name: p for p in svc.list_compute_policies()}
            for role, (name, size) in C.SERVERLESS_RATE_LIMITED.items():
                obj = automated.get(name)
                got = (obj.as_dict().get("allowed_compute_products", {}).get("automated", {})
                       .get("per_workload_max", {}).get("t_shirt_size")) if obj else None
                check(f"rate-limited serverless '{name}' sized {size.split('_')[-1]}", got == size, str(got))
                if obj:
                    r = _runners(obj.compute_policy_id)
                    check(f"'{name}' usable by {role} only", r == {role}, str(sorted(r)))
            # the generation-owned DataEng pipeline/job really run on that role's cap + usage policy
            gen_obj = automated.get(C.SERVERLESS_RATE_LIMITED["alp_role_generation"][0])
            gen_pol = next((p for p in a.budget_policy.list()
                            if p.policy_name == C.serverless_usage_policy_name("alp_role_generation")), None)
            pl = next((x for x in w.pipelines.list_pipelines() if x.name == C.DATAENG_PIPELINE_NAME), None)
            if pl and gen_obj and gen_pol:
                sp = w.pipelines.get(pl.pipeline_id).spec
                check("DataEng pipeline on generation cap + usage policy",
                      sp.serverless_compute_id == gen_obj.compute_policy_id and sp.usage_policy_id == gen_pol.policy_id,
                      f"compute={sp.serverless_compute_id} policy={sp.usage_policy_id}")
                jb = next(iter(w.jobs.list(name=C.DATAENG_JOB_NAME)), None)
                if jb:
                    eff = w.jobs.get(jb.job_id).effective_usage_policy_id   # the policy actually applied
                    check("DataEng job on generation usage policy", eff == gen_pol.policy_id, str(eff))
            dflt = automated.get("Default Automated Compute")
            if dflt:
                r = _runners(dflt.compute_policy_id)
                check("Default Automated Compute (uncapped) not open to All Users / roles",
                      r == set(C.SERVERLESS_DEFAULT_AUTOMATED_USERS), str(sorted(r)))
            inter = next((s for s in svc.list() if s.name == "Default Interactive Compute"), None)
            if inter:
                r = _runners(inter.serverless_compute_id)
                check("Default Interactive Compute limited to notebook persona(s)",
                      r == set(C.SERVERLESS_DEFAULT_INTERACTIVE_USERS), str(sorted(r)))
        except Exception as e:
            print(f"  [INFO] serverless limits check skipped: {repr(e)[:80]}")

    print("== Data engineering assets (optional; run driver/70_dataeng_assets.py) ==")
    try:
        pl = next((p for p in w.pipelines.list_pipelines(filter=f"name LIKE '{C.DATAENG_PIPELINE_NAME}'")
                   if p.name == C.DATAENG_PIPELINE_NAME), None)
    except Exception as e:
        pl = None; print(f"  [INFO] pipelines unreadable: {repr(e)[:80]}")
    if pl is None:
        print("  [INFO] data-eng module not deployed (optional) — skipping its checks.")
    else:
        check(f"pipeline exists: {C.DATAENG_PIPELINE_NAME}", True, pl.pipeline_id)
        pacl = w.api_client.do("GET", f"/api/2.0/permissions/pipelines/{pl.pipeline_id}")
        pgrp = {x.get("group_name"): {q.get("permission_level") for q in x.get("all_permissions", [])}
                for x in pacl.get("access_control_list", []) if x.get("group_name")}
        pexp = {"MANAGE": "CAN_MANAGE", "RUN": "CAN_RUN", "VIEW": "CAN_VIEW"}
        for r, lvl in C.DATAENG_ROLE_LEVEL.items():
            check(f"pipeline {pexp[lvl]} for {r}", pexp[lvl] in pgrp.get(r, set()))
        job = next((j for j in w.jobs.list(name=C.DATAENG_JOB_NAME)
                    if (j.settings and j.settings.name) == C.DATAENG_JOB_NAME), None)
        check(f"job exists: {C.DATAENG_JOB_NAME}", job is not None, str(job.job_id) if job else "")
        if job:
            jacl = w.api_client.do("GET", f"/api/2.0/permissions/jobs/{job.job_id}")
            jgrp = {x.get("group_name"): {q.get("permission_level") for q in x.get("all_permissions", [])}
                    for x in jacl.get("access_control_list", []) if x.get("group_name")}
            jexp = {"MANAGE": "CAN_MANAGE", "RUN": "CAN_MANAGE_RUN", "VIEW": "CAN_VIEW"}
            for r, lvl in C.DATAENG_ROLE_LEVEL.items():
                check(f"job {jexp[lvl]} for {r}", jexp[lvl] in jgrp.get(r, set()))

    npass = sum(1 for ok, *_ in results if ok)
    print(f"\nMETADATA CHECKS: {npass}/{len(results)} passed.")

    print("""
== Interactive access-outcome checks (run in the UI role switcher) ==
These prove the live outcomes and cannot be scripted headlessly on this CLI
(role assumption for a user is interactive). Run sql/10_persona_queries.sql
after assuming each role. Expected:
  alp_role_generation  : generation OK (BE/DE/FR/NL); heating -> INSUFFICIENT_PERMISSIONS
  alp_role_heating     : heating OK (BE/DE/FR/NL); generation -> INSUFFICIENT_PERMISSIONS
  alp_role_cross_domain: both OK but FR+BE ONLY (gen 28 / heat 18); session_user() = 'alp_role_cross_domain'

Genie (interactive): each domain role opens ITS space and gets an answer; the
cross-domain role uses Genie One ("Ask Genie") to query across both domains and
gets FR+BE only. Genie runs as the active role, so the ABAC filter applies.

Ontology (interactive): in a domain Genie space or Genie One, ask a KPI question
that uses the certified metric view, e.g. "capacity factor by asset type" or
"total generation by country". The answer is computed from the metric views
generation.generation_metrics / heating.heating_metrics via MEASURE(), and the
cross-domain role still sees FR+BE only (the metric view inherits the base-table
geo filter). Then open the published dashboard "ALP Energy KPIs (Governed)":
it renders the SAME certified measures, published with INDIVIDUAL data permission
(run-as-viewer) so each viewer sees only their governed slice (cross-domain = FR+BE;
a single-domain role sees its own domain, the other domain's tiles are empty).
""")
    return 0 if npass == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
