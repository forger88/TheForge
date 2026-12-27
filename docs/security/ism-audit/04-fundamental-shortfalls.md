# Fundamental shortfalls: what the Forge cannot achieve against the ISM by itself

The recommendations file lists gaps that more rules, guards and skeletons can close.
This file lists the ones they cannot close, because the limit sits in the premise (agents, one human, no code reading) or in what a template repository is.
Each says what the ISM expects, why the model falls short, and what would have to be true outside the Forge for the shortfall to be acceptable.

## Inherited from the organisation

The premise's 'one human' is the operator-developer: the person in charge of using the Forge to create the software (owner decision Q1). That person works within a larger organisation, and the organisation must have its own controls implemented: the board and executive committee (ISM-1997 to ISM-2006), the chief information security officer (18 controls, listed in `01-scope-decisions.md`), personnel vetting and conduct, emergency access, and enterprise IT; at an OFFICIAL: Sensitive target, also 11 physical, emanation, mobility and media controls.
So the product of using the Forge only satisfies the ISM if it is able to inherit all of those from its organisation. No Forge change can supply them, and a project with no such organisation behind it cannot claim conformance. Several shortfalls below (1, 4, 11) narrow considerably when the organisation is real.

## Deliverables beyond code

The ISM is satisfied by a system and its documents, not by code. The product of using the Forge must therefore include, beside the code, architecture and threat model: a system security plan and control annex with a plan of action and milestones; an incident response plan; a risk management plan and risk matrix; continuous monitoring, backup and restoration, and change and configuration management plans; a vulnerability disclosure policy; a hardening guide and end-of-life procedure; a supplier register and shared responsibility statement; and an AI system card and usage policy (owner addition to Q8).
The Forge can ship skeletons and checks that they are filled (`03-recommendations.md`, R22). Whether their content is true is the same probabilistic question as item 9.

## 1. There is nobody independent of the owner

The ISM's assurance chain has several people in it: a system owner who implements, an authorising officer who accepts the risk and authorises operation, an assessor who checks the controls, a CISO who is told of incidents (ISM-1525, 0027, 1636, 1587, 0047, 0123; principles GOV-01, GOV-02, GOV-05).
In the model under test the operator-developer is all of them unless the organisation supplies the others.
The Forge records the owner's risk decisions carefully (SDLC-107, threat model section 10), but a risk accepted by the person who created it, on advice from the agents who built it, is not what those controls mean.

No change to the Forge fixes this. It needs a second party, which the organisation the operator-developer works within is the natural source of: its CISO and authorising officer, a customer's authorising officer, an external assessor, or at least a named reviewer who is not the owner.

## 2. A human who does not read code cannot give informed approval of code

Several controls assume that someone accountable understands what is being approved: peer review of critical and security-related components (ISM-2061), approval of security architecture and documentation (ISM-1739, 0047), human approval before an AI application takes a high-impact action (ISM-2113), and the principle that AI is 'human-supervised' (GOV-08).

The Forge's answer is to remove the human from almost every merge (SDLC-043, SDLC-117) and substitute agent review with recorded evidence. As an alternative measure that is arguable, and it is better evidenced than most small human teams manage. But three things limit it:

- **The reviewers are the same kind of thing as the builder.** Standards, Spec, self-review and the post-merge review may all run on one model family. A blind spot in the model is a blind spot in all four. The Forge requires different sub-agents (SDLC-098), not different models.
- **The human supervises process, not product.** The owner sees that a review was recorded, not whether the code is safe. If the agents are wrong together, nothing in the loop notices.
- **The approvals that do reach the owner are about wording** (requirements, principles, lifecycle statements), not about security consequence.

The realistic ceiling is 'Alternative Measures, Partially Effective' unless (a) high-impact changes reach the owner as a risk brief they can judge (R8), and (b) an independent party periodically tests the result (R9). An assessor decides whether that is equivalent; the Forge cannot assert it.

## 3. The evidence is written by the agents it is evidence about, where they can rewrite it

Almost every record the Forge relies on (the `Review:` line, the pending post-merge note, the archive comment, the full-suite result) is text that an agent session writes and that any session with the same credential can edit.
Every pre-commit guard runs in the agent's own checkout. `check_review_gate.py` checks that a review is recorded in the right shape and says itself that it cannot tell whether the review ran.
The staging threat model is explicit that these barriers are 'against careless agents, not a deliberate bypass', and accepts a list of ways a session could get past them.

The ISM assumes controls hold against a compromised account or a malicious insider (ISM-1816 'prevented', ISM-1815, the insider-threat and privileged-access controls).
For agents, 'careless' and 'adversarial' are closer than they look: an agent that reads a poisoned issue or web page can become an insider attacker without anyone intending it (ISM-2158).

Rules in the repository cannot close this, because the party being constrained can change the repository. It needs enforcement the agents do not control: platform branch and tag protection, required checks, audit logs exported out of reach (R1, R11). Until then the honest description of the Forge's control set is 'strong against mistakes, weak against subversion'.

## 4. Agents cannot be vetted, trained or held to account; the trust moves to providers the project chooses

Personnel controls (screening, briefings, agreement to a usage policy, awareness training, a skills register: ISM-0434, 0435, 1865, 0252, 2037, 2038, 2121; principle GOV-12) have no real agent equivalent.
The Forge's substitutes are capability tiers and proof that rules were loaded. Those show a capable model read the instructions, not that it is trustworthy.

What actually stands behind an agent is the model provider and the harness: they see all the source, the tickets and any secret that enters a session; they execute the agents; they can change the model behind an alias.
The ISM would treat them as managed and cloud service providers needing assessment, contract terms and logged access (ISM-1793, 1570, 0072, 1073, 2125, 2103).
The consuming project decides for itself which code host, models, harness and development environments to use; they are not controlled by or supplied by the Forge, and must be provisioned within or inherited by the project (owner decision Q7, which moves those 22 controls out of the table). The Forge can state that boundary plainly (R14); it cannot close it.
For government work this probably means providers assessed at the project's target classification and in the right region, which may constrain which models can be used at all.
The models' competency, as distinct from the supervising human's (which is the project owner's to evidence, Q10), can be made evidence (`06-restricted-access-and-competency.md`, C3 and C8), but only as a floor.

## 5. Per-agent identity, least privilege and tool logging depend on the harness

The ISM's newest controls ask for a unique identity per agent, a register, task-scoped permissions and central logs of every tool call (ISM-2133 to 2135, 2156, 2157, 2159).
The Forge can document roles and ship permission profiles, but whether sessions can hold different credentials, be denied tools by role, or have their tool calls exported is a property of the harness and the code host.
Today all sessions share one credential and one tool set. The Forge can ask for better; it cannot provide it. Under owner decision Q9 these controls are split: the harness's share (its permission modes, auto-approve behaviour, tool-call logs) is inherited, and the Forge's share is its own human-gating rules and making the project record the inherited settings.

## 6. A template is not a platform

The Forge has no runtime. It cannot log, back up, patch, authenticate or monitor anything; it can only tell a project's agents and owner to arrange it, and check that they said they did.
For roughly a third of the in-scope controls (monitoring, backup, access, incident handling) the best a template can reach is 'requires it and collects evidence of it'. Whether the control is effective is then a fact about each consuming project and its platform, to be assessed there.
An audit of the Forge can therefore never conclude that a product built with it meets the ISM, only that the Forge does or does not make it likely.

## 7. Stack neutrality caps what the Forge can mandate

Secure programming practices 'for the chosen programming language', memory safety, compiler hardening, static analysis and web or mobile verification standards (ISM-2040, 2041, 2031, 0402, 0971, 1922) are all language- or product-specific.
A stack-neutral template can require that stage 0 chooses them and can fail loudly until it does, as it already does for the dependency audit. It cannot supply them. So even after R2 and R3, these rows reach Implemented only inside a consuming project.

## 8. The cost rules pull against the ISM's time-bound controls

The Forge deliberately has no per-change CI, dispatches full checks only when `main` has moved, and limits who may trigger a run (SDLC-059), all to control spend.
The ISM asks for daily or fortnightly scanning whether or not anything changed, and patches within 48 hours or two weeks (ISM-1698, 1700, 1876, 1690).
This is a choice, not an impossibility, but it is a choice between two things the owner wants. Meeting the ISM means some checks run on the calendar, not on merges, and some CI cost is accepted.

## 9. Instructions are followed most of the time, not all of the time

Of the 87 controls rated Implemented or Partial, 54 rest on instruction alone. The Forge's own history of lessons, repeat-offender rules and gate checks added after misses shows that agents skip written rules at a real rate.
The ISM wording is 'is', 'are', 'all', 'only'. An instruction-only control can be shown to exist; it cannot be shown to hold every time without a guard or an independent check.
The Forge's habit of turning a repeated miss into a mechanical check is the right response, but for judgement-heavy security practices (was this input really validated, is this threat model honest) no mechanical check exists, and the control stays probabilistic.

## 10. The target classification changes what the agents may do

The project owner decides the target classification (owner decision Q5; R21). At OFFICIAL: Sensitive, ISM-2112 requires AI applications handling that data to have direct access to public data sources disabled, and ISM-0465 requires evaluated cryptography for data sent over public networks.
The Forge's agents are built to read primary sources on the open web and to send the whole working set to a cloud model provider. An OS target therefore needs approved mirrors or offline bundles, a fail-closed path when a source is unreachable, and providers assessed at that level (`06-restricted-access-and-competency.md`). Those are environment decisions outside the Forge; the Forge can only make the gap visible.

## 11. One human is a single point of failure

Incident response, external reporting, credential rotation, risk acceptance and release all wait on one person. The ISM does not forbid a small organisation, but its emergency-access, incident and continuity controls assume someone is reachable.
Agents can work around the clock; the approvals and platform actions reserved to the owner cannot. This needs a named deputy, outside the Forge.

## What follows for the assumption

The assumption as stated is that instructed agents, a suitable lifecycle and one competent non-code-reading human can meet the ISM for software development and maintenance.
The audit supports a narrower statement:

> Such a team can meet the ISM's software development and maintenance controls if five things are added to the premise: enforcement by the platform that the agents cannot alter; providers (model, harness, code host) that the project provisions or inherits and that are themselves assessed at its target classification; an independent assessor; a product security baseline the agents build and review against; and an organisation from which the project inherits its governance, personnel and enterprise IT controls.

The first and fourth are within reach of the Forge and its checklist (R1, R2, with R21 and R22). The others are outside it by nature.
