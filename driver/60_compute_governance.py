"""60 · Compute & cost governance (OPTIONAL — complements the UC *data* governance).

Three controls, all ADDITIVE / non-destructive by default. Cost attribution is PER
ROLE: one policy per role group, each stamping a distinct `alp_role` tag, scoped to
that role group only — so system.billing.usage.custom_tags can split spend by role.

  (a) Compute (cluster) policies      [GA]      — ONE per role group. Each enforces the
      common tags + alp_role=<role> on CLASSIC compute, so every cluster a role creates
      is auto-tagged for that role (+ cost guardrails). CAN_USE is granted to the matching
      role group ONLY.
  (b) Serverless usage policies [Preview] — ONE per role group, ASSIGNED to that role
      (roles/budgetPolicy.user), stamping the per-role tags onto SERVERLESS usage
      (notebooks/jobs/pipelines/apps/serving). TAGGING / attribution only — not a cap.
  (c) Serverless LIMITS per role:
      - rate-limited automated compute [Beta] — one admin-sized object per role
        (generation=Medium ~120 DBU/h, heating=Small ~60 DBU/h per workload), CAN_USE to
        that role only. Created in the UI (no SDK create); found here by name.
      - access control [GA] — the UNCAPPED defaults are gated: Default Automated = admins
        only (roles must use their capped object); Default Interactive = generation only.
        All Users removed. Set DEMO_SERVERLESS_OPEN=1 to leave the defaults open.
  (d) The generation-owned DataEng pipeline/job run on generation's cap + usage policy.
  No native per-group $ cap exists for compute: budgets ALERT (account console), they
  don't block; rate limits are per workload, not aggregate.

Run:  python driver/60_compute_governance.py
Env:  DEMO_SERVERLESS_OPEN=1   keep Default serverless compute open to All Users
"""
from __future__ import annotations
import json, os, sys, uuid
import _common as C
from databricks.sdk.service import iam


# (a) Compute (cluster) policies — one per role ------------------------------
def cluster_policy_definition(role: str) -> str:
    """Databricks Cluster Policy Definition Language: attribute path -> rule."""
    d = {
        # cost guardrail: idle clusters self-terminate within 2h (default 30m)
        "autotermination_minutes": {"type": "range", "maxValue": 120, "defaultValue": 30},
        # governance guardrail: UC-compliant access modes only
        "data_security_mode": {"type": "allowlist",
                               "values": ["USER_ISOLATION", "SINGLE_USER"],
                               "defaultValue": "USER_ISOLATION"},
    }
    # fixed custom tags (common + alp_role) -> every cluster under this policy is auto-tagged
    for k, v in C.compute_tags_for_role(role).items():
        d[f"custom_tags.{k}"] = {"type": "fixed", "value": v}
    return json.dumps(d)


def ensure_cluster_policies(w) -> None:
    existing = {p.name: p for p in w.cluster_policies.list()}
    # drop legacy flat-tag single policy if present
    for legacy in C.LEGACY_COMPUTE_POLICY_NAMES:
        if legacy in existing:
            w.cluster_policies.delete(policy_id=existing[legacy].policy_id)
            print(f"(a) removed legacy compute policy: {legacy}")
    existing = {p.name: p for p in w.cluster_policies.list()}
    for role in C.ROLE_GROUPS:
        name, definition = C.compute_policy_name(role), cluster_policy_definition(role)
        if name in existing:
            pid = existing[name].policy_id
            w.cluster_policies.edit(policy_id=pid, name=name, definition=definition)
            print(f"(a) compute policy updated: {name} ({pid})")
        else:
            pid = w.cluster_policies.create(name=name, definition=definition).policy_id
            print(f"(a) compute policy created: {name} ({pid})")
        # CAN_USE to the MATCHING role group only -> that role's clusters carry its tag
        acl = [iam.AccessControlRequest(group_name=role, permission_level=iam.PermissionLevel.CAN_USE)]
        try:
            w.cluster_policies.set_permissions(cluster_policy_id=pid, access_control_list=acl)
            print(f"    CAN_USE -> {role}  (tag {C.COMPUTE_ROLE_TAG_KEY}={C.COMPUTE_ROLE_TAG_VALUES[role]})")
        except Exception as e:
            print(f"    set_permissions WARN: {repr(e)[:120]}")


# (b) Serverless usage policies — one per role, assigned to that role (Public Preview)
#     Tags every serverless workload of the role (notebooks/jobs/pipelines/apps/serving)
#     with alp_role=<role> -> per-role cost attribution in system.billing.usage.
#     A role assigned exactly ONE policy gets it applied automatically.
def ensure_serverless_usage_policies(a, w) -> dict:
    from databricks.sdk.service.billing import BudgetPolicy
    from databricks.sdk.service.compute import CustomPolicyTag
    out = {}
    try:
        by_name = {p.policy_name: p for p in a.budget_policy.list()}
    except Exception as e:
        print(f"(b) serverless usage policies SKIPPED (Preview off / no permission): {repr(e)[:140]}")
        return out
    ws_id = w.get_workspace_id()
    for role in C.ROLE_GROUPS:
        name = C.serverless_usage_policy_name(role)
        tags = [CustomPolicyTag(key=k, value=v) for k, v in C.compute_tags_for_role(role).items()]
        try:
            if name in by_name:
                pol = by_name[name]; pid = pol.policy_id
                bound = [int(x) for x in (pol.binding_workspace_ids or [])]
                if bound and ws_id not in bound:
                    # e.g. the workspace was recreated: rebind to THIS workspace (drop stale ids)
                    pol.binding_workspace_ids = [ws_id]
                    a.budget_policy.update(policy_id=pid, policy=pol)
                    print(f"(b) serverless usage policy REBOUND to workspace {ws_id}: {name} (was {bound})")
                else:
                    print(f"(b) serverless usage policy exists: {name} ({pid})")
            else:
                pid = a.budget_policy.create(policy=BudgetPolicy(policy_name=name, custom_tags=tags,
                                             binding_workspace_ids=[ws_id]), request_id=str(uuid.uuid4())).policy_id
                print(f"(b) serverless usage policy created: {name} ({pid})")
        except Exception as e:
            print(f"(b) serverless usage policy '{name}' SKIPPED: {repr(e)[:140]}"); continue
        out[role] = pid
        # assign: the role group is a policy USER (manager stays the creator)
        rs_name = f"accounts/{a.config.account_id}/budgetPolicies/{pid}/ruleSets/default"
        try:
            rs = a.access_control.get_rule_set(name=rs_name, etag="")
            rules = [r for r in (rs.grant_rules or []) if r.role != "roles/budgetPolicy.user"]
            rules.append(iam.GrantRule(role="roles/budgetPolicy.user", principals=[f"groups/{role}"]))
            a.access_control.update_rule_set(name=rs_name, rule_set=iam.RuleSetUpdateRequest(
                name=rs_name, etag=rs.etag, grant_rules=rules))
            print(f"    assigned (User) -> {role}  (tags {C.COMPUTE_ROLE_TAG_KEY}={C.COMPUTE_ROLE_TAG_VALUES[role]})")
        except Exception as e:
            print(f"    assign WARN: {repr(e)[:120]}")
    return out


# (c) Serverless compute LIMITS per role: rate-limited objects + gated defaults ----
def _set_acl(w, cid, groups, label):
    acl = [iam.AccessControlRequest(group_name=g, permission_level=iam.PermissionLevel.CAN_USE) for g in groups]
    w.permissions.set(request_object_type="serverless-compute", request_object_id=cid, access_control_list=acl)
    print(f"(c) {label}: CAN_USE -> {groups or 'admins only'}")


def ensure_serverless_limits(w) -> dict:
    """Per-role rate-limited automated compute (Beta) + restrict the uncapped defaults.
    Set DEMO_SERVERLESS_OPEN=1 to leave the defaults open to All Users (additive mode)."""
    svc = w.serverless_compute_service
    automated = {p.display_name: p for p in svc.list_compute_policies()}
    interactive = {s.name: s for s in svc.list()}
    capped = {}
    for role, (name, size) in C.SERVERLESS_RATE_LIMITED.items():
        obj = automated.get(name)
        if not obj:
            print(f"(c) MISSING rate-limited compute '{name}' — create it in the UI: Compute > Serverless > "
                  f"Create serverless compute > Name='{name}', Size={size.split('_')[-1].title()} "
                  "(needs Previews > 'Serverless Compute Rate Limit'), then re-run.")
            continue
        capped[role] = obj.compute_policy_id
        _set_acl(w, obj.compute_policy_id, [role], f"'{name}' (per-workload cap)")
    if os.environ.get("DEMO_SERVERLESS_OPEN") == "1":
        print("(c) DEMO_SERVERLESS_OPEN=1 -> default serverless objects left open to All Users.")
        return capped
    if "Default Automated Compute" in automated:
        _set_acl(w, automated["Default Automated Compute"].compute_policy_id,
                 C.SERVERLESS_DEFAULT_AUTOMATED_USERS, "'Default Automated Compute' (uncapped; All Users removed)")
    if "Default Interactive Compute" in interactive:
        _set_acl(w, interactive["Default Interactive Compute"].serverless_compute_id,
                 C.SERVERLESS_DEFAULT_INTERACTIVE_USERS, "'Default Interactive Compute' (notebooks; All Users removed)")
    return capped


# (d) Put the generation-owned pipeline + job on that role's cap + usage policy --
def attach_dataeng_to_generation(w, capped: dict, usage: dict) -> None:
    from databricks.sdk.service import jobs
    role = "alp_role_generation"
    obj, pol = capped.get(role), usage.get(role)
    if not (obj and pol):
        print("(d) skip: generation cap or usage policy missing"); return
    p = next((x for x in w.pipelines.list_pipelines() if x.name == C.DATAENG_PIPELINE_NAME), None)
    if p:
        spec = w.pipelines.get(p.pipeline_id).spec
        d = {k: getattr(spec, k) for k in spec.__dataclass_fields__
             if getattr(spec, k) is not None and k not in ("id", "budget_policy_id")}
        d.update(serverless_compute_id=obj, usage_policy_id=pol)
        w.pipelines.update(pipeline_id=p.pipeline_id, **d)
        print(f"(d) pipeline '{C.DATAENG_PIPELINE_NAME}' -> capped compute + usage policy ({role})")
    j = next(iter(w.jobs.list(name=C.DATAENG_JOB_NAME)), None)
    if j:
        w.jobs.update(job_id=j.job_id, new_settings=jobs.JobSettings(usage_policy_id=pol))
        print(f"(d) job '{C.DATAENG_JOB_NAME}' -> usage policy ({role})")


# (e) Per-role budgets with e-mail alert (account-level; alerting, not blocking) ----
def ensure_role_budgets(a, w) -> None:
    from databricks.sdk.service import billing as b
    me = w.current_user.me().user_name
    try:
        existing = {x.display_name: x for x in a.budgets.list()}
    except Exception as e:
        print(f"(e) budgets SKIPPED (no permission?): {repr(e)[:140]}"); return
    ws_id = w.get_workspace_id()
    for role in C.ROLE_GROUPS:
        name, usd = C.budget_name(role), C.BUDGET_MONTHLY_USD[role]
        if name in existing:
            bud = existing[name]; bid = bud.budget_configuration_id
            wsc = bud.filter.workspace_id if bud.filter else None
            if wsc and ws_id not in [int(x) for x in (wsc.values or [])]:
                # workspace recreated: a budget's filter is immutable ("Delete and recreate the
                # budget instead") -> delete it here and fall through to the create below
                a.budgets.delete(budget_id=bid)
                print(f"(e) budget bound to old workspace {wsc.values} -> deleted, recreating: {name}")
            else:
                print(f"(e) budget exists: {name} ({bid})")
                continue
        budget = b.CreateBudgetConfigurationBudget(
            display_name=name,
            filter=b.BudgetConfigurationFilter(
                workspace_id=b.BudgetConfigurationFilterWorkspaceIdClause(
                    operator=b.BudgetConfigurationFilterOperator.IN, values=[ws_id]),
                tags=[b.BudgetConfigurationFilterTagClause(key=C.COMPUTE_ROLE_TAG_KEY,
                      value=b.BudgetConfigurationFilterClause(operator=b.BudgetConfigurationFilterOperator.IN,
                                                              values=[C.COMPUTE_ROLE_TAG_VALUES[role]]))]),
            alert_configurations=[b.CreateBudgetConfigurationBudgetAlertConfigurations(
                time_period=b.AlertConfigurationTimePeriod.MONTH,
                trigger_type=b.AlertConfigurationTriggerType.CUMULATIVE_SPENDING_EXCEEDED,
                quantity_type=b.AlertConfigurationQuantityType.LIST_PRICE_DOLLARS_USD,
                quantity_threshold=str(usd),
                action_configurations=[b.CreateBudgetConfigurationBudgetActionConfigurations(
                    action_type=b.ActionConfigurationType.EMAIL_NOTIFICATION, target=me)])])
        try:
            r = a.budgets.create(budget=budget)
            print(f"(e) budget created: {name} — ${usd}/month on {C.COMPUTE_ROLE_TAG_KEY}="
                  f"{C.COMPUTE_ROLE_TAG_VALUES[role]} -> e-mail {me} ({r.budget.budget_configuration_id})")
        except Exception as e:
            print(f"(e) budget '{name}' SKIPPED: {repr(e)[:160]}")


def main() -> int:
    w = C.ws(); a = C.acct()
    print("== (a) Compute (cluster) policies, one per role [GA] ==");    ensure_cluster_policies(w)
    print("== (b) Serverless usage policies, one per role [Preview] ==");  usage = ensure_serverless_usage_policies(a, w)
    print("== (c) Serverless limits: per-role rate-limited compute [Beta] + gated defaults [GA] ==")
    capped = ensure_serverless_limits(w)
    print("== (d) DataEng pipeline/job on the generation cap + usage policy ==")
    attach_dataeng_to_generation(w, capped, usage)
    print("== (e) Per-role budgets with e-mail alert (alerting, not blocking) ==")
    ensure_role_budgets(a, w)
    print("\nCOMPUTE GOVERNANCE: done. Each role has its own compute policy stamping "
          f"{C.COMPUTE_ROLE_TAG_KEY}=<role> (+ {', '.join(C.COMPUTE_TAGS)}), so spend splits per role in "
          "system.billing.usage.custom_tags. Attribution query:\n"
          "  SELECT custom_tags.alp_role, sku_name, SUM(usage_quantity) dbus\n"
          "  FROM system.billing.usage\n"
          "  WHERE custom_tags.alp_cost_center = 'alp-governance-demo'\n"
          "  GROUP BY 1, 2 ORDER BY 3 DESC;")
    return 0


if __name__ == "__main__":
    sys.exit(main())
