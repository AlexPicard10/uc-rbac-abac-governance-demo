"""60 · Compute & cost governance (OPTIONAL — complements the UC *data* governance).

Three controls, all ADDITIVE / non-destructive by default. Cost attribution is PER
ROLE: one policy per role group, each stamping a distinct `alp_role` tag, scoped to
that role group only — so system.billing.usage.custom_tags can split spend by role.

  (a) Compute (cluster) policies      [GA]      — ONE per role group. Each enforces the
      common tags + alp_role=<role> on CLASSIC compute, so every cluster a role creates
      is auto-tagged for that role (+ cost guardrails). CAN_USE is granted to the matching
      role group ONLY.
  (b) Serverless usage/budget policies [Preview] — ONE per role group, stamping the same
      per-role tags onto SERVERLESS usage (notebooks/jobs/pipelines/apps). Degrades
      gracefully if the preview/permission isn't available on the account.
  (c) Serverless compute access control [GA]    — grants the role groups CAN_USE on the
      built-in Default Interactive / Default Automated Compute. ADDITIVE by default (All
      Users left intact). Set DEMO_RESTRICT_SERVERLESS=1 to tighten to the role groups + you.
      (This is access control, not tagging — the Default serverless compute is shared, so
      serverless per-role *tagging* comes from the budget policies in (b).)

Run:  python driver/60_compute_governance.py
Env:  DEMO_RESTRICT_SERVERLESS=1   restrict Default serverless compute to role groups + current user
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


# (b) Serverless usage / budget policies — one per role (Public Preview) ------
def ensure_serverless_usage_policies(a, w) -> None:
    acc = a.config.account_id
    base = f"/api/2.1/accounts/{acc}/budget-policies"
    try:
        listing = a.api_client.do("GET", base) or {}
    except Exception as e:
        print(f"(b) serverless usage policies SKIPPED (Preview off / no permission on account): {repr(e)[:140]}")
        return
    by_name = {p.get("policy_name"): p for p in (listing.get("policies") or listing.get("budget_policies") or [])}
    for legacy in C.LEGACY_SERVERLESS_USAGE_NAMES:
        if legacy in by_name:
            try:
                a.api_client.do("DELETE", f"{base}/{by_name[legacy].get('policy_id')}")
                print(f"(b) removed legacy serverless usage policy: {legacy}")
            except Exception as e:
                print(f"(b) legacy serverless policy delete WARN: {repr(e)[:100]}")
    for role in C.ROLE_GROUPS:
        name = C.serverless_usage_policy_name(role)
        if name in by_name:
            print(f"(b) serverless usage policy exists: {name} ({by_name[name].get('policy_id','')})")
            continue
        tags = [{"key": k, "value": v} for k, v in C.compute_tags_for_role(role).items()]
        body = {"policy": {"policy_name": name, "custom_tags": tags,
                           "binding_workspace_ids": [w.get_workspace_id()]},
                "request_id": str(uuid.uuid4())}
        try:
            r = a.api_client.do("POST", base, body=body) or {}
            print(f"(b) serverless usage policy created: {name} ({r.get('policy_id','')})")
            print(f"    -> grant this policy's CAN_USE to {role} (UI: Account > Usage > Budget policies) "
                  "so that role's serverless usage is attributed to it.")
        except Exception as e:
            print(f"(b) serverless usage policy '{name}' SKIPPED: {repr(e)[:140]}")


# (c) Serverless compute access control --------------------------------------
def ensure_serverless_access(w) -> None:
    svc = getattr(w, "serverless_compute_service", None)
    if svc is None:
        print("(c) serverless access control: SDK service unavailable — grant CAN_USE on "
              "'Default Interactive/Automated Compute' in the UI (see examples/compute-policies/).")
        return
    restrict = os.environ.get("DEMO_RESTRICT_SERVERLESS") == "1"
    try:
        computes = list(svc.list())
    except Exception as e:
        print(f"(c) serverless access control: list failed ({repr(e)[:90]}) — set it in the UI.")
        return
    me = w.current_user.me().user_name
    for c_ in computes:
        cid = getattr(c_, "serverless_compute_id", None) or getattr(c_, "id", None)
        cname = getattr(c_, "name", None) or cid
        if not cid:
            continue
        if restrict:
            # replace ACL: role groups + current user (so the presenter keeps access); drops All Users
            acl = [iam.AccessControlRequest(group_name=r, permission_level=iam.PermissionLevel.CAN_USE)
                   for r in C.ROLE_GROUPS]
            acl.append(iam.AccessControlRequest(user_name=me, permission_level=iam.PermissionLevel.CAN_MANAGE))
            try:
                w.permissions.set(request_object_type="serverless-compute",
                                  request_object_id=cid, access_control_list=acl)
                print(f"(c) serverless RESTRICTED to role groups + {me} on '{cname}' (All Users removed)")
            except Exception as e:
                print(f"(c) serverless restrict WARN on '{cname}': {repr(e)[:110]}")
        else:
            acl = [iam.AccessControlRequest(group_name=r, permission_level=iam.PermissionLevel.CAN_USE)
                   for r in C.ROLE_GROUPS]
            try:
                w.permissions.update(request_object_type="serverless-compute",
                                     request_object_id=cid, access_control_list=acl)
                print(f"(c) serverless CAN_USE -> role groups on '{cname}' (additive; All Users intact)")
            except Exception as e:
                print(f"(c) serverless grant WARN on '{cname}': {repr(e)[:110]}")
    if not restrict:
        print("    Set DEMO_RESTRICT_SERVERLESS=1 to gate serverless to the role groups only.")


def main() -> int:
    w = C.ws(); a = C.acct()
    print("== (a) Compute (cluster) policies, one per role [GA] ==");    ensure_cluster_policies(w)
    print("== (b) Serverless usage/budget policies, one per role [Preview] =="); ensure_serverless_usage_policies(a, w)
    print("== (c) Serverless compute access control [GA] ==");          ensure_serverless_access(w)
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
