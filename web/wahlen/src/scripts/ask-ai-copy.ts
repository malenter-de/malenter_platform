// Progressive-enhancement copy controller for /ki-fragen/ and /en/ask-ai/.
// Bundled ES module (zero inline script, zero arithmetic). Supports both
// Invoker Commands (`command` + `commandfor`) and standard click events.

const RESET_DELAY_MS = 2500;

function fallbackClipboardWrite(payload: string): boolean {
	const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;
	const scratch = document.createElement("textarea");
	scratch.value = payload;
	scratch.readOnly = true;
	scratch.setAttribute("aria-hidden", "true");
	scratch.style.cssText = "position:fixed;top:0;left:0;opacity:0;pointer-events:none";
	document.body.append(scratch);
	scratch.select();
	let ok = false;
	try {
		ok = document.execCommand("copy");
	} catch {
		ok = false;
	}
	scratch.remove();
	active?.focus({ preventScroll: true });
	return ok;
}

async function writeToClipboard(payload: string): Promise<boolean> {
	try {
		if (navigator.clipboard?.writeText) {
			await navigator.clipboard.writeText(payload);
			return true;
		}
	} catch {
		// Use synchronous textarea copy when Clipboard API is unavailable or denied.
	}
	return fallbackClipboardWrite(payload);
}

function wireAskAiCopyControls(): void {
	const container = document.querySelector<HTMLElement>("[data-ask-ai-root]");
	const mainPrompt = document.getElementById("ask-ai-prompt");
	if (!container || !mainPrompt) return;

	const okText = container.dataset.copiedMsg ?? "";
	const errText = container.dataset.failedMsg ?? "";
	const clearTimers = new WeakMap<Element, number>();
	let prevAnnouncement = "";

	const announce = (btn: Element, success: boolean): void => {
		const row = btn.closest("[data-copy-control]");
		const region = row?.querySelector("[data-copy-status]") ?? null;
		const existing = clearTimers.get(btn);
		if (existing !== undefined) window.clearTimeout(existing);

		btn.removeAttribute("data-copied");
		btn.removeAttribute("data-failed");
		let text = success ? okText : errText;
		if (text && text === prevAnnouncement) text = `${text}\u00A0`;
		prevAnnouncement = text;

		if (region) region.textContent = "";
		btn.setAttribute(success ? "data-copied" : "data-failed", "");
		if (region) window.requestAnimationFrame(() => (region.textContent = text));

		const id = window.setTimeout(() => {
			btn.removeAttribute("data-copied");
			btn.removeAttribute("data-failed");
			if (region) region.textContent = "";
		}, RESET_DELAY_MS);
		clearTimers.set(btn, id);
	};

	const payloadFor = (target: Element, cmd: string): string => {
		if (cmd === "--copy-question") {
			const prebuilt = target instanceof HTMLElement ? target.dataset.copyText : undefined;
			if (prebuilt) return prebuilt;
			const base = mainPrompt.textContent?.trim() ?? "";
			const q = target.textContent?.trim() ?? "";
			return base && q ? `${base}\n${q}` : q;
		}
		const raw = target.textContent?.trim() ?? "";
		return raw ? `${raw} ` : "";
	};

	const invoke = async (btn: Element | null, target: Element | null, cmd: string): Promise<void> => {
		if (!btn || !target) return;
		const payload = payloadFor(target, cmd);
		if (!payload) return;
		announce(btn, await writeToClipboard(payload));
	};

	if ("CommandEvent" in window) {
		document.addEventListener(
			"command",
			(ev) => {
				const cmdEvent = ev as Event & { command?: string; source?: Element | null; target?: Element | null };
				const cmd = cmdEvent.command ?? "";
				if (cmd === "--copy" || cmd === "--copy-question") {
					void invoke(cmdEvent.source ?? null, cmdEvent.target ?? null, cmd);
				}
			},
			true,
		);
		return;
	}

	document.addEventListener("click", (ev) => {
		if (ev.defaultPrevented) return;
		const btn = ev.target instanceof Element ? ev.target.closest('button[command^="--copy"]') : null;
		if (!btn) return;
		const refId = btn.getAttribute("commandfor");
		const target = refId ? document.getElementById(refId) : null;
		void invoke(btn, target, btn.getAttribute("command") ?? "--copy");
	});
}

wireAskAiCopyControls();
