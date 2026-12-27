# Anything else: principles, things outside the brief, and limits of this audit

## 1. The ISM principles sheet

The workbook has a second sheet of 49 cyber security principles. They were not in the request, but the Info sheet says the same assessment applies to them, and they are a quick way to see the shape of the result. Rated at summary level, on the same basis as the controls (what the Forge mandates and enforces in a consuming project).

**19 Partial, 24 Not implemented, 6 out of scope, none Implemented.**
The Partial ratings cluster in GOVERN, IDENTIFY and PROTECT, where lifecycle discipline counts. DETECT, RESPOND and RECOVER are almost entirely Not implemented: the Forge is built to prevent defects, and has nothing for noticing or handling a security event.

| Function | Identifier | Topic | Rating | Note |
|---|---|---|---|---|
| GOVERN | GOV-01 | Executive cyber security accountability | Partial | The owner is the accountable role (SDLC-008), but accountability for cyber security is not stated and nobody holds the owner to it. |
| GOVERN | GOV-08 | Executive artificial intelligence accountability | Partial | The principle closest to the premise. Supervision exists for wording and risk acceptance; code merges are unsupervised by design (SDLC-043). See 04, item 2. |
| GOVERN | GOV-02 | Cyber security leadership | Not implemented | No security leadership role distinct from the owner; no risk reporting. Structural (04, item 1). |
| GOVERN | GOV-04 | Cyber security resourcing | Partial | Capability tiers match work to model strength (SDLC-010). Human resourcing is one person. |
| GOVERN | GOV-09 | Security risk management responsibilities | Not implemented | No shared responsibility model between Forge, project, owner and providers (R14). |
| GOVERN | GOV-03 | Security risk management assurance | Partial | Threat model, post-merge security axis and owner risk decisions exist; no independent monitoring of them. |
| GOVERN | GOV-05 | Security risk acceptance | Partial | Accepted risks carry the owner's recorded words (SDLC-107). There is no authorisation-for-use step and the accepter is the creator. |
| GOVERN | GOV-06 | Security risk communication | Partial | Open security gaps and accepted risks go in release notes (SDLC-078). Inherited provider risks are not communicated. |
| GOVERN | GOV-10 | System exposure minimisation | Not implemented | Not shipped. The staging repository has strong disclosure controls for itself (denylist, merge-text scan, publish snapshot), all root-only. |
| GOVERN | GOV-11 | Supplier cyber security assurance | Not implemented | No supplier assurance for the model provider, harness or code host (R14). |
| GOVERN | GOV-12 | Personnel suitability assurance | Not implemented | No suitability assurance for the human; none possible for agents beyond capability tier (04, item 4). |
| GOVERN | GOV-13 | Cyber security and safety | Out of scope | Out of scope: no safety-related system assumed. |
| GOVERN | GOV-14 | Legacy system management | Partial | The retrofit skill and shrink-only baselines bring an existing code base under control without pretending it is clean. No security-specific treatment of legacy. |
| GOVERN | GOV-07 | Continuous cyber security improvement | Partial | Lessons, repeat-offender rule and retrospectives improve the process. No threat intelligence and no exercises. |
| IDENTIFY | IDE-01 | Asset identification | Partial | Threat-model asset table; pin and lock files. No inventory of identities, credentials or services. |
| IDENTIFY | IDE-05 | Asset interdependencies | Partial | Trust-boundary peers and security assumptions are recorded per project. Impact of one system's compromise on another is not. |
| IDENTIFY | IDE-02 | Business criticality rating identification | Not implemented | Business criticality is never asked for (R17). |
| IDENTIFY | IDE-03 | Security requirement identification | Partial | Requirements specification and threat-register controls; no security requirements baseline (R2). |
| IDENTIFY | IDE-06 | Resilience requirement identification | Not implemented | Resilience requirements are never asked for (R17). |
| IDENTIFY | IDE-04 | Security risk identification | Partial | STRIDE threat modelling with recorded risk decisions is the Forge's strongest security practice. No threat-intelligence input. |
| PROTECT | PRO-01 | Secure system lifecycle | Partial | A full lifecycle from idea to release with security steps in design and review. Secure by Design and Default are not named; decommissioning is absent. |
| PROTECT | PRO-16 | Cyber supply chain security | Partial | Pinning, vendored-skill locks and sync trust checks. No supplier assessment, signing or coordinated incident response. |
| PROTECT | PRO-13 | Identity, credential and access management | Not implemented | Left wholly to the platform and owner; not required or evidenced (R12). |
| PROTECT | PRO-12 | Least privilege access | Not implemented | All agent sessions share one credential and tool set (R7). |
| PROTECT | PRO-05 | Secure administration | Partial | Administration by ticketed PR is accountable and auditable. `main` is not protected against direct change (R1). |
| PROTECT | PRO-04 | Secure configuration management | Partial | Configuration lives in version control with drift and override checks (SDLC-105). No hardening baselines; no enforcement on a running system. |
| PROTECT | PRO-06 | Vulnerability management | Partial | Dependency audit path and MoSCoW triage. No timeframes, no static or dynamic testing, no verification of mitigation (R3, R5). |
| PROTECT | PRO-07 | Trustworthy software | Partial | Dependencies pinned and locked. Nothing signed or verified as authentic (R10). |
| PROTECT | PRO-08 | Cryptographic protection | Not implemented | No cryptographic standard (R2). |
| PROTECT | PRO-17 | Cryptographic agility | Not implemented | No cryptographic agility or post-quantum planning (R2). |
| PROTECT | PRO-10 | Regular and proven backups | Not implemented | No backups of repository, tracker or evidence (R16). |
| PROTECT | PRO-18 | Network segmentation and segregation | Out of scope | Out of scope: operator network. |
| PROTECT | PRO-19 | Operational technology isolation | Out of scope | Out of scope: operational technology. |
| PROTECT | PRO-20 | Remote access to operational technology | Out of scope | Out of scope: operational technology. |
| PROTECT | PRO-09 | Content filtering | Out of scope | Out of scope: security-domain gateways. |
| PROTECT | PRO-14 | Cyber security awareness training | Not implemented | No training for the supervising human (R20). |
| PROTECT | PRO-15 | Physical access control | Out of scope | Out of scope: physical security. |
| DETECT | DET-01 | Centralised event logging | Not implemented | No central, protected log; evidence is editable by the agents (R11). |
| DETECT | DET-04 | Baselined high-risk access activities | Not implemented | No baseline of access activity. |
| DETECT | DET-02 | Cyber security event detection | Not implemented | Process anomalies are caught by Main Health and the queue sweep; security events are not looked for. |
| DETECT | DET-03 | Cyber security incident identification | Not implemented | Nothing defines or identifies an incident (R6). |
| DETECT | DET-05 | Detection capability efficacy | Not implemented | No detection capability to evaluate. |
| RESPOND | RES-01 | Cyber security incident planning | Not implemented | No incident, continuity or recovery plan (R6, R16). |
| RESPOND | RES-05 | Cyber security incident coordination | Not implemented | Incident roles are undefined (R6). |
| RESPOND | RES-03 | Cyber security incident response | Not implemented | No containment or eradication procedure; fix-forward and bug-first rules are the nearest thing. |
| RESPOND | RES-02 | Cyber security incident reporting | Not implemented | No reporting path, inside or outside (R6). |
| RESPOND | RES-04 | Cyber security incident insights | Partial | The lessons file and repeat-offender rule would capture insights if incidents were recognised as such. |
| RECOVER | REC-02 | System recovery assurance | Not implemented | No post-incident assurance step. |
| RECOVER | REC-01 | Business operations resumption | Not implemented | No post-incident risk acceptance step. |

## 2. Things the brief did not ask about that I think matter

**The Forge's own threat model assumes a weaker adversary than the ISM does.**
`docs/security/threat-model.md` is thorough, and it is candid that its controls are a barrier 'against careless agents, not a deliberate bypass'. Its section 10 accepts, with the owner's recorded words, that nothing server-side protects `main`, release tags or `green`, and that several guards trust a local ref a session could rewrite.
Those were reasonable calls for a private template repository. They are not compatible with a claim of ISM conformance, and each would need revisiting if that claim is the goal.
Section 8 of that document reads 'None open'; this audit suggests that is true only against the document's own narrower adversary.

**TheForge is itself a supplier.**
Every consuming project is downstream of it, syncing rule files and executable guard scripts with `copier update --trust`. From the consumer's side the ISM's supply chain controls apply to TheForge: is it delivered with integrity, is it authentic, does it disclose vulnerabilities, has it been assessed?
Today its releases are unsigned annotated tags, it has no `SECURITY.md`, and its trust-diff check tells a consumer what changed, not whether to trust it.
A project claiming ISM conformance would have to list TheForge as a supplier and would currently have little to show for it. Publishing a control annex like this one with each release would be a cheap, strong answer.

**The 'developer' can change without notice.**
The tier mapping names models by alias so that it 'follows new releases'. When the provider moves the alias, every agent in every role is replaced at once, with no qualification step. The ISM's nearest controls are behaviour baselines for AI applications (ISM-2114) and model integrity (ISM-2086). A short regression pack run when a tier's model changes would be the equivalent of a probation period.

**Everything the agents see goes to the provider.**
Source, tickets, design discussions and anything pasted into a session leave the organisation. The Forge has no data-handling rule: nothing says what may not be shown to an agent (customer data, production credentials, material under a confidentiality obligation). For government work this is likely to be the first question asked, before any control table.

**Pinning and patching pull against each other.**
The Forge pins everything, down to image digests, and treats any pin move as its own ticketed PR. That is good supply-chain practice and it also means nothing is ever patched by default. Without a standing refresh (R5), a well-run Forge project drifts steadily out of patch compliance while every guard stays green.

**The dependency audit can sit unrun.**
It is dispatched only in the scheduled pass, and the pass is skipped when `main` has not moved. A finished, quiet product, which is exactly the maintenance case the owner asked about, gets no vulnerability scanning from the Forge's own routine.

**Nothing forces the threat model into existence.**
A new project gets an empty skeleton that tells it to record 'Open gap: no threat model yet' on the tracker until bootstrap has run. Stage 3 then writes security sections 'against' that file. No check stops features being built against an empty threat model.

**Controls the staging repository has but does not ship.**
The commit-identity rule, the denylist and merge-text scans, the publish-snapshot scan and the identity check on merge commits are all root-only. They are information-disclosure controls (principle GOV-10) that a consuming project with any confidentiality need would want. The lifecycle document also has no statement behind the identity rule: its numbering runs 113, 115.

**Essential Eight, briefly.**
The workbook maps 126 controls to the Essential Eight. 22 of the in-scope controls are needed for Maturity Level One (patching timeframes, vulnerability scanning frequency, MFA, privileged access, backups). None is rated Implemented: 2 Partial, 17 Not implemented, 3 Not evidenced. A Forge project does not reach Maturity Level One on the parts of the Essential Eight a software team owns. Application control, macro settings and user application hardening were scoped out as enterprise IT.

**Single-human continuity.**
The six emergency-access controls were scoped out as enterprise identity administration, but the underlying point applies: if the owner is unavailable or loses access to the hosting account, there is no documented second route in.

**Licensing is credited for skills only.**
`THIRD_PARTY.md` and the skills lock cover vendored skills. A project's library dependencies have no licence check. This is not an ISM matter, but an SBOM (R10) would give it for free.

**Where the Forge is ahead.**
The ISM gives one line each to things the Forge does unusually well: maintainable structure (ISM-2043), tested code (ISM-2062), root-cause and class-wide fixes (ISM-1909), issue-linked change (ISM-2025), threat modelling (ISM-1238). Its change-control evidence is better than most human teams could produce. The rating counts understate that, because the ISM does not weight controls.

## 3. Limits of this audit

- **Desk review only.** I read the rules, skills, scripts, hooks, workflows, the threat model, the ADR index and the lifecycle document. I did not observe a consuming project, run the guards against bad input, or test whether agents follow the instructions. Every 'Implemented' is 'mandated and, where stated, mechanically checked', not 'observed to be effective'.
- **Descriptions, not guidance.** The workbook carries each control's one-sentence description. The ISM's surrounding guidance, which says how a control is meant to be read, was not in the data. Where a control's intent was unclear I read it literally.
- **I am rating a framework with a tool built for a system.** The annex template assumes a deployed system with an owner and an assessment boundary. Applying it to a template repository required the conventions in the scope file (four responsibility holders, conditional controls, 'not evidenced'). An assessor would rate a specific product built with the Forge, and would get different numbers.
- **Ratings in groups.** The software development guideline's 114 controls were rated one by one. Elsewhere, controls that fail for the same reason (the 36 cryptography rows, the 16 monitoring rows) share one comment. The CSV has the full text for each.
- **The counts are dominated by absence, and partly by scope.** 91 of the 326 rows are conditional on what a project builds, and 85 of those are Not implemented. Without the conditional rows the picture is 11 Implemented, 70 Partial, 131 Not implemented, 23 Not evidenced, of 235. Collapsing the cryptography rows would shift the totals again (the owner chose to keep them separate, Q6). The verdict does not depend on which cut is used.
- **'Partial' is wide.** It runs from 'one missing element' (the change and configuration plan, ISM-0912) to 'a weak proxy' (model self-report as integrity verification, ISM-2086). The comments say which.
- **No assessor's judgement on alternative measures.** Ten controls are rated as Alternative Measures, nine of them because agents stand in for a human role. Whether that is acceptable is exactly the question the owner posed, and only an accredited assessor or a customer's authorising officer can answer it for a real engagement.
- **The first-pass scoping was mechanical.** Every borderline topic was confirmed or moved out, 65 first-pass inclusions among them, but I did not re-read all 477 first-pass exclusions control by control; I checked them by section and topic name.
- **Scope follows the owner's decisions.** The table reflects the owner's answers to the ten scope questions (`01-scope-decisions.md`), including the classification range of non-classified through OFFICIAL: Sensitive. A project targeting PROTECTED or higher needs its own re-cut.
- **A point in time.** The repository was read at commit `63b04d3` (2026-12-04). The Forge changes daily.
- **Method as directed.** Data was extracted mechanically, checked for completeness, then analysed here. The inventory's one-line descriptions were not relied on for any rating; each cited file was opened or searched. Absences (no static analysis, no secret scanning, no OWASP reference, no signing, no backup rule, no disclosure policy) were confirmed by searching `template/`, `docs/`, `CLAUDE.md` and `copier.yml`.
