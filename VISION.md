# malenter_platform — Vision

**The open data platform behind malenter.de: sources, loader, API and MCP for the budget, council, calendar, elections and environment of Malente**

---

## Core Philosophy & Mission

**TO-BE:** What is the ultimate goal of this project?
> **The Prime Directive:** [e.g., "Data Integrity is paramount" or "Reproducibility above all else"]. 
> Every design decision must subordinate to this principle.

---

## Architecture & Technology Vision

### Tech Stack
- **Language/Runtime:** Python 3.15
- **Build/Orchestration:** `uv`, `hatchling`, `just`



### Key Concepts
- **Immutability of Raw Data:** Raw data is never modified.
- **Named processing stages:** Data flows from `raw` through `corrected` to
  `filtered`. Name each stage after what it did to the data — this project rejects
  borrowed paradigm names (Bronze/Silver/Gold, Data Lake) because they promise a
  structure the code does not have.

---

## Component Architecture

| Component / Module | Role & Responsibility | Status |
| --- | --- | --- |
| `packages/malenter` | Core analysis package: reusable functions, configuration, data loading, processing, and plotting logic | AS-IS |
| `[Module Name]` | [Description] | Planned |

---

## Design Principles

1. **Keep It Simple, Stupid (KISS)** — Avoid over-engineering. Write boring, robust code.
2. **Reproducibility** — A fresh checkout must produce identical results.
3. **Transparency** — Log generously, fail fast and loudly.
4. **Modularity** — Separate data extraction from processing and analysis.

---

## See Also
- **[README.md](README.md)** — Project overview
- **[ROADMAP.md](ROADMAP.md)** — Milestone planning
- **[AGENTS.md](AGENTS.md)** — Binding rules for AI coding assistants

> **AI Agents:** This document is normative. When designing new modules or refactoring architecture, you **MUST** consult the Design Principles and Architecture above. Do not deviate without explicit human approval.
