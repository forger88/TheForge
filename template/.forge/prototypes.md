# Prototype branches never land on main

Throwaway code that answers a question (a library trial, a spike, a UI variation, a proof of concept) lives on its own `prototype/<name>` branch.
The issue it serves points at the branch and records the verdict.
The decision lands on `main`; the prototype branch never does, and it is deleted once the verdict is captured.

Small, selected hunks of a prototype (a spacing tweak, a label) may be copied into an ordinary change that merges to `main`, which meets the same ticket, test and review rules as any other code (SDLC-036).
A prototype wanted whole, or a feature that still needs design, is rebuilt through the feature pipeline, never promoted.
A `keep:` commit made with the owner in an interactive UI refinement session (`.agents/skills/interactive-ui-refinement-session/SKILL.md`) is production code, not prototype code, so this rule does not apply to it.

## Why

An experiment left on `main` behind a flag bends the real code around itself: every change keeps both sides of the flag working, reviewers read code that may never ship, and nobody schedules its removal.
Copying a small hunk into a reviewed change brings none of that across, and rebuilding a trivial approved edit from a description only costs rounds of instruction.
