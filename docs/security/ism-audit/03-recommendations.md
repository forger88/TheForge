# Recommendations to close the gaps

Each recommendation names the controls it addresses, a rough size (S: days, M: a week or two of agent work plus owner decisions, L: a multi-slice feature), and where the work belongs.
'Template' means a change under `template/` that every consuming project receives on its next sync; 'Project' means something a consuming project does at stage 0 or after; 'Owner' means an act only the supervising human can take.
Tickets are proposed, not filed.
Several items add or change a lifecycle statement, so they need the owner's approval of exact wording before anything merges (SDLC-002).

The count in brackets is how many of the named controls are rated Not implemented or Not evidenced today, against the 326-row table (owner scope decisions, `01-scope-decisions.md`). Some controls are named by two recommendations.
The 22 managed-service and cloud-service controls are not in the table (Q7): they are named here only where a recommendation helps a project answer them, and are not counted.
R21 and R22 come from the owner's scope decisions and sit in Priority 1; they are numbered last. The restricted-access and competency changes from `06-restricted-access-and-competency.md` are group R-C at the end.

## Priority 1: without these the assumption cannot hold

### R1. Enforce the merge path on the platform, not only in the client (S to M; Template + Owner)

Controls: ISM-1816, ISM-1422, ISM-2113; principles PRO-05, PRO-07. [0; raises 3 from Partial]

Every guard the Forge has runs in the agent's own checkout or is a PR check nobody is forced to pass. A session with the push credential can skip all of them, and the staging threat model says so and accepts it.
Make the initiation checklist's 'Branch protection' item mandatory and specific: no direct or force push to `main`, `green` or release tags; `review-gate-check` a required status check; merges only through a PR.
Have `bootstrap.py` (or a Main Health check) read the settings back and report a red result when they are missing, the way it already probes the token.
This is compatible with agent self-merge: the agent still merges, but only a PR that passed the required check.
For the staging repository this reopens a recorded owner decision (threat model, accepted risks section); the ISM reading is that 'detect after the fact' does not meet a control worded 'prevented'.

Proposed ticket: "Require and verify server-side protection of main, green and release tags".

### R2. Ship a product security baseline and make design and review check against it (L; Template)

Controls: ISM-2040, 2041, 2042, 0401, 2044 to 2052, 1240, 2016, 2057 to 2059, 1275, 1276, 1278, 1536, 1818, 2013, 1817, 2014, 1910, 2015, 1911, 0971, 1849, 1850, 1851, 1922, 2063 to 2067, 1424, 1552, 1241, 2060, 2033, 1402, the 38 cryptography controls (the 36 kept as separate rows by owner decision Q6, plus ISM-0457 and 0465, which apply from OFFICIAL: Sensitive) and the 7 database controls. [80]

This is the largest single closure. Today the process guarantees that security is thought about (a STRIDE section, a threat model) but gives the agents no statement of what secure software must do. The result is that 85 conditional product-security controls are rated Not implemented.
Add a forge-owned reference, one topic per file like `.forge/`, covering: input validation and output encoding; authentication and authorisation on every interface; session and cookie handling; secrets and default credentials; security event logging and what must never be logged; a cryptographic standard (approved algorithms, key sizes, TLS settings, key management, no hand-rolled cryptography); database access; secure-by-default configuration; memory-safe language preference; the OWASP verification standards as the test of completeness for web, API and mobile work; and the 'design-to' product controls from Q2 of the scope file, which the owner took out of the control table on the basis that the Forge carries them here instead.
Ship with it a deployment hardening checklist for projects (owner decision Q4): operating system, server application, virtualisation, database server placement, network segmentation and SSH settings, for the design-tier thread to apply when the project's agents write deployment configuration.
Make both selectable by the target classification and maturity level the project owner records (R21), so an OFFICIAL: Sensitive project gets the OS-only items (for example evaluated cryptographic libraries) and a non-classified one does not.
Then wire it in at three points: stage 3's security section records which baseline items apply and why the others do not; each applicable item becomes a requirement with a guard test; the Standards review axis and the post-merge security axis name the baseline as a standards source.
Add it to the artefact map so `check_review_gate.py` treats it as full-gate.

Proposed tickets: "Security baseline reference for delivered software" (feature pipeline); "Stage 3 security section records baseline applicability".

### R3. Put security testing in the pipeline (M; Template + Project)

Controls: ISM-2028, 2102, 0402, 1780, 2031, 2026, 1808, 1698, 1700, 1701, 1702, 2118. [6; raises 6 from Partial]

- Add a `security-lint` hook slot beside `project-lint` that stage 0 must fill with a static analysis tool for the project's language, and make an unfilled slot fail loudly the way the dependency-audit placeholder already does.
- Decouple the dependency audit from 'only when `main` has moved': advisories arrive without merges, so run it daily as its own Main Health routine with its own evidence line and absence check (`queue-sweep` check 11).
- Scan container base images in the same routine.
- Add a release gate: no release notes are drafted until static analysis, composition analysis and, for a web-facing product, a dynamic scan have run on the commit being tagged, with results on the release ticket.
- Require an independent vulnerability assessment or penetration test before first deployment and on a cycle (see R9).

Proposed tickets: "Static security analysis slot at stage 0"; "Daily dependency and image audit independent of merges"; "Security test gate before release".

### R4. Scan for secrets at commit and on a schedule (S; Template)

Controls: ISM-2030, 1875, 2142. [2]

Add a pinned secret-scanning hook to the shipped pre-commit configuration and a monthly full-history scan to Main Health. Pair it with R6's leaked-credential runbook.

Proposed ticket: "Secret scanning hook and scheduled history scan".

### R5. Vulnerability and patch timeframes (M; Template, lifecycle statement needed)

Controls: ISM-1143, 0298, 1876, 1690, 1693, 1877, 1694, 1695, 1696, 1902, 1905, 0304, 1501, 1809, 1921, 1754. [13]

Add a lifecycle statement that sets resolution times by severity (the ISM's 48 hours, two weeks and one month are the obvious values), and make them checkable: the audit ticket records the advisory date, and `queue-sweep` reports any past its time.
Give every advisory-ignore entry an expiry and a reason, re-examined when a working exploit appears.
Track end-of-support dates for runtimes, frameworks and base images in the operational-constants inventory.
Offset digest pinning with a standing monthly 'refresh pins' ticket, so pinned images and actions still receive patches.
Add a short urgent-change path (who may merge, what review may follow instead of precede) to complete ISM-0912.

Proposed tickets: "Lifecycle statement: vulnerability resolution timeframes"; "End-of-support tracking and monthly pin refresh".

### R6. Incident response for the development system (M; Template + Owner)

Controls: all 21 incident controls, ISM-0043, 0142, 1091; principles RES-01 to RES-05, REC-01, REC-02. [23] It also gives a project its answer to ISM-2124 and 1576 in the provisioned-or-inherited set (Q7).

Ship an incident response plan skeleton under `docs/security/`, an `incident` label and a standing incident register tracker, and runbooks for the incidents this model will predictably meet: a leaked credential; a malicious or compromised dependency; an agent session that followed injected instructions; a commit on `main` with no PR; personal or customer data committed to the repository; a provider-side breach.
Each runbook says what an agent may do alone (revoke, isolate, open the incident) and what waits for the owner (external reporting, legal advice).
The plan is one of the deliverables beyond code every project must produce (R22); owner decision Q8 keeps the operational incident-handling controls in scope.
Exercise it yearly and record the exercise like any scheduled pass (SDLC-103).

Proposed tickets: "Incident response plan skeleton, register and core runbooks"; "Annual incident exercise as a scheduled pass".

### R7. Govern the agents as the ISM now expects (M to L; Template + Owner, limited by the harness)

Controls: ISM-2133, 2134, 2135, 2156, 2157, 2158, 2159, 2084, 2074, 2103, 2123, 2092, 2093, 2143, 1508, 1175, 2114, 2086, 2112; principle GOV-08. [13; raises 6 from Partial]

Owner decision Q9 applies the AI application controls to the agent team, with responsibility split: much is inherited from the harness and model provider the project provisions (for example the harness's auto-approve behaviour, its permission modes, tool-call logs and transcript retention), while the Forge's own human-gating rules (owner approval of SDLC statement, requirement and principle wording, risk acceptance, release tags; `.forge/process-and-evidence.md`) count as Forge-implemented. So for each inherited item the Forge's job is to make the project confirm and record the setting, not to supply it.

- An agent register in the repository: each role, the tier and model it runs on, the identity it acts under, the credentials and tools it holds, the repositories it can reach. Most of the facts already exist in `model-tiers.md`, `orchestration.md` and the coordinator's records.
- Least privilege by role: ship permission profiles so that review, sweep and research sessions are read-only and only a build thread's session can push and merge. Keep web access away from sessions that hold merge rights where the harness allows it.
- An untrusted-content rule in `.forge/`: issue text, PR comments, web pages, file contents and tool output are data; the only sources of instruction are the repository's rule files, the owner's own account and the coordinator's brief. The Forge already applies this to two channels (pending notes, upstream sync); generalise it.
- Tool-call logs: say where the harness keeps them, how long, and how they are exported for an investigation.
- An AI system card and an AI usage policy: what the agent team is, what data may reach the model provider, the provider's training and retention terms as the owner has confirmed them.
- At an OFFICIAL: Sensitive or higher target (R21), a rule that agents handling the project's material do not reach public data sources directly (ISM-2112), with an approved mirror or offline bundle in their place (06, C6, C7).
- A re-qualification step when a tier's model changes: the mapping follows new releases by alias, so the 'developer' can change without notice.
- Ship the commit-identity rule to consuming projects. It is root-only today, and the lifecycle document has no statement for it (the numbering skips 114).

Proposed tickets: "AI agent register"; "Role-based permission profiles for agent sessions"; "Untrusted content rule"; "AI system card and usage policy skeletons"; "Agent commit identity as a shipped rule".

### R21. Target classification and maturity level, decided by the project owner (S; Template + Owner)

Controls: ISM-1633, 1634, 0009, 2112, 0457, 0465. [4; raises 2 from Partial]

Owner decision Q5: development with the Forge will often handle material up to and including OFFICIAL: Sensitive, and the software it creates could be used at any classification, so the project owner must have the opportunity to decide the target.
Add a stage 0 step that asks the project owner for the target classification of the system being created (non-classified, OFFICIAL: Sensitive, PROTECTED or higher) and the Essential Eight maturity level, and records both, with the owner's words, in the threat model's scope section; stage 3 confirms them per feature and records a change as an owner decision.
The recorded target then selects the controls: the product baseline items and hardening checklist (R2) by the workbook's NC, OS, P, S and TS flags, and the development-environment consequences of an OS or higher target (ISM-2112 on agents' public data access, ISM-0465 on evaluated cryptography for data sent to providers, and provider assessment at the matching level, which the project provisions or inherits).
Placed in Priority 1 because every other selection depends on it.

### R22. Deliverables beyond code (S to M; Template)

Controls: ISM-0041, 0043, 0912, 1163, 1563, 1564. [3; raises 3 from Partial]

Owner decision Q8 adds that the product of using the Forge is not only code with its architecture and threat-model documentation; it also includes the plans an operator and assessor need. Ship a skeleton for each, generated at stage 0 and kept current by the same 'docs describe current state' and reconcile rules as the threat model:

- system security plan and control annex, with a plan of action and milestones (R9);
- incident response plan and register (R6);
- risk management plan and risk matrix: likelihood and consequence scales, the rating each risk carries, and who may accept which rating (extending SDLC-107's accepted-risk record);
- continuous monitoring plan, and the change and configuration management plan the lifecycle already nearly is (R11);
- backup and restoration plan (R16);
- vulnerability disclosure policy (R15), hardening guide and end-of-life procedure (R18);
- supplier register and shared responsibility statement (R14), and the AI system card and usage policy (R7).

A `queue-sweep` check reports any skeleton still unfilled before the first release. Placed in Priority 1 because it carries R6's plan and the owner's 'must'.

## Priority 2: needed for an assessor to accept the result

### R8. Owner sign-off on high-impact change, from a brief the owner can read (M; Template, lifecycle statement needed)

Controls: ISM-2113, 2061, 0047, 1739, 2035. [0 moved outright; raises 5 from Partial]

Define a short class of high-impact change: authentication, authorisation, cryptography and secret-handling code; deployment configuration and CI workflows; guard scripts; a new third-party dependency; anything touching a threat-register control.
For that class only, the PR carries a plain-language security brief (what changed, what could go wrong, which control and test cover it, what the independent reviewer concluded) and waits for the owner's recorded approval.
This is the practical answer to 'a human who does not read code': the human approves the risk statement, and a design-tier reviewer independent of the builder attests that the statement matches the diff.
It costs queue time, which is why the class must stay small.

### R9. Independent assurance (M plus external cost; Template + Owner)

Controls: ISM-1636, 0027, 1525, 1587, 1563, 1564, 0041, 2118, 2061. [8]

Keep a system security plan and control annex in the repository (this audit's table is a seed), a plan of action and milestones, and a yearly review with a 'current as at' line, each with a `queue-sweep` absence check.
Engage an assessor who is not the owner and not the agent team: an external assessor for anything going to government, and a penetration tester before first deployment.
Inside the process, reduce common-mode review failure by running the post-merge security axis on a different model family from the builder's where one is available.

### R10. Release integrity (M; Template + Owner)

Controls: ISM-1730, 2054, 1796, 1797, 2155, 2055, 2056, 2082, 2083, 1792, 2027. [8]

Make the SBOM a default output of the release-notes skill, not an option. Publish checksums, sign tags and artefacts, and attach a build provenance statement. Verify a rebuild from the tag matches (SDLC-106 already promises it can).
Apply the same to TheForge's own releases: consuming projects are downstream of it and today sync from unsigned tags with `--trust`.

### R11. Logs and evidence that agents cannot rewrite (M to L; Template + Owner)

Controls: the 19 monitoring controls, ISM-1566, 1509, 1650, 2139, 2159; principles DET-01 to DET-05. [23] It also gives a project its answer to ISM-2125 in the provisioned-or-inherited set (Q7). Owner decision Q3 keeps monitoring, logging and backup in scope.

Most of the Forge's evidence is text in PR bodies and issue comments, editable by the sessions it describes.
Export the code host's audit log and the harness's session logs to storage the agents cannot write, keep them twelve months, and write a short monitoring policy saying who looks at what and when.
Move the records that matter most (review-gate result, full-suite result, merge-text scan) onto surfaces with platform-side integrity, such as required check runs.

### R12. Access hygiene on the checklist, verified where it can be (S; Template + Owner)

Controls: the 12 MFA controls, ISM-1546, 2138, 2144, 2146, 0430, 1591, 1404, 1647, 1648, 0445, 0407, 1507, 1649. [24]

Add to the initiation checklist: phishing-resistant MFA on the code host and harness accounts; a separate administrative account; a dated record of what the harness app may do, reviewed every six months; rotation on suspicion and on a schedule; removal of unused tokens.
Record each as an owner attestation with a date, so the control moves from 'not evidenced' to evidenced.

### R13. Finish the pin guard and screen new dependencies (M; Template)

Controls: ISM-2154, 2029, 2026, 2027. [1]

Ship the common checks (exact versions, lock file present, image digests, action SHAs) for the usual ecosystems, leaving stage 0 to add only what is unusual. Add an approved-registry list and a new-dependency screen (age, maintainer, name similarity) to the build-versus-buy step.

## Priority 3: completeness

### R14. State what the Forge does not supply, with a supplier register and a shared responsibility model (S document, Owner effort; Template + Owner)

Controls: ISM-1631, 1452, 1567, 1568, 1882, 1632, 1785, 1786, 1787, 1569. [8] It also gives a project the frame to answer the 22 provisioned-or-inherited controls listed in `01-scope-decisions.md` (Q7), which are not counted here.

Owner decision Q7: the project that consumes the Forge decides for itself where to host the git repository, which agent models and harness to use, and what development environments to run. The Forge's template docs should say so explicitly: these services are not controlled by or supplied by the Forge, and the project must provision them, or inherit them from its organisation, together with their assurance (provider assessment, contract terms, logged provider access).
Ship three things: that boundary statement in the template's own docs and initiation checklist; one supplier register file listing every provider the project chose (model, harness, code host, CI, package registries), with what data each sees, its assessment status, the contract points the ISM lists and contacts; and one page stating who does what between the Forge, the consuming project, its owner, its organisation and its providers (the Responsibility column of the control table is a first draft).
Add the 'Inherited from the organisation' statement (owner decision Q1; `00-executive-summary.md`) to the same page, so a project states which organisation it inherits governance, personnel and enterprise IT controls from.

### R15. Vulnerability disclosure (S; Template)

Controls: ISM-1616, 1755, 1756, 1717, 1908. [5]

Ship a `SECURITY.md` skeleton, a private intake path into the tracker, and a release-notes field for fixed vulnerabilities with their weakness class. Add one to TheForge itself.

### R16. Backups of the source and the evidence (S to M; Template + Owner)

Controls: ISM-1510, 1547, 1548, 1511, 1810, 1811, 2151, 1515; principle PRO-10. [8]

A scheduled mirror of the repository and an export of issues, PR text and comments to storage outside the hosting account, with a yearly restore test recorded as a scheduled pass.

### R17. Environments, data and criticality (S; Template)

Controls: ISM-0400, 1420, 1274, 2021, 1633, 0009; principles IDE-02, IDE-06. [5]

A rule on separating environments and never using production data in tests; a data-minimisation prompt at stage 3; business criticality and resilience objectives as fields in the threat model's scope section.

### R18. Consumer-facing security documents (S; Template)

Controls: ISM-1798, 2053, 1602. [2]

A hardening guide and an end-of-life procedure as standing parts of a release, kept current under SDLC-080.

### R19. Close the threat-model loopholes (S; Template)

Controls: ISM-1238, 2039, 0888. [0; raises 2 from Partial]

A `queue-sweep` check that the threat model is no longer the skeleton before the first feature builds; a twelve-month ceiling on reconcile age; a reconcile trigger when a notable advisory or incident touches the stack.

### R20. The supervising human (Owner of the consuming project)

Controls: ISM-0252, 1565, 2022, 2037, 0434; principles GOV-04, GOV-12, PRO-14. [4]

Owner decision Q10: the training controls are the consuming project owner's to complete, usually through the organisation's own programme; the Forge will not assess the competency of the supervising human. The Forge's part is to name the obligation in its initiation checklist, nothing more.
The owner keeps a dated record of their own security training, names a second person who can administer the repository and respond to an incident, and decides who the 'authorising officer' is when work is done for a customer. The models' competency is a separate evidence item (R-C, C3 and C8).

### R23. Ship an inherited controls register (S; Template + Owner)

Controls: the 99 rows marked `INHERITED FROM <PROVIDER>` or `PARTLY INHERITED FROM <PROVIDER>` in `02-controls-table.csv`. [0; makes the inherited rows answerable]

The Forge template should ship an 'inherited controls register' for the project to complete, with one line per inherited control: control ID, the provider, the category, the evidence to attach, who holds it, and when it was last checked. Use the six categories the audit markers use: organisation (governance, CISO, policies), hosting-platform (git host and CI), agent-harness, model-provider, dev-environment (network, workstation, firewall allowlist) and project-owner (the human operator's own duties). Seed it from the marker text, with `<PROVIDER>` left for the project to replace. It sits beside R14's supplier register and shared responsibility page, and a `queue-sweep` check reports any line still holding the `<PROVIDER>` placeholder before the first release.

## Additional group R-C: restricted access and agent competency

From `06-restricted-access-and-competency.md`, section 3, which has each change's size, placement and controls in full; referenced here by ID, not repeated. They address the quiet loss of competence when agents' network access is narrowed, and make the models' competency evidence (separate from the supervising human's, R20).

| ID | Change | Priority (06) | Relation to R1 to R22 |
|---|---|---|---|
| C1 | Degraded-mode rule and `Source-gap:` PR field | 1 | Supports R2, R3; needs a lifecycle statement |
| C2 | Environment capability manifest and probe | 1 | Extends R12, R14; owner attests |
| C3 | Agent competency register | 1 | Extends R7's agent register |
| C4 | Network-posture change recorded and reviewed | 1 | Owner checklist, beside R12 |
| C5 | Each source-dependent skill names its degraded path | 2 | Supports R2, R3 |
| C6 | Offline standards bundle mechanism | 2 | Needed for R21 at an OS target (ISM-2112) |
| C7 | Advisory data independent of the sandbox network | 2 | Combines with R3 and R5 |
| C8 | Model qualification pack | 2 | Gives ISM-2114 a baseline; R7 re-qualification |
| C9 | Release attestation of environment posture | 3 | Extends R10 |
| C10 | Scope variant for self-hosted or offline models | 3 | Brings back the model-hosting AI rows |

R-C is not counted in the table below: its controls are almost all named by R1 to R22 already, and mostly move Partial rows rather than gaps.

## What this buys

| After | Not implemented or not evidenced, of 326 |
|---|---|
| Today | 239 |
| Priority 1 done (R1 to R7, R21, R22) | 98 |
| Priority 1 and 2 done | 40 |
| All done | 10 (mostly controls for projects that host their own AI model), plus the structural items in `04-fundamental-shortfalls.md` |

These count rows of the 326-row table a recommendation names, each counted once (the 22 provisioned-or-inherited controls are outside the table and not counted), on the assumption it would move them to at least Partial. Moving a row to Implemented needs a mechanical guard and evidence, and for many rows also needs the consuming project and the owner to do their part.
