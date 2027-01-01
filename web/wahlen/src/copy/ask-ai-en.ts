// British English copy for /en/ask-ai/ ("Ask with ChatGPT, Gemini or Claude").
// Must satisfy the exact shape of ask-ai-de.ts.

import type { InstanceWords } from "../lib/words.ts";
import type { AskAiCopy } from "./ask-ai-de.ts";

export function buildAskAiEn(words: InstanceWords["en"]): AskAiCopy {
	return {
		navLabel: "Ask AI",
		heading: "Ask with ChatGPT, Gemini or Claude",
		lead: "Ask questions about election results in {municipality} in your own words – using the free version of your everyday AI app, with no extra sign-up or installation.",
		dataLinkIntro: "All open files and the frozen read API are listed on",
		dataLinkLabel: "Data and sources",
		step1Heading: "1. Copy the text",
		step1Intro:
			"This short text gives your AI app the addresses of the compact text files and asks it to open only the matching ones and answer strictly from them.",
		copyPromptButton: "Copy text",
		copyQuestionButton: "Copy with question",
		copyQuestionAriaSuffix: "– {question}",
		copiedMessage: "Copied.",
		copyFailedMessage: "Copy failed.",
		noscriptHint:
			"Without JavaScript, select the text in the box directly and copy it (Ctrl+C or Cmd+C), then type your question right after it.",
		promptLabel: "Prepared text for your AI app",
		prompt:
			'I would like to ask a question about elections in {municipality}. Please open only the one or two files that fit:\n{fileList}\n\nIf an address fails, tell me which address failed – do not answer from memory.\n\nAnswer briefly from these files only, with year, kind of election and counting basis for each figure and the page address at the end; no forecasts; if missing, say "not in the data".\n\nMy question:',
		questionPromptSingle:
			'I would like to ask a question about elections in {municipality}. Please open this file:\n{fileList}\n\nIf the address does not open, please tell me which address failed – do not answer from memory.\n\nAnswer only from this file in plain, short language, with year, kind of election and counting basis for every figure and the page address at the end; no forecasts. If missing, say "that is not in the data".\n\nMy question:',
		questionPromptMulti:
			'I would like to ask a question about elections in {municipality}. Please open these files:\n{fileList}\n\nIf the address does not open, please tell me which address failed – do not answer from memory.\n\nAnswer only from these files in plain, short language, with year, kind of election and counting basis for every figure and the page address at the end; no forecasts. If missing, say "that is not in the data".\n\nMy question:',
		step2Heading: "2. Open your AI app and paste",
		step2Intro: "Open your AI app, paste the copied text into the message box, and type your question right behind it.",
		step2LeavesPortal: "All three links leave this portal for external providers (no recommendation):",
		step2AppLink: "{name} ({host})",
		step2OtherApps: "Other AI apps work just the same – as long as the app can open web addresses.",
		step3Heading: "3. Ask a question – or try one of these three examples",
		step3Intro:
			"Simply type your own question after the pasted text. Or pick an example below: each button copies a short prompt with only the matching files together with the question.",
		exampleLatestKind:
			"How did {municipality} vote in the latest {kind} – which options came first and how high was turnout?",
		exampleLatestGeneric:
			"How did {municipality} vote in the latest election – which options came first and how high was turnout?",
		examplePlace:
			"How did {place} vote in the latest election – and how does the result differ from {municipality} as a whole on the same counting basis?",
		exampleCouncil: `Who sits on the ${words.council.singular} of {municipality}, how are the seats distributed, and does any party or voter group hold a majority on its own?`,
		exampleTurnout:
			"How has turnout in {municipality} developed over the years, and how high was the share with a polling card?",
		exampleTerms:
			"What do counting basis, postal voting and valid votes mean for the election results of {municipality}?",
		honestHeading: "Please note – what an AI app can and cannot do",
		honestItems: [
			"An AI app can make mistakes, mix up figures or invent details. Always check important results against the linked page on this portal – the official notices of the returning officers are binding.",
			"Do not enter personal data (no name, address or private details): whatever you type goes to your chosen AI app's provider under its own terms and privacy policy.",
			"This portal sends nothing to any third party, has no AI of its own, and does not know which app you open or what you ask.",
		],
	};
}
