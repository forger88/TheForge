# Executive summary: TheForge against the ISM

Commit `63b04d3` (2026-12-04); ISM workbook, September 2026; development rated against non-classified through OFFICIAL: Sensitive. Owner scope decisions applied (`01-scope-decisions.md`).

## Verdict

**The assumption does not hold for the Forge as it ships today.**
The Forge is strong where the ISM asks for disciplined change: one authoritative source, ticketed and traced change, recorded reviews, threat modelling, tested code, class-wide fixes.
It is nearly silent on what makes software *secure*: no secure-coding or cryptographic standard, no security testing beyond a stub dependency audit, no secret scanning, no incident response, logging, backup or disclosure process, and little governance of the agents themselves.
Its evidence records what agents did, never what they could reach, so narrowed access quietly lowers competence (`06-restricted-access-and-competency.md`).

A narrower assumption is reachable: agents plus one non-code-reading operator-developer can meet these controls **if** the platform enforces what agents cannot alter, the services the project provisions are assessed, an independent assessor exists, agents build against a product security baseline, and the project inherits its organisation's controls (`04-fundamental-shortfalls.md`).

## Boundaries

**Inherited from the organisation.** The single human is the operator-developer, not the organisation. The Forge's product satisfies the ISM only if it can inherit the board, CISO, personnel, emergency-access and enterprise IT controls from its organisation (28 governance controls by ID, plus 11 more at OFFICIAL: Sensitive; listed in `01`).

**Provisioned by or inherited into the project.** The code host, model provider, agent harness and development environments are the project's choice, not supplied by the Forge; their 22 managed-service controls are listed in `01`, outside the table.

**Deliverables beyond code.** Using the Forge must also produce: system security plan and control annex, incident response plan, risk management plan and risk matrix, continuous monitoring, backup and change management plans, disclosure policy, hardening guide, supplier register and AI system card (R22).

## Counts

326 controls in the table, 22 provisioned or inherited by the project, 112 above OFFICIAL: Sensitive, 683 out for other reasons, of 1,143.

| Rating | All in table | Software development guideline |
|---|---|---|
| Implemented | 11 | 9 |
| Partial | 76 | 34 |
| Not implemented | 216 | 65 |
| Not evidenced (inherited) | 23 | 6 |
| Total | 326 | 114 |

Of the 87 Implemented or Partial, 33 have a mechanical guard; 54 rest on instruction alone.
28 controls presume distinct human roles; 10 are rated as alternative measures.
Three rows apply only from OFFICIAL: Sensitive; ISM-2112, disabling agents' direct public data access, conflicts with how the Forge sends agents to primary sources.
Principles: 19 Partial, 24 Not implemented, 6 out of scope.

## Top five gaps

1. **No product security baseline.** 85 conditional product controls are unaddressed.
2. **Guards run where agents can skip them, and the evidence is theirs to edit.** `main` is unprotected on the platform (ISM-1816).
3. **No security testing or patch discipline**, and no fail-closed path when advisories are unreachable.
4. **Nothing for when things go wrong**, and none of the plans beyond code.
5. **Agents ungoverned.** One shared credential, no register; inherited harness settings unrecorded.

## Top recommendations

1. **R1** Platform protection of `main`, `green` and release tags.
2. **R2** Product security baseline and hardening checklist (closes 80 gaps).
3. **R21** Project owner decides and records target classification and maturity level at stage 0, confirmed at stage 3; product controls selected by it.
4. **R3 to R6, R22** Security testing, secret scanning, patch timeframes, incident response, deliverables beyond code.
5. **R7 and R-C (C1 to C4)** Agent register, permissions, untrusted-content rule; degraded-mode rule, environment manifest, model competency register.

Priority 1 takes the gaps from 239 to about 98. For an assessor, add R8 (owner sign-off from a risk brief) and R9 (independent assessment).

## Owner decisions

All ten scope questions are answered; `01-scope-decisions.md` records each answer.
