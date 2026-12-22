<!-- Written in German as requested in the workpack brief for the portal owner (Kyell). -->

# Bürgersicht- und Rathaus-Prüfung: Offener Haushalt Malente (`haushalt.malenter.de`)

**Datum:** 22. Dezember 2026 · **Geprüfter Stand:** Statischer Build `input/site/` (Release `2026-12-21.4`, 5.989 HTML-Dateien, inkl. 1. Nachtragshaushalt 2026 vom 2. Dezember 2026; Bevölkerungsdaten `2026-12-17.1`; amtliche Finanzstatistik `2026-12-18.1`; Hinweis: Der geprüfte Build liegt zeitlich vor `HEAD` `a2ba983`, wo einzelne Kleinigkeiten wie das Fußzeilen-Komma in `5d4373b` bereits im Quellcode behoben wurden) · **Prüfumgebung:** Lokaler HTTP-Server + Headless Chromium 159 bei **375 × 812 px** und **1.280 × 900 px** (sowie Header-Kontrolle bei 1.024 px, Accessibility-Tree, Tastatur-Tab-Folge, `@media print`). **Nicht prüfbar:** Dateien unter `/daten/<label>/` (erst beim Deploy ergänzt) sowie externe Seiten auf `malenter.de` (Startseite, Impressum, Datenschutz, Barrierefreiheit).

## Kurzfazit

Das Portal ist technisch sauber gebaut, visuell ruhig und weitgehend barrierefrei, zeigt aber im aktuellen Stand mit dem 1. Nachtragshaushalt 2026 schwerwiegende inhaltliche Risse für Alltagsnutzende. **Klarheit:** Die Startseite liefert die großen Zahlen und den Aufgaben-Ring auf den ersten Blick, wird aber durch Nachtrag-Hinweise und eine weit unten liegende Schuldenkarte (375 px: `y = 2.408 px`) gedehnt. **Wege:** Die Struktur ist grundsätzlich nachvollziehbar, doch zwei prominente Startseiten-Links (`Steuern und Zuweisungen`, `Kreisumlage und andere Umlagen`) führen auf **`0 €`**, und zwei Links auf `/2026/einnahmen/` brechen ihr Versprechen („Kreis und Land“ fehlt dort). **Verständlichkeit:** Wer Haushaltsbegriffe kennt, findet viel; Erstbesuchende stolpern über „ordentliche Aufwendungen“, fehlende Überleitungen bei internen Verrechnungen und 0-€-Anzeigen auf `/statistik/` (`Soziale Leistungen: 0 €`). **Barrierefreiheit:** Landmarks, Überschriften, Fokusrahmen, Tastaturbedienung und Alternativlisten sind stark, offen bleiben 34 identische PDF-Linktexte auf `/2026/nachtrag/`, versteckte Sprache auf Mobilgeräten sowie fehlende Leichte Sprache / Gebärdensprache (konkreter Pflichtumfang für öffentliche Stellen in SH nicht geprüft). **Bürgerfragen:** Von 15 zusätzlichen Alltagsfragen ist nur **1 leicht**, **9 sind mühsam** und **5 nicht beantwortbar** – und bei den unbeantwortbaren Fragen fehlt meist ein klarer Hinweis auf die Lücke. **Einführung / FAQ:** Eine eigene Hilfeseite lohnt nicht, wohl aber eine kompakte Seite **„Häufige Fragen“ (`/fragen/`)** im Hauptmenü mit 2-Absatz-Kurzeinführung und 14 konkreten Fragen samt Zahl, Link und ehrlicher Nennung der Grenzen.

---

## Besuche

### 1. Rentnerin / Rentner am Smartphone (375 px), Erstbesuch, „Malente macht Schulden“
- **Klickpfad:** `/` (375×812 px) → scrollen bis `y = 2.408 px` („Schulden laut amtlicher Statistik“) → `/statistik/` → zurück `/` → `/2026/` → `/2026/investitionen/`.
- **Wo die Person zögert und was sie falsch liest:** Ganz oben auf `/` (Abb. 1) sieht sie zwei dichte Karten: `2026 · geplant · inkl. 1. Nachtrag` mit `Fehlbetrag −979 Tsd. €` und `Planung bis 2029: Fehlbetrag −6,1 Mio. €`, direkt darunter `2025 · tatsächlich` mit `+2,5 Mio. € Überschuss`. Ohne Vorwissen verwechselt sie „Fehlbetrag“ sofort mit „Schulden“ und wundert sich über den Widerspruch zwischen `+2,5 Mio. €` (2025) und `−6,1 Mio. €` (2029). Außerdem wechselt die Beschriftung zwischen den beiden Karten von `pro Kopf` (2026) zu `je Einwohnerin und Einwohner` (2025). Das Wort **„Schulden“** erscheint erst nach **drei vollen Bildschirmhöhen** bei `y = 2.408 px` (Abb. 2: `1.803 € je EW · 19,7 Mio. € gesamt`, Stand 2024). Auf `/statistik/` liest sie `19,7 Mio. €` (2024), findet aber weder den Schuldenstand Ende 2025/2026 noch eine Erklärung, wie die `4,7 Mio. € neue Kredite` und `1,5 Mio. € Tilgung` auf `/2026/investitionen/` (und `24,0 Mio. €` Finanzplanung 2027) damit zusammenhängen.
- **Ergebnis:** **Teilweise beantwortet** (Schuldenstand 2024 `19,7 Mio. €` gefunden, aber erst nach langem Scrollen; der Zusammenhang zwischen Defizit, neuen Krediten und Gesamtschulden bleibt offen).
- **Unbekannte Wörter auf dem Weg:** *inkl. 1. Nachtrag, Fehlbetrag, ordentliche Erträge/Aufwendungen, Finanzplanung, Kernhaushalt, Kassenkredite, Zensus 2011/2022, Wegweiser Kommune, Saldo aus Investitionstätigkeit*.

![Abb. 1: Startseite 375 px mit beiden Karten und uneinheitlichem pro Kopf / je EW](2026-12-22-ux-citizens/01-start-375.png)
![Abb. 2: Startseite 375 px bei y=2408 px: Schuldenkarte erst nach drei Bildschirmhöhen](2026-12-22-ux-citizens/02-start-375-schulden.png)

### 2. Elternteil: „Was kostet die Kita die Gemeinde – und wurde Geld gekürzt?“
- **Klickpfad:** `/` → „Häufig gesucht: Kinderbetreuung“ → `/2026/themen/kinderbetreuung/` → (optional) `/2026/aufgabe/group-3-6-5/` → `/2026/einheit/produktbudget-331501/`.
- **Wo die Person zögert und was sie falsch liest:** Der Einstieg auf `/2026/themen/kinderbetreuung/` (Abb. 3) ist hervorragend: `Ausgaben 6,9 Mio. € (6.895.500 €)`, `Eigene Einnahmen 4,6 Mio. € (4.628.600 €)` und **`Zuschuss der Gemeinde 2,3 Mio. € (2.266.900 €)`** (67,1 % Deckung) beantworten den ersten Teil in einem Klick. Bei „Wurde gekürzt?“ stockt sie dreifach: (1) Der Nachtrag-Hinweis über dem Ring nennt `−32.000 €` (`6.684.600 € statt 6.716.600 €`), direkt über dem Verlauf steht aber absurd **`2026 6,9 Mio. € statt 6,9 Mio. €`** (Abb. 4). (2) Im Balkendiagramm „Alle Teile des Themas“ wirkt 2026 (`6,90 Mio. €`, 3 Bereiche inkl. 2 Gebäuden) höher als 2025 (`6,81 Mio. €`, 1 Bereich ohne Gebäude) – erst nach Umschalten auf `Vergleichbarer Kern (1 Bereich)` zeigt sich, dass der laufende Kita-Betrieb (`Tageseinrichtungen für Kinder`) von `6.814.600 €` (2025) auf `6.684.600 €` (2026, **−130.000 € / −2 %**) sank (Zuschuss 2025 `2,40 Mio. €` → 2026 `2,27 Mio. €`, ab 2027 steigend bis `2,44 Mio. €`). (3) Warum im Nachtrag `−50.000 €` bei `Transferaufwendungen` und `+18.000 €` bei `Personal` verschoben wurden (ob Plätze oder Beiträge betroffen sind), steht nirgends.
- **Ergebnis:** **Beantwortet, aber beim Kürzungs-Teil mühsam** (Zuschuss 2026 sofort klar; echter Vergleich 2025→2026 erfordert Wechsel zur Kernreihe und Tabelle).
- **Unbekannte Wörter:** *ordentliche Aufwendungen, interne Verrechnungen, Transferaufwendungen, bilanzielle Abschreibungen, Vergleichbarer Kern, Finanzplanung*.

![Abb. 3: Themenseite Kinderbetreuung 1280 px mit Zuschusskarte](2026-12-22-ux-citizens/08-themen-kinderbetreuung-1280.png)
![Abb. 4: Themenseite Kinderbetreuung: Verlauf mit 6,9 Mio. € statt 6,9 Mio. €](2026-12-22-ux-citizens/09-themen-kinderbetreuung-trend-1280.png)

### 3. Gewerbetreibende / Gewerbetreibender: „Wohin fließt meine Gewerbesteuer?“
- **Klickpfad:** `/` → „Häufig gesucht: Steuern und Zuweisungen“ → `/2026/themen/steuern/` → Sackgasse (`0 €`) → zurück `/` → `/2026/` → `Zeige: Einnahmen` (`/2026/einnahmen/`) → `Steuern` nicht klickbar → `/2026/themen/kreisumlage/` → erneut `0 €`.
- **Wo die Person zögert und was sie falsch liest:** Auf `/2026/themen/steuern/` prangt in großer Schrift **`0 €`** (`0 € je Einwohnerin und Einwohner`, Ring `0 €`, Abb. 5), weil der 1. Nachtragshaushalt 2026 die Einzelkonten von Einheit `900101` nicht mehr abdruckt. Die Gewerbesteuer 2026 fehlt auch im Verlauf darunter (er springt von `2025: 1,95 Mio. €` auf `2027: 2,00 Mio. €`; der ursprüngliche 2026-Ansatz `2,00 Mio. €` steckt tief in „Alle Änderungen zeigen (34)“). Auch der Wechsel über `/2026/einnahmen/` scheitert: **`Steuern und ähnliche Abgaben (13,6 Mio. €)` ist dort kein Link mehr** (Abb. 6). Wer nach der Gewerbesteuerumlage sucht (`/2026/themen/kreisumlage/`), landet wieder bei **`0 €`** (Abb. 12). Und die Kernfrage *„Wohin fließt meine Gewerbesteuer?“* (Gesamtdeckungsprinzip: Steuern sind nicht zweckgebunden, sondern speisen gemeinsam mit allgemeinen Zuweisungen die „allgemeinen Mittel“) deutet `/2026/` zwar im Flussbild an und nennt in dessen Hover-/Fokus-Tooltips auch je Aufgabe den Betrag *„aus allgemeinen Mitteln“* (`5,2 Mio. €` Verwaltung, `4,3 Mio. €` Umwelt, `3,3 Mio. €` Soziales/Jugend, `2,9 Mio. €` Schule/Kultur), aber diese Aufteilung steht nicht offen im Text, das Glossar hat keinen Eintrag für „allgemeine Mittel“/Gesamtdeckung, und der Bogen zur Gewerbesteuer wird nirgends in einem Satz geschlagen.
- **Ergebnis:** **Gescheitert für 2026** (nur historische Zahlen bis 2025 auffindbar; das Prinzip der Gesamtdeckung bleibt unerklärt).
- **Unbekannte Wörter:** *ordentliche Erträge, Schlüsselzuweisung, Gewerbesteuerumlage, Konto 4013000/5341000, privatrechtliche / öffentlich-rechtliche Leistungsentgelte, Nicht gedeckt vor Zinsen*.

![Abb. 5: Themenseite Steuern 2026 zeigt 0 Euro](2026-12-22-ux-citizens/04-themen-steuern-1280.png)
![Abb. 6: Einnahmenseite 2026: Steuern und Zuwendungen sind nicht klickbar](2026-12-22-ux-citizens/07-einnahmen-2026-1280.png)

### 4. Vereinsmitglied: „Welche Zuschüsse gibt es für Sport und Kultur?“
- **Klickpfad:** `/` → „Häufig gesucht“ (weder Sport noch Kultur) → Ring `Gesundheit und Sport` (`/2026/aufgabe/area-4/`) → `Förderung des Sports` (`/2026/aufgabe/group-4-2-1/` → `/2026/einheit/produktbudget-331801/`) → zurück `/` → `Schule und Kultur` (`/2026/aufgabe/area-2/`) → `Büchereien`, `Volkshochschulen`, `Musikschulen`, `Heimat- und sonstige Kulturpflege` → Versuch über `/2026/verzeichnis/` mit Suche „Verein“.
- **Wo die Person zögert und was sie falsch liest:** Die Suche nach **`Verein`** im Verzeichnis liefert **`Keine Treffer für „Verein“.`** (Abb. 8). Auf `/2026/aufgabe/area-4/` (Abb. 7) irritiert der Summenkopf sofort: `Einnahmen 1,0 Mio. €`, `Ausgaben 772 Tsd. €`, aber **`Ergebnis −38 Tsd. € Fehlbetrag`** – ohne Erklärung an Ort und Stelle (Ursache sind `−308 Tsd. €` interne Verrechnungen). Bei `Förderung des Sports` stehen `20.700 €` (`20.400 € Transferaufwendungen`, +7 % ggü. 2025), aber im Verzeichnis tauchen Sportplätze doppelt auf (`Sportplatz Benz` unter *Gesundheit und Sport* `10.000 €` und unter *Zentrale Verwaltung* `9.000 €` für Gebäude). In `Schule und Kultur` gehen 96 % an Schulen; Kultur versteckt sich unter „Übrige“ (`Büchereien 5.400 €` mit rätselhaftem `−79 %` ggü. 2025, `VHS 4.500 €`, `Musikschulen 2.500 €`, `Heimat-/Kulturpflege 500 €` – wovon 500 € reine Abschreibungen sind!). Welche Vereine Geld erhalten oder wie man einen Zuschuss beantragt, steht nicht im Plan.
- **Ergebnis:** **Mühsam teilweise beantwortet** (Gesamtbudgets gefunden, aber verstreut über zwei Bereiche; Einzelempfänger und Förderwege fehlen).
- **Unbekannte Wörter:** *Produktbereich, Produktgruppe, Produktbudget, Transferaufwendungen, interne Leistungsbeziehungen, Sachbereichs-/Sonderbudget, bilanzielle Abschreibungen*.

![Abb. 7: Bereich Gesundheit und Sport: 1,0 Mio. Einnahmen, 772 Tsd. Ausgaben, aber -38 Tsd. Fehlbetrag](2026-12-22-ux-citizens/11-gesundheit-sport-area4-1280.png)
![Abb. 8: Verzeichnissuche 375 px: Verein liefert keine Treffer](2026-12-22-ux-citizens/13-verzeichnis-suche-verein-375.png)

### 5. Blinde Person mit Screenreader und reine Tastaturnutzung
- **Prüfbasis:** CDP `Accessibility.getFullAXTree` und 30-Schritt-Tab-Walk auf 10 Seiten bei 1.280 px und 375 px (`/`, `/2026/`, `/2026/themen/kinderbetreuung/`, `/2026/verzeichnis/`, `/2026/einheit/produktbudget-331501/`, `/verlauf/aufgabe/`, `/statistik/`, `/daten/`, `/2026/nachtrag/`, `/en/`).
- **Stärken (bestätigt):** Durchgehend `0` leere Links, `0` unbenannte Buttons, `0` übersprungene Überschriften-Ebenen, zwei Skip-Links (`Zum Inhalt springen`, `Zur Übersicht aller Seiten am Seitenende springen`), klar benannte Landmarks (`Hauptmenü`, `Haushaltsjahr`, `Sprache`, `Pfad im Haushalt`, `Fußzeile`), sichtbarer `3px solid`-Fokusrahmen auf allen Elementen inkl. der sichtbaren `<label>`-Fläche von `Form: Kreis/Balken` (`oklch(0.444 0.172 259)`), `tabindex="-1"` auf Links innerhalb `<svg aria-hidden="true">` (keine Geister-Tab-Stops), `scope` an allen geprüften Tabellenköpfen (`noScopeCount = 0`), `.sr-only` exakt statt doppelt für Kurz-/Langbeträge, sowie funktionierende Live-Region (`role="status"`) und ausblendende Buchstabenleiste nach Eingabe im Verzeichnis (nach „Kita“ geht Tab direkt auf `Suche leeren` → `Kinderbetreuung`).
- **Hürden und Fehler:** (1) Auf `/2026/nachtrag/` tragen **34 Links denselben Namen** *„1. Nachtragshaushalt 2026 (www.malente.de)“* (WCAG 2.4.4: in einer Screenreader-Linkliste ununterscheidbar, zu welcher Einheit welcher Beleg gehört); ähnlich auf `/daten/` (18× *„Datenlizenz Deutschland …“*, 9× *„CC BY 4.0 …“*) und `/2026/` (4× *„Alle Änderungen im 1. Nachtrag 2026“*). (2) Im unbefilterten `/2026/verzeichnis/` muss eine Tastaturnutzerin **21 Buchstaben-Links (`A`–`Z`)** durchtabben, um die erste Aufgabe zu erreichen. (3) Native `popovertarget`-Buttons tragen kein explizites `aria-haspopup`/`aria-expanded` (Chromium meldet den Zustand je nach Screenreader nicht immer konsistent; nicht mit NVDA/JAWS live getestet – *nicht geprüft*). (4) Die `Verlaufsreihe wählen`- und `Form`-Radio-Inputs sind `1×1 px` groß (visuell über `<label>` gut gelöst, aber Screenreader-Fokusrechteck liegt auf 1 px). (5) `Planung bis 2029`-Link auf `/` gibt im `innerText` Kurz- und Langbetrag aus, im AX-Tree jedoch sauber nur die exakte Zahl – gut.
- **Ergebnis:** **Gut nutzbar**, mit klaren Restmängeln bei wiederholten Linktexten in Tabellen und langen Tab-Strecken im Verzeichnis.

### 6. Neuzugezogene Person mit wenig Deutsch oder Bedarf an Leichter Sprache
- **Klickpfad:** `/` bei 375 px (suchend nach Sprachwechsel) → `Menü` öffnen → `English` (`/en/`) → `/en/2026/` → `/en/2026/topics/kinderbetreuung/`.
- **Wo die Person zögert und was sie falsch liest:** Auf dem Smartphone (375 px, Abb. 1) zeigt der Header nur `Offener Haushalt · Malente · Menü · Jahr wählen` – **`English` ist im zugeklappten `Menü` unsichtbar** (Abb. 9). Wer kein Deutsch liest, erkennt weder `Menü` sicher als Fundort für Sprache noch gibt es ein sichtbares `EN`-Kürzel. Auf `/en/` und `/en/2026/` (Abb. 10) sind Rahmen, Karten, Glossar und Methode vorbildlich übersetzt – **aber der gesamte Aufgaben-Ring bleibt auf Deutsch** (`Zentrale Verwaltung`, `Soziales und Jugend`, `Gestaltung der Umwelt`, `Zentrale Finanzleistungen`, `Schule und Kultur`, `Gesundheit und Sport`). Selbst die 6 landesweit standardisierten Produktbereiche erhalten keine englische Übersetzung in Klammern. Für Menschen ohne Englischkenntnisse, die **Leichte oder Einfache Sprache** auf Deutsch bräuchten, gibt es kein Angebot: Sätze auf `/methode/` und in Nachtrag-/Zensus-Hinweisen enthalten 25–40 Wörter und verschachtelte Fachkomposita (*Verpflichtungsermächtigung, öffentlich-rechtliche Leistungsentgelte, Zensus-Grundlage, interne Leistungsbeziehungen*).
- **Ergebnis:** **Mit Englisch teilweise nutzbar** (Zahlen ja, Aufgaben-Ring nein); **ohne Englisch / mit Bedarf an Leichter Sprache nicht ausreichend**.
- **Unbekannte Wörter:** auf Deutsch fast alle Verwaltungskomposita (s. o.); auf `/en/` die unübersetzten deutschen Aufgaben- und Zeilenbezeichnungen (*Zentrale Verwaltung, Tageseinrichtungen für Kinder, Aufwendungen für Sach- u. Dienstleistungen*).

![Abb. 9: Mobiles Menü 375 px: English ist erst nach Öffnen sichtbar](2026-12-22-ux-citizens/16-mobile-menu-375.png)
![Abb. 10: Englische Jahresansicht 2026: alle sechs Produktbereiche bleiben unübersetzt deutsch](2026-12-22-ux-citizens/14-en-2026-1280.png)

---

## Fragen

Fünfzehn zusätzliche Alltagsfragen, die das Audit vom 19. Dezember 2026 (`input/previous-audit.md`) nicht stellte. Bewertung wie 2026-12-19: **leicht** (≤ 3 Schritte, klar ablesbar), **mühsam** (Suchen/Rechnen/Verstreut/Hürden), **nicht beantwortbar** (Kernzahl fehlt – mit Angabe, ob das Portal dies ehrlich sagt oder vergeblich suchen lässt).

| # | Alltagsfrage | Weg (ab `/`) | Schritte | Antwort im Portal (mit Zahlen) | Bewertung |
|---|---|---|---|---|---|
| 1 | Warum steigt die Grundsteuer – und wie hoch ist der aktuelle Hebesatz ab 2025/2026? | `/` → `/statistik/` | 1 | Hebesatz Grundsteuer B laut Diagramm `(2006–2024)` nur bis **2024: 425 %** (2009: 360 %, Gewerbesteuer `380 %`). Aktueller Hebesatz ab 2025/2026 und Gründe einer Erhöhung fehlen. | **nicht beantwortbar** *(Zeitraum `2006–2024` steht im Titel, aber ohne Hinweis, wo aktuelle Satzungs-Hebesätze ab 2025/26 und Gründe zu finden sind)* |
| 2 | Was passiert mit meinem Steuer-Euro? | `/` → `/2026/` → `/2026/einnahmen/` | 2 | Steuern und ähnliche Abgaben (`13,6 Mio. €`) machen `43,4 %` der laufenden Einnahmen (`/2026/einnahmen/`) bzw. `42,8 %` der laufenden Ausgaben (`/2026/`) aus und fließen ohne Zweckbindung in die allgemeinen Mittel. Die Aufgaben-Anteile im Ring (`26,5 %` Verwaltung, `24,9 %` Soziales/Jugend …) beziehen sich auf die *Gesamtausgaben* (`31,8 Mio. €`), nicht auf den Steuer-Euro allein. Erst in den SVG-Tooltips des Flussbilds auf `/2026/` steht, wie viel je Bereich *aus allgemeinen Mitteln* kommt (`5,2 Mio. €` Verwaltung, `4,3 Mio. €` Umwelt, `3,3 Mio. €` Soziales/Jugend, `2,9 Mio. €` Schule/Kultur; selbst gerechnet zusammen `15,7 Mio. €`, anteilig ~33 % / 27 % / 21 % / 18 %); ein Glossar-Eintrag zu Gesamtdeckung / allgemeinen Mitteln fehlt. | **mühsam** |
| 3 | Was kosten Friedhöfe und Bestattungswesen (inkl. Ruheforst Timmdorf) – und tragen sie sich selbst? | `/` → `/2026/aufgabe/area-5/` → `/2026/aufgabe/group-5-5-3/` (`332001`, `332002`) | 2 | `Friedhofs- und Bestattungswesen`: Ausgaben **227.500 €**, eigene Einnahmen **207.400 €** (**91,2 %** Deckung), Ergebnis **−33.800 € Fehlbetrag**. `Ruheforst Timmdorf` (`332002`) bringt **+9.800 €** (`200.000 €` / `190.200 €`), `Bestattungswesen` (`332001`) **−43.600 €** (`7.400 €` / `37.300 €`). Aber: Sowohl in `group-5-5-3` (`207.400 − 227.500 = −20.100 €` vs. `−33.800 €`) als auch in `332001` (`7.400 − 37.300 = −29.900 €` vs. `−43.600 €`) bleibt die Differenz (`13.700 €` interne Verrechnungen) im Kopf unerklärt (→ M4). | **mühsam** |
| 4 | Wie viele Rücklagen (Eigenkapital / Geld auf dem Konto) hat Malente noch? | `/` → `/glossar/#fehlbetrag-ueberschuss`, `/2026/verzeichnis/` („Rücklage“: 0 Treffer), `/statistik/` | 3+ | Keine Bilanz, keine Ergebnis-/Allgemeine Rücklage, keine liquiden Mittel im Portal. | **nicht beantwortbar** *(lässt vergeblich suchen; Glossar nennt Rücklagen, `/methode/` verschweigt das Fehlen)* |
| 5 | Was kostet die Verwaltung – und wie hoch sind die Personalkosten insgesamt? | `/` → `/2026/` → `<details>` „Als Tabelle anzeigen“ (`Zeile 11/12`) + `/statistik/` | 2 (+Aufkl.) | `Zentrale Verwaltung` `8,44 Mio. €` (enthält aber Feuerwehr & Gebäude). Gesamte **Personalaufwendungen 2026: 7.373.200 €** + Versorgung `137.000 €` (selbst gerechnet zusammen **7,51 Mio. €** = **23,6 %** der laufenden Ausgaben `31,85 Mio. €`); 2024: `606 €/EW`. Verzeichnis „Personal“ findet nur `Haupt- und Personalamt` (`1,33 Mio. €`). | **mühsam** |
| 6 | Steht Malente finanziell schlechter da als andere Gemeinden? | `/` → `/statistik/` | 1 | Nur Zahlen für Malente (2006–2024); kein Kreis-/Landesdurchschnitt, keine Nachbarkommunen. | **nicht beantwortbar** *(Portal sagt auf `/statistik/` und `/methode/` nicht, dass Vergleichswerte fehlen)* |
| 7 | Was hat sich durch den 1. Nachtragshaushalt 2026 geändert – und warum? | `/` → `/2026/nachtrag/` | 1 | *Was* leicht: Ausgaben **−1,16 Mio. €** (`31,85 Mio. €`), Einnahmen **+221 Tsd. €** (`31,38 Mio. €`), Fehlbetrag **−979 Tsd. €** statt `−2,70 Mio. €`, Investitionen/Kredite **−9,40 Mio. € (−67 %)** auf `4,69 Mio. €`. *Warum* fehlt komplett (kein Vorbericht). | **mühsam** *(Zahlen leicht; Begründungen fehlen ohne Hinweis)* |
| 8 | Was kosten die Flüchtlings- und Asylunterkünfte? | `/` → `/2026/verzeichnis/` („Flüchtling“: 0 Treffer; „Asyl“: 2 Treffer) → `331202` + `430109` | 3 | Betrieb `Einrichtungen für Spätaussiedler und Asylbewerber` (`331202`): **730.900 €** Ausgaben (`183.300 €` Einnahmen, Ergebnis `−635.700 €`); Gebäude `Asylunterkünfte` (`430109`): laufend **417.200 €** (`0 €` Ergebnis), Investitionen **1.050.500 €** (statt `4,25 Mio. €`). | **mühsam** |
| 9 | Wie viel gibt Malente für Sportvereine und Kultur aus? | `/` → `/2026/aufgabe/area-4/` → `group-4-2-1` + `/2026/aufgabe/area-2/` | 4 | `Förderung des Sports`: **20.700 €** (`20.400 €` Transfer); Kultur in `area-2`: `Büchereien` **5.400 €** (`−79 %`), `VHS` **4.500 €**, `Musikschulen` **2.500 €**, `Heimat-/Kulturpflege` **500 €**. „Verein“ im Verzeichnis: `0 Treffer`. | **mühsam** |
| 10 | Was kosten Spielplätze und Jugendarbeit? | `/` → `/2026/verzeichnis/` („Spielplatz“ + „Jugend“) → `430114`, `331601`, `331401` | 3 | `Jugendzentrum/Spielplätze` (`430114`): laufend **61.000 €** (Investitionen im Nachtrag von `35.000 €` auf **0 €** gekürzt); `Einrichtungen der Jugendarbeit` (`331601`): **165.300 €** (`−216.700 €` Ergebnis); `Sonstige Jugendarbeit` (`331401`): **4.800 €**. | **mühsam** |
| 11 | Was kosten die Dorfgemeinschaftshäuser in den Ortsteilen? | `/` → `/2026/verzeichnis/` („Dorfgemeinschaftshäuser“) → `440102` + `430122` | 3 | Betrieb `Dorfgemeinschaftshäuser` (`440102`): **26.500 €** Ausgaben (`0 €` Einnahmen, Ergebnis `−28.600 €`); `Gebäude Dorfgemeinschaftshäuser` (`430122`): **17.600 €** (`0 €` Ergebnis) zzgl. `0 €`-Umzugseintrag. Aufgeteilt auf zwei Bereiche ohne gemeinsames Thema. | **mühsam** |
| 12 | Wie viele Mitarbeiterinnen und Mitarbeiter hat die Gemeinde (Stellenplan)? | `/` → `/2026/verzeichnis/` („Stellen“: nur `Stabsstellen`), `/daten/`, `/methode/` | 3+ | Kein Stellenplan, keine Vollzeitäquivalente im Portal. | **nicht beantwortbar** *(lässt vergeblich suchen; kein Hinweis auf `/methode/`)* |
| 13 | Was kosten Gemeindevertretung, Politik und Bürgermeisteramt? | `/` → `/2026/verzeichnis/` („Bürgermeister“/„Politik“/„Gemeindevertretung“: 0 Treffer) → `500101` | 3 | Unter Amtsbegriff `Gemeindeorgane` (`500101`): **538.700 €** Ausgaben (davon `402.300 €` Personal), Ergebnis **−463.200 €**; `Gemeindeorgane und Stabsstellen`: `1,70 Mio. €`. | **mühsam** |
| 14 | Wo stehen die Finanzen der Gemeindewerke (Wasser, Abwasser, Energie)? | `/` → `/2026/verzeichnis/` („Gemeindewerke“/„Eigenbetrieb“: 0 Treffer), `410101`, `210601`, `/glossar/#kernhaushalt` | 3 | `Abwasserbeseitigung` (`410101`), `Gas`, `Fernwärme` zeigen **`0 €`**, `Wasserversorgung` (`210601`) `0 €` Ausgaben / `186.500 €` Einnahmen. Ausgegliederte Betriebe fehlen im Kernhaushalt. | **nicht beantwortbar** *(nur im Glossar unter „Kernhaushalt“ erwähnt; auf den 0-€-Seiten selbst fehlt jeder Hinweis)* |
| 15 | Was kostet der Baubetriebshof? | `/` → `/2026/verzeichnis/` („Baubetriebshof“: 2 Treffer) → `440101` + `430102` | 2 | Betrieb (`440101`, Gestaltung der Umwelt): **2,34 Mio. €** (`2.343.700 €`, davon `1,91 Mio. €` Personal, Ergebnis `+78.100 €` durch Verrechnungen); Gebäude (`430102`, Zentrale Verwaltung): **66.300 €**. | **leicht** |

**Bilanz der 15 zusätzlichen Alltagsfragen:** **1 × leicht** (Q15) · **9 × mühsam** (Q2, Q3, Q5, Q7, Q8, Q9, Q10, Q11, Q13) · **5 × nicht beantwortbar** (Q1, Q4, Q6, Q12, Q14 – davon Q4, Q6, Q12 völlig ohne Hinweis; Q1 nennt nur `(2006–2024)` ohne Hinweis auf fehlende Satzungswerte, Q14 nur indirekt im Glossar).

---

## Navigation

### Tatsächliche Seitenkarte (Seitentypen und Verbindungen)

```mermaid
flowchart TD
    Start["Start /"] --> Jahr["Jahr /{y}/ (Aufgabe)"]
    Start --> Themen["Thema /{y}/themen/{slug}/"]
    Start --> Verlauf["Verlauf /verlauf/aufgabe/"]
    Start --> Statistik["Statistik /statistik/"]
    Start --> Glossar["Glossar /glossar/"]
    Start --> Daten["Daten /daten/"]
    Start --> Methode["Methode /methode/"]
    Start --> Verz["Verzeichnis /{y}/verzeichnis/"]
    Start --> Nachtrag["Nachtrag /2026/nachtrag/"]

    Jahr --> Amt["Nach Amt /{y}/amt/"]
    Jahr --> Einn["Einnahmen /{y}/einnahmen/"]
    Jahr --> Inv["Investitionen /{y}/investitionen/"]
    Jahr --> Ebene["Bereich/Gruppe /{y}/aufgabe/{id}/"]
    Jahr --> Plan["Plan /{y}/plan/ (nur bei Abweichung)"]
    Jahr --> Nachtrag
    Jahr --> Verz

    Ebene --> Einheit["Einheit /{y}/einheit/{slug}/"]
    Amt --> Einheit
    Inv --> Einheit
    Verz --> Themen
    Verz --> Ebene
    Verz --> Einheit
    Themen --> Einheit
    Themen --> Einn
    Einn --> EinnDetail["Einnahmenart /{y}/einnahmen/{kind}/"]
    Verlauf --> Ebene
```

*(Kopfzeile verlinkt überall `Start`, `Über die Jahre`, `Begriffe`, `Amtliche Statistik`, `Quellen und Daten` + auf Jahresseiten `Verzeichnis` sowie das Jahresmenü `2019–2026`; Fußzeile ergänzt `Methode`, `Alle Aufgaben von A bis Z` und externe Rechtsseiten auf `malenter.de`.)*

### Orientierung, Sackgassen, Doppelnamen und gebrochene Versprechen
- **Wo bin ich / woher / wohin?** Auf Ebenen-, Themen- und Einheitsseiten sehr gut dank Breadcrumb (`Start › 2026 › …`), Kicker (`PRODUKTBEREICH 4`, `THEMA · 2026`), aktivem Jahresmenü samt Statuswort (`Plan` / `Ergebnis`) und Rück-Link im Ring (`↑ …`). Schwachpunkt: Im Ring-Zentrum wird `↑ Gesamthaushalt` zu `↑ Gesam…` abgeschnitten (Abb. 7). Auf `/404.html` führen Links sauber zurück zu `/`, `/2026/verzeichnis/` und `/glossar/`.
- **Sackgassen & fehlende Rückwege:** (1) `/2026/einnahmen/` ist für 2026 praktisch eine **Sackgasse**: die 4 größten Einnahmenarten (`Steuern`, `Zuwendungen`, `privatrechtliche`, `öffentlich-rechtliche Leistungsentgelte` = 96,7 %) sind nicht klickbar; nur `sonstige Erträge` (2,9 %) öffnet eine Unterseite. (2) `/2026/themen/steuern/` und `/2026/themen/kreisumlage/` enden oben bei `0 €` ohne direkten Link auf die noch gültige Einheit `produktbudget-900101` (`20,2 Mio. €` / `5,2 Mio. €`). (3) Die Fußzeile hat keinen Link auf `/2026/nachtrag/`.
- **Zwei Namen für dasselbe Ziel:** `Begriffe` (Kopfzeile) = `Glossar` (H1, Startseite „Weiterführende Seiten“, Fußzeile); `Quellen und Daten` (Kopfzeile) = `Daten` (H1, Breadcrumb) = `Daten und Downloads` (Startseite, Fußzeile); `Verzeichnis` (Kopfzeile auf Jahresseiten) = `Alle Aufgaben von A bis Z` (Mobiles Menü, Fußzeile, unter jedem Bild); `Amtliche Statistik` (Kopfzeile) = `Finanzen laut amtlicher Statistik` (H1) = `Schulden laut amtlicher Statistik` (Startseite). Für Neulinge wirkt das wie verschiedene Bereiche.
- **Gebrochenes Link-Versprechen:** Auf `/2026/themen/kreisumlage/` (Abb. 12) und `/2026/themen/zinsen/` steht prominent **`Alle Umlagen, Abgaben und Zinsen 2026 im Überblick (Kreis und Land) →`**, verlinkt aber auf `/2026/einnahmen/` – dort stehen weder Umlagen noch Zinsen noch ein Abschnitt „Kreis und Land“.
- **Ist die Startseite (`/`) überladen?** Bei 1.280 px ist sie mit `3.363 px` Höhe gut proportioniert (Abb. 11), bei 375 px aber durch zwei volle Karten + Nachtrag-Kasten über dem Ring (`y = 625 px`, Ring erst ab `~830 px`) und die erst bei `y = 2.408 px` erscheinende Schuldenkarte zäh. **Was wegkann (ohne Kyells Entscheidungen anzutasten):** (1) Die Doppelung „Weiterführende Seiten“ (`Daten und Downloads`, `So entstehen die Zahlen`, `Glossar` bei `y = 2.560 px`) steht 300 px tiefer identisch in der Fußzeile – streichen oder durch einen kompakten Einstiegslink auf `/fragen/` ersetzen. (2) Im Block „Wofür 2026?“ den langen Nachtrag-Kasten auf eine einzeilige Info mit Link zu `/2026/nachtrag/` verkürzen (Details bleiben in `/2026/nachtrag/`), damit der Ring auf 375 px wieder sichtbar nach oben rückt. (3) Die Schuldenkarte (`19,7 Mio. € · 1.803 €/EW`) direkt über das Jahresdiagramm oder als kompakte dritte Kennzahl-Zeile neben/unter die beiden Jahreskarten ziehen, statt ans Seitenende.

![Abb. 11: Startseite 1280 px: ruhiger Aufbau, aber Nachtrag-Kasten schiebt den Ring nach unten](2026-12-22-ux-citizens/03-start-1280.png)

---

## Einführung/FAQ

- **Eigene Hilfeseite (Bedienungsanleitung): Nein.** Niemand liest eine Anleitung „Wie bediene ich den Ring?“; Bedienhinweise gehören an das jeweilige Element (ein Satz unter dem Summenkopf bei internen Verrechnungen, klare Linktexte).
- **Vorgeschaltete Einführungsseite: Nein – aber ein 3-Sätze-Kopfblock auf einer neuen FAQ-Seite: Ja.** `/` muss für alle, die sofort Zahlen sehen wollen, direkt mit Summen und Ring starten. Erstbesuchende wie Persona 1 brauchen aber genau *einen* Ort, der in fünf Zeilen erklärt: *Was ist ein Haushaltsplan? Was unterscheidet laufenden Betrieb (Ergebnisplan) von Investitionen & Krediten (Finanzplan)?*
- **FAQ-Seite: Ja – klar sinnvoll.** Die Besuche (Abschnitt 1) und die 15 neuen Fragen (Abschnitt 2) zeigen zwei Lücken, die Fachseiten allein nicht schließen können: (a) Querschnittsfragen (*Steuer-Euro, Schulden vs. Defizit, Nachtrag, Kita-Zuschuss, Verwaltungskosten*), (b) ehrliche Negativantworten (*Rücklagen, Stellenplan, Hebesatz 2025/26, Gemeindewerke, Gemeindevergleich*), bei denen Nutzende heute erfolglos suchen.
- **Ort und Name (klare Festlegung):** Adresse **`/fragen/`** (EN `/en/questions/`), Name **`Häufige Fragen`**. Fester Platz ist das **Hauptmenü** an dritter Stelle (`Start · Über die Jahre · Häufige Fragen · Glossar · Statistik · Daten`) – dafür werden `Amtliche Statistik` → `Statistik` und `Quellen und Daten` → `Daten` verkürzt (wie in N1 ohnehin nötig), sodass der 1.280-px-Header einzeilig bleibt. Zusätzlich steht der Link im Fußzeilen-Block „Haushalt verstehen“ und als Abschluss unter „Häufig gesucht“ auf `/`.
- **14 Fragen in der Reihenfolge, wie Bürgerinnen und Bürger sie stellen** (jede Antwort: 1 konkrete Zahl + 1–2 Sätze Einordnung + Direktlink):
  1. *Was ist ein kommunaler Haushalt – und was bedeutet „Fehlbetrag“?* (2026: `−979 Tsd. €`, Unterschied laufender Betrieb vs. Kredite → `/2026/`, `/glossar/`)
  2. *Wie hoch sind die Schulden von Malente – und kommen 2026 neue dazu?* (`19,7 Mio. €` / `1.803 €/EW` Ende 2024; 2026 `4,69 Mio. €` neue Kredite vs. `1,47 Mio. €` Tilgung → `/statistik/`, `/2026/investitionen/`)
  3. *Was passiert mit meinem Steuer-Euro?* (Gesamtdeckungsprinzip in 2 Sätzen: Steuern `13,6 Mio. €` = `43,4 %` der Einnahmen / `42,8 %` der Ausgaben, nicht zweckgebunden; Bedarf aus *allgemeinen Mitteln* nach eigenen Einnahmen laut `/2026/`-Flussbild: Verwaltung `5,2 Mio. €`, Umwelt `4,3 Mio. €`, Soziales/Jugend `3,3 Mio. €`, Schule/Kultur `2,9 Mio. €` → `/2026/`, `/2026/einnahmen/`)
  4. *Warum gibt es 2026 einen Nachtragshaushalt – und was hat sich geändert?* (Defizit `−2,70` → `−0,98 Mio. €`, Investitionen `14,08` → `4,69 Mio. €`; Gründe im offiziellen PDF-Vorbericht → `/2026/nachtrag/`)
  5. *Wofür gibt die Gemeinde das meiste Geld aus?* (Top 3: Verwaltung `8,4 Mio. €`, Soziales/Jugend `7,9 Mio. €`, Umwelt `6,3 Mio. €` → `/2026/`)
  6. *Was kosten Kitas und Schulen – und wie viel schießt die Gemeinde zu?* (Kita `6,9 Mio. €`, Zuschuss `2,3 Mio. €`; Schulen `4,2 Mio. €` → `/2026/themen/kinderbetreuung/`, `/2026/themen/schulen/`)
  7. *Welche Bauprojekte und Investitionen sind geplant?* (2026 `4,69 Mio. €` für 22 Vorhaben, 2027 Finanzplanung `23,96 Mio. €` → `/2026/investitionen/`, `/verlauf/aufgabe/#investitionen`)
  8. *Warum steigt die Grundsteuer – wo finde ich die aktuellen Hebesätze?* (Statistik bis 2024: `425 %` Grundsteuer B, `380 %` Gewerbesteuer; Satzung 2025/26 auf `malente.de` → `/statistik/`)
  9. *Wie viel Geld fließt an Kreis, Land und Banken (Kreisumlage & Zinsen)?* (Umlagen `5,2 Mio. €`, Zinsen brutto `589 Tsd. €` / netto `−510 Tsd. €` → `/2026/themen/kreisumlage/`, `/2026/themen/zinsen/`)
  10. *Was kosten Verwaltung, Personal und Gemeindevertretung?* (Personalaufwendungen gesamt `7,37 Mio. €`, zzgl. Versorgung `137 Tsd. €` = selbst gerechnet `7,51 Mio. €` / `23,6 %` der laufenden Ausgaben; Gemeindeorgane `539 Tsd. €`; Stellenplan nicht im Portal → `/2026/`, `/2026/einheit/produktbudget-500101/`)
  11. *Was gibt Malente für Feuerwehr, Straßen, Sportvereine und Kultur aus?* (Feuerwehr `1,10 Mio. €`, Straßen `1,06 Mio. €`, Sportförderung `20,7 Tsd. €`, Büchereien `5,4 Tsd. €` → jeweilige Seiten)
  12. *Wie viele Rücklagen hat Malente – und wo stehen die Gemeindewerke?* (Ehrlich: Bilanz/Rücklagen und Eigenbetriebe stehen nicht im Kernhaushalt-Portal; Verweis auf Jahresabschluss-PDF auf `/daten/`)
  13. *Steht Malente besser oder schlechter da als andere Gemeinden?* (Ehrlich: Portal zeigt derzeit nur Malente; externer Vergleich über Wegweiser Kommune → `/statistik/`)
  14. *Kann ich Fehler melden oder zum Haushalt mitreden?* (Portalfehler über `malenter.de`; formelle Einwendungen nur bei der Gemeinde Malente während der öffentlichen Auslegung → `/methode/`, `/daten/`)

---

## Blick des Rathauses

Angenommen, die Gemeinde Malente hätte dieses Portal selbst in Auftrag gegeben – fünf interne Stellen würden Folgendes einfordern (Regelwerke nur genannt, wo sicher; schleswig-holsteinische Landesdetails und exakte Paragraphen-Wortlaute ohne Netzzugang sowie externe Rechtstexte auf `malenter.de` sind *nicht geprüft*):

1. **Kämmerei:**
   - *Abweichungen und Nachtrag in eigenen Worten:* Die automatisch berechneten Texte („Was steckt dahinter?“) ersetzen keinen **Vorbericht** (vgl. **GemHVO-Doppik SH**): Warum schrumpften 2026 die Investitionen um `−9,4 Mio. €`? Warum sanken `Büchereien` um `−79 %`?
   - *Vollständiges Finanzbild:* **Bilanz / Rücklagen / Eigenkapital**, **Stellenplan**, **Haushaltssatzung** (aktuelle Hebesätze 2025/2026, Kreditermächtigung) sowie **Eigenbetriebe und Beteiligungen** (Gesamtabschluss / Beteiligungsbericht nach **GemHVO-Doppik SH** und kommunalrechtlichen Vorgaben SH – *Einzelvorschriften nicht geprüft*), damit `Abwasserbeseitigung: 0 €` nicht fehlgedeutet wird.
   - *Haftung & Freigabe:* Bei falscher Zahl im Amtsportal (aktuell `Steuern: 0 €`!) haftet die Gemeinde politisch und verwaltungsrechtlich – nötig wäre ein **Vier-Augen-Freigabeprozess** vor Veröffentlichung statt vollautomatischem PDF-Auslesen („Prototyp“).
   - *Interkommunaler Vergleich:* Landes-/Kreisdurchschnitt oder vergleichbare Größenklasse auf `/statistik/`, damit Zahlen wie `1.803 €/EW` Schulden eingeordnet werden können.
2. **Beauftragte / Beauftragter für Barrierefreiheit:**
   - Für öffentliche Stellen gelten die **EU-Richtlinie 2016/2102**, **EN 301 549** und (auf Bundesebene) **BITV 2.0** sowie das jeweilige Landesrecht in Schleswig-Holstein *(genaue Gesetzes-/Verordnungsbezeichnung, exakter Umfang der Pflichten zu Leichter Sprache und Deutscher Gebärdensprache sowie zuständige Durchsetzungs-/Schlichtungsstelle in SH nicht geprüft – vor kommunalem Betrieb mit der Barrierefreiheitsbeauftragten der Gemeinde zu klären)*. Zu prüfen und herzustellen wären: (a) **Erläuterungen in Leichter Sprache und Deutscher Gebärdensprache (DGS)** zu wesentlichen Inhalten und Navigation, (b) eine eigene, direkt verlinkte **Barrierefreiheitserklärung** mit Prüfdatum, Mängelliste, **Feedback-Mechanismus** samt Antwortfrist und Hinweis auf die zuständige Beschwerde-/Schlichtungsstelle (der bestehende Link `Fehler melden auf malenter.de` in der Prototyp-Zeile auf `/` und der Footer-Link `malenter.de/barrierefreiheit/` liegen außerhalb von `input/site/` und waren *nicht prüfbar*; für eine Gemeinde reicht ein einzelner Link auf `/` ohne dokumentierte Antwortfrist zudem nicht aus), (c) Behebung der 34 identischen Linknamen auf `/2026/nachtrag/` (WCAG 2.4.4) und ein offizieller BITV-/WCAG-Prüfbericht inkl. Screenreader-Praxistest.
3. **Datenschutzbeauftragte / Datenschutzbeauftragter:**
   - Sehr gute Ausgangslage: **0 Drittanbieter-Skripte**, kein externes Tracking, kein Cookie-Banner nötig. Verlangt würden: eigene Datenschutzerklärung auf derselben Domain (statt nur extern auf `malenter.de/datenschutz/`, *nicht geprüft*), Auftragsverarbeitungsvertrag (AVV) mit dem Hoster und Prüfung der Server-Logfiles (IP-Speicherdauer nach **DSGVO** und Landesdatenschutzrecht SH – *Landesdetails nicht geprüft*), sowie ein datenschutzkonformer Feedback-Kanal ohne unnötige Pflichtdaten.
4. **Pressestelle / Öffentlichkeitsarbeit:**
   - **Neutralität:** Die aktuellen Texte sind wohltuend sachlich und wertfrei („beschreiben die Zahlen, ohne sie zu bewerten“) – das würde die Pressestelle ausdrücklich loben und für jede neue FAQ/Erläuterung verbindlich festschreiben.
   - **Corporate Design & Druck:** Anpassung an das Gemeinde-Design (Logo, Schriften, Farben) sowie **druckfähige Einzelblätter** für Bürgerversammlungen und Ausschusssitzungen. Test mit `@media print`: CSS blendet Header/Navigation vorbildlich aus (`size: landscape`, `.print-meta`), **aber alle zugeklappten `<details>`-Tabellen (13 auf `/2026/`, 8 auf Einheitsseiten) bleiben im Ausdruck geschlossen und leer**.
   - **Redaktionsprozess & Kontinuität:** Klarer Ablauf bei Haushaltsentwurf → Beschluss → Nachtrag → Jahresabschluss, dokumentierter Betrieb ohne Ein-Personen-Abhängigkeit (Bus-Faktor), Barriere-/Fehler-Postfach mit SLA und Langzeitarchivierung.
5. **Gemeindevertretung (Politik):**
   - Verlässliche, widerspruchsfreie Zahlen vor öffentlichen Beratungen (keine `0 €`-Ausfälle nach Nachtrag), klare Trennung **Entwurf vs. Beschluss vs. unverbindliche Finanzplanung** (heute schon gut gelöst!), und eine einfache Antwort auf Bürgerfragen in Sitzungen (z. B. warum `Soziale Leistungen: 0 €` auf `/statistik/` steht).

### Einordnung der Anforderungen

| Kategorie | Maßnahmen |
|---|---|
| **Das private Projekt sollte es auch tun** | Nachtrag-Datenbrüche (`0 €`, `5,8 Mio. €`) und Link-Versprechen sofort beheben; `/fragen/` (FAQ + Kurzeinführung + ehrliche Grenzen zu Rücklagen, Stellenplan, Eigenbetrieben, Hebesätzen 2025/26); kontextuelle Hinweise auf 0-€-Seiten (`Soziale Leistungen`, `Abwasser`/`Wasser`); eindeutige Linktexte in Tabellen (WCAG 2.4.4); Druckansicht für geöffnete Tabellen / Ein-Klick-„Alles für Druck aufklappen“ (optional ohne JS als Druck-Hinweis); 6 Produktbereiche auf `/en/` übersetzen und `EN` mobil sichtbar machen; den bestehenden Link `Fehler melden auf malenter.de` auch im Footer verankern und transparenten Umgang mit Meldungen dokumentieren (*Zielseite `malenter.de` nicht geprüft*). |
| **Das kann nur die Gemeinde** | Verbindliche Freigabe und rechtliche Verantwortung für Zahlen; politische/fachliche Erläuterungen zu Abweichungen und Nachträgen (Vorbericht-Prosa); Veröffentlichung von Bilanz/Rücklagen, Stellenplan, Eigenbetrieben/Beteiligungsbericht und aktuellen Satzungs-Hebesätzen als offene Daten; amtliche Leichte Sprache und Gebärdensprach-Videos (DGS) gemäß **EU-Richtlinie 2016/2102** / **BITV 2.0** und SH-Landesrecht (*SH-Umfang nicht geprüft*); formelles Beschwerde-/Einwendungsverfahren mit Antwortfrist und kommunales Corporate Design; dauerhafter Haushalts- und IT-Betrieb (SLA). |
| **Lohnt sich nicht** | Interaktive Bürgerhaushalts-Abstimmungstools oder Kommentarspalten; komplexe eigene Vergleichs-Engine über alle 1.100 SH-Gemeinden (ein kuratierter Link zum Wegweiser Kommune bzw. Landesdurchschnitt als Einzelzahl reicht); aufwendige PDF-Generierung per Backend (sauberes `@media print` genügt). |

---

## KI-Apps

Geprüft wurde der reine Textinhalt, den die Seiten beim Auslesen ohne JavaScript liefern; die Bewertung für kostenlose Alltags-KIs (ChatGPT, Gemini, Claude) ist eine Folgerung aus der Aufgabenannahme (eine Adresse als Text, Abbruch bei langen/vielen Dateien – ein Live-Test gegen externe KI-Anbieter erfolgte ohne Netz *nicht*):

| Adresse | HTML-Größe | Plain-Text (Tags gestrippt) | Sichtbarer `innerText` | In `<details>` verborgen | Befund für Alltags-KI (abgeleitet aus dem Textbefund) |
|---|---:|---:|---:|---:|---|
| `/` | 97 KB | 14.038 Zeichen | 5.743 Zeichen | 4.206 Zeichen | **Gut für Überblick**, aber doppelte Beträge (`31,4 Mio. € 31.377.100 €`), verklebte SVG-Wörter (`ZentraleVerwaltung 27 %`), keine Einzelsteuern/Personal/Investitionen. |
| `/2026/` | 174 KB | 24.617 Zeichen | 7.875 Zeichen | 11.182 Zeichen | **Riskant bei Kürzung:** Die Ergebnisplan-Tabelle nach Arten beginnt im gestrippten Text erst ab Zeichen `11.985` (`11 Personalaufwendungen` bei Zeichen `12.648`; nur der Nachtrag-Diff nennt Personal schon bei Zeichen `7.044`), HTML enthält 2,2 KB `data:text/csv`, und doppelte Kurz-/Langwerte verwirren. |
| `/2026/themen/kinderbetreuung/` | 102 KB | 12.127 Zeichen | 4.210 Zeichen | 4.474 Zeichen | **Gut für 2026** (Ausgaben, Einnahmen, Zuschuss mit Jahr/Einheit/Plan im Klartext), aber über dem Verlauf steht `2026 6,9 Mio. € statt 6,9 Mio. €` (hohes Fehlinterpretationsrisiko). |
| `/2026/themen/steuern/` | 127 KB | 18.445 Zeichen | 5.402 Zeichen | 8.410 Zeichen | **Hohes Halluzinationsrisiko:** Ganz oben steht `Einnahmen 2026, geplant: 0 €`, erst weiter unten `2026: 20,2 Mio. €`, und im Einzelverlauf fehlt 2026. Eine Chat-App, die den Text liest oder kürzt, hat starken Anlass, fälschlich „0 € Steuereinnahmen 2026“ zu melden. |
| `/llms.txt` | 13,5 KB | 13.485 Zeichen | — | 0 Zeichen | **Alleine für Alltags-KIs unbrauchbar:** Enthält **`0` Euro-Beträge**, nur Metadaten, URLs und OpenAPI-Hinweise. Unter der Aufgabenannahme (nur die eine genannte Datei lesen, keine 5–10 JSON-Folgeabrufe) lassen sich daraus **0 von 15** Fragen beantworten. |

**Was EINE einzige statische Textdatei (z. B. `/llms-full.txt` oder `/fakten.txt`, ca. 15–25 KB Markdown/Klartext, direkt in `/llms.txt` ganz oben verlinkt) enthalten müsste, damit alle 15 Alltagsfragen aus ihr allein beantwortbar sind:**
1. **Kopf & Status:** Gemeinde (Malente, ARS `010550028028`), Release-Datum, Gültigkeitsstand (inkl. 1. Nachtrag 2026 vom 2. Dez. 2026), Einwohnerzahl + Stichtag (`10.842`, 31.12.2025), Hinweis auf Prototyp/Original-Verbindlichkeit.
2. **Gesamthaushalt 2019–2029 (eine kompakte Tabelle):** Jahr, Status (`tatsächlich` / `geplant inkl. 1. Nachtrag` / `Finanzplanung`), Einnahmen, Ausgaben, Zinsen netto, Ergebnis, je EW – plus eine explizite Zeile „Änderungen durch 1. Nachtrag 2026 (vorher → nachher)“.
3. **Einnahmen & Ausgaben 2026 nach Arten (Ergebnisplan):** alle Zeilen inkl. Steuern (`13,62 Mio. €`), Zuwendungen (`11,99 Mio. €`), Personal (`7,37 Mio. €`), Sach-/Dienstleistungen (`6,98 Mio. €`), Transfer (`12,93 Mio. €`), Abschreibungen (`1,88 Mio. €`), Zinsen brutto/netto (`589 Tsd. €` / `−510 Tsd. €`) – zzgl. Ein-Satz-Erklärung des Gesamtdeckungsprinzips.
4. **Aufgabenbereiche (6) & Top-Themen/Einheiten 2026:** alle 6 Produktbereiche (mit Anteil am Steuer-Euro), die kuratierten Themen sowie zentrale Alltags-Einheiten (Kita-Zuschuss, Schulen, Feuerwehr, Straßen, Tourismus, Friedhöfe/Ruheforst Timmdorf, Dorfgemeinschaftshäuser, Sportförderung `20,7 Tsd. €`, Kultur/Büchereien, Spielplätze/Jugend, Asyl `331202` + `430109`, Baubetriebshof, Gemeindeorgane) sowie die letzten bekannten Einzelsteuern & Umlagen (2025 + ursprünglicher Plan 2026 mit Hinweis auf fehlende Einzelausweisung im Nachtrag).
5. **Investitionen, Kredite & Schulden:** Investitionen/Kreditaufnahme/Tilgung 2019–2029 (inkl. 2026 `4,69 Mio. €` / `1,47 Mio. €` und 2027 `23,96 Mio. €`), Top-15-Investitionsvorhaben 2026, amtliche Schulden 2022–2024 (`19,66 Mio. €` / `1.803 €/EW`) und letzte Hebesätze bis 2024 (`425 %` / `380 %`).
6. **Explizite Negativliste („Nicht in diesen Daten enthalten“):** Bilanz/Rücklagen/Eigenkapital, Stellenplan, Hebesätze ab 2025/2026, Vorbericht-Begründungen, Eigenbetriebe/Gemeindewerke außerhalb des Kernhaushalts, Vergleichswerte anderer Gemeinden – damit eine KI ehrlich „nicht enthalten“ statt zu raten antwortet.

---

## Befunde

*(Hinweis: Aus 2026-12-19 sind H1, H2, H3 (Begründungen der 4 zurückgehaltenen Tabellen stehen auf `/daten/` und `/methode/`, Warnzeichen-Satz präzisiert – damit auch Neu-N3 behoben), H4, H6, H7, M1 (1.024 px nun `61 px`), M2–M13, N1, N3 (`6` statt `1`), N4 (`+` und `Zensus 2011`), N5, N6 sowie Neu-M2 (Korrekturhinweise auf `/2024/plan/` und allen 3 korrigierten 2024-Einheiten) und Neu-M4 (`≠`-Bruchmarker) behoben. Weiterhin offen sind die markierten Punkte.)*

### Schwere: Hoch

- **H1. 1. Nachtragshaushalt 2026 lässt `/2026/themen/steuern/`, `/2026/themen/kreisumlage/` und `/2026/verzeichnis/` auf `0 €` abstürzen und kappt `/2026/einnahmen/`** `[Verschärfung von H5 aus 2026-12-19]`
  - **Adresse & Viewport:** `/2026/themen/steuern/`, `/2026/themen/kreisumlage/`, `/2026/einnahmen/`, `/2026/verzeichnis/` (und `/en/`-Pendants), alle Viewports.
  - **Erlebnis & Beleg:** Beide Startseiten-Themen zeigen im Kopf und Ring **`0 €`** (`0 € je Einwohnerin und Einwohner`), obwohl derselbe Plan weiter unten `20,2 Mio. €` bzw. `5,2 Mio. €` nennt (Abb. 5, 12); im Verzeichnis steht `Thema · 0 Posten im Plan · 0 €` (Abb. 13). Auf `/2026/einnahmen/` sind `Steuern und ähnliche Abgaben (13,6 Mio. €)` und `Zuwendungen (12,0 Mio. €)` nicht mehr klickbar (Abb. 6).
  - **Warum wichtig:** Zentrale Bürgerfragen (Grundsteuer, Gewerbesteuer, Kreisumlage) wirken kaputt oder falsch („Malente nimmt 0 € Steuern ein“); zerstört Vertrauen und verwirrt KI-Apps.
  - **Vorschlag:** Wo ein Nachtrag nur Summenzeilen (Teil 1) abdruckt, auf der Themen- und Einnahmenseite die gültige Einheits-/Artensumme (`20,2 Mio. €` / `5,2 Mio. €` / `13,6 Mio. €`) als Hauptzahl zeigen, die Einzelkonten des ursprünglichen Plans 2026 explizit als *„ursprünglich geplant (im Nachtrag nicht mehr einzeln aufgeschlüsselt)“* ausweisen und auf `produktbudget-900101` verlinken.

![Abb. 12: Themenseite Kreisumlage 2026 zeigt 0 Euro und fehlerhaften Link](2026-12-22-ux-citizens/05-themen-kreisumlage-1280.png)
![Abb. 13: Verzeichnis 2026: Themen Steuern und Kreisumlage stehen mit 0 Posten und 0 Euro](2026-12-22-ux-citizens/12-verzeichnis-themen-0eur-1280.png)

- **H2. `/2026/themen/zinsen/` nennt im Nachtrag-Hinweis `5,8 Mio. € statt 5,8 Mio. €` (Faktor 10 falsch) und hat keine Y-Achsen-Werte**
  - **Adresse & Viewport:** `/2026/themen/zinsen/` (und `/en/2026/topics/zinsen/`), alle Viewports.
  - **Erlebnis & Beleg:** Über dem Diagramm „Gezahlte Zinsen über die Jahre“ (tatsächlicher Wert 2026: `589.100 €` statt `908.200 €`) steht wörtlich **`Stand 1. Nachtrag 2026 (2. Dezember 2026): 2026 5,8 Mio. € statt 5,8 Mio. €`** (Abb. 14). Auch im Nachtrag-Hinweis über dem Ring werden die ordentlichen Aufwendungen von `900101` (`5,2 Mio. €`) und `210201` (`523 Tsd. €`) statt deren Zinsen (`2.500 €` / `500 €`) genannt. Zudem hat das Verlaufsdiagramm keine Y-Achsen-Beschriftung.
  - **Warum wichtig:** Ein zehnfach falscher Betrag direkt über dem Zinsdiagramm untergräbt die Glaubwürdigkeit der nachgerechneten Zahlen.
  - **Vorschlag:** Nachtrag-Diff bei Zins-Themen ausschließlich aus dem Zins-Kennwert berechnen (`589 Tsd. € statt 908 Tsd. €`, `−319.100 €`) und eine Y-Achse (oder Datenbeschriftung) am Balkendiagramm ergänzen.

![Abb. 14: Themenseite Zinsen: Nachtrag-Hinweis zeigt 5,8 Mio. statt 5,8 Mio. Euro und fehlende Y-Achse](2026-12-22-ux-citizens/06-themen-zinsen-trend-1280.png)

- **H3. Gebrochenes Link-Versprechen „Kreis und Land“ auf `/2026/themen/kreisumlage/` und `/2026/themen/zinsen/`**
  - **Adresse & Viewport:** `/2026/themen/kreisumlage/`, `/2026/themen/zinsen/` → `/2026/einnahmen/`, alle Viewports.
  - **Erlebnis & Beleg:** Beide Seiten zeigen prominent `Alle Umlagen, Abgaben und Zinsen 2026 im Überblick (Kreis und Land) →` mit Ziel `/2026/einnahmen/`, doch dort gibt es 2026 weder eine Umlagen- noch eine Zinstabelle (Abb. 6, 12).
  - **Warum wichtig:** Wer aktiv weiterklickt, um eine Antwort zu finden, landet auf einer Seite ohne das versprochene Thema.
  - **Vorschlag:** Den Abschnitt „Abgaben an Kreis und Land & Zinsen“ auch in Nachtragsjahren auf `/2026/einnahmen/` ausspielen (mit gültiger Summe + ursprünglichen Einzelkonten) – oder den Link nur rendern, wenn der Zielanker `#kreis-und-land` tatsächlich existiert.

### Schwere: Mittel

- **M1. Rundungs-Tautologien (`X statt X`) in Nachtrag-Hinweisen und fehlender Nachtrag-Vermerk in der Investitions-Verlaufstabelle**
  - **Adresse & Viewport:** `/2026/themen/kinderbetreuung/` (`6,9 Mio. € statt 6,9 Mio. €`, Abb. 4), `/2026/themen/strassen/` (`1,1 Mio. € statt 1,1 Mio. €`), `/verlauf/aufgabe/#investitionen` (Quellenspalte `Haushaltsplan 2026` ohne `inkl. 1. Nachtrag`; CSV-Link mit `((UTF-8 …))`), alle Viewports.
  - **Erlebnis & Beleg:** Durch Rundung auf eine Nachkommastelle erscheinen identische Vorher-/Nachher-Werte direkt über dem Verlaufsdiagramm (`2026 6,9 Mio. € statt 6,9 Mio. €`, Abb. 4); im Investitionsverlauf fehlt bei 2026 der Zusatz `inkl. 1. Nachtrag`, obwohl bereits der gekürzte Nachtragsbetrag `4.688.000 €` gezeigt wird.
  - **Warum wichtig:** „6,9 Mio. € statt 6,9 Mio. €“ wirkt wie ein Softwarefehler, verwirrt Eltern bei der Frage nach Kürzungen und verleitet KI-Apps zu Fehlinterpretationen.
  - **Vorschlag:** Wenn gerundete Vorher-/Nachher-Kurzwerte identisch sind, automatisch exakte Beträge + Differenz ausgeben (`6.895.500 € statt 6.927.500 €, −32.000 €`), Quellenspalte im Investitionsverlauf mit `inkl. 1. Nachtrag` ergänzen und doppelte Klammern entfernen.

- **M2. Portal verschweigt seine Datenlücken und kennt zentrale Alltagswörter in der Verzeichnissuche nicht**
  - **Adresse & Viewport:** `/2026/verzeichnis/`, `/methode/`, `/2026/einheit/produktbudget-410101/`, `/2026/einheit/produktbudget-210601/`, alle Viewports.
  - **Erlebnis & Beleg:** Suche nach `Verein`, `Schulden`, `Rücklage`, `Flüchtling`, `Bürgermeister`, `Politik`, `Gemeindevertretung`, `Gemeindewerke`, `Eigenbetrieb`, `Winterdienst`, `Hebesatz` liefert **`Keine Treffer`** (Abb. 8). Auf `Abwasserbeseitigung (0 €)` und `Wasserversorgung (0 €)` fehlt jeder Hinweis auf ausgegliederte Betriebe; unter „Was noch fehlt“ auf `/methode/` fehlen Bilanz/Rücklagen, Stellenplan, Gemeindevergleich und Eigenbetriebe.
  - **Warum wichtig:** Vier von fünf unbeantwortbaren Alltagsfragen (Q1, Q4, Q6, Q12) lassen Bürgerinnen und Bürger vergeblich suchen; sie halten das Portal für unvollständig oder defekt, statt seine Grenzen zu verstehen.
  - **Vorschlag:** Synonymliste erweitern (`Flüchtling → Asyl`, `Bürgermeister/Politik/Gemeindevertretung → Gemeindeorgane`, `Verein → Förderung des Sports / Kultur`, `Winterdienst → Baubetriebshof`), bei 0 Treffern auf `/fragen/`, `/statistik/` und `/glossar/` verweisen, und auf `/methode/` + `/fragen/` ehrlich auflisten, was der Kernhaushalt nicht enthält.

- **M3. `/statistik/`: `Soziale Leistungen: 0 €` mit fehlerhafter Y-Achse `0 € / 1 € / 1 €` und Hebesätze nur bis 2024**
  - **Adresse & Viewport:** `/statistik/`, alle Viewports (Abb. 15).
  - **Erlebnis & Beleg:** Eine 19-Jahres-Grafik voller Nullwerte mit doppeltem Tick `1 €` direkt ohne Erklärung wirkt fehlerhaft und widerspricht scheinbar `Soziales und Jugend: 7,9 Mio. €` auf `/` (wovon laut `/2026/aufgabe/area-3/` `6.684.600 €` = `84,3 %` auf `Tageseinrichtungen für Kinder` entfallen). Hebesätze enden 2024 (`425 %`) ohne Hinweis auf die Grundsteuerreform 2025/2026.
  - **Warum wichtig:** Ohne Einordnung wirkt die Statistik widersprüchlich zur Startseite, und Eigentümerinnen/Eigentümer erhalten keine Auskunft, warum ihr aktueller Grundsteuer-Hebesatz fehlt.
  - **Vorschlag:** Null-Reihen nicht mit `0 €/1 €/1 €` plotten (oder aus den 7 Highlight-Karten entfernen und nur in der Gesamttabelle belassen), einen kurzen Hinweis ergänzen (dass `Soziales und Jugend` im Haushalt zu `84,3 %` Kitas umfasst; die fachliche Erklärung der 0-€-Statistikreihe – z. B. Kreiszuständigkeit – ist vor Textübernahme mit der Gemeinde / Statistik-Definition abzustimmen, da im Portal nicht belegt) und an den Hebesätzen vermerken, dass Werte ab 2025 in der Satzung stehen.

![Abb. 15: Statistikseite: Soziale Leistungen 0 Euro mit Y-Achse 0 Euro / 1 Euro / 1 Euro](2026-12-22-ux-citizens/10-statistik-soziale-hebesaetze-1280.png)

- **M4. Fehlende Überleitungszeile bei internen Verrechnungen auf Bereichs-, Gruppen- und Einheitsseiten**
  - **Adresse & Viewport:** `/2026/aufgabe/area-4/` (Abb. 7), `/2026/aufgabe/group-5-5-3/`, `/2026/einheit/produktbudget-332001/` (und weitere Seiten mit ILV), alle Viewports.
  - **Erlebnis & Beleg:** Auf `area-4` stehen `Einnahmen 1,0 Mio. €`, `Ausgaben 772 Tsd. €`, `Ergebnis −38 Tsd. € Fehlbetrag` (Differenz `−308 Tsd. €`), auf `group-5-5-3` (`Friedhofs- und Bestattungswesen`) `207.400 € − 227.500 € = −20.100 €` vs. `Ergebnis −33.800 €`, und auf `produktbudget-332001` (`Bestattungswesen`) `7.400 € − 37.300 € = −29.900 €` vs. `Ergebnis −43.600 €` (jeweils `13.700 €` interne Verrechnungen ohne Kopfzeilen-Erklärung).
  - **Warum wichtig:** Wer `1,0 Mio. € − 772 Tsd. € = −38 Tsd. €` oder `7.400 € − 37.300 € = −43.600 €` liest, misstraut den Zahlen des Portals, weil der Grund (interne Verrechnungen) erst weiter unten erklärt wird (und erschwert selbst einfache Fragen wie Q3).
  - **Vorschlag:** Wo `Einnahmen − Ausgaben` sichtbar vom `Ergebnis` abweicht, genau wie auf `/` eine ruhige Zusatzzeile *„dazu interne Verrechnungen (und Zinsen): −308 Tsd. €“* (bzw. `−13.700 €`) unter dem Ergebnis ergänzen.

- **M5. Wiederholte identische Linktexte (WCAG 2.4.4), leere Drucktabellen (`@media print`) und fehlende KI-Faktendatei**
  - **Adresse & Viewport:** `/2026/nachtrag/`, `/daten/`, `/2026/`, `/llms.txt`, alle Viewports (Abb. 16).
  - **Erlebnis & Beleg:** Auf `/2026/nachtrag/` tragen 34 Tabellenlinks denselben zugänglichen Namen *„1. Nachtragshaushalt 2026 (www.malente.de)“*, auf `/daten/` 18× *„Datenlizenz …“* / 9× *„CC BY 4.0“*, auf `/2026/` 4× *„Alle Änderungen im 1. Nachtrag 2026“*; beim Drucken bleiben 13 geschlossene `<details>`-Tabellen auf `/2026/` leer; `/llms.txt` enthält `0` Euro-Beträge.
  - **Warum wichtig:** Screenreader-Nutzende können Beleglinks in Linklisten nicht unterscheiden, Ausdrucke für Sitzungen verlieren die Detailtabellen, und kostenlose KI-Apps können `/llms.txt` allein nicht nutzen.
  - **Vorschlag:** Beleglinks um kontextuelles `<span class="sr-only">` ergänzen (*„… für Asylunterkünfte“*); Lizenzlinks je Abschnitt bündeln; ein kleines optionales `beforeprint`-Skript (mit Hinweis für No-JS) öffnet relevante Tabellen beim Drucken; zusätzlich eine kompakte `/llms-full.txt` (ca. 20 KB) aus dem Build generieren und in `/llms.txt` ganz oben verlinken.

![Abb. 16: Nachtragshaushalt 2026: klare Übersicht, aber 34 identische PDF-Linknamen darunter](2026-12-22-ux-citizens/15-nachtrag-2026-1280.png)

- **M6. Mobiler Einstieg (375 px): `English` versteckt, 6 Produktbereiche auf `/en/` unübersetzt, Schulden erst bei `y = 2.408 px`**
  - **Adresse & Viewport:** `/` (375 px, Abb. 1, 2, 9), `/en/` und `/en/2026/` (alle Viewports, Abb. 10).
  - **Erlebnis & Beleg:** Bei 375 px zeigt der Header nur `Offener Haushalt · Malente · Menü · Jahr wählen` (kein sichtbares `EN`); auf `/en/` und `/en/2026/` bleiben alle 6 Produktbereiche deutsch (`Zentrale Verwaltung` usw.); die Schuldenkarte auf `/` beginnt mobil erst bei `y = 2.408 px`.
  - **Warum wichtig:** Nicht-Deutschsprachige finden den Sprachwechsel am Smartphone kaum und können selbst auf `/en/` das Hauptdiagramm nicht verstehen; mobile Erstbesuchende mit der Frage „Schulden“ müssen über drei Bildschirmhöhen scrollen.
  - **Vorschlag:** Auf 375 px ein kompaktes `EN`-Kürzel neben `Menü` sichtbar lassen (ohne dritte Header-Zeile); für die 6 landesweiten Produktbereiche auf `/en/` englische Bezeichnungen mit deutschem Original in Klammern ergänzen (z. B. *Central administration (Zentrale Verwaltung)*); Schuldenkarte auf `/` kompakter und höher platzieren.

### Schwere: Niedrig

- **N1. Uneinheitliche Navigations- und Pro-Kopf-Bezeichnungen**
  - **Adresse & Viewport:** Globaler Header/Footer (alle Viewports) sowie `/` bei 375 px (Abb. 1).
  - **Erlebnis & Beleg:** Dasselbe Ziel trägt verschiedene Namen (`Begriffe` vs. `Glossar`, `Quellen und Daten` vs. `Daten` vs. `Daten und Downloads`, `Verzeichnis` vs. `Alle Aufgaben von A bis Z`); bei 375 px nutzt Karte 2026 `pro Kopf` direkt über `je Einwohnerin und Einwohner` in Karte 2025.
  - **Warum wichtig:** Wechselnde Bezeichnungen erzeugen bei Erstbesuchenden unnötige Unsicherheit, ob es sich um unterschiedliche Seiten oder Kennzahlen handelt.
  - **Vorschlag:** Einen kanonischen Namen je Ziel wählen (z. B. durchgehend `Glossar`, `Daten`, `Statistik`, `Verzeichnis A–Z`) und in beiden Startseiten-Karten einheitlich `je Einwohnerin und Einwohner` (oder einheitlich `je EW` mit ausgeschriebenem `<abbr>`) verwenden.

- **N2. Typografie-Reste, Ring-Kürzungen und eingebettete CSV-URIs** `[teilw. offen aus 2026-12-19: Neu-N2, N2]`
  - **Adresse & Viewport:** Fußzeile aller Seiten (`Schleswig-Holstein , Datenlizenz`, in `input/site/` noch sichtbar, im Quellcode `Layout.astro` bereits durch Commit `5d4373b` behoben – Neu-Deploy genügt), `/statistik/` (`Statistisches Amt … :` und `Bertelsmann Stiftung :`, noch im Quellcode offen), `/2026/verzeichnis/` (`( 332001)`, noch offen), `/2026/aufgabe/area-4/` (`↑ Gesam…`, Abb. 7), `/2026/einnahmen/` (einsame `…`-Zeilen am Ring, Abb. 6), alle Viewports; HTML-Größen durch `data:text/csv`-URIs (`/` 97 KB, `/2026/` 174 KB).
  - **Erlebnis & Beleg:** Sichtbare Leerzeichen vor Satzzeichen und abgeschnittene Beschriftungen (`↑ Gesam…`, einzelne `…`-Zeilen) fallen beim ruhigen Design sofort ins Auge; eingebettete CSV-URIs blähen HTML-Seiten auf.
  - **Warum wichtig:** Mindert den professionellen Eindruck (besonders aus Rathaus-Sicht) und verschlechtert die Lesbarkeit von Ring-Labels und HTML-Rohgröße.
  - **Vorschlag:** Verbleibende Leerzeichen vor `:` auf `/statistik/` und nach `(` im Verzeichnis tilgen (das Fußzeilen-Komma erledigt sich beim nächsten Build aus `HEAD`), `↑ Alle Aufgaben` statt `↑ Gesam…` im Ring-Zentrum nutzen, Einnahmen-Ring-Labels sauber umbrechen und CSV-Downloads optional als statische Dateien statt Base64/URI-Blöcke ausliefern.

---

## Pakete

Maximal vier Pakete, geordnet nach größtem Nutzen für Bürgerinnen und Bürger:

### Paket 1: Nachtrag-2026-Datenbrüche und fehlerhafte Hinweise reparieren (H1, H2, H3, M1)
- **Nutzen:** Behebt sofort die schwersten Vertrauens- und Datenfehler (`0 €` bei Steuern/Kreisumlage, `5,8 Mio. € statt 5,8 Mio. €` bei Zinsen, gebrochener Link auf `/2026/einnahmen/`, Rundungs-Tautologien).
- **Akzeptanzkriterien:**
  - `/2026/themen/steuern/` zeigt `20,2 Mio. €` (gültige Summe von `900101`) statt `0 €` und weist die Einzelsteuern des ursprünglichen Plans 2026 mit klarem Nachtrag-Hinweis aus; `/2026/themen/kreisumlage/` zeigt entsprechend `5,2 Mio. €` statt `0 €`; `/2026/verzeichnis/` zeigt bei beiden Themen gültige Beträge.
  - `/2026/einnahmen/` stellt auch bei Nachtrag einen Klickweg zu `Steuern` und `Zuwendungen` sowie `#kreis-und-land` bereit – oder Links auf `#kreis-und-land` erscheinen nur, wenn der Zielanker existiert.
  - `/2026/themen/zinsen/` nennt im Nachtrag-Hinweis `589.100 € statt 908.200 € (−319.100 €)` statt `5,8 Mio. €`, listet nur geänderte Zinsposten und zeigt eine beschriftete Y-Achse im Verlaufsdiagramm.
  - Identisch gerundete Nachtrag-Kurzwerte (`6,9 Mio. € statt 6,9 Mio. €` auf `kinderbetreuung`, `1,1 Mio. € statt 1,1 Mio. €` auf `strassen`) schalten automatisch auf ganze Euro + Differenz um; `/verlauf/aufgabe/#investitionen` nennt `inkl. 1. Nachtrag` und entfernt `((…))`.

### Paket 2: Einstiegs-FAQ (`/fragen/`), ehrliche Datenlücken, Synonyme und Bereichs-Brücken (M2, M3, M4 + Abschnitt „Einführung/FAQ“)
- **Nutzen:** Macht das Portal für Erstbesuchende, Eltern, Gewerbetreibende und Vereine selbstständig lesbar und verhindert vergebliches Suchen.
- **Akzeptanzkriterien:**
  - Neue statische Seite `/fragen/` (und `/en/questions/`) ohne JS-Zwang, erreichbar ab `/` und Navigation: 5-Zeilen-Kurzeinführung + die 14 kuratierten Bürgerfragen mit jeweils konkreter Zahl (aus dem Build, nie hartcodiert), Einordnung und Direktlink bzw. ehrlicher Angabe, was nicht im Portal steht (Rücklagen, Stellenplan, Hebesätze ab 2025, Eigenbetriebe, Gemeindevergleich).
  - `/2026/verzeichnis/` findet mindestens `Verein`, `Flüchtling`, `Bürgermeister`, `Politik`, `Gemeindevertretung`, `Winterdienst` und verweist bei `0 Treffern` auf `/fragen/`, `/statistik/` und `/glossar/`.
  - `/statistik/` verzichtet bei `Soziale Leistungen: 0 €` auf die fehlerhafte `0 €/1 €/1 €`-Achse, ordnet die Reihe sachlich (nach fachlicher Abstimmung zur Statistik-Definition) gegen `Soziales und Jugend` (`84,3 %` Kitas) ein und nennt bei den Hebesätzen die Grenze 2024; 0-€-Versorgungseinheiten (`410101`, `210601`) verweisen auf den Kernhaushalt-Hinweis; Bereichs-/Gruppenköpfe mit ILV-Abweichung (wie `area-4`) zeigen die Überleitungszeile direkt unter dem Ergebnis.

### Paket 3: Kompakte KI-Faktendatei, Barrierefreiheits- und Druck-Feinschliff sowie `/en/`-Einstieg (M5, M6)
- **Nutzen:** Ermöglicht Alltags-KIs korrekte Antworten aus einer Datei, schließt offene WCAG-2.4.4-/Druck-Lücken und öffnet das Portal für Nicht-Deutschsprachige am Smartphone.
- **Akzeptanzkriterien:**
  - Build erzeugt `/llms-full.txt` (≤ 25 KB Klartext/Markdown, oben in `/llms.txt` verlinkt), aus der alle 15 Alltagsfragen dieses Berichts ohne weitere Abrufe beantwortet bzw. ehrlich als „nicht enthalten“ erkannt werden.
  - Auf `/2026/nachtrag/`, `/daten/` und `/2026/` hat jeder Tabellen-Beleglink einen eindeutigen zugänglichen Namen (0 mehrfach identische Beleglinks im AX-Tree); `@media print` macht die wichtigsten Datentabellen druckbar (via `beforeprint` mit No-JS-Hinweis).
  - Bei 375 px ist `EN` direkt im Header erreichbar (ohne dritte Zeile); auf `/en/` und `/en/2026/` tragen die 6 landesweiten Produktbereiche englische Namen samt deutschem Original.

### Paket 4: Navigations-Benennungen vereinheitlichen, Startseite mobil straffen & Typografie schließen (N1, N2)
- **Nutzen:** Ruhigeres, konsistenteres Gesamtbild besonders auf Smartphones (375 px).
- **Akzeptanzkriterien:**
  - Einheitliche Namen in Kopfzeile, H1, Breadcrumb und Fußzeile (`Glossar`, `Daten`, `Statistik`, `Verzeichnis A–Z`); einheitliche Pro-Kopf-Formulierung in beiden Startseiten-Karten bei 375 px.
  - Schuldenkarte auf `/` bei 375 px oberhalb `y = 1.800 px`, redundanter „Weiterführende Seiten“-Block entfernt, Nachtrag-Hinweis über dem Startseiten-Ring einzeilig.
  - Alle im Quellcode noch offenen Typografie-Reste (` :` auf `/statistik/`, `( 332001)` im Verzeichnis, `↑ Gesam…`, einsame `…`-Zeilen am Einnahmen-Ring) bereinigt (das Fußzeilen-Komma aus `input/site/` ist bereits in `5d4373b` behoben).
