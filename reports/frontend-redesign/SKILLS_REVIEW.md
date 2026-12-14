# Design skills and MCP servers: review (2026-12-14)

Nothing was installed or run. No npx, npm install or pip install, and no repository or settings changes. Sources: GitHub repo tarballs and raw files (read as text only), the GitHub API (metadata, latest commit, releases), the npm registry, and vendor docs pages. Versions are as seen on 2026-12-14.

## 1. Verdicts at a glance

| # | Candidate | Version / latest activity seen | License | Verdict |
|---|---|---|---|---|
| 1 | pbakaus/impeccable | main `f62fb69` (2026-12-14). Repo `package.json` and SKILL.md 4.13.8. npm `latest` 4.13.14 and `beta` 4.13.15, both published 2026-12-14. Native engine 0.1.42. | Apache-2.0 | **Reading-only reference. This is the MAIN audit checklist (section 4).** Do not run `npx impeccable install`. |
| 2 | anthropics/skills `frontend-design` | Repo main `c82f95b` (2026-12-04). Skill last changed `41bbe19` (2026-09-03). | Apache-2.0 (the skill's own LICENSE.txt) | **Reading-only reference, secondary.** Use it as build-time guidance. It must never be a co-main skill with impeccable. |
| 3 | nextlevelbuilder/ui-ux-pro-max-skill | main `dc79809` (2026-12-13). Release v2.15.0 (2026-08-13). npm `ui-ux-pro-max-cli` 2.15.0. | MIT | **Reject** |
| 4 | vercel-labs/agent-skills | main `18e8440` (2026-12-11). `web-design-guidelines` v1.1.0. | MIT (README) | **`web-design-guidelines`: reading-only reference** for a supplementary code-level pass. **All other skills: reject.** |
| 5 | microsoft/playwright-mcp | v0.0.87 (2026-12-10). main `6d2551e` (2026-12-14). | Apache-2.0 | **Reject.** It duplicates the existing Playwright setup. |
| 6 | Mobbin MCP (mobbin/mobbin-mcp-server) | Repo `61d8fe5` (2026-10-27). server.json 1.0.1. The server itself is hosted. | Config repo MIT. The service is paid. | **Reject.** MCP access requires Pro or higher. |
| 7 | ChromeDevTools/chrome-devtools-mcp | v1.16.0 (2026-12-09). main `111def7` (2026-12-14). | BSD-3-Clause per the repo LICENSE file ("The Chromium Authors"). npm metadata says Apache-2.0. | **Reject for now.** It is the only MCP worth a later conditional trial (section 2.7). |
| 8a | Figma MCP (hosted) | Hosted service, no version | Proprietary service | **Reject** |
| 8b | Refero MCP (hosted) | Hosted service | Proprietary, paid | **Reject** |

Decision in one line: take impeccable's published rules as the single audit standard and apply them by hand. Use the browser tooling the project already has (Playwright with system Chrome) to collect screenshots and computed values. Treat frontend-design and web-design-guidelines as read-only supplements. Install no MCP server now.

---

## 2. Per-candidate detail

### 2.1 impeccable (proposed main)

**What `npx impeccable install` actually does.** I read `package.json`, `cli/bin/cli.js`, `docs/CLI-CONTRACT.md`, `docs/RUNTIME-ENV.md`, the README, and the committed `.claude/` build.

1. npx fetches the npm package `impeccable`. It has no install or postinstall scripts and no dependencies. It does have an optional platform dependency, `@impeccable/cli-windows-x64@0.1.42`, which is a native Rust binary. The `bin` entry, `cli/bin/cli.js`, is a shim that finds that binary and runs it with your arguments.
2. If the platform package is missing, the shim downloads `engine-v0.1.42/impeccable-windows-x64.exe` from GitHub releases. It checks the SHA-256 against a manifest bundled in the package and fails closed. The binary goes to **`~/.impeccable/bin/0.1.42/`**, which is outside the project, with a `.verified` stamp. When the platform package is present, the shim still copies the binary into that cache.
3. The `install` verb:
   - Detects agent folders and asks whether to install for this project or globally.
   - Uses default targets `.claude` and `.agents`, so it can also create `.agents/skills/impeccable`. `--providers=claude` narrows this.
   - Downloads a signed bundle from `https://impeccable.style/api/download/bundle/universal`, which redirects to a GitHub release ZIP. It verifies an Ed25519 signature before extracting.
4. Files it writes in the project (Claude, project scope):
   - `.claude/skills/impeccable/`: SKILL.md, about 50 reference .md files, POSIX and `.cmd` launchers, live-mode browser JS, and the engine checksum list.
   - `.claude/agents/impeccable-*.md`: five subagents (asset-producer, documenter, finish-reviewer, manual-edit-applier, motion-reviewer).
   - Hooks merged into **`.claude/settings.local.json`**: SessionStart, PostToolUse on `Edit|Write` (5 s timeout), and Stop (30 s "design deep pass"). All three run the native binary.
   - With global scope, the same files go to `~/.claude/skills` and `~/.claude/settings.json` instead.
5. Files it writes outside the project: the engine cache, `~/.impeccable/config.json` (release channel and telemetry choice), and `~/.impeccable/update-check.json`. Signing in to an account adds `~/.impeccable/account/...`, with tokens kept in Windows Credential Manager.
6. Network use after install:
   - A daily update check to impeccable.style. `IMPECCABLE_NO_UPDATE_CHECK=1` turns it off.
   - New-design work fetches "visual directions" from `impeccable.style/roll`. With consent, which the agent asks for once, it also records which direction you picked.
   - `DO_NOT_TRACK=1` or `npx impeccable telemetry off` disables telemetry. `IMPECCABLE_OFFLINE=1` stops all fetches.
   - The README says project name, code and PRODUCT.md are never sent.
   - An optional OAuth account (`api.impeccable.style`) unlocks a paid "Pro" rule pack and an opt-in DESIGN.md upload. Neither is needed.
   - No token, account or payment is needed for the base product.
7. Files it writes while in use, all inside the repo: `PRODUCT.md` and `DESIGN.md` at the root, and `.impeccable/` (config, critique snapshots, screenshots, hook cache). It suggests a `.gitignore` block for these.

**What it provides.**
- 24 sub-commands:
  - Steer: bolder, quieter, distill, colorize, typeset, layout, animate, delight, overdrive.
  - Review: `critique`, `audit`.
  - Finish: polish, harden, clarify, adapt, optimize, onboard.
  - Live, generate.
  - Shape, init, document, extract.
- A deterministic detector with 63 rules (`detect --list-rules`). It scans HTML/CSS source; rules that need rendering use the installed Chrome or Edge.
- Ranked reports: `audit` scores 5 dimensions out of 20 with P0 to P3 severities. `critique` scores Nielsen's 10 heuristics out of 40, adds a cognitive-load checklist and persona walkthroughs, and requires two isolated subagents (A: design review, B: detector and browser evidence).

**Why read-only rather than installed, for this repo.**
- The hooks run on every Edit or Write in every session that shares the worktree. The README itself warns that Claude Code hooks run even when the model's own commands are denied, and that the first edit can download the engine. Concurrent sessions in this worktree make that unacceptable.
- It executes a native binary that downloads and updates itself, and makes recurring network calls.
- It releases very fast: 4.13.14 and 4.13.15 both shipped on 12-14. That makes it a moving target.
- Its workflow writes PRODUCT.md, DESIGN.md and `.impeccable/` into the repo.
- Its posture is generative ("award-winning design director", "out-of-distribution craft"). That can over-steer a data-service UI when we only want an audit.
- The rules themselves are plain markdown under Apache-2.0. A reviewer can apply them by hand. Section 4 condenses them, pinned to commit `f62fb69`.

**If it is ever approved later**, the least invasive route is a throwaway worktree:

```
npx impeccable@4.13.14 install --providers=claude --scope=project --no-hooks -y
```

run with `IMPECCABLE_OFFLINE=1 DO_NOT_TRACK=1` set. Alternatively, use only `npx impeccable@<pinned> detect <localhost URL>` against the dev server. Both still run the downloaded native binary, so the owner has to decide.

### 2.2 anthropics/skills `frontend-design` (alternative)

- **Files:** `SKILL.md` (9.4 KB) and `LICENSE.txt` (Apache 2.0). No scripts, no network, no hooks.
- **What `npx skills add anthropics/skills --skill frontend-design` does.** This is the npm package `skills` 1.11.0 from vercel-labs/skills. It is MIT, needs Node 22.20 or later, depends on `tar`, `yaml` and `nostics`, and its only lifecycle script is the dev-only `prepare: husky`. It:
  - Fetches the whole anthropics/skills repo.
  - Writes a canonical copy to `.agents/skills/frontend-design` and symlinks it into `.claude/skills/frontend-design` (`--copy` copies instead).
  - Writes `skills-lock.json` at the project root, recording the commit and a content hash.
  - With `-g`, writes `~/.claude/skills` and a global lock instead.
  - Sends **anonymous telemetry and "security-audit" requests to skills.sh** by default. `DISABLE_TELEMETRY=1` or `DO_NOT_TRACK=1` disables them.
  - Needs no account.
- **What it provides.** Guidance for *building*, not auditing:
  - Ground the design in the subject matter.
  - Choose the hero deliberately.
  - Use one or two type families with a real scale.
  - Keep lines under 80 characters.
  - Avoid single-word headline accents, all-caps labels, and needless labels above content.
  - Use numbered markers only for real sequences.
  - Use one orchestrated motion moment.
  - It lists five "AI-generated clusters" (folded into section 4.6).
  - It prescribes a two-pass plan: 4 to 6 named hex colors, type roles, an ASCII wireframe and principles, then a review against the brief, then the build.
  - It warns about CSS specificity collisions.
  - "Spend boldness in one place."
  - It sets a quality floor: responsive, visible focus, reduced motion respected, accessible.
  - It asks for screenshot self-critique and plain, active-voice UX copy.
  - It has no scoring and no severity scale.
- **Verdict: reading-only reference.** If it is ever wanted as a live skill, copying the single SKILL.md by hand is safer than `npx skills` (no lock file, no telemetry, no `.agents/`). Even then, do not install it next to impeccable (section 3).

### 2.3 ui-ux-pro-max (`npx ui-ux-pro-max-cli init --ai claude`)

- **CLI.** The bin is `uipro` (`dist/index.js`). Dependencies are commander, chalk, ora and prompts. No install or postinstall scripts.
- **What `init --ai claude` does.** It uses the default "template" mode, which makes **no network calls**.
  - It writes `.claude/skills/ui-ux-pro-max/`: a rendered SKILL.md, about 17 CSV/JSON data files, and Python scripts (`search.py`, `core.py`, `design_system.py`, ...).
  - It also writes **six more skills**: `.claude/skills/{banner-design,brand,design,design-system,slides,ui-styling}`.
  - It skips the install if SKILL.md already exists, unless `--force` is given.
  - `-g` writes under the home folder instead.
  - Only the hidden `--legacy` path calls the GitHub releases API (optionally with a PAT via `--token`).
- **Runtime requirements and network use.**
  - It needs Python 3.
  - The `design` sub-skill's generators call **paid image APIs** (Gemini by default; Atlas Cloud, MuAPI, UberLLM). They read API keys from `.env` files, including `~/.claude/.env` and `~/.claude/skills/.env`.
  - `design-system/fetch-background.py` downloads Pexels images.
- **What it provides.**
  - A searchable catalog: 80 styles, 194 palettes, 74 font pairings, 141 UX guidelines, 105 icons, 25 chart types and 23 stacks.
  - A "design system generator".
  - A pre-delivery checklist that is explicitly scoped to App UI (iOS, Android, React Native, Flutter). Part of its icon section is written in Chinese.
- **Reject, because:**
  - Its style catalog promotes the looks impeccable's detector flags as AI tells: Glassmorphism, Neumorphism, Aurora UI, Claymorphism, Liquid Glass, Y2K, Cyberpunk, Vaporwave and others.
  - Its trigger description covers designing, building, reviewing and fixing any interface, so it collides with both other design skills.
  - It adds seven skills, most of them irrelevant here (slides, banners, brand, logo).
  - Its useful audit rows (contrast, touch targets, focus order) are already covered by impeccable.

### 2.4 vercel-labs/agent-skills

- **Skills that really exist on main:**
  - `composition-patterns`
  - `deploy-to-vercel`
  - `react-best-practices`
  - `react-native-skills`
  - `react-view-transitions`
  - `vercel-cli-with-tokens`
  - `vercel-optimize`
  - **`web-design-guidelines`** (v1.1.0)
  - `writing-guidelines`

  There is **no** `frontend-design` in this repo.
- **`web-design-guidelines`:**
  - Files: SKILL.md plus `references/command.md` (8 KB). The rules file is pinned to vercel-labs/web-interface-guidelines commit `434b7f9` with a SHA-256, and the skill says not to fetch rules from the network. No scripts.
  - Install path: `npx skills add ...`, with the same behavior as in 2.2.
  - Content: about 100 terse rules in 17 groups (accessibility, focus, forms, animation, typography, content handling, images, performance, navigation and state, touch, safe areas, dark mode, i18n, hydration, hover, copy, anti-patterns). Output is `file:line` findings.
  - Caveats: many items are written as React, Next.js or Tailwind idioms (`focus-visible:ring-*`, `onKeyDown`, hydration, nuqs). Its copy rules are English conventions (Title Case, curly quotes, `…`) and do not transfer to a Korean UI. A few rules are opinionated, such as `autocomplete="off"` on non-auth fields.
  - Verdict: **reading-only reference**, used as a code-level second pass after the main audit (condensed in section 4.9).
- **The other skills:** reject. They target React, React Native or Vercel deploys. This project's frontend is plain HTML/JS/CSS and it deploys to a GCP VM.

### 2.5 microsoft/playwright-mcp

- **Install.** `claude mcp add playwright npx @playwright/mcp@latest`. The npm package 0.0.87 has no install scripts and depends on `playwright` and `playwright-core` **`1.66.0-alpha-2026-12-10`**, a prerelease. Main has already moved to a 1.67 alpha.
- **How it runs.** It is a stdio MCP server, and the default browser is the system Chrome channel.
- **Where it stores data.** It uses a persistent profile by default at `%LOCALAPPDATA%\ms-playwright\mcp-{channel}-{workspace-hash}`. Only one browser can use a profile at a time, so concurrent clients conflict unless started with `--isolated` or a separate `--user-data-dir`.
- **Accounts, payment, data sharing.** No account or payment. The README documents no telemetry.
- **Tools.** Optional capability sets: vision, pdf, devtools, network, storage, testing.
- **What it would add.** The agent could drive the page itself (navigate, click, type, read the accessibility-tree snapshot) without writing a script.
- **Why reject.**
  - The project already drives system Chrome with Playwright scripts, using the local node_modules through NODE_PATH. Viewport screenshots, `getComputedStyle`, contrast reads and state checks are all already possible.
  - The README itself recommends Playwright CLI plus skills over MCP for coding agents, because the MCP's tool schemas and accessibility trees use more context.
  - It would add a second, alpha copy of Playwright and a persistent profile that concurrent sessions would fight over.

### 2.6 Mobbin MCP

- **What the repo contains.** Only configuration: `mcp.json` and `server.json` pointing at **`https://api.mobbin.com/mcp`** (Streamable HTTP), plus Cursor and Grok plugin JSON and a usage rule. There is no code to run locally.
- **Auth.** OAuth in the browser on first use. No API key.
- **Tools.** `search_screens`, `search_flows` and `search_sections`, plus collection tools (list, get, create, save, comment).
- **Rate limit.** 60 requests per 60 s per user.
- **Paid? Confirmed yes.** The docs say the MCP server is available on Pro, Team and Enterprise. The pricing page lists Free as "MCP: Not included". Prices:
  - Pro: $10/month billed yearly ($120) or $15/month billed quarterly ($45). There is no monthly billing.
  - Team: $16 to $24 per member per month.
  - Enterprise: custom.
- **Data sharing.** Search queries go to a third party.
- **Verdict: reject.** It is an inspiration library, not an audit tool, and it costs money.

### 2.7 ChromeDevTools/chrome-devtools-mcp

- **Install.**
  - `claude mcp add chrome-devtools --scope user npx chrome-devtools-mcp@latest`, or the Claude Code plugin marketplace, which also installs 8 skills.
  - npm 1.16.0 has no runtime dependencies (it is bundled) and supports Node 20.19+ or 22.12+. Its `prepare` script runs for development only.
  - It also ships a `chrome-devtools` CLI.
- **Defaults to know about:**
  - **Google usage statistics are ON by default.** Opt out with `--no-usage-statistics` or `CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS`. Setting `CI` also disables them.
  - **Performance tools send trace URLs to the Google CrUX API.** Opt out with `--no-performance-crux`.
  - It checks npm for updates periodically. `CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS` turns that off.
  - The persistent profile lives at `~/.cache/chrome-devtools-mcp/chrome-profile` unless `--isolated` is passed.
  - The docs warn that all browser content is exposed to the MCP client.
- **What it adds over the existing Playwright setup:**
  - `lighthouse_audit`: accessibility, SEO and best-practices scores, with the DOM nodes that fail.
  - `get_css_styles`: the full cascade for an element, with source line numbers and overridden declarations.
  - Performance traces and insights (LCP and similar).
  - CPU, network and viewport emulation.
  - Console output with source-mapped stack traces.
  - Screencasts.
- **Verdict: reject for now.** Nothing in this audit needs it yet. If one browser MCP is ever added, choose this one over playwright-mcp, configured as:
  - pinned `chrome-devtools-mcp@1.16.0`
  - flags `--isolated --headless --no-usage-statistics --no-performance-crux`
  - `CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS=1`
  - project scope, pointed only at localhost

### 2.8a Figma MCP

- **Servers.**
  - Remote: `https://mcp.figma.com/mcp`, added with `claude mcp add --transport http figma https://mcp.figma.com/mcp` and authorized through `/mcp`.
  - Desktop: `http://127.0.0.1:3845/mcp`. It requires a Dev or Full seat on a Professional, Education, Organization or Enterprise plan.
- **Limits per the "Rate limits & access" page:**

  | Seat and plan | Tool calls |
  |---|---|
  | View or Collab seat, any plan | 20 per month |
  | Full or Dev seat, Starter | No access listed |
  | Full or Dev seat, Professional or Education | 200 per day, 10 per minute |
  | Full or Dev seat, Organization | 200 per day, 15 per minute |
  | Full or Dev seat, Enterprise | 600 per day, 20 per minute |

- **Writing.** It can write to Figma canvases; writing outside your drafts needs a Full seat.
- **Verdict: reject.** The project has no Figma source of truth because its design lives in code. It would need a paid seat, and the write capability is unwanted.

### 2.8b Refero MCP

- **Official server.** `https://api.refero.design/mcp`. Auth is OAuth or a Bearer token: `claude mcp add --transport http refero https://api.refero.design/mcp --header "Authorization: Bearer <token>"`.
- **Plan.** It **requires a paid plan** (Pro, Team or Lifetime), with up to 8,000 tool calls per month per user. Business accounts pay per request.
- **Tools.** Sites, apps, styles, screens, images, similar screens and flows.
- **Community servers.** Third-party Refero MCP servers exist, such as fidgetcoding-refero-mcp. They are unofficial and one listing reports Refero is blocking it.
- **Verdict: reject.** It is paid and serves inspiration, not auditing.

---

## 3. Conflicts between candidates

- **impeccable vs frontend-design.**
  - impeccable says it "started from" frontend-design.
  - Both skill descriptions fire on the same requests (design, redesign, build UI). With both installed, two "design lead" system prompts would load and compete.
  - Their processes are incompatible:
    - impeccable runs a `context` launcher and requires PRODUCT.md and DESIGN.md, a dual-subagent critique, and a craft-floor read before every edit.
    - frontend-design runs a two-pass plan, a review against the brief, then the build.
  - Most of their rules agree, but phrasing and strictness differ. impeccable bans kicker labels outright, while frontend-design bans all-caps labels and single-word accents.
  - **Resolution:** impeccable's criteria are the single main standard. frontend-design is read only, and only its AI-cluster list is folded in (section 4.6).
- **ui-ux-pro-max vs both.** Its style catalog recommends exactly the looks the other two call AI tells. Its trigger description overlaps both.
- **web-design-guidelines vs impeccable audit.** The content is complementary: code-level idioms versus design and technical scoring. Its trigger phrases ("audit design", "review UX") overlap impeccable's, so do not install both as live skills.
- **playwright-mcp vs chrome-devtools-mcp vs the existing Playwright scripts.** All three automate the same system Chrome. Two MCPs would duplicate navigate, click and screenshot tools and keep two persistent profiles. Pick at most one MCP, preferably chrome-devtools-mcp.
- **impeccable hooks vs the shared worktree.** Project-scope hooks fire for every concurrent session. That alone rules out a project install here.
- **Mobbin, Refero, Figma.** These are paid reference sources, not audit tools. They do not conflict, but they add nothing to an audit.

---

## 4. Main audit checklist (condensed from impeccable `f62fb69`, own wording)

Sources:
- `.claude/skills/impeccable/reference/`: `audit.md`, `critique.md`, `critique-rubric.md`, `craft-floor.md`, `typeset.md`, `layout.md`, `colorize.md` and `polish.md`
- the detector registry `crates/foundation/src/registry.rs`

Supplements, labelled where used:
- frontend-design (section 4.6)
- web-design-guidelines (section 4.9)

### 4.0 Procedure (applied by hand)

1. **Pick a narrow target**: one page, panel or component. impeccable says a single section reviewed closely beats a whole page at a glance.
2. **Gather evidence before judging.**
   - Render at phone size (390x844) and at desktop size with the existing Playwright and system Chrome.
   - Capture default, hover, focus, loading, empty and error states.
   - Read computed values (font-size, line-height, letter-spacing, colors, padding and margins) rather than the source alone.
3. **Do the design judgment first (A), then the mechanical checks (B).** Do not let the mechanical checks anchor the design judgment. Record what each pass caught that the other missed. A clean mechanical pass is a floor, not proof of quality.
4. **Report every defect as its own finding.** Give each an ID (F1, F2, ...), a severity, a location (file, selector or line), what is wrong, its user impact, and a concrete fix. Do not write "consider exploring". Verify suspected false positives before reporting them.
5. **Say exactly what was examined**: files, URLs, viewports and states. An empty scan is never "clean" unless you say what was scanned.

### 4.1 Severity scale

| Level | Meaning | When to fix |
|---|---|---|
| **P0 Blocking** | The task cannot be completed, data is lost, state is misleading, or the path is inaccessible | Fix now |
| **P1 Major** | Real difficulty for users, or a WCAG AA failure | Fix before release |
| **P2 Minor** | An annoyance with a workaround | Next pass |
| **P3 Polish** | No real user impact | Keep these few, so they do not bury the important findings |

### 4.2 Technical audit: 5 dimensions, each scored 0 to 4, total out of 20

1. **Accessibility**
   - Text contrast: 4.5:1 for body text, 3:1 for large text, 7:1 for AAA.
   - Reduced motion:
     - `prefers-reduced-motion` should have a deliberate alternative that still shows state changes.
     - Flag a blanket 0.01ms kill that removes useful feedback.
     - Flag flashing, and motion that blocks reading or focus.
   - ARIA: roles, labels and states on interactive elements.
   - Keyboard:
     - visible focus
     - logical tab order
     - no keyboard traps
   - Semantics:
     - heading order
     - landmarks
     - real buttons rather than clickable divs
   - Alt text on images.
   - Forms:
     - every input has a label
     - required fields are marked
     - error messages are useful

   Score anchors: 0 = fails WCAG A, 2 = partial, 3 = AA mostly met, 4 = AA fully met.
2. **Performance**
   - Layout thrashing: reading and writing layout properties in loops.
   - Expensive animations: animating layout properties casually; unbounded blur, filter or shadow effects; effects that visibly drop frames.
   - Images that are not lazy-loaded or optimized.
   - `will-change` left on everywhere.
   - Unused imports and dependencies.
   - Needless re-renders.
3. **Theming**
   - Hard-coded colors instead of tokens.
   - Missing or broken dark mode, including contrast in the dark theme.
   - Wrong or mixed tokens.
   - Values that do not update when the theme switches.
4. **Responsive**
   - Fixed widths that break on mobile.
   - Touch targets:
     - aim for at least 44x44 px
     - the hard floor is 24x24 CSS px (WCAG 2.5.8)
     - a smaller target passes only if a 24 px circle centered on it overlaps no other target
   - Touch gestures:
     - drag and slider controls that fail under touch, swallow page scroll, or stay stuck after an interrupted gesture
     - code tells: mouse-only handlers, no `touch-action`, drag state that nothing clears
   - Horizontal scroll at narrow widths.
   - Layouts that break when text is enlarged.
   - Missing breakpoints.
   - RTL checks apply only to pages with `dir="rtl"` (not relevant here).
5. **Implementation integrity**
   - Repeated shortcuts.
   - Drift from the design system.
   - Misleading or decorative content.
   - Structure so generic that an unrelated product could ship it unchanged.

   Score anchors: 0 = systemic drift, 4 = coherent and intentional.

Score bands for the total: 18 to 20 excellent, 14 to 17 good, 10 to 13 acceptable, 6 to 9 poor, 0 to 5 critical.

Report order:
1. Integrity verdict (pass or fail, with evidence).
2. Score table.
3. Findings by severity.
4. Systemic patterns, for example "hard-coded colors in 15+ components".
5. What works well.
6. Prioritized next actions.

### 4.3 Design critique (judgment)

- **Design specificity verdict (start here).** Is this authored for *this* product, or could any category product use it unchanged? Judge this before looking at mechanical findings.
- **Nielsen's 10 heuristics, each scored 0 to 4.** 4 means genuinely excellent. Most real interfaces total 20 to 32 out of 40. A heuristic that does not apply can be marked n/a and the maximum reduced accordingly.

  | # | Heuristic | What to check |
  |---|---|---|
  | 1 | System status | Loading indicators; confirmation of save, submit and delete; progress through multi-step tasks; current location; inline validation |
  | 2 | Real-world match | Familiar words, logical order, recognizable icons, the audience's language |
  | 3 | Control and freedom | Undo, cancel, a way back, clearing filters and selections, escaping long flows |
  | 4 | Consistency | Same words, same actions, same results; platform conventions; consistent visuals |
  | 5 | Error prevention | Confirmation for destructive actions, constrained inputs, good defaults, autosave |
  | 6 | Recognition over recall | Visible options, inline hints, recent items, text labels on icons |
  | 7 | Flexibility | Shortcuts, bulk actions, power paths that do not clutter the basics |
  | 8 | Aesthetic and minimalist design | Only what is needed is shown; clear hierarchy; color with a purpose; no decorative clutter |
  | 9 | Error recovery | Plain-language message, the exact problem, a fix, shown next to its source, user work kept |
  | 10 | Help | Contextual, task-focused, findable without leaving the page |

  Rating bands (out of 40): 36 to 40 excellent, 28 to 35 good. For lower totals, see `critique.md`.

  For every heuristic below 4, name the findings whose fixes would earn the next point.
- **Cognitive load: 8 items.** Count failures. 0 or 1 is fine, 2 or 3 is moderate, 4 or more is critical.
  1. A single focus.
  2. Groups of 4 items or fewer.
  3. Related items grouped visually.
  4. The most important thing is obvious.
  5. One decision at a time.
  6. At most 4 visible options at any decision point. 5 to 7 is borderline; 8 or more is overloaded.
  7. No need to remember facts from a previous screen.
  8. Progressive disclosure.

  Practical limits:
  - Action buttons: 1 primary, 1 or 2 secondary, the rest in a menu.
  - Top-level navigation: 5 items or fewer.

  Named failure modes:
  - a wall of options
  - a memory bridge between steps
  - hidden navigation
  - jargon
  - a flat noise floor where everything has the same weight
  - inconsistent patterns
  - several tasks demanded at once
  - context switching to gather information for one decision
- **Personas.** Walk the primary task as 2 or 3 of these and name the exact elements that fail each one.

  | Persona | Checks |
  |---|---|
  | Power user | Keyboard paths, skippable onboarding, batch actions, no slow or unskippable animation |
  | First-timer | First action clear within 5 seconds, icons labelled, no jargon, success confirmed |
  | Keyboard or screen-reader user | Whole flow works by keyboard, focus visible, state changes announced, meaning not carried by color alone, works at 200% zoom |
  | Stress tester | 0, 1 and 1000 items; very long strings; emoji or pasted data; refresh mid-flow; empty states that guide |
  | Distracted mobile user | Thumb reach, state survives interruption, slow network, 44 pt targets |

  Suggested pairings: dashboard or data UI → power user and keyboard user. Form-heavy UI → first-timer, keyboard user and mobile user.
- **Also judge:**
  - the emotional journey (the peak-end rule, and reassurance at high-stakes moments)
  - 2 or 3 genuine strengths
  - pointed questions that could unlock a stronger solution

### 4.4 Craft floor (checked together in each look at the render)

- **Contrast**
  - Body and placeholder text at least 4.5:1; large text at least 3:1.
  - Controls, icons and focus indicators at least 3:1 (from `colorize.md`).
  - On colored surfaces, derive secondary text from the surface hue or the foreground color, never a generic gray.
- **Depth.** Shadows need an offset and a soft blur. A zero-offset colored halo is decoration.
- **Spacing**
  - Tight inside groups, generous between groups.
  - More space above a heading than below it.
  - Check computed values.
- **Type**
  - Body measure 65 to 75ch. typeset.md accepts 45 to 75ch for prose.
  - Display type at most 6rem.
  - Letter-spacing no tighter than -0.04em.
  - Balanced headings.
  - Clear steps between sizes and weights.
  - Real copy tested at every breakpoint with no overflow.
- **Motion**
  - One authored moment, not effects scattered everywhere or the same fade on every section.
  - Exponential ease-out starting from a visible default state.
- **States.** Hover, disabled, loading, error, empty and keyboard focus all exist. Content is real, controls actually work, and the layout is responsive.
- **Browser surfaces.** Text selection, caret, scrollbars, focus rings, underline offset and tabular numerals are themed, not left as browser defaults.
- **Copy**
  - Use the product's own words.
  - Buttons name their action.
  - Errors state the problem and the way to recover.
  - Never invent claims or replace factual copy without asking.
- **Coverage.** Every requirement is present and findable within seconds.

### 4.5 Typography, layout, color (system checks)

- **Typography**
  - Every family must earn its place.
  - Roles (heading, body, label, metadata, data) must be distinguishable at a glance. Adjacent sizes or weights that are too close cannot carry different jobs.
  - Use a deliberate role scale. A repeated role looks identical everywhere.
  - Body text floor is 16px unless density justifies less.
  - Tune line-height to the face and the measure: wider lines need more leading.
  - Light text on dark needs slightly more line-height, slightly more tracking, and sometimes one step more weight.
  - Use tabular figures for numbers.
  - Load only the font files you use, with metric-matched fallbacks and no invisible-text flash.
  - Respect zoom and user font settings.
  - Mark paragraphs with either spacing or an indent, not both.
  - Use `text-wrap: balance` on headings and `text-wrap: pretty` on body text.
  - Break headings by hand only between phrases, and check each break at every width.
- **Layout**
  - Squint test: with detail blurred, can you still see the primary element, the secondary element and the major groups in order?
  - Group by proximity before adding boxes.
  - Rhythm comes from contrasting tight and generous gaps.
  - Use a documented spacing scale; a 4-unit base is preferred.
  - Repeated cards or columns must be genuinely equivalent, not a framework default.
  - Density should match how often the area is used.
  - DOM and focus order must match the visual order.
  - Stress test with long content, empty states, sticky elements and overlays.
  - Use depth only to show state or hierarchy.
- **Color**
  - Build roles, not a bag of swatches:
    - canvas and raised surfaces
    - primary and secondary text
    - action, focus and selection
    - borders
    - success, warning, error and info
    - data scales
  - The primary action's color must not be spent on decoration.
  - Color must never be the only cue. In charts, also vary lightness, shape, labels or patterns.
  - Compose dark mode deliberately; do not invert the light theme mechanically.
  - Check contrast on every state, on overlays, on text over images, and in both themes.
  - Prefer explicit colors over stacked translucent layers, which make contrast depend on context.

### 4.6 AI-slop and template tells

Each item below is a category default, not an absolute ban, unless it is marked BAN. The brief can earn any of them.

- **Page scaffolds**
  - Same-size grids of cards each with an icon, a heading and text, used as the page structure.
  - **Nested cards: always wrong.**
  - The hero-metric template: a big number, a small label, supporting stats and an accent.
  - **BAN: a kicker or eyebrow label above a heading.** Delete it.
  - 01 / 02 / 03 section numbers when the content is not a sequence.
  - A modal for a task that needs neither interruption nor protected focus.
- **Surface habits**
  - Gradient text.
  - Glass or blur used as decoration.
  - A colored bar down one side of a rounded box, made with a one-sided border, an inset shadow or a pseudo-element. Use a full border, a tint or a leading icon instead.
  - Hard offset shadows outside a deliberately neobrutalist design.
  - Sparklines, progress rings or soft rounded rectangles standing in for content.
  - Monospace as a "technical" costume rather than for code or data.
  - System display faces such as Impact or Arial Black.
  - Emoji or Unicode symbols used as icons. Use one icon library with one stroke weight.
  - Geometric masks faking an organic cut-out.
  - **BAN: hate or militarist symbols as ornament.**
  - Choosing light or dark by category instead of by the real use scene.
- **Detector "slop" rules**
  - Overused faces: Inter, Roboto, Fraunces, Geist, Plus Jakarta Sans, Space Grotesk.
  - Purple or violet gradients, and cyan on dark.
  - A cream or beige page background chosen by reflex.
  - Glow shadows: a zero-offset colored halo, or any colored blurred shadow on dark.
  - A radial-gradient halo or spotlight behind a hero.
  - Icon tile stacked above a heading.
  - Italic serif display hero.
  - Hero eyebrow or pill chip.
  - Marquee.
  - A pulsing status dot that is not tied to live data.
  - A decorative blinking cursor.
  - Bounce or elastic easing.
  - Monotonous spacing: one value used everywhere.
  - Flat type hierarchy.
  - A full-sentence headline at display size.
  - Crushed letter-spacing.
  - Marketing buzzwords (streamline, empower, supercharge, world-class, ...).
  - Aphoristic cadence ("Not a feature. A platform.") repeated in 3 or more sections.
  - Em-dash saturation.
  - "Theater" framing in copy.
  - A hairline border plus a wide shadow on every card in a row.
  - Repeating-gradient stripes.
  - A decorative hairline grid background.
  - A large SVG "illustration" assembled from primitive shapes.
- **frontend-design's five clusters (supplement)**
  1. A warm cream background (around #F4F1EA) with a high-contrast serif and a terracotta or clay accent (around #D97757).
  2. Near-black with a single acid-green or vermilion accent.
  3. A broadsheet layout: hairline rules, zero border-radius, dense newspaper columns.
  4. The SaaS card kit: identical rounded cards, one radius on everything, the same soft gray shadow, gradient washes.
  5. Template chrome on any subject:
     - a tracked ALL-CAPS eyebrow above every heading
     - "A · B · C" metadata strings
     - "WORD — fragment" labels
     - tinted near-black (#0B0B0B, #111) in place of black
     - monospace for small data labels
     - "→" appended to links and buttons

  frontend-design also flags:
  - accenting a single word in a headline (italic, bold or a different color)
  - all-caps labels
  - unnecessary labels above content
  - fade-and-slide-up entrances on every section and hover transitions on every card

### 4.7 Mechanical thresholds (detector rules to check by hand)

**Type**

| Rule | Flag when |
|---|---|
| Flat hierarchy | Heading and body sizes are less than 1.25x apart at every step |
| Tight leading | line-height below 1.3x the font size (1.5 to 1.7 recommended for body) |
| Line length | More than one rendered line runs past about 80 characters (target 65 to 75ch) |
| Tiny body text | Below 12px (14px minimum recommended, 16px ideal) |
| Undersized UI text | Links, buttons, nav items, labels, table cells and metadata below 11px. Legal smallprint gets a 10px floor. Being a design token does not exempt it. |
| Wide tracking | Letter-spacing above 0.05em on body text |
| All-caps body | A sentence-length run of 80 characters or more in caps |
| Justified text | Justified without hyphenation in a narrow column |
| Stragglers and unbalanced headings | A one-word last line. Advisory only. |
| Off-system values | Fonts, font sizes, radii or colors not in DESIGN.md. Applies only if the project keeps one. |

**Spacing and structure**

| Rule | Flag when |
|---|---|
| Cramped padding | Text sits too close to a bordered or colored edge. Use at least 8px, ideally 12 to 16px. |
| Body text at viewport edge | Closer than 16px, or 12px on viewports 480px wide or narrower |
| Heading rhythm | The space above a heading is not larger than the space below it |
| Skipped heading level | For example, h1 followed by h3 |
| Hover layout shift | A border, padding or bold weight that appears on hover or focus moves neighboring elements |
| First-viewport column overflow | One opening column runs far past the fold while its sibling fits |
| Edge-flush cards | Cards in a horizontal scroller have their edges cut off |
| Clipped positioned child | An `overflow: hidden` wrapper cuts off a tooltip or menu |

**Rendering and integrity**

| Rule | Flag when |
|---|---|
| Low contrast | Below AA |
| Gray text on a colored background | Any occurrence |
| Text occluded by an overlapping element | Any occurrence |
| Content overflowing its container | It is clipped, collides with another box, or reaches the viewport edge |
| Broken or placeholder images | Any occurrence |
| Uncaught script error on load | Any occurrence |
| Content still invisible at rest | After the reveal handlers should have run |
| Buried image | A raster under a near-opaque wash, or at near-zero opacity |
| Repeated text in one container | The same text 3 or more times inside one card or panel |

### 4.8 Polish triage order (when fixing after the audit)

1. Broken or blocked tasks, data loss, misleading state, inaccessible paths.
2. Missing states: loading, empty, error, success, disabled, permission.
3. Flow, hierarchy, responsive and design-system drift.
4. Visual and motion inconsistency.
5. Code and asset cleanup.

Classify each drift before fixing it:
- a missing token
- a one-off that should use a shared component
- a mismatch with neighboring product areas
- a local defect

Fix it at the narrowest correct level. Do not perfect one corner while the rest stays below the bar.

### 4.9 Supplementary code-level pass (condensed from web-design-guidelines; only items that apply to plain HTML/JS)

- **Accessibility markup**
  - `aria-label` on icon-only buttons.
  - A label on every form control.
  - `<button>` for actions and `<a>` for navigation; never a clickable `<div>` or `<span>`.
  - `alt` on images, empty for decorative ones.
  - `aria-hidden` on decorative icons.
  - `aria-live="polite"` for toasts and validation messages.
  - Ordered headings and a skip link.
- **Focus**
  - Never `outline: none` without a replacement.
  - Prefer `:focus-visible`.
  - Use `:focus-within` for compound controls.
  - Sticky bars must not cover the focused element.
- **Forms**
  - Correct `type`, `inputmode`, `autocomplete` and `name`.
  - Never block paste.
  - Labels are clickable.
  - Submit stays enabled until the request starts, then shows a spinner.
  - Errors appear inline, and focus moves to the first error.
  - Warn before leaving with unsaved changes.
- **Animation**
  - Honor `prefers-reduced-motion`.
  - Animate transform and opacity only.
  - Never `transition: all`.
  - Animations can be interrupted.
  - Autoplaying motion longer than 5 s needs pause controls.
- **Content**
  - Containers handle very long text (truncate, line-clamp, break-words).
  - Flex children that should truncate need `min-width: 0`.
  - Empty strings and arrays get an empty state, not broken UI.
  - Use tabular numerals in number columns.
- **Images**: explicit width and height; `loading="lazy"` below the fold.
- **Performance**
  - Virtualize lists of more than 50 items.
  - No layout reads during render.
  - Batch DOM reads and writes.
  - Preconnect to asset domains.
  - Preload critical fonts with `font-display: swap`.
- **State**
  - The URL reflects filters, tabs and pagination.
  - Destructive actions get a confirmation or an undo window.
- **Touch**
  - `touch-action: manipulation`.
  - `overscroll-behavior: contain` in modals and drawers.
  - Every gesture has a tap or keyboard alternative.
  - `autofocus` sparingly.
- **Theming**
  - `color-scheme` set for dark themes.
  - A `theme-color` meta tag.
  - Native `<select>` given explicit colors.
- **i18n**: use `Intl.DateTimeFormat` and `Intl.NumberFormat` instead of hand-made formats.
- **Anti-patterns to flag**
  - `user-scalable=no` or `maximum-scale=1`
  - blocked paste
  - `transition: all`
  - images without dimensions
  - inputs without labels
  - gesture-only actions
- **Skip for this project**
  - English copy conventions: Title Case, curly quotes, `…`
  - React, hydration and Tailwind items

### 4.10 Reviewer adaptation notes for this project (mine, not from the source skills)

- The UI is in Korean, and several rules assume Latin script. Treat these as advisory or not applicable:
  - em-dash saturation
  - all-caps body and eyebrow checks
  - Title Case
  - curly quotes
- The overused-font list (Inter, Roboto, ...) covers only Latin faces. Whether a Korean face is a reflexive default is a judgment call; record the reasoning.
- `ch` is based on the width of the Latin "0". Hangul glyphs are roughly full-width, so a 65 to 75ch box holds far fewer Hangul characters. Judge measure on the rendered lines, not on character counts.
- This is a data-heavy service, so it is in impeccable's "Operate" mode: precision and restraint beat bold styling. Weight Nielsen heuristics 1, 4, 5 and 9, the keyboard and power-user personas, and the data-color rules most heavily.

---

## 5. Sources read

- impeccable: https://github.com/pbakaus/impeccable. Read from the tarball of main `f62fb69`: README.md, package.json, cli/bin/cli.js, docs/CLI-CONTRACT.md (install, update and engine sections), docs/RUNTIME-ENV.md, .claude/settings.json, .claude/skills/impeccable/SKILL.md, the reference .md files named above, crates/foundation/src/registry.rs and LICENSE. Also https://registry.npmjs.org/impeccable.
- frontend-design: https://github.com/anthropics/skills/tree/main/skills/frontend-design (raw SKILL.md and LICENSE.txt).
- skills CLI: https://github.com/vercel-labs/skills (README, docs/agents.md, docs/commands.md, docs/troubleshooting.md) and https://registry.npmjs.org/skills.
- ui-ux-pro-max: https://github.com/nextlevelbuilder/ui-ux-pro-max-skill (tarball of main `dc79809`: cli/src/index.ts, cli/src/commands/init.ts, cli/src/utils/template.ts, cli/assets, stack/README.md, LICENSE) and https://registry.npmjs.org/ui-ux-pro-max-cli.
- vercel agent-skills: https://github.com/vercel-labs/agent-skills (tarball of main `18e8440`: skills/*/SKILL.md, skills/web-design-guidelines/references/command.md, README).
- playwright-mcp: https://github.com/microsoft/playwright-mcp (README.md, package.json) and https://registry.npmjs.org/@playwright/mcp/0.0.87.
- chrome-devtools-mcp: https://github.com/ChromeDevTools/chrome-devtools-mcp (README.md, LICENSE, docs/tool-reference.md, docs/configuration.md, docs/client-configurations.md) and https://registry.npmjs.org/chrome-devtools-mcp/1.16.0.
- Mobbin: https://github.com/mobbin/mobbin-mcp-server (all files), https://mobbin.com/mcp, https://docs.mobbin.com/mcp/introduction and https://mobbin.com/pricing.md.
- Figma: https://developers.figma.com/docs/figma-mcp-server/, https://developers.figma.com/docs/figma-mcp-server/rate-limits-access/ and https://help.figma.com/hc/en-us/articles/35281350665623 (setup command, as reported in search results).
- Refero: https://refero.design/ (the page has no MCP details) and https://doc.refero.design/mcp/getting-started.md.
