"""60 · Compute & cost governance (OPTIONAL — complements the UC *data* governance).

Three controls, all ADDITIVE / non-destructive by default:

  (a) Compute (cluster) policy        [GA]      — enforces fixed custom_tags + cost
      guardrails on CLASSIC compute, so every cluster created under it is auto-tagged
      and auto-terminates. CAN_USE is granted to the demo role groups.
  (b) Serverless usage/budget policy  [Preview] — auto-stamps the same tags onto
      SERVERLESS usage (notebooks/jobs/pipelines/apps) so spend shows up in
      system.billing.usage.custom_tags for attribution. Degrades gracefully if the
      preview isn't enabled on the account.
  (c) Serverless compute access control [GA]    — grants the role groups CAN_USE on the
      built-in Default Interactive / Default Automated Compute. By default this is
      ADDITIVE (All Users access is left intact, so you can't lock yourself out).
      Set DEMO_RESTRICT_SERVERLESS=1 to tighten access to the role groups + you only.

Run:  python driver/60_compute_governance.py
Env:  DEMO_RESTRICT_SERVERLESS=1   restrict Default serverless compute to role groups + current user
"""
from __future__ import annotations
import json, os, sys, uuid
import _common as C
from databricks.sdk.service import iam


# (a) Compute (cluster) policy ----------------------------------------------
def cluster_policy_definition() -> str:
    """Databricks Cluster Policy Definition Language: attribute path -> rule."""
    d = {
        # cost guardrail: idle clusters self-terminate within 2h (default 30m)
        "autotermination_minutes": {"type": "range", "maxValue": 120, "defaultValue": 30},
        # governance guardrail: UC-compliant access modes only
        "data_security_mode": {"type": "allowlist",
                               "values": ["USER_ISOLATION", "SINGLE_USER"],
                               "defaultValue": "USER_ISOLATION"},
    }
    # fixed custom tags -> every cluster created under this policy is auto-tagged
    for k, v in C.COMPUTE_TAGS.items():
        d[f"custom_tags.{k}"] = {"type": "fixed", "value": v}
    return json.dumps(d)


def ensure_cluster_policy(w) -> None:
    name, definition = C.COMPUTE_POLICY_NAME, cluster_policy_definition()
    existing = next((p for p in w.cluster_policies.list() if p.name == name), None)
    if existing:
        w.cluster_policies.edit(policy_id=existing.policy_id, name=name, definition=definition)
        pid = existing.policy_id; print(f"(a) compute policy updated: {name} ({pid})")
    else:
        pid = w.cluster_policies.create(name=name, definition=definition).policy_id
        print(f"(a) compute policy created: {name} ({pid})")
    acl = [iam.AccessControlRequest(group_name=r, permission_level=iam.PermissionLevel.CAN_USE)
           for r in C.ROLE_GROUPS]
    try:
        w.cluster_policies.set_permissions(cluster_policy_id=pid, access_control_list=acl)
        print(f"    CAN_USE -> {C.ROLE_GROUPS}")
    except Exception as e:
        print(f"    set_permissions WARN: {repr(e)[:120]}")


# (b) Serverless usage / budget policy (Public Preview) ----------------------
def ensure_serverless_usage_policy(a, w) -> None:
    name = C.SERVERLESS_USAGE_POLICY
    acc = a.config.account_id
    tags = [{"key": k, "value": v} for k, v in C.COMPUTE_TAGS.items()]
    base = f"/api/2.1/accounts/{acc}/budget-policies"
    try:
        listing = a.api_client.do("GET", base) or {}
        policies = listing.get("policies") or listing.get("budget_policies") or []
        found = next((p for p in policies if p.get("policy_name") == name), None)
        if found:
            print(f"(b) serverless usage policy exists: {name} ({found.get('policy_id','')})")
            return
        body = {"policy": {"policy_name": name, "custom_tags": tags,
                           "binding_workspace_ids": [w.get_workspace_id()]},
                "request_id": str(uuid.uuid4())}
        r = a.api_client.do("POST", base, body=body) or {}
        print(f"(b) serverless usage policy created: {name} ({r.get('policy_id','')})")
    except Exception as e:
        print(f"(b) serverless usage policy SKIPPED (Preview may be off on this account): {repr(e)[:140]}")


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
    print("== (a) Compute (cluster) policy [GA] ==");              ensure_cluster_policy(w)
    print("== (b) Serverless usage/budget policy [Preview] =="); ensure_serverless_usage_policy(a, w)
    print("== (c) Serverless compute access control [GA] ==");   ensure_serverless_access(w)
    print("\nCOMPUTE GOVERNANCE: done. Classic compute is auto-tagged + guardrailed; serverless "
          "usage is tagged for attribution; serverless access is scoped to the role groups.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
