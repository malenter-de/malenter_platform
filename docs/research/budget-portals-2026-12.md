# Research: how budget portals present their data (December 2026)

> **Status:** research note of 2026-12-17, from a session with Kyell. It
> asks how current portals show a public budget to residents, what works
> and what does not, as the ground for
> [the budget portal's concept](../ideas/haushalt-portal.md). *(seen)*
> means the page itself was opened on 2026-12-17; everything else names
> its kind of source. The earlier note on platforms and their fate is
> [budget-data-model-2026-12.md](budget-data-model-2026-12.md).

## What the good ones share *(seen)*

| Pattern | Where |
|---|---|
| One big number first, then its parts | bundeshaushalt.de, USAspending, Boston |
| A table beside the chart with the same data; its rows are the way deeper | bundeshaushalt.de, USAspending (treemap and table toggle), Bern, openspending.nl |
| Going deeper by clicking a named row, with a visible trail back | USAspending, openspending.nl, the IKVS portals |
| Plan and actual named in words, never by colour alone | bundeshaushalt.de (Soll, Ist), IKVS ("Ergebnis, Ansatz, Plan"), Boston (a sentence beside the chart) |
| Time as a view of its own, not mixed into the hierarchy | bundeshaushalt.de ("Jahresvergleich"), openspending.nl, Boston |
| Figures per resident or per everyday unit | openspending.nl, IKVS ("Ergebnis je Einwohner"), France ("pour 1000 € d'impôts", a school year per pupil), USAFacts (a personal receipt) |
| A term explained in a sentence where it occurs | France, Fiscal Data, Institute for Government |
| Headlines that are questions | Fiscal Data, France, Institute for Government |
| The download next to the figure | bundeshaushalt.de (CSV per chart), openspending.nl, Boston |
| The date and source of the data stated | USAspending, Bern |
| A version in easy language | bundeshaushalt.de (Leichte Sprache, sign language), France |

## What confuses *(seen)*

- A pie with 26 slices as the default view, the small ones unlabelled
  (bundeshaushalt.de).
- Treemap labels cut off to a letter (USAspending); bubble clusters
  whose areas cannot be compared (Bern).
- Accounting units and jargon without a word of help: "In Tausend Euro
  555.435.744", "obligated amount", ratio names of the accounting law.
- No address for where one is: the address did not change on going
  deeper (bundeshaushalt.de).
- An entry like a tool's: a loading notice of about 15 seconds, then a
  logo and a list of PDFs before any figure, and a PDF manual to use it
  (the IKVS portals of Bonn, Nürnberg).
- Explanations kept apart from the data (videos and a quiz, but no
  glossary beside the figures).

## Which chart for a hierarchy

- **Ranked bars, or a list with a bar in each row,** are the safe first
  form. The UK government's guidance says to rank bars by value and to
  keep a pie to five categories or fewer *(seen)*.
- **Treemap:** good for one level of "share of the whole", weak for
  going deeper. One study (Woodburn, Yang and Marriott 2019, twelve
  participants) found it slower and least liked against an icicle
  *(seen)*; an older one found treemaps faster on a budget of 357 nodes
  *(secondary)*.
- **Icicle:** best in that study for finding one's way and seeing the
  ancestors.
- **Sunburst:** dropped in the study's pilot for cramped labels.
- **Sankey:** none of the portals opened uses one.

The evidence is thin, and none of it tests lay readers on a budget.
What a pie or ring does that a list of bars does not is show the share
of the whole at once; the federal portal's weak point is its number of
slices, not the form. The portal's concept therefore pairs a ring with
the list (rule 3 there).

## Accessibility

A municipality's own site falls under its state's law implementing
Directive (EU) 2016/2102 *(secondary)*; this project is no public body,
and takes the same standard as its own rule: EN 301 549, in effect WCAG
at level AA *(from memory)*. What bites on charts: a text alternative
for every chart, which a real HTML table is *(seen, W3C)*; no meaning
by colour alone; 3:1 contrast for the marks; reflow at a phone's width;
every step deeper reachable by keyboard. bundeshaushalt.de shows the
gap: its chart is a canvas with `role="img"` and no label, and the
table carries the content *(seen)*.

## The portals opened

| Portal | What it does | Works | Does not |
|---|---|---|---|
| [bundeshaushalt.de](https://www.bundeshaushalt.de/DE/Bundeshaushalt-digital/bundeshaushalt-digital.html) | Total, pie or columns or year comparison, switches for Soll/Ist and for the lens (department, function, kind) | The table is the navigation; three lenses on one budget | The pie, figures in thousands, no address per view |
| [USAspending explorer](https://www.usaspending.gov/explorer) | Three entry cards (function, agency, kind), treemap with table toggle, trail | Choosing a lens first | Cut labels, jargon |
| [Fiscal Data, spending guide](https://fiscaldata.treasury.gov/americas-finance-guide/federal-spending/) | Question headline, takeaways, inline definitions | Narrative before data | No way deeper |
| [Bonn on IKVS](https://primary.axians-ikvs.de) (also Dortmund, Nürnberg) | Tree, tables over several years with trend arrows, ratios per resident | Complete, plan and actual side by side | An accountant's tool, slow |
| [openspending.nl](https://www.openspending.nl) | Tables for every municipality, years 2016 to 2027, per resident, comparison, downloads | Comparison and normalising | No picture to start with |
| [economie.gouv.fr, "À quoi servent mes impôts"](https://www.economie.gouv.fr/aqsmi) | Question cards, "per 1000 €", unit costs, easy-language version | Everyday anchors | No data behind it |
| [Boston, operating budget](https://www.boston.gov/departments/budget/fy27-operating-budget) | Text and bar charts per year and department | Text and chart side by side | No table on the page |
| [budget.opendata.ch, Bern](https://budget.opendata.ch/bern) | Bubble clusters with a table | The table and the row of years | The bubbles |
| [USAFacts, tax receipt](https://usafacts.org/articles/tax-receipt) | A personal receipt from one's own tax | The personal anchor | Asks before it shows |

Not reachable or without an interactive budget on 2026-12-17:
checkbooknyc.com, wheredoesmymoneygo.org, Vienna, Zurich, Stuttgart.
