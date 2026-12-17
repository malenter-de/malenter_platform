# Open sources for Malente and its villages (December 2026)

> **Status:** research note of 2026-12-16, from a session with Kyell.
> Not legal advice. *(verified)* means fetched in that session and found to
> deliver data; *(unverified)* means named by a catalogue or a page but not
> fetched. It answers the open "which sources" questions of
> [calendar.md](../ideas/calendar.md) and
> [open-data-portals.md](../ideas/open-data-portals.md); a source the
> platform reads becomes a TOML under `instances/malente/sources/`
> ([sources.md](../development/sources.md)).

Identifiers used below: municipality key (AGS) `01055028`, regional key
(ARS) `010550028028`, OSM relation 382435, DWD warning cell `801055028`,
postcode 23714. **Sielbeck belongs to Eutin**, not Malente, and
"Neukirchen Ostermade" in the bathing-water list is another Neukirchen.

## What Malente publishes itself

The municipality runs no open data portal and offers no API. Everything
below is a feed of its website or council system, or someone else's data
that covers it.

| Source | Address | Format | Notes |
|---|---|---|---|
| Council meetings, subscription *(verified)* | `https://www.malente.sitzung-online.de/public/ics/SiKalAbo.ics` | iCalendar | ALLRIS net 4.1.7 (CC e-gov); 10 meetings ahead; `X-PUBLISHED-TTL` one hour |
| Coming meetings *(verified)* | `https://www.malente.sitzung-online.de/public/rss/sifuture` | RSS 2.0 | Room, time, link to the agenda |
| Agenda, item, document *(verified)* | `/public/to010?SILFDNR=<id>`, `/public/vo020?VOLFDNR=<id>`, `/public/wicket/resource/org.apache.wicket.Application/doc<id>.pdf` | HTML, PDF | Stable numeric ids; a PDF loads without a session |
| Council OParl | `/public/oparl/system` | — | HTTP 500, not 404: the module seems installed but not running. Asking the municipality to have CC e-gov enable it is the cleanest route to the council data |
| News, including official notices *(verified)* | `https://www.malente.de/nachrichten/feed` | Atom | 705 entries back to 2020-09 (1.4 MB) |
| Events *(verified)* | `https://www.malente.de/veranstaltungen/feed`; iCalendar link on `/veranstaltungen` | Atom, iCalendar | One entry (a council meeting); the iCalendar URL carries a TYPO3 `cHash`, take it from the page |
| Town map | `/ortsplan`; `?eID=map-address-groups`, `?eID=map-marker-icons` | HTML, JSON | About 80 places in the HTML; the JSON holds categories and icons only |
| Budget, statutes, jobs, tenders | `/buergerservice-politik/rathaus/finanzen`, `/ortsrecht-und-satzungen`, `/stellenausschreibungen`, `/ausschreibungen-vergaben` | PDF, HTML | Budget already watched: [budget-2026-12.md](budget-2026-12.md) |
| Appointment booking | `malente.communicetime.de` | HTML | `robots.txt` disallows everything; not read further |

`malente.de` has no `robots.txt` and its imprint states no terms of reuse
(checked 2026-12-16). Satzungen and official notices are public domain
under § 5 UrhG; for council papers and minutes that is disputed, and
minutes carry personal data.

## Budget history before 2020

The finance page reaches back to the budget plan 2020 and the annual
accounts 2019 (`instances/malente/sources/budget_documents.state.json`).
The municipality never put an older plan online: its earlier site's
finance pages (archived 2020 and 2023) link 2020 as the first plan.
What exists for earlier years, checked 2026-12-17:

| Source | Address | Years | What it holds | Licence |
|---|---|---|---|---|
| Wegweiser Kommune, finance indicators *(verified)* | `https://www.wegweiser-kommune.de/data-api/rest/export/finanzen+malente+2006-2024+tabelle.csv` (Latin-1, `;`) | 2006–2024 | 28 indicators in EUR per inhabitant: current revenue and spending, investment, debt in the core budget, liquidity credits, Grundsteuer B and Gewerbesteuer with their rates, income tax share, key allocations, district levy, personnel | CC0 |
| Old malente.de, Internet Archive *(verified)* | `https://web.archive.org/web/2023id_/http://www.malente.de/docs/<file>` with `haushaltssatzung_2010.pdf`, `haushaltssatzung_2012.pdf`, `haushaltsatzung_2013.pdf`, `i_nachtragshaushaltssatzung_der_gemeinde_malente_fr_das_haushaltsjahr_2011.pdf`, `ii_nachtragshaushaltssatzung_der_gemeinde_malente_fr_das_haushaltsjahr_2012.pdf`, `jahresabschluss_2008_kurverwaltung.pdf`, `jahresabschluss_2008_gemeindewerke.pdf` | 2008–2013 | Budget statutes with their totals (still cameral: Verwaltungshaushalt 2010 income EUR 11,747,800, spending EUR 14,810,900), credits, tax rates, posts; the notices of the 2008 accounts of Kurverwaltung and Gemeindewerke. `haushaltssatzung_2011_1.pdf` and `1_nachtragshaushaltssatzung_2009.pdf` are listed but not retrievable | § 5 UrhG (official notices) |
| Old malente.de, later files *(verified)* | Same prefix: `haushaltsplan_2020.pdf`, `hh-plan_2021_endfassung_001.pdf`, `haushaltsplan_2022_gesamt.pdf` | 2020–2022 | Other editions of plans the finance page has today (0.9–1 MB against 6–21 MB) | — |
| Kommunaler Finanzausgleich, Land SH *(verified)* | `https://transparenz.schleswig-holstein.de/api/3/action/package_search?q=Finanzausgleich%20Schl%C3%BCsselzuweisungen`, annexes `…anlage_03.2_steuerkraft_gemeinden.pdf` and `…anlage_04.2_gem.-schlsselzuw._gemeinden.pdf` | 2020–2026 | Per municipality: inhabitants, tax capacity, key allocations (row `55028 Malente`) | CC BY-ND 4.0 |
| Statistikamt Nord, Realsteuervergleich (series L II 7) *(verified)* | `https://www.statistik-nord.de/fileadmin/Dokumente/Statistische_Berichte/wirtschaft_und_finanzen/L_II_7_j_S/L_II_7_j20_SH.pdf` (also `j04` … `j22`, older ones on `epub.sub.uni-hamburg.de` and `statistischebibliothek.de`) | 2004 on | Per municipality: tax base, tax rates, tax revenue. 2020 has text rows for Malente; 2004 lists "Steuereinnahmekraft nach Gemeinden" but yields almost no text, so its tables are likely images (OCR needed) | — |
| Statistikamt Nord, municipal debt *(verified)* | `https://www.statistik-nord.de/fileadmin/Dokumente/Erhebungen/%C3%96ffentliche_Finanzen/Gemeindetabelle-Schulden-der-kommunalen-Kernhaushalte-in-SH-2020.pdf`; series L III 1, e.g. `https://www.statistischebibliothek.de/mir/servlets/MCRFileNodeServlet/SHHeft_derivate_00010916/L_III_1_j_2004_S.pdf` | 2004 on | Debt of the core budget per municipality (2004: EUR 6,355,587) | — |
| Statistikamt Nord, Finanzausgleich (series L II 9) *(unverified)* | `epub.sub.uni-hamburg.de`, e.g. `…/2016/52581/pdf/L_II_9_j15_SH.pdf` | 2015 on | Tax capacity and key allocations; the host refused our requests (403) | — |
| Regionalstatistik.de | GENESIS tables on municipal finance and taxes | — | Refused us (403); needs a free account | dl-de/by-2.0 |

Not reached: the old council system at `www.malente.de/bi/` and
`/buergerinformationssystem/` (ALLRIS 3, archived 2013–2023) may hold
older budget drafts; the Internet Archive was offline for its listing on
2026-12-17. The 2008 accounts of the Kurverwaltung and the Gemeindewerke
are notices only; the full accounts of the municipal companies would be
in the Unternehmensregister, not searched. Anything older or more
detailed is a request under the IZG-SH ([budget-2026-12.md](budget-2026-12.md)).

## Calendars around the municipality

| Source | Address | Format | Coverage | Licence |
|---|---|---|---|---|
| Tourist events, Tourismuszentrale Holsteinische Schweiz via destination.one *(verified)* | `https://meta.et4.de/rest.ashx/search/?experience=holsteinischeschweiz&type=Event&template=ET2014A.json&q=city:Malente&limit=500` (lighter: `ET2014A_LIGHT.json`) | JSON, no key | 38 events in Malente (172 in the whole experience); `district` filled only for Malente-Zentrum and Malkwitz | Per item: CC BY-SA 4.0 for 36 of 38, one CC BY-NC-ND; images carry their own. No published terms for keyless use |
| Tourist events, state tourism database (TA.SH) *(unverified)* | `https://opendata.schleswig-holstein.de/dataset/a7a32f11-6249-463b-aa28-bb6b229c2d8a/resource/51c3176f-f552-4be9-9a7d-1d3191f2e5a8/download/events.json.gz` | JSON, daily | Statewide; per entry `mediaLicense` | "other-open", texts and images under various CC licences. The legally cleanest route for tourist events; the portal refused our connections that day |
| Waste collection, ZVO *(verified)* | `https://www.zvo.com/api/wastecollectionNEW/calendar/cities?year=2027` → `districts?year=2027&city=54` → `streets?…&district=<id>` → `housenumbers?…&street=<id>` → `calendar/dates/<id>` (JSON) or `calendar/ical/<id>` (iCalendar) | JSON, iCalendar | All 16 localities, down to the house number; 2027 only (`year=2026` is empty) | None stated; undocumented, read from the site's widget script. The older API (`/api/wastecollection/…`, POST) is what Home Assistant's `waste_collection_schedule` uses |
| Protestant parish Malente *(verified)* | `https://kirche-malente.de/events/?ical=1`; `/wp-json/tribe/events/v1/events` | iCalendar, JSON | 25 events to 2027-03 | None stated. Services also appear in destination.one: deduplicate |
| District council Ostholstein *(verified)* | `https://www.kreis-oh.sitzung-online.de/public/ics/SiKalAbo.ics`, `/public/rss/sifuture` | iCalendar, RSS | 84 meetings to 2027-12; OParl HTTP 500 as in Malente | — |
| District press *(verified)* | `https://www.kreis-oh.de/media/rss/AktuellePressemitteilungen_1.xml` | RSS | Districtwide | — |
| Gemeindewerke Malente *(verified)* | `https://gemeindewerke-malente.de/feed/`, `/wp-json/wp/v2/ladestation` | RSS, JSON | 3 posts, 5 charging stations; no calendar | — |
| unser-malente-2030.de *(verified)* | `/feed/` | RSS | News only | — |
| 5-Seen-Fahrt | `5-seen-fahrt.de/5-seen-fahrt/` | HTML | Timetable as tables; its events are in destination.one | — |
| Kirchenkreis Ostholstein | `https://www.nordkirche.de/api/v1/events` | JSON | HTTP 401: needs a token from the Nordkirche (NAPI) | — |

Not found: evangelische-termine.de has nothing for Malente; Kurpark
Malente has no calendar of its own (it links the tourist office); no
machine-readable opening hours anywhere.

## Clubs and villages

The municipality's club register,
`https://www.malente.de/leben-erleben/freizeit-aktivitaeten/vereine-verbaende`,
lists 49 clubs on one page, without categories: each is a
`div.address-group--item` with `data-address-uid`, its fields in
`aria-label` attributes. Only 10 name a website; searching found 13 more.
`https://www.malente.de/?eID=addresses-digital-map&pid=8,958` *(verified)*
returns the town map's 81 addresses as JSON (name, street, coordinates,
`www`, `addressgroup`), but only the 17 clubs with coordinates (group
324). The register also carries private contacts' names, phones and
mail addresses: take name and website only.

| Club or village | Address | Format | Seen 2026-12-16 |
|---|---|---|---|
| Dorfverein Schönes Timmdorf *(verified)* | `https://timmdorf.de/wp-json/tribe/events/v1/events?start_date=2020-01-01`; `/events/list/?ical=1&eventDisplay=past` | JSON, iCalendar (The Events Calendar) | 28 events 2023–2026, none ahead; `/events/?ical=1` returns HTML while none are ahead |
| CDU Malente *(verified)* | `https://www.cdu-malente.de/views/view/termine/panel_pane_1/ics` | iCalendar | 2 events, next 2027-01-09; no `UID`, no `LOCATION`; `Crawl-delay: 10` |
| Landfrauen Malente (Neversfelde) *(verified)* | `https://www.landfrauen-malente.de/veranstaltungen?format=feed&type=rss` | RSS (iCagenda) | 2 events, next 2027-01-18; `pubDate` is the event start in local time labelled +0000 |
| MC Motor-Club Malente *(verified)* | `https://motocrossmalente.com/wp-json/r34icspro/v5/ics/fc670a734986aef751b705de7320244d3596a695` | iCalendar (ICS Calendar Pro) | 47 events; two weekly or monthly series (club evening, track closed), one-off dates for 2027 not yet in |
| Blood donation, DRK-Blutspendedienst Nord-Ost *(verified)* | `https://www.blutspende-nordost.de/blutspendetermine/termine.rss?radius=10&term=23714`; per event `/blutspendetermine/termine/<id>/ical.ics` | RSS, iCalendar | 8 within 10 km, one in Malente, next 2027-02-19 |
| TSV Benz-Nüchel, football *(verified)* | `https://www.fussball.de/ajax.team.matchplan/-/mode/PAGE/team-id/02M4I4Q8NC000000VS5489B2VTKNAG5C` | HTML fragment | 8 matches, next 2027-03-12; fussball.de has no API or iCalendar, scores are font-obfuscated; TSV Malente's team ids not yet looked up |
| DLRG Malente | `https://malente.dlrg.de/die-ortsgruppe/termine/termine.json?ce=1259394` | JSON (FullCalendar) | Works, empty |
| Dorfschaft Benz | WordPress with EventON | — | 503 maintenance; `/wp-json/wp/v2/ajde_events` gives titles without dates |
| Heimat- und Verschönerungsverein | WordPress with Modern Events Calendar | JSON-LD | `/wp-json/wp/v2/mec-events` without dates; dates only in each page's schema.org `Event` |

HTML only, no feed: TSV Malente, Segler-Vereinigung (SVMG), Tennisclub
RW, Schützenverein, Ostholsteiner Reiterverein, Kreisjägerschaft Eutin,
TSV Dörfergemeinschaft (Malkwitz), AWO, BUND, SoVD, DRK Ortsverein,
Kinderschutzbund, Wildpark, Schienenverkehr Malente-Lütjenburg, VHS
Eutin (course search filters by place), the volunteer fire brigades
(Bad Malente-Gremsmühlen, Timmdorf, Nüchel, Kreuzfeld). Several of
these run WordPress with a working REST API: a calendar plugin there
would give a feed at once, worth asking for. No website found for 22
entries, among them the Verschönerungsvereine of Kreuzfeld, Krummsee,
Malkwitz, Neukirchen, Nüchel and Sieversdorf; `malkwitz.de` and
`sieversdorf.de` answer 403, `buergerbus-malente.de` is parked.

Of the 16 localities only Timmdorf has a calendar of its own; for the
rest, the village is a field to derive from the place of each event (the
ZVO calendar and destination.one's `district` name some of them).

## Lake levels and other waters

The Landesamt für Umwelt (LfU) publishes every gauge as daily means since
1984-11, in cm above the gauge datum (PNP, in m NHN in the master list),
CC BY 4.0, as datasets "Wasserstand Pegel …" on the state portal.
`https://hsi-sh.de/pegel/download/<id>_w_messwerte.csv` is the data
(`;`, columns `Zeit[MEZ];wasserstand;wasserstand_status;valueType`, the
newest days `null` until checked); `https://hsi-sh.de/pegel/od/<id>_w_messwerte.json`
only describes it. `https://hsi-sh.de/pegel/hsidata/<id>W.txt` holds the
last seven days hourly; it is the HSI app's own path, no licence stated.
The master list of every gauge with UTM coordinates and active dates is
`https://hsi-sh.de/pegel/stamm_csv/pegel_stammdaten.csv`.

| Gauge | Id | Water | Daily CSV, newest value *(verified)* | Hourly |
|---|---|---|---|---|
| Kellersee | 114084 | Kellersee | 2026-12-15, 2441 cm (PNP −0.010 m) | yes, to 2026-12-16 |
| Dieksee | 114020 | Dieksee | 2026-12-07 | stale since 2026-11-19 |
| Behler See | 114237 | Behler See (Timmdorf) | 2026-12-07 | no |
| Sieversdorf | 114524 | Malenter Au | 2026-12-15; discharge (Q) daily to 2026-04 | yes, to 2026-12-16 |
| Ukleisee | 114226 | Ukleisee (Eutin side) | 2026-12-13 | no |
| Gr. Eutiner See | 114081 | Großer Eutiner See | 2026-12-15 | yes |
| Kl. Eutiner See | 114080 | Kleiner Eutiner See | 2026-12-07 | no |
| Grebin | 114296 | Schmarkau | 2026-12-07 | no |
| Eutin Neumühle | 114605 | Schwentine | 2026-12-07 | no |
| Tresdorfer See | 114508 | Tresdorfer See | 2026-12-13 | no |
| Neukirchener See | 114487 | Neukirchener See | closed 2022-05-31 | — |
| Gr. Benzer See | 114476 | Großer Benzer See | closed 2012 (last value 2011-11-13) | — |
| Malente | 114223 | Malenter Au | closed 1987 | — |

Krummsee (114470, closed 2006), Kl. Benzer See, Schwonausee and
Schierensee are in the master list as closed gauges without data.

## Environment

| Source | Address | Coverage | Licence |
|---|---|---|---|
| Bathing waters SH *(verified)* | `https://efi2.schleswig-holstein.de/bg/opendata/v_badegewaesser_odata.csv`, `v_proben_odata.csv`, `v_einstufung_odata.csv`, `v_badesaison_odata.csv`, `v_infrastruktur_odata.csv` (`\|`-separated, Latin-1) | DESH_PR_0106 Dieksee, 0107 Kellersee Malente, 0108 Behler See Timmdorf, 0109 Neukirchener See, 0110 Gr. Benzer See Benz, 0111 Krummsee; nearby 0103 Kellersee Fissau, 0113 Kellersee Sielbeck. All "ausgezeichnet" 2022–2025 | CC BY 4.0 |
| Groundwater *(verified)* | `https://umweltanwendungen.schleswig-holstein.de/GrundwasserChemie/ganglinie_download.php?inst_id=10&ortnr=100007029&von=&bis=` (Neversfelde F1; F2 is `100007030`) | 1999 on, six-hourly, about nine months behind | dl-de/by-2.0 |
| LfU Umweltatlas WFS *(verified)* | `https://umweltgeodienste.schleswig-holstein.de/WFS_UWAT` (WFS 2.0, `outputFormat=application/geo+json`) | 141 layers; in Malente's box: `nsg_5000`, `ffh_5000`, `lsg`, `spa_5000`, `naturpark`, `seen` (the Digitales Seenverzeichnis), `seen_wrrl`, `seen_chemie`, `gwmn`, `wsg_zonen`, `ueberschwemm` | CC BY 4.0 |
| Lake chemistry | `https://umweltanwendungen.schleswig-holstein.de/db/dbnuis?thema=seenprobenneu&seenummer=0178` (Kellersee; Dieksee is 0061) | HTML tables only; samples to 2026-07 | — |
| Flood hazard maps 2019 *(unverified)* | `https://opendata.schleswig-holstein.de/data/melund_wasser/HWGK_HWRK_2019_Flusshochwasser.zip` | Statewide | per portal |
| Biotope mapping SH4 *(unverified)* | `https://opendata.schleswig-holstein.de/data/lfu51/SH4_BKSH_Linien_gesamt.zip` | Statewide, SHP | CC BY 4.0 |
| Weather, DWD via Bright Sky *(verified)* | `https://api.brightsky.dev/current_weather?lat=54.17&lon=10.55`, `/weather`, `/alerts` (returns "Gemeinde Malente"), `/radar` | Point | DWD terms, attribution |
| DWD forecast and warnings *(verified)* | MOSMIX point P0348 MALENTE: `https://opendata.dwd.de/weather/local_forecasts/mos/MOSMIX_L/single_stations/P0348/kml/MOSMIX_L_LATEST_P0348.kmz`; WFS `https://maps.dwd.de/geoserver/dwd/ows` with `typeName=dwd:Warnungen_Gemeinden` and `CQL_FILTER=WARNCELLID=801055028` | Municipality | DWD |
| DWD climate stations | Malente-Bad Gremsmühlen 03145 closed; nearest active Dörnick 06163 (12.9 km), Süsel-Kesdorf 19995 (precipitation) | — | DWD |
| Pollen, UV *(verified)* | `https://opendata.dwd.de/climate_environment/health/alerts/s31fg.json`, `uvi.json` | Region "Geest, SH und HH" | DWD |
| Air quality, UBA *(verified)* | `https://luftdaten.umweltbundesamt.de/api/air-data/v4/airquality/json?…&station=1535` (v3 ends 2027-02-01) | Eutin DESH036 delivers nothing; nearest with data Bornhöved (22 km) | Attribution |

## Geodata, statistics, energy

| Source | Address | Coverage | Licence |
|---|---|---|---|
| ALKIS buildings and parcels, LVermGeo OpenGBD *(verified)* | `https://dienste.gdi-sh.de/WFS_SH_ALKIS_vereinf_OpenGBD?Request=GetFeature&Service=WFS&Version=2.0.0&gemeindeschluessel=01055028&StoredQuery_ID=GetGebByGemeinde` (also `GetFlstByGemeinde`); Atom feed `…/Atom_SH_ALKIS_vereinf_OpenGBD_01055028.xml` | 11,884 buildings, GML only | CC BY 4.0, "© GeoBasis-DE/LVermGeo SH" |
| Orthophotos, DGM1, LoD2, DTK *(verified)* | `https://geodaten.schleswig-holstein.de/gaialight-sh/_apps/dladownload/`; WMS `https://service.gdi-sh.de/WMS_SH_DOP20col_OpenGBD` | Statewide; Malente flown 2023 | CC BY 4.0 |
| Kreis Ostholstein ArcGIS *(verified)* | `https://service.kreis-oh.de/arcgis/rest/services?f=json`: `Bauleitplanung_Internet/FeatureServer` (115 Bebauungspläne for 01055028, wind, PV, land-use plans), `Internet_Karte` (natural monuments, LSG) | District | Public, **no licence stated** |
| Bebauungsplan archive *(verified)* | `http://service.kreis-oh.de/planarchiv/index.php?ort=01055028` | About 310 PDF and JPG files | — |
| Monument list Kreis Ostholstein *(unverified)* | State portal series "Denkmalliste Kreis Ostholstein", e.g. `…/resource/398d3d21-885d-483a-9ab0-7a50f3156c3d/download/kreis-ostholstein.json` | District, CSV/JSON, many versions | per portal |
| Statistikamt Nord, 8 datasets "… in Malente" *(verified)* | State portal, `q=Malente` | Population, housing, land use, business | dl-de/by-2.0 |
| Wegweiser Kommune *(verified)* | `https://www.wegweiser-kommune.de/data-api/rest/export/demografische-entwicklung+malente+2017-2024+tabelle.csv` | Municipality | CC0 |
| Destatis Gemeindeverzeichnis *(verified)* | `AuszugGV3QAktuell.xlsx` | 69.07 km², 10,842 inhabitants (2025-12-31) | dl-de/by-2.0 |
| Zensus 2022 *(verified)* | Grid: `https://www.destatis.de/static/DE/zensus/gitterdaten/Zensus2022_Bevoelkerungszahl.zip`; database API needs a free account | 100 m grid | dl-de/by-2.0 |
| Regionalstatistik.de | GENESIS API | Refused us (403); needs a free account | dl-de/by-2.0 |
| Marktstammdatenregister *(verified)* | Bulk `https://download.marktstammdatenregister.de/Gesamtdatenexport_<date>_<version>.zip` (3.4 GB, daily); per municipality (web UI's endpoint) `…/MaStR/Einheit/EinheitJson/GetErweiterteOeffentlicheEinheitStromerzeugung?…&filter=Gemeindeschlüssel~eq~'01055028'` | 1,288 generating units with coordinates | dl-de/by-2.0 |
| OpenStreetMap | Overpass, relation 382435 | Everything mapped | ODbL |

## Mobility, elections, administration

| Source | Address | Coverage | Licence |
|---|---|---|---|
| Timetables NAH.SH *(verified)* | State portal dataset "Fahrplandaten"; mirror `https://www.connect-info.net/opendata/gtfs/nah.sh/rjqfrkqhgu` | GTFS, daily: 38 stops `de:01055:52xx`, station `de:01055:5261` "Bad Malente-Gremsmühlen", RE83/RB84, Autokraft buses 543–545 and 3 | CC BY 4.0, "nah.sh" |
| Real time *(verified)* | `https://realtime.gtfs.de/realtime-free.pb` | GTFS-RT, Malente trips unconfirmed | CC BY-SA 4.0 |
| Charging points, BNetzA *(verified)* | `https://data.bundesnetzagentur.de/…/Ladesaeulenregister_BNetzA_<date>.csv` | 43 points in 23714 | CC BY 4.0 |
| Road works, LBV.SH *(verified)* | `https://dienste.gdi-sh.de/WFS_SH_Baustelleninformationen` (`Baustelleninformationen:Baustellenpunkte_SH`) | GML; e.g. "Malente, Dorfstr. (L55)" | CC BY 4.0 |
| Election results *(verified)* | `https://www.wahlen-sh.de/grw/ergebnis-download-gemeindewahl.csv`, `/ergebnis-download-kreiswahl.csv`, `/btw25/ergebnis-download-bundestagswahl_2025_sh.csv`, `/ew24_sh/ergebnis-download-europawahl_2024_sh.csv`; column keys in the `feldbezeichner` XLSX beside them | 16–17 polling-district rows each, key `010550028028` | None stated |
| Services, offices, opening hours (PVOG) *(verified)* | `https://pvog.fitko.net/suchdienst/api/v8beta1/servicedescriptions?ars=010550028028&q=<term>&page=0&size=5&useArsHierarchy=true`; `/v6beta1/organisationunits/<id>/detail` | The source of malente.de's "Was erledige ich wo"; `q` required, `size` ≥ 5 | None stated for third parties |
| EU tenders, TED *(verified)* | `POST https://api.ted.europa.eu/v3/notices/search`, `buyer-name~"Malente"` | 18 notices 2017–2026 (Gemeinde, Gemeindewerke) | EU reuse |
| Day-care centres *(verified)* | `https://www.kitaportal-sh.de/api/einrichtungen` | 10 in Malente with hours and fees | The portal's internal API, no terms |

## How to use them

- **Clear to republish:** CC BY, CC0, dl-de/by and ODbL sources, with
  attribution; CC BY-SA event texts only as CC BY-SA, which the platform's
  CC BY 4.0 data cannot absorb (keep them apart or write our own summary
  and link, as [calendar.md](../ideas/calendar.md) plans).
- **Ask first:** the undocumented endpoints (ZVO, PVOG, Kita-Portal,
  hourly HSI values, the Kreis ArcGIS without licence) and every club
  site. One mail to the operator settles it.
- **Be slow:** opendata.schleswig-holstein.de refused all connections
  after about 35 quick API calls on 2026-12-16; GovData's CKAN
  (`https://ckan.govdata.de/api/3/action/package_search`) mirrors its
  catalogue.
