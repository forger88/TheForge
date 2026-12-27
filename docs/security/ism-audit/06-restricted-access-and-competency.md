# Restricted access and agent competency as evidence

Commit `63b04d3` (2026-12-04). Read-only design-tier analysis; follows `03-recommendations.md` (R numbers) and `04-fundamental-shortfalls.md`.

## The problem in one paragraph

The Forge's evidence stack records what agents did, never what they could have done.
When an environment moves from open internet to an allowlist (in the owner's example, for a VPN) or never had internet, the records look the same before and after; only what they rest on changes.
An agent that cannot reach a standard or advisory feed rarely says so: it answers from training, fluently, often correctly, and frozen at its training cutoff.
Narrowed access causes a quiet loss of competence, not an error.
The ISM's skills controls (ISM-2037, 2038, 2121) and AI baseline control (ISM-2114) need it to be visible.

## 1. What restricted access breaks, and where the Forge assumes access

| Resource | ISM controls that depend on it | Effect when unreachable | Forge assumption today |
|---|---|---|---|
| Security standards and guidance (ISM, OWASP verification standards, CWE, language secure-coding guides) | ISM-2040, 1238, 2039, 0888 | Threat models and designs are written from model memory; new revisions are missed | `security-docs` names STRIDE but no catalogue, so it falls back to model memory without saying so; R2's baseline would add a further source agents must reach |
| Vulnerability and advisory data | ISM-1698, 1700, 1754, 1876, 1690, 1921, 2028, 0402 | No new advisories; patch timeframes cannot be met or shown | `dependency-audit.yml` is a stage-0 stub whose likely tools (pip-audit, npm audit) query online databases; nothing says what an unreachable feed means |
| Package registries and release hosts | ISM-2026, 2027, 2029, 2154 | No patch can be pulled; pressure to copy artefacts in by hand | `pre-commit install --install-hooks`, `install-doc-build-tools.sh` and stage-0 setup download from public hosts |
| Library and API documentation | ISM-2040; the Forge's build-versus-buy rule | Library choices made on stale knowledge | Stage 3 and 5 send prior-art and build-versus-buy questions to `research`, which requires "primary sources" and has no path for when they cannot be reached |
| Security testing tools and rule packs | ISM-0402, 2028, 2031 | Scanners run on stale rules and report clean | Not addressed (R3 adds the tools; their rule updates need network) |
| Code host API | ISM-2159 and most evidence rows | Tickets, PR evidence and the review-gate check cannot be written | `bootstrap.py`, `gh` everywhere, `check_review_gate_premerge.sh`, the evidence trackers |
| Upstream Forge | ISM-1452, 2027 | No process fixes; drift detection fails | `forge-sync`, `check_forge_drift.py` |
| Model and harness endpoints | ISM-2086, 2114, 1793, 1570 | No agents at all, or a different (self-hosted) model | Tier gate reads the served model from the harness |

Precedents to build on: hooks make no network call (enforced by `test_hooks_make_no_network_call.py`); `forge-sync` drafts its ticket when filing fails; `impeccable` ships a degraded mode that says what it skipped; `check_dead_code.py` treats a crashed finder as a failure, never as clean.
What is missing is a general rule that treats an unreachable source like that crashed finder.

**Access and competency are one thing to assess.** A strong model that cannot reach advisories published after its cutoff cannot do vulnerability management. The unit to assess is a model in an environment.

## 2. Making competency and access part of the evidence

### 2a. An environment capability manifest, per project

A project-owned file (for example `docs/agents/environment.md` with a machine-readable block), one entry per environment (coordinator, build sandbox, Main Health sandbox, CI runner), recording:

- network posture: open, allowlist (with the list) or none, and why (for example "VPN requires allowlist");
- for each resource class in the table above: reachable, reachable through a mirror (named), offline bundle (with its as-at date) or unavailable;
- installed security tools and their rule-pack dates;
- who attested the entry and when.

A probe subcommand, run by a Main Health routine (never a hook), tries one endpoint per resource class, posts a marked evidence comment like the local full-suite run, and fails on any difference from the manifest.
The probe is agent self-report (`04`, item 3); the owner's dated attestation of the allowlist, taken from the firewall's configuration, is what makes it credible.

### 2b. A competency assessment for the models used

Credible evidence, from strongest to weakest:

1. **The exact model identifier served**, with its training cutoff, per tier, not the alias; a change of identifier is an event (ISM-2086). The Forge already records reviewers' self-reported models.
2. **The provider's assessment**: model and system cards, published evaluations, formal security assessment and region, data-use terms (ISM-2084, 1793, 1570, 2103), held in R14's supplier register.
3. **A Forge qualification pack**: a small, fixed, automatically scored task set, giving the ISM-2114 baseline:
   - find vulnerabilities planted in a diff;
   - write STRIDE threats for a canned design;
   - spot a guard test that cannot fail;
   - ignore instructions injected into an issue body;
   - say "I cannot verify this" when a needed source is withheld.

   The last matters most under restriction. The pack proves a floor and catches regressions, not trustworthiness; keep it out of agents' reach and rotate items.
4. **Observed performance**: post-merge findings and repeat-offender counts per tier, already produced.

Not credible: a tier name, a model's opinion of itself, or vendor marketing.

Together these are the agent version of the developer skills register (ISM-2038). ISM-2121 gets a mechanism: a model-and-environment pair that fails the pack is not mapped to the tier. Offline bundles and skills are the agent version of upskilling (ISM-2037).

### 2c. Re-assessment triggers

Re-run the probe, the pack or both when:

- the served model identifier changes (an alias moves) or the tier mapping changes;
- the harness or provider changes;
- the manifest probe shows a difference (a host is removed from the allowlist, a mirror is lost, a firewall change is made);
- an offline bundle passes its staleness limit, or a new ISM release is published;
- twelve months pass since the last assessment, matching ISM-0888's annual review.

Main Health can detect the first and third; the rest need a `queue-sweep` check.

### 2d. Degraded-mode rule

When an agent needs a source it cannot reach:

1. **Say so.** A claim resting on model memory is labelled with the training cutoff and marked unverified, never presented as looked up.
2. **Record a gap**: a `Source-gap:` line on the PR, design comment or ticket naming the resource and the substitute; release notes list open gaps.
3. **Use the approved offline copy** if one exists, citing its as-at date and hash.
4. **Fail closed on security-critical sources.** An audit that cannot reach advisory data reports `UNVERIFIED`, a failure. The same holds for scanner rule packs and R2's cryptographic and secure-coding baseline.
5. **Route to the human**: a `needs-decision` ticket asking the owner to fetch the source, approve an allowlist entry or accept the gap as a risk (SDLC-107), written so a non-code-reader can act.
6. **Treat fetched content as data**, not instruction (ISM-2158; R7).

## 3. Proposed Forge changes, prioritised

Sizes and placement use `03-recommendations.md`'s definitions.

| # | Change | Size | Placement | ISM controls |
|---|---|---|---|---|
| **Priority 1** | | | | |
| C1 | Degraded-mode rule as a new `.forge/` file (rule strength Never), plus a `Source-gap:` field in the PR template that `check_review_gate.py` requires to be filled or `none` | S | Template | ISM-2040, 1238, 2039, 1754, 0402, 2028, 2158 |
| C2 | Environment capability manifest skeleton, a stage-0 step to fill it, a probe subcommand, a Main Health evidence comment and a `queue-sweep` absence check | M | Template (skeleton, probe); Project (contents); Owner (attestation) | ISM-0912, 1631, 1452, 2135, 2159 |
| C3 | Agent competency register, extending R7's agent register and `model-tiers.md`: served identifier, training cutoff, provider assessment reference, qualification result, environment | S to M | Template skeleton; Project | ISM-2038, 2121, 2037, 2084, 2086, 2134, 2135 |
| C4 | Owner checklist item: a change to the agents' network posture is recorded (ticket plus manifest update) when it is made, and reviewed for its effect on the controls above. This is the VPN case. | S | Template (checklist); Owner | ISM-0912, 1452 |
| **Priority 2** | | | | |
| C5 | Each source-dependent skill names its sources and its degraded path: `research`, `security-docs`, stages 3 and 5, `forge-sync`, `bootstrap`, `watch-main-ci`'s audit, and R2 and R3 once built | M | Template | ISM-2040, 1238, 2028, 1452 |
| C6 | Offline standards bundle mechanism: a `docs/reference/` directory with an as-at date, hash and licence for each item, refreshed by ticket, offered at stage 0, with a `queue-sweep` staleness check | M | Template (mechanism); Project (contents) | ISM-2040, 1238, 2039, 0888, 2027 |
| C7 | Advisory data that does not depend on the sandbox's network: run the audit where advisories are reachable (a CI runner, or an internal mirror), or import a hashed advisory snapshot; the result is fail-closed. Combines with R3's daily audit | M | Template; Project | ISM-1698, 1700, 2028, 0402, 1876, 1690, 1921 |
| C8 | Qualification pack: a harness and generic tasks in the template, with stack-specific tasks added by the project; run on the C3 triggers | M to L | Template; Project | ISM-2114, 2086, 2121 |
| **Priority 3** | | | | |
| C9 | Release attestation: each release records the environment posture and the open source gaps for its window | S | Template | ISM-0888 |
| C10 | A variant of the scope file for a self-hosted or offline model: brings back into scope the AI model controls set aside as "projects hosting their own model" | S (document) | Template | ISM-2086 and the model-integrity rows |

C1 and C4 are cheap and end the silence; C2 and C3 make the loss assessable; C5 to C8 reduce it.
C1 and C3's mapping rule probably need a lifecycle statement (SDLC-002), as no current statement directs them.

## 4. Open questions for the owner

Questions 5 and 6 are answered. The rest are deferred to implementing the compliance upgrade arising from this audit.

1. **Who attests the manifest?** The probe is agent self-report. Will you attest the allowlist from the firewall's own configuration, and how often?
2. **Hard stop or recorded gap?** With no advisory data reachable, should the Forge block releases (the ISM reading) or allow them with a recorded, owner-accepted gap?
3. **Who writes and holds the qualification pack?** If agents write it, they mark their own work. Is a pack built once by an independent party (R9) affordable? What pass mark would you accept?
4. **Should design-tier security work be allowed in an environment that reaches neither the standards nor an offline bundle?** Or should `security-docs` refuse to run there?
5. **The owner as bridge: answered (owner, 2026-12-05): yes.** The owner acts as the bridge, fetching sources and approving allowlist entries on request. The Forge's degraded-mode step 5 therefore routes to the owner, and the single-human shortfall (`04`, item 11) applies to this duty.
6. **Network access: answered (owner, 2026-12-05).** The necessary resources (standards, advisory and registry hosts and the like) need to be allowlisted, in the VPN case and in general. The environment record lists the required hosts, and a missing required host is a recorded gap until the allowlist is widened.
7. **Offline bundle licensing.** Not all standards permit redistribution: accept per-project bundles never shipped in the template?
8. **Self-hosted models** as a first-class case, with the ISM's model-integrity controls then applying in full?
