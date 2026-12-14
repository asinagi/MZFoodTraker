# BACKEND_HANDOFF: applying only the backend changes (trend-v2.0 to trend-v2.2)

This handoff is for a team member who runs their own server and wants to take only the backend changes from main.
It covers the backend changes made after `feat/mz-news-app` branched from main at `e81a212`.

- Repository: `asinagi/MZFoodTraker`
- Backend changes up to: main `e65acb6` (trend-v2.2)
- Final integrated main: the backend commits above, then the frontend integration commits `d94929a` and `1a996a0`, then this document's commit.
- Data and the frontend are not covered here.
- This document holds no secrets. Settings and environment variables appear by name only.

## 1. Backend commits and changed files

| Commit | Content | Backend files |
|---|---|---|
| `429d3d6` | trend-v2.0 daily evaluation, lifecycle and public TOP lists (F02–F06, F08) | `food_trends/{trend_v2,trend_schema,trend_settings,trend_worker,trend_public,trend_admin,trend_http,app_api,api,oracle_execution}.py`, `static/{index.html,style.css,trend_v2_admin.js}`, `docs/app-api/*`, tests |
| `1ed607f` | A failed observation read stops the step instead of being treated as "not observed" | `food_trends/trend_v2.py`, `tests/test_trend_v2.py` |
| `14ec756` | Each evaluated day records the settings it was evaluated with | `food_trends/trend_v2.py`, `tests/test_trend_v2.py` |
| `59e37ab` (mixed) | Backend part only: the detail `v2.days` covers 30 → 90 days | `food_trends/trend_public.py`, `docs/app-api/openapi.*` (the rest is `frontend/`) |
| `e677d03` | trend-v2.1: new foods enter quickly, the probe→approval observation fix, D 60 | `food_trends/{trend_v2,trend_settings,trend_public,food_observations,oracle_observations}.py`, `docs/app-api/openapi.*`, `tests/test_trend_v2.py` |
| `e65acb6` | trend-v2.2: brands, stores, ingredients, food types, recipes and ways of eating can be trend subjects (entity type = metadata) | `food_trends/{trend_v2,trend_settings,trend_public,trend_admin,trend_bridge,trend_pipeline,discovery_engine,food_judge,food_lexicon}.py`, `docs/app-api/openapi.*`, `tests/test_trend_pipeline.py` |

You do not need to take these:
- `0909dc7` and `160e385`: frontend only (`frontend/`).
- `c2aaf15`: reports.
- `d94929a`: merge of the team frontend.
- `1a996a0`: serving the team app on this service's gateway (`deploy/app/gateway.py`, `Dockerfile`, `.dockerignore`, `frontend/serve.py`) plus the `apps/mz-news` connection changes.

All backend files changed from `e81a212` to `e65acb6`:

```
food_trends/api.py  food_trends/app_api.py  food_trends/food_observations.py  food_trends/oracle_execution.py
food_trends/oracle_observations.py  food_trends/trend_admin.py  food_trends/trend_http.py  food_trends/trend_public.py
food_trends/trend_schema.py  food_trends/trend_settings.py  food_trends/trend_v2.py  food_trends/trend_worker.py
food_trends/trend_bridge.py  food_trends/trend_pipeline.py  food_trends/discovery_engine.py  food_trends/food_judge.py
food_trends/food_lexicon.py
static/index.html  static/style.css  static/trend_v2_admin.js
docs/app-api/README.md  docs/app-api/openapi.json  docs/app-api/openapi.yaml
tests/test_app_contract.py  tests/test_oracle_backend.py  tests/test_trend_oracle.py  tests/test_trend_v2.py  tests/test_trend_worker.py
tests/test_trend_pipeline.py
```

## 2. Detection, tracking and ranking algorithms

### trend-v2.0 (`429d3d6`, `trend_v2.py`)

**Scope and timing.** Only approved foods (`food_entities.status='ACTIVE'`) are evaluated. The trend worker's `v2` step runs hourly. It evaluates each completed KST day once, 6 hours after the day ends (`grace_hours`).

**Observation protocol.** The unit is a food's own Instagram hashtag searches.
- If the union of the read spans covers the whole day, the day is `COMPLETE`, and its value is the number of distinct posts published that day.
- If only part of the day was read, the day is `LIMITED`: there is no value, only a lower bound.
- If nothing was read, the day is `NOT_OBSERVED`.
- `null` is never 0.

**Components (0–100, fixed scales).**

| Component | Definition | Needs |
|---|---|---|
| P (popularity) | `100·ln(1+x7)/ln(1001)`, where x7 is the 7-day post count | ≥ 5 COMPLETE days out of 7 |
| G (growth) | Last 3 days vs. the 3 days before | 6 consecutive COMPLETE days with the same query set |
| A (acceleration) | Change in growth | 9 such days |
| B (diffusion) | Independent channels and outlets | — |
| R (recency) | Evidence age, half-life 72 h | — |
| S (sustain) | Share of read days with ≥ 3 posts over the last 14 days | ≥ 7 read days |

**Scores.**
- Detection: `D = .10P + .40G + .20A + .15B + .10R + .05S`.
- Tracking: `T = .40P + .15G + .05A + .10B + .10R + .20S`.
- If any component is null, the score is null.

**Rising gate.**
- The food is verified.
- At least 3 posts in the previous 3 days and at least 10 in the last 3.
- An increase of at least 25%.
- Spread over at least 2 of the 3 days.
- `D ≥ rising_min_detection`.

**Sustained.** A food enters after 3 consecutive days with P ≥ 60 and 7-day posts ≥ 20. It stays while P ≥ 40 and 7-day posts ≥ 10.

**Lifecycle.**
- States: ACTIVE, COOLING, DORMANT, with hysteresis.
- COOLING is searched every 6 h and DORMANT every 168 h.
- A DORMANT food that comes back starts a new episode.

**Public lists (`tr_top_snapshots`).**
- `rising` is ranked by D; `sustained` by P.
- At most 10 items each. The lists are disjoint and never padded.
- Rank changes compare against the last snapshot of an earlier day.

### trend-v2.1 (`e677d03`, `POLICY_VERSION='trend-v2.1'`)

**1. Reusing observations from before approval.** One `query_id` stands for one search spec. The planner's hash covers the source, account, hashtag, page limits and versions, but not the kind. So a candidate probe and an approved food that search the same hashtag share one `query_id`.

- `food_observations._probe_run` decides by the kind stored in `planner_queries`, and that kind stays at the first one recorded (`PROBE`). Before this fix, a food's own search after approval could be treated as a probe run, so it produced no food mentions.
  - Fixed: a run whose job maps to a tracking target is that food's own search.
  - `PROBE_ONLY_EXCLUSION` changes in the same way.
- When an alias is approved, `apply_entity_changes` re-links the posts from the probe search of exactly that hashtag (`parameters.q == normalize_tag(alias)`). It uses the same exact-caption-hashtag mention rule.
- `trend_v2.load_observations` also reads runs of the same `query_id` from before the food's first own run of that query (`pre_approval: true`).
  - It never reads them after that point, so there is no double counting.
  - Completeness still comes from the same protocol (`protocol_days`).
- If a food has an approved alias or food change from the last 48 h that the core has not reprocessed yet, that food waits one cycle (`pending_entity_foods`). This stops it from writing days once from incomplete mentions.

**2. Rising D threshold 75 → 60.**
- In production from 12-09 to 12-13, every other gate passed on these days, and D was the only blocker:
  - 약과 12-09 and 12-10: +53%, D 72.1 and 73.7.
  - 버터떡 12-11 and 12-12: +28% and +38%, D 70.4 and 70.8.
  - 탕후루 12-13: +42%, D 69.3.
- On flat days D sits around 40–67, and the increase gate blocks those days.

**3. New-interest rising (`rising_basis = NEW_INTEREST`).** This applies only when the food has no 6-day comparison yet (G is null because the window is incomplete or the query set changed), and only to new or returning foods (fewer than 6 COMPLETE days in the last 9). All of these must hold:
- The last `new_min_days` (3) days are COMPLETE with the same query set.
- Their total is at least `new_min_posts_3d` (30).
- At least `new_min_active_days` (2) of them have posts.
- `R ≥ new_min_recency` (50).
- The new-interest score `detection_new` (P on those 3 days, B and R, with the D weights) is at least `rising_min_detection` (60).

`growth_rate` stays null: this is a size of new interest, not a growth claim. A food that is already sustained does not take this path.

**4. Early sustained entry (`sustained_basis = EARLY`).** For a new food that has no P yet (fewer than 5 read days), a day counts toward entry based on the median of its last 3 read days. Entry still needs 3 consecutive days, so a single viral spike cannot enter.

**5. Order in the rising list.**
- Items confirmed by growth (`GROWTH`) come first, ordered by D.
- New-interest items come next, ordered by `detection_new`.
- The two scores are never compared with each other.

**6. Re-evaluation.**
- A `tr_food_state` row with a different `policy_version` is replayed from scratch under v2.1, from its first observation or 45 days back, whichever is later.
- v2.0's `tr_food_days`, snapshots and events stay as they are; the key includes `policy_version`.
- The worker does this automatically on its first `v2` step after deploy. No manual command is needed.

### trend-v2.2 (`e65acb6`, `POLICY_VERSION='trend-v2.2'`)

The tracked subject may be a food, a product, a brand, a store, an ingredient, a food type, a recipe or a way of eating. The type is metadata and is never a reason to drop a subject.

**1. Discovery (`food_judge` v2, `discovery_engine`, `trend_pipeline`).**
- Food brands and specific food stores are kept as candidates (class `BRAND` / `RESTAURANT`, confidence 40) instead of being rejected by rule.
- Still excluded as before:
  - distribution platforms: convenience stores, marts, department stores, delivery and shopping apps (`food_lexicon.PLATFORMS`);
  - short Latin tokens (fyp, asmr …);
  - a place, generic word or food name plus a shop word (부산카페, 디저트카페, 머랭롤맛집).
- A term rejected only by the old rule returns to `NLP_FILTERED` when it is now a BRAND or RESTAURANT. LLM or admin rejections stay.
- An LLM-judged BRAND/RESTAURANT with a food category is watched (`WATCHLIST`) instead of rejected.

**2. Approval (`trend_admin`, `trend_bridge`).**
- `entity_type` accepts `FOOD, FOOD_PRODUCT, INGREDIENT, BRAND, STORE, RESTAURANT, FOOD_TYPE, RECIPE, METHOD`.
- In the core:
  - brand, store, food type and method become `FOOD_CONCEPT`;
  - recipe becomes `DISH`;
  - the finer type stays on the approval (`tr_terms.override_json.entity_type`).

**3. Evaluation.**
- Each tracked subject gets `entity_type`:
  - from the approval's override, else the LLM's type, else the rule class;
  - for a food approved in the core only, from its core kind.
- A `BRAND` or `STORE` enters the rising list only on a measured rise (`GROWTH`), never on `NEW_INTEREST`. A big brand's steady volume is not a new interest.
- At most `rising_max_brand_store` (3) brands and stores per rising list. The rest stay evaluated, and the list is never padded.
- `brand_context`, for BRAND and STORE only:
  - It counts the subject's Instagram posts of the last 7 KST days, each post once.
  - It takes the share that also mention another tracked food.
  - At ≥ `brand_product_share` (0.5), with ≥ `brand_min_posts` (5) posts, the basis is `PRODUCT_DRIVEN`: the brand is mentioned because of a product. Otherwise it is `BRAND_ITSELF`.
  - The top three co-mentioned tracked foods are listed.
- Everything else, including the components and the 40% G / 20% A weights, is v2.1 unchanged. The replay on policy change works as in v2.1.

## 3. DB schema and migrations

- **trend-v2.0 (`TREND_SCHEMA_VERSION = 3`)**
  - Adds four tables: `tr_food_days` (key `food_id, day_key, policy_version`), `tr_food_state`, `tr_food_episodes` and `tr_top_snapshots`.
  - The trend worker creates them on startup with `TrendStore.migrate()`. This step only adds; it never DROPs anything.
  - The core (`MZ_APP` core tables) is untouched.
- **trend-v2.1: no DDL.**
  - Only rows change: new `tr_food_days` rows with `policy_version='trend-v2.1'`, and `tr_food_state` updated by the replay.
  - The core table changes are logic only: which runs count as probe runs, and re-linking approved alias mentions.
- **trend-v2.2: no DDL.** New `tr_food_days` rows with `policy_version='trend-v2.2'` and the replay. The rule judge's new classes take effect on the next scoring pass (`classifier_version` `food-judge-v2`).
- **Rollback.**
  - Deploying the previous code makes v2.0 read its own `policy_version` rows again.
  - A `tr_food_state` row already rewritten under v2.1 is replayed again from scratch under v2.0, because its `policy_version` differs.
  - No data needs deleting.

## 4. API differences and integration

| Before (as of the team branch) | Now (main) |
|---|---|
| `GET /api/v1/trends/rankings?source=instagram_graph&period=7d&limit=5` (single ranking) | **`GET /api/v1/trends/top?limit=10`**: two lists `data.rising` and `data.sustained`. `rankings` remains for the old frontend. |
| `GET /api/v1/foods/{id}/timeline` (representative chart) | **`GET /api/v1/foods/{id}/trend` → `data.v2.days`**: up to 90 days, each with `date, state, posts, popularity, detection, tracking, public_status` |
| `GET /api/v1/trends/lists?type=candidate_*`, `/trends/candidates/{id}` (public candidates) | **Removed from the public API.** Admin-only (`/api/trend-admin/candidate-lists`, `/api/trend-admin/candidate/{id}`). Unapproved names are never public. |
| — | `GET /api/v1/foods/{id}`: `data.freshness.last_observed_at` (UTC; show it in KST) |

**`/trends/top` fields.** Each of `data.rising` and `data.sustained` has `{status: OK|EMPTY|INSUFFICIENT_DATA, items, basis, ranked_by}`. Each item has:
- `rank`, `previous_rank`, `rank_change` and `movement` (NEW, UP, DOWN or SAME).
- `food_id` and `name`.
- `posts_7d` and `posts_7d_estimated` (true when there are fewer than 7 read days: daily mean × 7).
- `recent_72h`, `previous_72h` and `growth_rate`.
- `components` (P, G, A, B, R, S, D, T).
- `sparkline` (7 days).

v2.1 adds these fields; it removes and renames nothing:
- `rising_basis`: `GROWTH` or `NEW_INTEREST`.
- `sustained_basis`: `SEVEN_DAY` or `EARLY`.
- `new_interest_score`.
- `posts_3d`.

`data.v2` gains `rising_basis` and `sustained_basis` in the same way.

v2.2 adds, again without removing or renaming anything:
- `entity_type` on each `/trends/top` item and on `data.v2`: `FOOD | FOOD_PRODUCT | INGREDIENT | BRAND | STORE | FOOD_TYPE | RECIPE | METHOD`. `data.v2.entity_type` is null before evaluation.
- `brand_context` on `/trends/top` items:
  - `{basis: BRAND_ITSELF|PRODUCT_DRIVEN|null, posts_7d, with_other_food_share, top_foods: [{food_id, name, posts}]}`;
  - BRAND and STORE only, otherwise null.
- A frontend that ignores unknown fields keeps working.

**`growth_rate` units.**
- It is a fraction: `0.42` means +42%.
- It is null when the previous 3 days total 0, when there is no comparison, or for NEW_INTEREST.
- null means "cannot be compared"; never show it as 0.

**Frontend rules.**
- Do not compute ranks in the frontend: use `rank` as is.
- Never merge the two lists or pad either one.
- Show `EMPTY` and `INSUFFICIENT_DATA` and errors as different states.
- Show null or `NOT_OBSERVED` as a gap, not 0. A `LIMITED` day is a lower bound and has no value in `days`.
- When `previous_as_of_date` is null, the `NEW` badge may be omitted.

**Local proxy allowlist (`apps/mz-news/serve.py`).** Replace `trends/(?:rankings|lists|candidates/...)` with `trends/(?:rankings|lists|top)`, and keep `foods/{id}/trend` included. This is already applied in main's `1a996a0`.

**What the frontend uses.** On this service, main's `apps/mz-news/public/studio.js` uses:
- `trends/top?limit=10`;
- `foods?limit=20`;
- `foods/{id}`;
- `foods/{id}/trend`;
- `foods/{id}/public-supply`;
- `public-data/products/{no}`.

It makes no candidate, timeline or rankings calls.

## 5. Git commands for taking only the backend changes

Your branch (`feat/mz-news-app`) has not changed `food_trends/`, so you can bring main's backend files over as they are, path by path.

```bash
git fetch origin
git switch -c backend-trend-v2.2 feat/mz-news-app        # or your deployment branch
# Preview what changes
git diff --stat e81a212 e65acb6 -- food_trends static docs/app-api tests
# Bring in backend files only, at e65acb6 (no frontend or deploy files)
git checkout e65acb6 -- food_trends/ static/ docs/app-api/ \
  tests/test_trend_v2.py tests/test_trend_oracle.py tests/test_trend_worker.py tests/test_app_contract.py tests/test_oracle_backend.py \
  tests/test_trend_pipeline.py
# (Optional) the local proxy allowlist
git checkout 1a996a0 -- apps/mz-news/serve.py
git commit -m "backend: trend-v2.2 from main e65acb6"
```

To keep commit-level history instead, cherry-pick in this order and resolve conflicts:

```bash
git cherry-pick 429d3d6 1ed607f 14ec756
git checkout 59e37ab -- food_trends/trend_public.py docs/app-api/openapi.json docs/app-api/openapi.yaml && git commit -m "backend part of 59e37ab"
git cherry-pick e677d03 e65acb6
```

**Checks after applying.** Run these on your own server:
- `python -m unittest discover -s tests -p "test_trend_v2.py"`
- `python -m food_trends.app_contract --check`

## 6. Settings and dependencies

**Dependencies.** No change to `requirements.txt` since `e81a212`. There are no new environment variables. Leave `AUTO_APPROVAL_ENABLED` off (automatic public approval stays on hold).

**Settings (`tr_settings`, code defaults).**
- If your DB has no stored value, the defaults below apply. The `tr_settings` table on this service is empty.
- If your DB has a stored value, it overrides the default per key. Check with `SELECT setting_key, value_json FROM tr_settings WHERE setting_key LIKE 'v2%'`.
- To change a setting, use the admin `setting` action. Each change is recorded as a revision and a `SETTING_CHANGED` event, and can be rolled back.

| Key | Values |
|---|---|
| `v2` | `rising_min_detection 60` (was 75), `rising_min_previous 3`, `rising_min_recent 10`, `rising_min_increase 0.25`, `rising_min_days 2`, `p_min_days 5`, `x_ref_posts_7d 1000`, `grace_hours 6`, `backfill_days 45`, **new** `new_min_days 3`, `new_min_posts_3d 30`, `new_min_active_days 2`, `new_min_recency 50` |
| `v2` (v2.2) | **new** `new_interest_brand_store false`, `rising_max_brand_store 3`, `brand_product_share 0.5`, `brand_min_posts 5` |
| `v2_lifecycle` | `mode ON`, `sustained_enter_p 60`, `sustained_enter_posts_7d 20`, `sustained_enter_days 3`, `sustained_keep_p 40`, `sustained_keep_posts_7d 10`, `cooling_hours 6`, `dormant_hours 168`, **new** `sustained_early true` |
| `v2_detection_weights` | P .10, G .40, A .20, B .15, R .10, S .05 |
| `v2_tracking_weights` | P .40, G .15, A .05, B .10, R .10, S .20 |

**Process.**
- The trend worker (`deploy/app/trend_entry.py` → `trend_worker.py`, step `v2`) must be running.
- Alias reprocessing (`apply_entity_changes`) runs hourly in the app's maintenance loop.
- After approving a new food in admin, the flow is:
  1. The alias reprocessing runs.
  2. The food's first own search runs.
  3. The `v2` step evaluates the food. Any earlier probe days with the same query enter the evaluation together.

**Order for applying.**
1. Back up.
2. Deploy the backend.
3. On its first hourly `v2` step, the worker replays existing foods under v2.1.
4. Check `GET /api/v1/trends/top`: `policy_version` is `trend-v2.2`.
5. Then deploy the frontend.

**Approving a new subject.** If needed, use the existing admin manual approval: `POST /admin/api/trend-admin/approve` with `term_id`, `canonical_name`, `entity_type` (any trackable type above, e.g. `BRAND`), optional `aliases`, `actor_ref` and `reason`. Admin requests need the same-origin `Origin` header and the page's `X-MZ-Admin-Token`. Mind the Instagram budget: 30 unique hashtags per rolling 7 days per account (this service plans with a soft limit of 28). Each approved subject's hashtag uses one.

**Case that prompted this change.** 머랭롤 was detected as a candidate and under active candidate tracking, but it was never approved. So it had no food ID and was not evaluated by v2. On 12-15, the owner requested a manual approval through the existing procedure.
