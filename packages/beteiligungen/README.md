# `beteiligungen`

Standalone application package for municipal organisations, holding relations
and yearly holding facts (`beteiligungen` dataset).

- Depends only on `malenter` and `haushaltsrecht` — never imports `haushalt`
  and never imports a PDF reader directly (reads files through `malenter.sandbox`).
- Names no municipality and no organisation in code; everything municipality-specific
  lives in `instances/<name>/organisations.toml` and `instances/<name>/sources/`.
- Releases into `published.organisation`, `published.organisation_relation`,
  `published.beteiligungen_fact`, and `published.beteiligungen_check`, and
  freezes answers validated against `spec/api/beteiligungen.openapi.yaml`.
- Unlabelled plan year columns carry `basis = "unstated"` (beaten by printed
  `actual` or `plan` readings; carrying a German note where `unstated` is the
  only reading), facts carry verbatim overview footnotes and outside-period
  notes, and the `Holdings Overviews` gate stage in `scripts/project_checks.py`
  keeps those invariants in place.
