# ISM audit of TheForge

An audit of TheForge's own template and process against the Australian Cyber Security Centre's Information Security Manual (ISM) controls workbook, September 2026 release.
It was audited at commit `63b04d3` on 2026-12-04.
The analysis was done by a design-tier model, with the data gathered by the mechanical tier.

## Files

- `00-executive-summary.md`: the verdict, the counts and the main findings.
- `01-scope-decisions.md`: the assessed boundary, assumptions, scoping of every control, and the owner's decisions on the ten scope questions.
- `02-controls-table.csv`: the full control table, one row per assessed control, with ratings, responsibility, classification applicability and inheritance category.
- `02a-controls-table-software-development.md`, `02b-controls-table-governance-assurance.md`, `02c-controls-table-management-access-crypto.md`: the same table in readable form, grouped by area.
- `03-recommendations.md`: recommendations R1 to R22, with the controls each addresses.
- `04-fundamental-shortfalls.md`: what the Forge cannot achieve against the ISM by itself.
- `05-anything-missed.md`: limits of the audit and matters outside the control table.
- `06-restricted-access-and-competency.md`: restricted-access and model-competency controls and the changes they call for.

## Rating vocabulary

The ratings and responsibility terms are defined in `01-scope-decisions.md`, assumptions section, and in the header of each controls table file.

## Status

This is a point-in-time assessment.
It goes stale as `template/` changes.
It is refreshed by repeating the audit, when the owner decides; the `security-docs` skill's reconcile mode does not cover it.

Last audited: 2026-12-04, commit 63b04d3

## Inherited-control markers

Rows marked `INHERITED FROM <PROVIDER>` (or `PARTLY INHERITED FROM <PROVIDER>`) carry a placeholder.
The consuming project replaces `<PROVIDER>` and attaches its own evidence.
