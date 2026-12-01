# Demo video — recording storyboard (shot list)

**Purpose:** a scene-by-scene script to *record* the live UC governance demo as a video. Each scene gives you **DO** (actions / click path), **PASTE** (copy-ready SQL or Genie question), **EXPECT** (what appears on screen), **SAY** (one-line narration), and **FRAME** (what must be visible for the shot). Target total: **~7 min** (core) or **~9 min** (with the optional scenes).

All data is synthetic. Everything shown is GA. The one identity move the whole demo rests on is the **top-right role switcher** (workspace/catalog name → *Assume role*) — assuming a role *replaces* your permissions with that role's only.

---

## Pre-flight (do NOT record — set up first)

- [ ] **Entitlements refreshed:** if you were already assumed as a role in the browser, drop/re-assume it (or reload) so the new 3-persona entitlements apply (`generation` = Workspace access + SQL; `heating` = SQL only; `cross_domain` = Consumer).
- [ ] **Warehouse running:** serverless/pro SQL warehouse is **Running** (first query cold-start won't stall the take).
- [ ] **Tabs open and logged in:**
  1. **SQL Editor** (on the warehouse)
  2. **Genie** — both spaces (`ALP Generation Operations`, `ALP District Heating`) + **Genie One ("Ask Genie")**
  3. **Catalog → `alp_governance_demo`** (Catalog Explorer)
  4. **Discover → Browse by domain**
  5. Published dashboard **"ALP Energy KPIs (Governed)"**
  6. **Jobs & Pipelines** and (as admin) **Compute → Serverless**
- [ ] **Switch roles ONLY with the top-right switcher.** The active role lives in the URL's `aid=` parameter — pasting/bookmarking a URL without it **silently drops you back to admin** (a dashboard then shows all four countries). After each switch, glance at the name under the workspace.
- [ ] **Open a NEW query tab after each role switch** (SQL Editor → **+** → Query). A query saved under another identity shows *"You need Databricks workspace access to view this query"* for the SQL-only role.
- [ ] **Delete earlier Genie One chats** for `alp_role_cross_domain` (left nav → Chats) — Genie One remembers past chats and otherwise opens with *"From the prior conversation…"*.
- [ ] **Refresh the dashboard** (⟳ top-right) as the cross-domain role after any data rebuild — published tiles are cached and can show stale totals.
- [ ] **Run SQL one statement at a time** (⌘↵ runs the statement under the cursor; a multi-statement paste may only run one, and a failing statement hides the earlier results).
- [ ] **Capture hygiene:** 1920×1080, browser zoom ~110 %, hide the bookmarks bar, close unrelated tabs, put the role switcher in frame on every SQL/Genie shot.
- [ ] **ABAC-in-SQL decision (Scene 4):** `alp_role_cross_domain` is **Consumer access** → *no SQL editor*. Default path shows its proof in **Genie One** (honest, no changes). If you want the crisp `28/18` + `REDACTED` in the SQL editor instead, temporarily grant it SQL access **before recording** and revert after:
  ```sql
  -- before (optional, enables the SQL-editor variant of Scene 4):
  -- (run as admin) then re-assume the role so it picks up SQL access
  --   grant via SCIM is in driver/10; or in UI: Admin → Groups → alp_role_cross_domain → Entitlements → + Databricks SQL access
  -- after recording, remove it to restore the Consumer persona.
  ```

---

## Scene 0 · Framing (20s)

- **FRAME:** Catalog Explorer on `alp_governance_demo` (schemas `generation`, `heating`, `gov`, `shared`), or the web-app title slide.
- **SAY:** *"Two data domains — renewable **generation** and district **heating** — and three groups of users. I'll prove, live, that access is enforced by the **platform**, not the app — and that the same governance carries into Genie, dashboards, and even compute."*

---

## Scene 1 · The "before" — admin sees everything (20s)

- **DO:** SQL Editor, **no role assumed** (switcher shows your own name).
- **PASTE:**
  ```sql
  SELECT country_code, count(*) AS rows
  FROM alp_governance_demo.generation.generation_daily
  GROUP BY country_code ORDER BY country_code;
  ```
- **EXPECT:** four rows — **BE, DE, FR, NL** (14 each).
- **SAY:** *"As an admin I see all four countries. Now watch what happens when I stop being an admin and become a **role**."*
- **FRAME:** result grid + the role switcher showing your own identity.

---

## Scene 2 · RBAC — assume `alp_role_generation` (45s)

- **DO:** Top-right switcher → **Assume role** → `alp_role_generation`. (New entitlement: this role has Workspace access + SQL, so the SQL editor works.)
- **PASTE (run one at a time):**
  ```sql
  SELECT session_user() AS acting_as;                    -- expect: alp_role_generation
  ```
  ```sql
  SELECT country_code, count(*) AS rows
  FROM alp_governance_demo.generation.generation_daily
  GROUP BY country_code ORDER BY country_code;           -- expect: BE, DE, FR, NL
  ```
  ```sql
  SELECT count(*) FROM alp_governance_demo.heating.heating_consumption;   -- expect: INSUFFICIENT_PERMISSIONS
  ```
- **EXPECT:** `acting_as = alp_role_generation`; generation → all four countries; heating → **INSUFFICIENT_PERMISSIONS**.
- **SAY:** *"I assumed a role and my identity is now the role itself. I still see my whole domain — all four countries — but the other domain is denied. Assuming a role **replaced** my permissions; I lost my admin reach."*
- **FRAME:** make the `session_user()` result and the red INSUFFICIENT_PERMISSIONS both visible (two separate result shots are fine).

---

## Scene 3 · RBAC — the mirror, `alp_role_heating` (25s, optional but strong)

- **DO:** Switcher → **Assume role** → `alp_role_heating`.
- **PASTE:**
  ```sql
  SELECT country_code, count(*) AS rows
  FROM alp_governance_demo.heating.heating_consumption
  GROUP BY country_code ORDER BY country_code;           -- expect: BE, DE, FR, NL
  ```
  ```sql
  SELECT count(*) FROM alp_governance_demo.generation.generation_daily;  -- expect: INSUFFICIENT_PERMISSIONS
  ```
- **EXPECT:** heating → all four; generation → **INSUFFICIENT_PERMISSIONS** (the exact inverse of Scene 2).
- **SAY:** *"Same model, mirror image: the heating role owns heating and is denied generation. Domain isolation, enforced by Unity Catalog."*

---

## Scene 4 · ABAC — cross-domain sees FR + BE only (75s)  ⭐ the punchline

**Default path — Genie One (honest Consumer flow, no changes):**
- **DO:** Switcher → **Assume role** → `alp_role_cross_domain` → open **Genie One ("Ask Genie")**.
- **PASTE (ask in turn):**
  - `Compare the capacity factor of wind versus solar for each country.`
    → **EXPECT:** only **FR** and **BE** appear (not DE/NL). Same certified metric the analysts use — now governed to this consumer.
  - `For France, compare renewable generation with district-heating consumption by month.`
    → **EXPECT:** an answer spanning **both** domains — only the cross-domain role can.
  - `Show heating consumption for Germany.`
    → **EXPECT:** **no rows** — Genie cannot exceed the role's ABAC scope.
- **SAY:** *"Same person, now the cross-domain consumer. It can touch **both** domains — but every answer is filtered to **France and Belgium only**, and it can't ask its way past that. **Which** countries comes from a single entitlement table keyed on the active role — to widen access I add one row, no new policy."*

**Optional SQL variant (crisp 28/18 + REDACTED — needs the temp SQL grant from pre-flight):**
- **PASTE:**
  ```sql
  SELECT session_user() AS acting_as;                                           -- alp_role_cross_domain
  SELECT country_code, count(*) FROM alp_governance_demo.generation.generation_daily GROUP BY 1 ORDER BY 1;  -- FR+BE = 28
  SELECT country_code, count(*) FROM alp_governance_demo.heating.heating_consumption  GROUP BY 1 ORDER BY 1;  -- FR+BE = 18
  SELECT DISTINCT site_name FROM alp_governance_demo.generation.generation_daily;      -- single value: REDACTED
  ```
- **EXPECT:** generation 28 / heating 18 (FR+BE), and `site_name` → **REDACTED** (ABAC column mask; the generation role saw real names in Scene 2).
- **FRAME:** if you did Scene 2's `SELECT DISTINCT site_name`, cut between the real names (generation) and `REDACTED` (cross-domain) for the mask contrast.

---

## Scene 5 · Ontology — analysts ask rich questions; governance holds (90s)

- **DO (a) generation analyst:** Assume `alp_role_generation` → open **"ALP Generation Operations"** Genie space.
  - `Compare the capacity factor of wind versus solar for each country.`
    → **EXPECT:** all four countries; wind ≈ 57 % vs solar ≈ 19 % (certified `generation_metrics`, joined to `asset_reference`).
  - `What's the utilization by technology, and which sites fall under the 85% availability maintenance rule?`
    → **EXPECT:** utilization → Capacity Factor (synonym), plus the maintenance rule from the governed **Page**.
- **DO (b) heating analyst:** Assume `alp_role_heating` → open **"ALP District Heating"** Genie space.
  - `Rank customer segments by total heating consumption and show each segment's share of the total.`
    → **EXPECT:** certified `heating_metrics` by Customer Segment with share-of-total.
- **DO (c) governed dashboard:** Assume `alp_role_cross_domain` → open dashboard **"ALP Energy KPIs (Governed)"**.
  - **EXPECT:** the same certified measures render **FR + BE only** (published with individual data permission / run-as-viewer).
- **SAY:** *"The ontology — domains, certified metric views, synonyms, and business-rule Pages — lets anyone ask for a KPI in plain language and get a precise, governed answer. Same measure in Genie **and** the dashboard; the cross-domain consumer still only ever sees France and Belgium."*

---

## Scene 6 · Compute & pipeline governance — persona gates the surface (60s)  ⭐ new

> **Verified live 2026-11-30 / 12-01:** this workspace is **serverless-only** — for *everyone, admin included*, All-purpose compute + **Cluster Policies** have no UI (the per-role cluster policies exist via the API only). The serverless equivalents ARE shown: **rate-limited serverless compute per role** (DO d) and **serverless usage policies per role** (DO e).

- **DO (a) as `alp_role_generation`** (the "builder" — Workspace access + SQL): look at the **left nav**, then open **Jobs & Pipelines**.
  - **EXPECT:** Compute and Jobs & Pipelines are **enabled**; the list shows **`ALP DataEng Job`** and **`ALP DataEng Pipeline`** (this role holds CAN_MANAGE on both).
- **DO (b) switch to `alp_role_heating`** (SQL only) — look at the **left nav**.
  - **EXPECT:** **Compute, Jobs & Pipelines and Visual Data Prep are greyed out with a lock** — a SQL-only persona can't open them. Switch to **`alp_role_cross_domain`** (Consumer): the whole UI collapses to the **Genie One** shell (New chat / Library / Agents / Discover). *"The entitlement persona gates which surfaces you can even reach."*
- **DO (c) back as admin:** open **`ALP DataEng Pipeline`** / **`ALP DataEng Job`** → **Permissions**.
  - **EXPECT:** per-role RBAC — generation **CAN_MANAGE**, heating **CAN_RUN** (job: CAN_MANAGE_RUN), cross-domain **CAN_VIEW**. The pipeline's derived table `dataeng.alp_generation_rollup` has 8 rows.
- **DO (d) still admin — limits per population:** **Compute → Serverless**.
  - **EXPECT:** `ALP Serverless - generation (Medium)` and `ALP Serverless - heating (Small)` (rate-limited, ~120 / ~60 DBU/h per workload). Open each → **Actions → Edit permissions** → only its role has **Can Use** → **Cancel**. Open **Default Automated Compute** → permissions: **admins only** (All Users removed — roles *must* run on their capped object); **Default Interactive Compute** → `alp_role_generation` only.
- **DO (e) admin — attribution per population:** **Settings → Compute → Serverless usage policies → Manage** → filter `ALP Governance Demo Serverless` → open `- generation` → **Tags** (`alp_role=generation`, `alp_cost_center`, `alp_managed_by`) → **Permissions**: `alp_role_generation` = User. Then **Jobs & Pipelines → ALP DataEng Pipeline → Settings**: compute = `ALP Serverless - generation (Medium)`, usage policy = `… - generation`.
- **DO (f) account console → Usage → Budgets** → search `ALP Governance Demo Budget` → open `- heating`.
  - **EXPECT:** threshold **$50/month**, **Email** when exhausted, workspace `alp-governance-demo`, tag `alp_role: heating`.
  - **(optional) billing** — after the job has run (billing lands with a few hours' delay): the attribution query below returns `alp_role = generation`.
- **SAY:** *"The same role model governs pipelines and compute, not just tables. Each population gets a serverless ceiling — generation Medium, heating Small — and can't fall back to the uncapped default. Every workload is auto-tagged with its role, so cost splits by population in the billing tables. What there isn't, natively, is a hard dollar cap per group: budgets alert, rate limits cap each workload."*
- **(optional) billing attribution — as admin:**
  ```sql
  SELECT custom_tags.alp_role, sku_name, round(sum(usage_quantity),2) AS qty
  FROM system.billing.usage
  WHERE custom_tags.alp_cost_center = 'alp-governance-demo'
  GROUP BY 1,2 ORDER BY 1,2;
  ```
  > Note: this only returns rows **after** tagged compute has actually run; on a fresh demo it may be empty — show it as *"this is how per-role cost rolls up once the policies are in use."*

---

## Scene 7 · How it works — provable in SQL (30s, optional)

- **DO:** Drop the role (or a fresh tab as admin).
- **PASTE:**
  ```sql
  SHOW EFFECTIVE POLICIES ON TABLE alp_governance_demo.generation.generation_daily;   -- row filter + column mask
  SHOW GRANTS ON TABLE alp_governance_demo.generation.generation_daily;                -- SELECT to ROLE groups only
  SELECT * FROM alp_governance_demo.gov.role_country_entitlements ORDER BY 1,2;         -- cross_domain -> FR, BE
  ```
- **EXPECT:** both tables carry the one `alp_country_row_filter` + `alp_mask_confidential`; data granted to **role** groups only; the entitlement table drives the FR/BE rule.
- **(live "change access" moment — very effective):** add Netherlands to the cross-domain role, re-ask the Genie One capacity-factor question (NL now appears), then remove it:
  ```sql
  INSERT INTO alp_governance_demo.gov.role_country_entitlements VALUES ('alp_role_cross_domain','NL');
  -- re-ask Genie One: NL now shows. Then revert:
  DELETE FROM alp_governance_demo.gov.role_country_entitlements WHERE role_name='alp_role_cross_domain' AND country_code='NL';
  ```
- **SAY:** *"Classify, tag, one policy protects every matching asset — and access changes by editing one table row. No DDL, no redeploy, provable in SQL."*

---

## Scene 8 · Takeaway (20s)

- **FRAME:** web-app recap slide, or Catalog Explorer.
- **SAY:** *"RBAC picks your active context; ABAC protects the rows and columns within it; the ontology lets anyone ask for a governed KPI in plain language — and the same role model reaches Genie, dashboards, pipelines, and compute cost. One grant model, enforced everywhere."*

---

## Quick scene index

| # | Scene | Role | ~time |
|---|-------|------|-------|
| 0 | Framing | — | 20s |
| 1 | Admin "before" | none | 20s |
| 2 | RBAC generation | `alp_role_generation` | 45s |
| 3 | RBAC heating (mirror) | `alp_role_heating` | 25s |
| 4 | ABAC FR+BE + mask ⭐ | `alp_role_cross_domain` | 75s |
| 5 | Ontology / Genie / dashboard | all three | 90s |
| 6 | Compute & pipeline ⭐ | generation vs heating | 60s |
| 7 | How it works (SQL proof) | admin | 30s |
| 8 | Takeaway | — | 20s |

**Core cut** (0,1,2,4,6,8) ≈ 4 min · **Full cut** (all) ≈ 7–9 min.
