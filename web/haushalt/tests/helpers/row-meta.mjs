// Shared test helper attaching statutory SH model-form metadata (block, total,
// plain_de, plain_en, slug_de, slug_en) to synthetic kinds, table lines,
// corrections, and temporary API fixture directories.
// Generated directly from packages/budget_pdf/src/budget_pdf/state_forms.py.

import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";

export const PARTIAL_RESULT_META = {
	1: {
		block: "ordinary_income",
		total: false,
		plain_de: "Steuern",
		plain_en: "Taxes",
		slug_de: "steuern",
		slug_en: "taxes",
	},
	2: {
		block: "ordinary_income",
		total: false,
		plain_de: "Zuweisungen und Zuschüsse",
		plain_en: "Grants and allocations",
		slug_de: "zuwendungen",
		slug_en: "transfers",
	},
	3: {
		block: "ordinary_income",
		total: false,
		plain_de: "Sonstige Übertragungen",
		plain_en: "Other transfers",
		slug_de: "sonstige-uebertragungen",
		slug_en: "other-transfers",
	},
	4: {
		block: "ordinary_income",
		total: false,
		plain_de: "Gebühren und Beiträge",
		plain_en: "Fees and contributions",
		slug_de: "gebuehren-und-beitraege",
		slug_en: "fees-and-contributions",
	},
	5: {
		block: "ordinary_income",
		total: false,
		plain_de: "Mieten und Verkäufe",
		plain_en: "Rents and sales",
		slug_de: "mieten-und-verkaeufe",
		slug_en: "rents-and-sales",
	},
	6: {
		block: "ordinary_income",
		total: false,
		plain_de: "Erstattungen",
		plain_en: "Reimbursements",
		slug_de: "erstattungen",
		slug_en: "reimbursements",
	},
	7: {
		block: "ordinary_income",
		total: false,
		plain_de: "Sonstiges",
		plain_en: "Other income",
		slug_de: "sonstiges",
		slug_en: "other-income",
	},
	8: {
		block: "ordinary_income",
		total: false,
		plain_de: "Selbst erstellte Anlagen",
		plain_en: "Self-constructed assets",
		slug_de: "selbst-erstellte-anlagen",
		slug_en: "self-constructed-assets",
	},
	9: {
		block: "ordinary_income",
		total: false,
		plain_de: "Bestandsveränderungen",
		plain_en: "Inventory changes",
		slug_de: "bestandsveraenderungen",
		slug_en: "inventory-changes",
	},
	10: {
		block: "ordinary_income",
		total: true,
		plain_de: "Laufende Einnahmen",
		plain_en: "Operating income",
		slug_de: "laufende-einnahmen",
		slug_en: "operating-income",
	},
	11: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Personal",
		plain_en: "Staff",
		slug_de: "personal",
		slug_en: "staff",
	},
	12: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Versorgung",
		plain_en: "Pensions",
		slug_de: "versorgung",
		slug_en: "pensions",
	},
	13: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Sach- und Dienstleistungen",
		plain_en: "Goods and services",
		slug_de: "sach-und-dienstleistungen",
		slug_en: "goods-and-services",
	},
	14: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Abschreibungen",
		plain_en: "Depreciation",
		slug_de: "abschreibungen",
		slug_en: "depreciation",
	},
	15: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Zuschüsse und Umlagen",
		plain_en: "Grants and levies",
		slug_de: "zuschuesse-und-umlagen",
		slug_en: "grants-and-levies",
	},
	16: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Sonstiges",
		plain_en: "Other expenses",
		slug_de: "sonstiges",
		slug_en: "other-expenses",
	},
	17: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Davon Verfügungsmittel",
		plain_en: "Of which discretionary funds",
		slug_de: "verfuegungsmittel",
		slug_en: "discretionary-funds",
	},
	18: {
		block: "ordinary_expenses",
		total: true,
		plain_de: "Laufende Ausgaben",
		plain_en: "Operating expenses",
		slug_de: "laufende-ausgaben",
		slug_en: "operating-expenses",
	},
	19: {
		block: "ordinary_result",
		total: true,
		plain_de: "Ordentliches Ergebnis",
		plain_en: "Operating balance",
		slug_de: "ordentliches-ergebnis",
		slug_en: "operating-balance",
	},
	20: {
		block: "financial",
		total: false,
		plain_de: "Zinserträge",
		plain_en: "Interest received",
		slug_de: "zinsertraege",
		slug_en: "interest-received",
	},
	21: {
		block: "financial",
		total: false,
		plain_de: "Zinsen",
		plain_en: "Interest paid",
		slug_de: "zinsen",
		slug_en: "interest-paid",
	},
	22: {
		block: "financial",
		total: true,
		plain_de: "Finanzergebnis",
		plain_en: "Financial result",
		slug_de: "finanzergebnis",
		slug_en: "financial-result",
	},
	23: {
		block: "result_before_internal",
		total: true,
		plain_de: "Ergebnis vor internen Verrechnungen",
		plain_en: "Result before internal charges",
		slug_de: "ergebnis-vor-internen-verrechnungen",
		slug_en: "result-before-internal-charges",
	},
	24: {
		block: "internal",
		total: false,
		plain_de: "Verrechnungen innerhalb der Verwaltung (erhalten)",
		plain_en: "Internal charges between units (received)",
		slug_de: "interne-verrechnungen-erhalten",
		slug_en: "internal-charges-received",
	},
	25: {
		block: "internal",
		total: false,
		plain_de: "Verrechnungen innerhalb der Verwaltung (gezahlt)",
		plain_en: "Internal charges between units (charged)",
		slug_de: "interne-verrechnungen-gezahlt",
		slug_en: "internal-charges-charged",
	},
	26: {
		block: "result",
		total: true,
		plain_de: "Ergebnis",
		plain_en: "Result",
		slug_de: "ergebnis",
		slug_en: "result",
	},
};

export const OVERALL_RESULT_META = {
	1: {
		block: "ordinary_income",
		total: false,
		plain_de: "Steuern",
		plain_en: "Taxes",
		slug_de: "steuern",
		slug_en: "taxes",
	},
	2: {
		block: "ordinary_income",
		total: false,
		plain_de: "Zuweisungen und Zuschüsse",
		plain_en: "Grants and allocations",
		slug_de: "zuwendungen",
		slug_en: "transfers",
	},
	3: {
		block: "ordinary_income",
		total: false,
		plain_de: "Sonstige Übertragungen",
		plain_en: "Other transfers",
		slug_de: "sonstige-uebertragungen",
		slug_en: "other-transfers",
	},
	4: {
		block: "ordinary_income",
		total: false,
		plain_de: "Gebühren und Beiträge",
		plain_en: "Fees and contributions",
		slug_de: "gebuehren-und-beitraege",
		slug_en: "fees-and-contributions",
	},
	5: {
		block: "ordinary_income",
		total: false,
		plain_de: "Mieten und Verkäufe",
		plain_en: "Rents and sales",
		slug_de: "mieten-und-verkaeufe",
		slug_en: "rents-and-sales",
	},
	6: {
		block: "ordinary_income",
		total: false,
		plain_de: "Erstattungen",
		plain_en: "Reimbursements",
		slug_de: "erstattungen",
		slug_en: "reimbursements",
	},
	7: {
		block: "ordinary_income",
		total: false,
		plain_de: "Sonstiges",
		plain_en: "Other income",
		slug_de: "sonstiges",
		slug_en: "other-income",
	},
	8: {
		block: "ordinary_income",
		total: false,
		plain_de: "Selbst erstellte Anlagen",
		plain_en: "Self-constructed assets",
		slug_de: "selbst-erstellte-anlagen",
		slug_en: "self-constructed-assets",
	},
	9: {
		block: "ordinary_income",
		total: false,
		plain_de: "Bestandsveränderungen",
		plain_en: "Inventory changes",
		slug_de: "bestandsveraenderungen",
		slug_en: "inventory-changes",
	},
	10: {
		block: "ordinary_income",
		total: true,
		plain_de: "Laufende Einnahmen",
		plain_en: "Operating income",
		slug_de: "laufende-einnahmen",
		slug_en: "operating-income",
	},
	11: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Personal",
		plain_en: "Staff",
		slug_de: "personal",
		slug_en: "staff",
	},
	12: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Versorgung",
		plain_en: "Pensions",
		slug_de: "versorgung",
		slug_en: "pensions",
	},
	13: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Sach- und Dienstleistungen",
		plain_en: "Goods and services",
		slug_de: "sach-und-dienstleistungen",
		slug_en: "goods-and-services",
	},
	14: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Abschreibungen",
		plain_en: "Depreciation",
		slug_de: "abschreibungen",
		slug_en: "depreciation",
	},
	15: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Zuschüsse und Umlagen",
		plain_en: "Grants and levies",
		slug_de: "zuschuesse-und-umlagen",
		slug_en: "grants-and-levies",
	},
	16: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Sonstiges",
		plain_en: "Other expenses",
		slug_de: "sonstiges",
		slug_en: "other-expenses",
	},
	17: {
		block: "ordinary_expenses",
		total: true,
		plain_de: "Laufende Ausgaben",
		plain_en: "Operating expenses",
		slug_de: "laufende-ausgaben",
		slug_en: "operating-expenses",
	},
	18: {
		block: "ordinary_result",
		total: true,
		plain_de: "Ordentliches Ergebnis",
		plain_en: "Operating balance",
		slug_de: "ordentliches-ergebnis",
		slug_en: "operating-balance",
	},
	19: {
		block: "financial",
		total: false,
		plain_de: "Zinserträge",
		plain_en: "Interest received",
		slug_de: "zinsertraege",
		slug_en: "interest-received",
	},
	20: {
		block: "financial",
		total: false,
		plain_de: "Zinsen",
		plain_en: "Interest paid",
		slug_de: "zinsen",
		slug_en: "interest-paid",
	},
	21: {
		block: "financial",
		total: true,
		plain_de: "Finanzergebnis",
		plain_en: "Financial result",
		slug_de: "finanzergebnis",
		slug_en: "financial-result",
	},
	22: {
		block: "result",
		total: true,
		plain_de: "Ergebnis",
		plain_en: "Result",
		slug_de: "ergebnis",
		slug_en: "result",
	},
};

export const FINANCIAL_META = {
	1: {
		block: "operating_in",
		total: false,
		plain_de: "Steuern",
		plain_en: "Taxes",
		slug_de: "steuern",
		slug_en: "taxes",
	},
	2: {
		block: "operating_in",
		total: false,
		plain_de: "Zuweisungen und Zuschüsse",
		plain_en: "Grants and allocations",
		slug_de: "zuwendungen",
		slug_en: "transfers",
	},
	3: {
		block: "operating_in",
		total: false,
		plain_de: "Sonstige Transfereinzahlungen",
		plain_en: "Other transfer inflows",
		slug_de: "sonstige-transfereinzahlungen",
		slug_en: "other-transfer-inflows",
	},
	4: {
		block: "operating_in",
		total: false,
		plain_de: "Gebühren und Beiträge",
		plain_en: "Fees and contributions",
		slug_de: "gebuehren-und-beitraege",
		slug_en: "fees-and-contributions",
	},
	5: {
		block: "operating_in",
		total: false,
		plain_de: "Mieten und Verkäufe",
		plain_en: "Rents and sales",
		slug_de: "mieten-und-verkaeufe",
		slug_en: "rents-and-sales",
	},
	6: {
		block: "operating_in",
		total: false,
		plain_de: "Erstattungen",
		plain_en: "Reimbursements",
		slug_de: "erstattungen",
		slug_en: "reimbursements",
	},
	7: {
		block: "operating_in",
		total: false,
		plain_de: "Sonstige Einzahlungen",
		plain_en: "Other operating inflows",
		slug_de: "sonstige-einzahlungen",
		slug_en: "other-operating-inflows",
	},
	8: {
		block: "operating_in",
		total: false,
		plain_de: "Zinserträge (Einzahlungen)",
		plain_en: "Interest received (cash)",
		slug_de: "zinseinzahlungen",
		slug_en: "interest-inflows",
	},
	9: {
		block: "operating_in",
		total: true,
		plain_de: "Einzahlungen laufender Betrieb",
		plain_en: "Operating inflows",
		slug_de: "einzahlungen-laufender-betrieb",
		slug_en: "operating-inflows",
	},
	10: {
		block: "operating_out",
		total: false,
		plain_de: "Personal",
		plain_en: "Staff",
		slug_de: "personal",
		slug_en: "staff",
	},
	11: {
		block: "operating_out",
		total: false,
		plain_de: "Versorgung",
		plain_en: "Pensions",
		slug_de: "versorgung",
		slug_en: "pensions",
	},
	12: {
		block: "operating_out",
		total: false,
		plain_de: "Sach- und Dienstleistungen",
		plain_en: "Goods and services",
		slug_de: "sach-und-dienstleistungen",
		slug_en: "goods-and-services",
	},
	13: {
		block: "operating_out",
		total: false,
		plain_de: "Zinsen (Auszahlungen)",
		plain_en: "Interest paid (cash)",
		slug_de: "zinsauszahlungen",
		slug_en: "interest-outflows",
	},
	14: {
		block: "operating_out",
		total: false,
		plain_de: "Zuschüsse und Umlagen",
		plain_en: "Grants and levies",
		slug_de: "zuschuesse-und-umlagen",
		slug_en: "grants-and-levies",
	},
	15: {
		block: "operating_out",
		total: false,
		plain_de: "Sonstige Auszahlungen",
		plain_en: "Other operating outflows",
		slug_de: "sonstige-auszahlungen",
		slug_en: "other-operating-outflows",
	},
	16: {
		block: "operating_out",
		total: true,
		plain_de: "Auszahlungen laufender Betrieb",
		plain_en: "Operating outflows",
		slug_de: "auszahlungen-laufender-betrieb",
		slug_en: "operating-outflows",
	},
	17: {
		block: "operating",
		total: true,
		plain_de: "Saldo laufender Betrieb",
		plain_en: "Operating cash balance",
		slug_de: "saldo-laufender-betrieb",
		slug_en: "operating-balance",
	},
	18: {
		block: "investing_in",
		total: false,
		plain_de: "Investitionszuschüsse (erhalten)",
		plain_en: "Investment grants received",
		slug_de: "investitionszuschuesse-erhalten",
		slug_en: "investment-grants-received",
	},
	19: {
		block: "investing_in",
		total: false,
		plain_de: "Verkauf von Grundstücken und Gebäuden",
		plain_en: "Sale of land and buildings",
		slug_de: "verkauf-grundstuecke-gebaeude",
		slug_en: "sale-of-land-and-buildings",
	},
	20: {
		block: "investing_in",
		total: false,
		plain_de: "Verkauf von beweglichem Vermögen",
		plain_en: "Sale of movable assets",
		slug_de: "verkauf-bewegliches-vermoegen",
		slug_en: "sale-of-movable-assets",
	},
	21: {
		block: "investing_in",
		total: false,
		plain_de: "Verkauf von Finanzanlagen",
		plain_en: "Sale of financial assets",
		slug_de: "verkauf-finanzanlagen",
		slug_en: "sale-of-financial-assets",
	},
	22: {
		block: "investing_in",
		total: false,
		plain_de: "Abwicklung von Baumaßnahmen",
		plain_en: "Settlement of construction projects",
		slug_de: "abwicklung-baumassnahmen",
		slug_en: "construction-settlement",
	},
	23: {
		block: "investing_in",
		total: false,
		plain_de: "Rückflüsse aus Ausleihungen",
		plain_en: "Loan repayments received",
		slug_de: "rueckfluesse-ausleihungen",
		slug_en: "loan-repayments-received",
	},
	24: {
		block: "investing_in",
		total: false,
		plain_de: "Beiträge für Investitionen",
		plain_en: "Investment contributions",
		slug_de: "investitionsbeitraege",
		slug_en: "investment-contributions",
	},
	25: {
		block: "investing_in",
		total: false,
		plain_de: "Sonstige Investitionseinzahlungen",
		plain_en: "Other investment inflows",
		slug_de: "sonstige-investitionseinzahlungen",
		slug_en: "other-investment-inflows",
	},
	26: {
		block: "investing_in",
		total: true,
		plain_de: "Einzahlungen für Investitionen",
		plain_en: "Investment inflows",
		slug_de: "einzahlungen-investitionen",
		slug_en: "investment-inflows",
	},
	27: {
		block: "investing_out",
		total: false,
		plain_de: "Investitionszuschüsse (gezahlt)",
		plain_en: "Investment grants paid",
		slug_de: "investitionszuschuesse-gezahlt",
		slug_en: "investment-grants-paid",
	},
	28: {
		block: "investing_out",
		total: false,
		plain_de: "Kauf von Grundstücken und Gebäuden",
		plain_en: "Purchase of land and buildings",
		slug_de: "kauf-grundstuecke-gebaeude",
		slug_en: "purchase-of-land-and-buildings",
	},
	29: {
		block: "investing_out",
		total: false,
		plain_de: "Kauf von beweglichem Vermögen",
		plain_en: "Purchase of movable assets",
		slug_de: "kauf-bewegliches-vermoegen",
		slug_en: "purchase-of-movable-assets",
	},
	30: {
		block: "investing_out",
		total: false,
		plain_de: "Kauf von Finanzanlagen",
		plain_en: "Purchase of financial assets",
		slug_de: "kauf-finanzanlagen",
		slug_en: "purchase-of-financial-assets",
	},
	31: {
		block: "investing_out",
		total: false,
		plain_de: "Baumaßnahmen",
		plain_en: "Construction works",
		slug_de: "baumassnahmen",
		slug_en: "construction-works",
	},
	32: {
		block: "investing_out",
		total: false,
		plain_de: "Gewährung von Ausleihungen",
		plain_en: "Loans granted for investments",
		slug_de: "gewaehrung-ausleihungen",
		slug_en: "investment-loans-granted",
	},
	33: {
		block: "investing_out",
		total: false,
		plain_de: "Sonstige Investitionsauszahlungen",
		plain_en: "Other investment outflows",
		slug_de: "sonstige-investitionsauszahlungen",
		slug_en: "other-investment-outflows",
	},
	34: {
		block: "investing_out",
		total: true,
		plain_de: "Auszahlungen für Investitionen",
		plain_en: "Investment outflows",
		slug_de: "auszahlungen-investitionen",
		slug_en: "investment-outflows",
	},
	35: {
		block: "investing",
		total: true,
		plain_de: "Saldo Investitionen",
		plain_en: "Investing cash balance",
		slug_de: "saldo-investitionen",
		slug_en: "investing-balance",
	},
	36: {
		block: "balance",
		total: true,
		plain_de: "Finanzmittelüberschuss/-fehlbetrag",
		plain_en: "Cash surplus or shortfall",
		slug_de: "finanzmittelsaldo-vor-finanzierung",
		slug_en: "cash-surplus-or-shortfall",
	},
	37: {
		block: "financing",
		total: false,
		plain_de: "Kreditaufnahmen für Investitionen",
		plain_en: "Borrowing for investments",
		slug_de: "kreditaufnahmen",
		slug_en: "borrowing",
	},
	38: {
		block: "financing",
		total: false,
		plain_de: "Rückflüsse aus Geldanlagen",
		plain_en: "Returns from cash loans",
		slug_de: "rueckfluesse-geldanlagen",
		slug_en: "cash-loan-returns",
	},
	39: {
		block: "financing",
		total: false,
		plain_de: "Aufnahme von Kassenkrediten",
		plain_en: "Short-term cash credits taken",
		slug_de: "kassenkredite-aufnahme",
		slug_en: "cash-credits-taken",
	},
	40: {
		block: "financing",
		total: false,
		plain_de: "Tilgung von Investitionskrediten",
		plain_en: "Repayment of investment loans",
		slug_de: "tilgung",
		slug_en: "repayment",
	},
	41: {
		block: "financing",
		total: false,
		plain_de: "Anlage liquider Mittel (Darlehen)",
		plain_en: "Cash loans granted",
		slug_de: "geldanlagen-darlehen",
		slug_en: "cash-loans-granted",
	},
	42: {
		block: "financing",
		total: false,
		plain_de: "Tilgung von Kassenkrediten",
		plain_en: "Repayment of cash credits",
		slug_de: "kassenkredite-tilgung",
		slug_en: "cash-credits-repaid",
	},
	43: {
		block: "financing",
		total: true,
		plain_de: "Saldo Finanzierung",
		plain_en: "Financing balance",
		slug_de: "saldo-finanzierung",
		slug_en: "financing-balance",
	},
	44: {
		block: "cash",
		total: true,
		plain_de: "Veränderung der Zahlungsmittel",
		plain_en: "Change in cash",
		slug_de: "veraenderung-zahlungsmittel",
		slug_en: "change-in-cash",
	},
	45: {
		block: "cash",
		total: false,
		plain_de: "Anfangsbestand Zahlungsmittel",
		plain_en: "Opening cash balance",
		slug_de: "anfangsbestand-zahlungsmittel",
		slug_en: "opening-cash",
	},
	46: {
		block: "cash",
		total: false,
		plain_de: "Sonstige haushaltsunwirksame Auszahlungen",
		plain_en: "Other non-budgetary outflows",
		slug_de: "sonstige-haushaltsunwirksame-auszahlungen",
		slug_en: "other-non-budgetary-outflows",
	},
	47: {
		block: "cash",
		total: false,
		plain_de: "Sonstige haushaltsunwirksame Einzahlungen",
		plain_en: "Other non-budgetary inflows",
		slug_de: "sonstige-haushaltsunwirksame-einzahlungen",
		slug_en: "other-non-budgetary-inflows",
	},
	48: {
		block: "cash",
		total: true,
		plain_de: "Endbestand Zahlungsmittel",
		plain_en: "Closing cash balance",
		slug_de: "endbestand-zahlungsmittel",
		slug_en: "closing-cash",
	},
};

function inferMeta(row, { statement = "result", overall = false, feeds = null, total = null, label = "" } = {}) {
	if (statement === "financial") {
		if (row === 33 && total === true) return FINANCIAL_META[35];
		if (row === 26 && total === false) return FINANCIAL_META[28];
		if (FINANCIAL_META[row]) return FINANCIAL_META[row];
		if (feeds === 9)
			return {
				block: "operating_in",
				total: false,
				plain_de: label || `Zeile ${row}`,
				plain_en: label || `Row ${row}`,
				slug_de: `zeile-${row}`,
				slug_en: `row-${row}`,
			};
		if (feeds === 16)
			return {
				block: "operating_out",
				total: false,
				plain_de: label || `Zeile ${row}`,
				plain_en: label || `Row ${row}`,
				slug_de: `zeile-${row}`,
				slug_en: `row-${row}`,
			};
		if (feeds === 26)
			return {
				block: "investing_in",
				total: false,
				plain_de: label || `Zeile ${row}`,
				plain_en: label || `Row ${row}`,
				slug_de: `zeile-${row}`,
				slug_en: `row-${row}`,
			};
		if (feeds === 34)
			return {
				block: "investing_out",
				total: false,
				plain_de: label || `Zeile ${row}`,
				plain_en: label || `Row ${row}`,
				slug_de: `zeile-${row}`,
				slug_en: `row-${row}`,
			};
		if (feeds === 43)
			return {
				block: "financing",
				total: false,
				plain_de: label || `Zeile ${row}`,
				plain_en: label || `Row ${row}`,
				slug_de: `zeile-${row}`,
				slug_en: `row-${row}`,
			};
		return {
			block: "investing_out",
			total: Boolean(total),
			plain_de: label || `Zeile ${row}`,
			plain_en: label || `Row ${row}`,
			slug_de: `zeile-${row}`,
			slug_en: `row-${row}`,
		};
	}
	const table = overall ? OVERALL_RESULT_META : PARTIAL_RESULT_META;
	if (table[row]) return table[row];
	let block = "ordinary_expenses";
	if (feeds === 10) block = "ordinary_income";
	else if (feeds === 17 || feeds === 18) block = "ordinary_expenses";
	else if (feeds === 21 || feeds === 22) block = "financial";
	else if (feeds === 26) block = "internal";
	return {
		block,
		total: Boolean(total),
		plain_de: null,
		plain_en: null,
		slug_de: null,
		slug_en: null,
	};
}

export function enrichKind(kind, opts = {}) {
	if (
		kind.block &&
		kind.total !== undefined &&
		"plain_de" in kind &&
		"plain_en" in kind &&
		"slug_de" in kind &&
		"slug_en" in kind
	) {
		return kind;
	}
	const meta = inferMeta(kind.row, { ...opts, feeds: kind.feeds, total: false, label: kind.label });
	return {
		...kind,
		block: kind.block ?? meta.block,
		total: kind.total ?? false,
		plain_de: "plain_de" in kind ? kind.plain_de : meta.plain_de,
		plain_en: "plain_en" in kind ? kind.plain_en : meta.plain_en,
		slug_de: "slug_de" in kind ? kind.slug_de : meta.slug_de,
		slug_en: "slug_en" in kind ? kind.slug_en : meta.slug_en,
	};
}

export function enrichLine(line, statement = "result", overall = false) {
	if (line.block && line.plain_de && line.plain_en && line.slug_de && line.slug_en) {
		return line;
	}
	const meta = inferMeta(line.row, { statement, overall, total: line.total, label: line.label });
	return {
		...line,
		block: line.block ?? meta.block,
		plain_de: line.plain_de ?? meta.plain_de,
		plain_en: line.plain_en ?? meta.plain_en,
		slug_de: line.slug_de ?? meta.slug_de,
		slug_en: line.slug_en ?? meta.slug_en,
	};
}

export function enrichCorrection(corr, overall = false) {
	if (corr.kind !== "amend" || corr.row === null || corr.row === undefined) {
		return corr;
	}
	if (corr.block && typeof corr.total === "boolean") {
		return corr;
	}
	const isOverall = overall || corr.unit?.is_whole_budget === true;
	const meta = inferMeta(corr.row, {
		statement: corr.statement ?? "result",
		overall: isOverall,
		label: corr.label ?? "",
	});
	return {
		...corr,
		block: corr.block ?? meta.block,
		total: corr.total ?? meta.total,
	};
}

export function enrichDocument(doc) {
	if (!doc || !Array.isArray(doc.corrections)) return doc;
	const overall = doc.kind === "annual_accounts";
	return {
		...doc,
		corrections: doc.corrections.map((c) => enrichCorrection(c, overall)),
	};
}

export function enrichNode(node) {
	const out = { ...node };
	if (Array.isArray(node.kinds)) {
		out.kinds = node.kinds.map((k) => enrichKind(k, { statement: "result" }));
	}
	if (Array.isArray(node.financial_kinds)) {
		out.financial_kinds = node.financial_kinds.map((k) => enrichKind(k, { statement: "financial" }));
	}
	return out;
}

export function enrichLensTree(tree) {
	return {
		...tree,
		document: tree.document ? enrichDocument(tree.document) : tree.document,
		nodes: Array.isArray(tree.nodes) ? tree.nodes.map(enrichNode) : tree.nodes,
	};
}

export function enrichUnitDetail(detail) {
	const isOverall = detail.unit?.is_whole_budget === true;
	return {
		...detail,
		document: detail.document ? enrichDocument(detail.document) : detail.document,
		tables: Array.isArray(detail.tables)
			? detail.tables.map((t) => ({
					...t,
					lines: Array.isArray(t.lines) ? t.lines.map((l) => enrichLine(l, t.statement, isOverall)) : t.lines,
				}))
			: detail.tables,
	};
}

export function enrichAccountsPayload(accounts) {
	return {
		...accounts,
		document: accounts.document ? enrichDocument(accounts.document) : accounts.document,
		result: Array.isArray(accounts.result)
			? accounts.result.map((k) => enrichKind(k, { statement: "result", overall: true }))
			: accounts.result,
		financial: Array.isArray(accounts.financial)
			? accounts.financial.map((k) => enrichKind(k, { statement: "financial", overall: true }))
			: accounts.financial,
	};
}

export function enrichPayload(data) {
	if (!data || typeof data !== "object") return data;
	if (Array.isArray(data.nodes)) return enrichLensTree(data);
	if (Array.isArray(data.tables) && data.unit) return enrichUnitDetail(data);
	if (Array.isArray(data.result) && Array.isArray(data.columns)) return enrichAccountsPayload(data);
	if (Array.isArray(data.documents)) {
		return { ...data, documents: data.documents.map(enrichDocument) };
	}
	if (data.document && Array.isArray(data.document.corrections)) {
		return { ...data, document: enrichDocument(data.document) };
	}
	if (Array.isArray(data.plans)) {
		return {
			...data,
			plans: data.plans.map((p) => (p.document ? { ...p, document: enrichDocument(p.document) } : p)),
		};
	}
	return data;
}

/** Recursively enrich every JSON file under a synthetic test API directory. */
export async function enrichApiDir(apiDir) {
	async function walk(dir) {
		const entries = await readdir(dir, { withFileTypes: true });
		for (const entry of entries) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) {
				await walk(full);
			} else if (entry.isFile() && entry.name.endsWith(".json")) {
				const raw = await readFile(full, "utf8");
				const parsed = JSON.parse(raw);
				const enriched = enrichPayload(parsed);
				const next = `${JSON.stringify(enriched, null, "\t")}\n`;
				if (next !== raw) {
					await writeFile(full, next, "utf8");
				}
			}
		}
	}
	await walk(apiDir);
}
