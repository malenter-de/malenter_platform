# Malenter — Vision

> **Status:** AS-IS / TO-BE (2026-12-18). Live as a prototype: the open
> budget at [`haushalt.malenter.de`](https://haushalt.malenter.de)
> ([`web/haushalt/`](web/haushalt/), built on
> [`packages/malenter/`](packages/malenter/),
> [`packages/budget_pdf/`](packages/budget_pdf/README.md),
> [`packages/haushalt/`](packages/haushalt/) and
> [`packages/bevoelkerung/`](packages/bevoelkerung/)), with dataset
> files, frozen API answers, `/openapi.yaml` and `/llms.txt`. Still the
> plan: a running API server, the MCP server, and the other areas
> (council, calendar, elections, environment, participation) — see
> [ROADMAP.md](ROADMAP.md).

Malenter makes public information about Malente and its villages easy to
find, to understand and to reuse: the budget, the council, local dates,
elections, the environment, and residents' participation. It is an
independent, non-commercial, open-source project, not a service of the
municipality and not of any party.

## Close a gap, then make way

Malenter exists because there is a gap today: the budget is published
only as PDF, decisions sit in the council information system, data is
online without explanation. A PDF is tedious for residents to read and
next to useless for computers.

**Every part of the platform is a bridge.** As soon as the municipality
or another public body offers something itself, openly, machine-readably
and clearly explained, Malenter links there and retires its part. That
is the greatest success the project can have, and it shapes how the
parts are built: each one separable from the others, each one's code
and data free to be taken over.

## Cooperation

Malenter is open to working with the municipality of Malente, the
district of Ostholstein and other public bodies, and helps to carry
ideas, code and data over into public digital services. The open
licences make that possible without obstacles.

## Principles

- **Transparent.** Every number names its source, its licence and its
  version; where and how the project is hosted and developed is said in
  public.
- **Open.** Code is free software; the data is open data (CC BY 4.0),
  to download and through modern, documented APIs.
- **Free of charge and free of advertising.** No account to read, no
  tracking.
- **Independent and non-partisan.** Every side of local politics gets
  the same room.
- **No power to decide, and no wish for it.** Participation informs,
  hears opinions, holds polls and collects signatures, and hands the
  results to the municipal council, where decisions stay.
- **AI suggests, a person decides.** Where a model reads or proposes
  something, a person checks it before it is published, and the site
  names where AI is used.

## Three kinds of reader

Residents (pages, charts, maps), programs (REST, files, standards) and AI
agents (MCP, `llms.txt`) are served equally. An agent is a first-class
reader, not an afterthought.

## Scope

Malente and its villages first; that is what is built now. The code
behind it knows no municipality: another one can run it as an instance
of its own, or join the same database, and the platform knows from the
start that areas nest and overlap, from the federal state down to the
polling district ([ARCHITECTURE.md](ARCHITECTURE.md), "One platform,
many municipalities").

## See also

- [ROADMAP.md](ROADMAP.md): the parts and their order
- [ARCHITECTURE.md](ARCHITECTURE.md): how it is built
- [docs/ideas/](docs/ideas/): the parts one by one
