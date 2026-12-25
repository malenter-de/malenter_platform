# haushaltsrecht

Statutory rules of German state municipal budget law (*kommunales Haushaltsrecht*),
packaged as one immutable profile per federal state (`StateProfile`). It knows no
PDF, no database and no municipality, and has no external dependencies.

## What it holds

- **Model forms and total rules (`forms.py`, `state_forms.py`):** named rows,
  blocks, totals, outflow rows, closing roles, third-party sub-rows, row mappings
  between partial/overall plans and annual accounts, plain German and English row
  names, stable URL slugs, and § 6 Abs. 1 Nr. 1 GemHVO preliminary-report tax
  overview line specifications.
- **Product framework (`state_forms.py`, `frameworks/product_areas.toml`):**
  product areas, valid code patterns, formatting and strict validation. Any code
  or key that does not fit the state's framework raises
  `InvalidFrameworkCodeError` naming both the code and the unit — never silently
  cutting or coercing foreign codes.
- **Chart of accounts (`account_chart.py`):** non-cash and internal-charge
  classifications, unambiguous printed-abbreviation expansions, 50-character
  truncation markers, and statutory district-levy account matching.
- **State profiles (`profiles.py`):** plain lookup table `STATE_PROFILES` and
  `get_state_profile(code)` returning one `StateProfile` per state (currently
  Schleswig-Holstein, `"SH"`). An unknown state raises `UnknownStateError`.
