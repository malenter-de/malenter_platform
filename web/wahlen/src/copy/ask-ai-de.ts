// German copy for /ki-fragen/ ("Ask with ChatGPT, Gemini or Claude").
// Resident-friendly "du" tone matching web/wahlen; no municipality, year,
// party or election kind hardcoded.

import { germanForms, type InstanceWords } from "../lib/words.ts";

export function buildAskAiDe(words: InstanceWords["de"]) {
	const council = germanForms(words.council);
	return {
		navLabel: "KI fragen",
		heading: "Mit ChatGPT, Gemini oder Claude fragen",
		lead: "Stelle Fragen zu den Wahlergebnissen in {municipality} in eigenen Worten – mit der kostenlosen Version deiner KI-App, ohne zusätzliche Anmeldung und ohne Installation.",
		dataLinkIntro: "Alle offenen Dateien und die eingefrorene Schnittstelle findest du unter",
		dataLinkLabel: "Daten und Quellen",
		step1Heading: "1. Text kopieren",
		step1Intro:
			"Dieser kurze Text nennt deiner KI-App die Adressen der kompakten Textdateien und bittet sie, nur die passenden Dateien zu öffnen und ausschließlich daraus zu antworten.",
		copyPromptButton: "Text kopieren",
		copyQuestionButton: "Mit Frage kopieren",
		copyQuestionAriaSuffix: "– {question}",
		copiedMessage: "Kopiert.",
		copyFailedMessage: "Kopieren fehlgeschlagen.",
		noscriptHint:
			"Ohne JavaScript kannst du den Text im Kasten direkt markieren und kopieren (Strg+C oder Cmd+C) und deine Frage einfach dahinter schreiben.",
		promptLabel: "Vorbereiteter Text für deine KI-App",
		prompt:
			"Ich möchte eine Frage zu den Wahlen in {municipality} stellen. Bitte öffne nur die ein oder zwei Dateien, die passen:\n{fileList}\n\nLässt sich eine Adresse nicht öffnen, nenne bitte genau diese Adresse – antworte nicht aus dem Gedächtnis.\n\nAntworte kurz nur aus diesen Dateien, mit Jahr, Wahlart und Zählgrundlage bei jeder Zahl und der Seitenadresse am Ende; keine Prognosen; fehlt etwas: „steht nicht in den Daten“.\n\nMeine Frage:",
		questionPromptSingle:
			"Ich möchte eine Frage zu den Wahlen in {municipality} stellen. Bitte öffne diese Datei:\n{fileList}\n\nFalls sich die Adresse nicht öffnen lässt, nenne bitte genau diese Adresse – antworte nicht aus dem Gedächtnis.\n\nAntworte bitte nur aus dieser Datei, kurz und verständlich, mit Jahr, Wahlart und Zählgrundlage bei jeder Zahl und der Seitenadresse am Ende; keine Prognosen. Fehlt etwas, sage „das steht nicht in den Daten“.\n\nMeine Frage:",
		questionPromptMulti:
			"Ich möchte eine Frage zu den Wahlen in {municipality} stellen. Bitte öffne diese Dateien:\n{fileList}\n\nFalls sich eine Adresse nicht öffnen lässt, nenne bitte genau diese Adresse – antworte nicht aus dem Gedächtnis.\n\nAntworte bitte nur aus diesen Dateien, kurz und verständlich, mit Jahr, Wahlart und Zählgrundlage bei jeder Zahl und der Seitenadresse am Ende; keine Prognosen. Fehlt etwas, sage „das steht nicht in den Daten“.\n\nMeine Frage:",
		step2Heading: "2. KI-App öffnen und einfügen",
		step2Intro:
			"Öffne deine KI-App, füge den kopierten Text in das Eingabefeld ein und schreibe deine Frage direkt dahinter.",
		step2LeavesPortal: "Alle drei Links führen aus diesem Portal heraus zu externen Anbietern (keine Empfehlung):",
		step2AppLink: "{name} ({host})",
		step2OtherApps: "Andere KI-Apps funktionieren genauso – Hauptsache, die App kann Webadressen öffnen.",
		step3Heading: "3. Frage stellen – zum Beispiel eine dieser drei Fragen",
		step3Intro:
			"Schreibe einfach deine eigene Frage hinter den kopierten Text. Oder wähle ein Beispiel: Jeder Knopf kopiert einen kurzen Text mit den passenden Dateien zusammen mit der Frage.",
		exampleLatestKind:
			"Wie hat {municipality} bei der letzten {kind} gewählt – welche Wahlvorschläge lagen vorn und wie hoch war die Wahlbeteiligung?",
		exampleLatestGeneric:
			"Wie hat {municipality} bei der letzten Wahl gewählt – welche Wahlvorschläge lagen vorn und wie hoch war die Wahlbeteiligung?",
		examplePlace:
			"Wie hat {place} bei der letzten Wahl gewählt – und wie unterscheidet sich das Ergebnis von ganz {municipality} auf derselben Zählgrundlage?",
		exampleCouncil: `Wer sitzt ${council.inDat} von {municipality}, wie sind die Sitze verteilt und hat eine Partei oder Wählergruppe allein die Mehrheit?`,
		exampleTurnout:
			"Wie hat sich die Wahlbeteiligung in {municipality} über die Jahre entwickelt, und wie hoch war der Anteil mit Wahlschein?",
		exampleTerms:
			"Was bedeuten Zählgrundlage, Briefwahl und gültige Stimmen bei den Wahlergebnissen von {municipality}?",
		honestHeading: "Bitte beachten – was eine KI-App kann und was nicht",
		honestItems: [
			"Eine KI-App kann Fehler machen, Zahlen verwechseln oder Lücken füllen. Prüfe wichtige Ergebnisse immer auf der verlinkten Seite dieses Portals – verbindlich sind die amtlichen Veröffentlichungen der Wahlleitungen.",
			"Gib keine persönlichen Daten ein (keinen Namen, keine Adresse, keine privaten Angaben): Dein Text geht an den Anbieter deiner KI-App und unterliegt dessen eigenen Nutzungs- und Datenschutzbedingungen.",
			"Dieses Portal schickt nichts an Dritte, hat keine eigene KI und erfährt nicht, welche App du öffnest oder was du fragst.",
		] as readonly string[],
	};
}

export type AskAiCopy = ReturnType<typeof buildAskAiDe>;
