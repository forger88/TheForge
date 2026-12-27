# ADR-0016: Every timer tick asks the coordinator to reload, and the core holds the timer thread's brief

**Status:** accepted; adds constraint 13 to ADR-0012's list (ADR-0012's other constraints stand unchanged)

## Context

The coordinator has no wake timer of its own, so a separate timer thread wakes it every 30 minutes.
ADR-0014 made a timer's ask to reload valid (constraint 12), but nothing in the forge said a timer thread must send that ask, or what the thread's brief contains.
That brief lived only in a project's own instructions, which are never synced, so it was never part of the forge.

## Decision

Constraint 13: every timer tick, from the coordinator's own wake or a timer thread, asks the coordinator to reload; it runs the full self-check (constraint 12).
The timer thread's brief is held verbatim in `.forge/coordinator-core.md`, "The 30-minute timer is essential", and the thread does nothing but count ticks, list the `queued` and `in-flight` tickets with the change since the last tick, report marker lag, and send that reminder (owner decision, 2026-12-04: the coordinator can lose its memory between ticks).
The timer thread stays mechanical-tier.
A standing owner decision can still add a line to the tick.

### Options considered

- **The brief in the coordinator skill.** Rejected: the skill holds look-up procedures the coordinator can skip, while the core is read in full at every reload.
- **The brief in project instructions only.** Rejected: that is where it lived before, and why the forge never carried it.

## The guard for this constraint

| Constraint | Guard |
|---|---|
| 13 | `ConstraintGuards.test_constraint_13_every_tick_asks_for_a_full_reload` |

## Consequences

- Each tick costs a full reload (two small mechanical helpers every 30 minutes), which is what the owner asked for.
- Constraint 8's guard now pins the reworded timer-thread sentence.
