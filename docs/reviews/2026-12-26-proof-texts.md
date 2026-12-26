# Proof-reading of the portal's texts, 2026-12-26

Claude, an AI model, read the German and English texts of the budget portal by
Kyell's order: the catalogues `web/haushalt/src/copy/*.ts` (glossary, method
page, data page, AI page, compact files, explanations, notices) and
`instances/malente/topics.toml`. **No person has checked the texts or this
report.**

## How

Both catalogues were dumped side by side, key by key, and read. Claims were
checked against the portal's code and against text extracted from the budget
plans, bylaws and annual accounts of 2026-12-16 (nothing from them is in the
repository). There was no network, so no law text was read: where a statement
rests on state law, the source is the passage of a plan that cites it.

## What was wrong

German is quoted; English was changed to say the same.

### Untrue or misleading

| Where | Old | New | Why |
|---|---|---|---|
| Glossary, core budget | „ohne rechtlich selbstständige Eigenbetriebe, …“ | „ohne Eigenbetriebe, …“ | An Eigenbetrieb has no legal personality of its own; the plan 2023 says so of one. |
| Glossary, cash loan | „wenn der Kassenbestand vorübergehend unter null fällt“ | „mit dem die Gemeinde pünktlich zahlt, wenn das eigene Geld dafür vorübergehend nicht reicht“ | On 31.12.2022 the balance sheet held a cash loan of 1.5 million € and 3.8 million € of liquid funds (annual accounts 2023). |
| Glossary, carried-over authorisations; carry-over lead and compact file | „im nächsten Jahr noch … ausgegeben werden darf“ | „später noch für denselben Zweck“; the glossary gives both limits | Plan 2026, preliminary remarks 2.5 (§ 23 GemHVO): running costs until the end of the next year, investments as a rule until the last payment. |
| Glossary, deficit | „muss aus Rücklagen gedeckt werden“ | „wird aus Rücklagen gedeckt oder in spätere Jahre vorgetragen“ | The balance sheets carry a „vorgetragener Jahresfehlbetrag“. |
| Glossary, financial plan; table explainer | „Welche Zahlungen … tatsächlich ein- und ausgehen“ | „Der Plan für das Geld, das … ein- und ausgeht“ | A plan is not what actually happened. |
| Glossary, commitment authorisation; supplement page | contracts that cost money later | contracts **for investments** | The bylaw and plan use them for investments. |
| Common questions, deficit and surplus (3 bodies) | „Die laufenden Ausgaben übersteigen die laufenden Einnahmen“ | „Die Ausgaben samt Zinsen sind höher als die Einnahmen“ | The figure beside it includes interest; the portal's „laufende“ excludes it. |
| Interest topic, bridge note, topic description | „gezahlte Kreditzinsen“; interest income alone | interest mainly on loans; interest income **including profit shares** | The rows are „Zinsen und sonstige Finanzaufwendungen“ and „Finanzerträge“; dividends are most of the latter in the accounts 2024. |
| Interest labels | „Gezahlte Zinsen“, „Zinsen gezahlt“, „Kreditzinsen“ beside figures | „Zinsausgaben“ | Nothing planned is paid yet, and the row holds more than loan interest. |
| Notes and method sentences on the annual accounts | „ein Jahresabschluss schlüsselt nur nach Arten auf“ | „der **veröffentlichte** Jahresabschluss …“ | The accounts are published without their partial accounts; the law provides for them. |
| Method, which figure a year shows | only the actual result | adds „Gibt es das noch nicht, zeigen wir den Plan“ | The current year shows the plan. |
| Method, without accounts | „weichen davon meist nur um einige hundert bis einige tausend Euro ab; die Jahresabschlüsse nehmen wir als Nächstes auf“ | „können davon abweichen“ | Not provable without the accounts; the promise is stale. |
| Method, held-back tables | example: the whole budget printed under one unit | example dropped; the public list holds what is **corrected** | That case is now shown corrected to 0 €, not held back; automatic hold-backs are not in the list. |
| Trend page, district and state | „und was kommt zurück?“ | „und was kommt vom Land?“ | Key grants come from the state's equalisation, not back from the district. |
| Sources, column of a provisional year (EN) | “column Provisional result” | “column Result” | The German cites „Ergebnis“; “provisional” is said beside it. |

### Hard to read

- Hebesatz (short text): „mit dem die Gemeinde … für ihr Gebiet festlegt“ had
  no object; it now is the first sentence of the definition.
- The planning note said „beschlossen“ twice; the negative-cash notes said
  „rechnerisch“ and „Kontoprognose“; „ungleich 0 €“, „Musterform“,
  „etwaiger“, „abzgl.“, „rein finanzplanseitige Lücken“, „Wie viele
  Rücklagen“, the group title „Die folgenden weiteren Bereiche“ (now „Diese
  Angaben“), „Liegenschaften“.
- The subsidy sentence of a topic now says what own income is (fees, grants of
  state and district) and names the word „Zuschuss“ the label uses.
- One thought per sentence in the held-back and planning-year sentences.
- EN: “How have the debts developed?”, “stand in” for „stehen in“.

### Said twice on one page

- Method page: that a printed figure is changed only where other figures prove
  it stood in four sections; it stays in „Korrekturen“.
- Interest topic: the explainer repeated the net-figure sentence.

## Words unified

| Thing | Now | Instead of |
|---|---|---|
| Expenses minus own income (DE/EN) | Zuschuss / subsidy | Netto-Kosten, Netto / net cost, Net |
| Department entries (DE/EN) | Ämter / departments | Sachbereiche / departmental area |
| laufende Einnahmen und Ausgaben (EN) | operating | running; ordinary in the compact files |
| Vorbericht (EN) | introductory report | preliminary report (read as “provisional”) |
| Investment cash flows (EN) | investment receipts, payments, balance | investing payments in/out, outflows, balance of investing |
| Zinserträge (EN, bridge) | interest income | interest received |
| Expense side of interest (DE/EN) | Zinsausgaben / interest expenses | gezahlte Zinsen, Kreditzinsen, Zinsaufwendungen / interest paid, loan interest |
| Ordinary expenses in the bridge (EN) | Operating expenses | Operating spending |
| Hebesatz headings (EN) | tax rates (assessment rates) | local tax assessment rates |
| Kassenkredit (EN) | cash loan | cash credit |
| Aufgabenbereich (EN, compact files) | task area | main area |
| Einheit/Produkt (EN, compact files) | facilities and products | facilities and units |

Both gender forms: the compact file's column „Einwohner (Stichtag)“ and note
now write them out; „private Geldgeber“ became „private Stellen“.

## Findings of the review of the AI page

| Finding | State |
|---|---|
| L1, no space after „Meine Frage:“ | settled before this run: the copy button's script adds it, a test pins it; who selects the text by hand gets none |
| L2, header font shrunk | settled before this run (0.88 rem, menu takes over below 70 rem); **new** test: at least 0.84 rem |
| L4, dead buttons without JavaScript | settled before this run: hidden, a test pins it |
| L5, prompt box cut off without `field-sizing` | fixed: a hidden copy of the text gives the box its height. The tests found 577 px hidden at 375 px before, and 48 px at 320 px after a first fix that estimated rows |
| L6, relative unit paths in the compact file | fixed: the pattern is a full address. A full address in every cell would break the existing rule that rows do not repeat the origin |

## Open: not rewritten, for Kyell

1. **The 2026 budget was approved only in part.** Under the bylaw the
   supervisory authority approved 8,450,000 € of 14,084,100 € of credits and
   10,808,000 € of 18,013,500 € of commitment authorisations. No text of the
   portal says so; pages that show the planned borrowing may mislead.
   *Checked in the originals after this report:* the first supplementary bylaw
   of 2026 replaced both figures (4,688,000 € and 3,275,000 €) and was approved
   in full on 2026-12-01. The portal shows 2026 with that supplement, so it
   does not mislead. What the council set and what the authority allowed, first
   and later, comes with `hh-bylaw-caps`.
2. „Formelle Einwendungen zum Haushalt nimmt nur die Gemeinde entgegen“: no
   objection procedure was found; the notices name only inspection (§ 79
   Abs. 3 GO).
3. AI page: that the free version of an app suffices „ohne zusätzliche
   Anmeldung“ cannot be checked from here.
4. „Einnahmen“ and „Ausgaben“ stand for Erträge and Aufwendungen, so „Die
   Gemeinde nahm mehr ein, als sie ausgab“ speaks of the result, not of cash.
5. Hebesatz: that it multiplies the tax office's base amount is not explained;
   the law text was not available.
6. The row labels „Zinserträge“, „Zinsen“ / “Interest received”, “Interest
   paid” come from `haushaltsrecht` and are part of the released data; the rows
   are „Finanzerträge“ and „Zinsen und sonstige Finanzaufwendungen“. Unchanged.
   The topic and section names „Zinsen für Kredite“ stay too: loans are most of
   it, not all.
7. „Ämter“: in Schleswig-Holstein an Amt is a union of municipalities (the
   glossary's levy text uses it so). The word is in the address `/amt/`.
8. EN “Estimate” for Ansatz is unusual English; it is a glossary title.
9. „Je Einwohner/in“ stays on two chart panels: written out, it is clipped at
   320 px.

## Not checked

- Figures, and sentences filled from data: release notes, hold-back reasons,
  `corrections.toml` (audited on 2026-12-25), statistics' own labels.
- The claim that labels are cut after 50 characters; that older years' small
  differences come from moved tasks; per year, that a plan's result column was
  written before the accounts were closed.
- Search synonyms, OpenAPI descriptions under `spec/`, the elections and
  calendar portals.
- The new texts against real Malente data: the tests build the fixtures. The
  compact files' 9,000-character limit is checked by the build of a release.
- The topic descriptions of `topics.toml` reach the site with the next
  release.

## The accessibility statement of the landing page

`barrierefreiheit.astro` belongs to the landing page's repository and was not
changed. The claims about the portal match its tests (contrast in both themes,
widths, automatic checks); those about malenter.de were not checked. Proposed
wording:

| Old | Proposed | Why |
|---|---|---|
| Malenter soll für alle nutzbar sein. … Wir geben sie freiwillig ab. | … Die Erklärung ist freiwillig. | plainer |
| Woran wir uns halten | Woran wir uns messen | only automatic checks were made; „halten“ claims conformity |
| Maßstab sind die Web Content Accessibility Guidelines (WCAG) 2.2, Stufe AA. Das heißt zum Beispiel: | Unser Ziel sind die internationalen Regeln für barrierefreie Webseiten (WCAG 2.2, Stufe AA). Zum Beispiel soll gelten: | plainer, same reason |
| Die verlinkten Originaldokumente sind PDF-Dateien der Gemeinde. Auf ihre Zugänglichkeit haben wir keinen Einfluss | Die verlinkten Originale stammen von der Gemeinde und anderen Stellen. Wie zugänglich sie sind, können wir nicht ändern | statistics come from other publishers |
| Wenn Sie eine Zahl oder einen Text in anderer Form brauchen, schicken wir sie Ihnen gern zu. | Brauchen Sie eine Zahl oder einen Text in anderer Form? Wir schicken Ihnen das gern. | „sie“ did not fit „eine Zahl oder einen Text“ |

The English page needs the same changes.
