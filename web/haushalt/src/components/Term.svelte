<script lang="ts">
// Inline glossary term trigger with native HTML popover (hh-web-terms Req 1 & 8).
// Renders a dotted-underlined button opening a native popover="auto" panel with
// one-sentence explanation and a link ("im Glossar" / "in the glossary") to the
// term's anchor on /glossar/ (/en/glossary/). Works without JavaScript, closes
// on Escape and light-dismiss outside click. Imports no catalogue or formatter.
import type { TermPopoverData } from "../lib/statement.ts";

interface Props {
	data: TermPopoverData;
}

const { data }: Props = $props();
const hasPunct = $derived(Boolean(data.leadingPunct || data.trailingPunct));
</script>

{#snippet termInline()}
	<span class="term-inline" data-term={data.termId}
		><button
			type="button"
			class="term-trigger"
			popovertarget={data.id}
			data-term-trigger={data.termId}
			lang={data.lang}
			style={`anchor-name: --${data.id}`}
		>
			{data.label}
		</button><a class="term-fallback-link" href={data.href} data-term-fallback={data.termId} lang={data.lang}
			>{data.label}</a
		><span
			id={data.id}
			popover="auto"
			class="term-popover arbo-surface"
			data-term-popover={data.termId}
			style={`position-anchor: --${data.id}`}
			><strong class="term-popover-title">{data.term}</strong>{data.definition}<a
				class="term-popover-link"
				href={data.href}
				aria-label={data.linkAriaLabel}
				data-term-glossary-link
				>{data.linkLabel}</a
			></span
		></span
	>
{/snippet}{#if hasPunct}
	<span class="term-punct-wrap"
		>{#if data.leadingPunct}
			<span class="term-punct">{data.leadingPunct}</span>
		{/if}{@render termInline()}{#if data.trailingPunct}
			<span class="term-punct">{data.trailingPunct}</span>
		{/if}</span
	>
{:else}
	{@render termInline()}
{/if}

<style>
.term-inline {
	display: inline;
}

/* Keep attached brackets and sentence punctuation glued to the atomic <button> trigger so
   a closing bracket or full stop never starts a new line (Brief 3), while keeping .term-inline
   itself strictly single-child (button / fallback link + popover). Inside the trigger itself
   wrapping stays enabled with a safety cap so long multi-word terms never overflow at 320 px. */
.term-punct-wrap {
	white-space: nowrap;
}

.term-punct-wrap .term-trigger,
.term-punct-wrap .term-fallback-link {
	white-space: normal;
	max-width: calc(100% - 1.5em);
}

/* Fallback for browsers without the Popover API (hh-web-polish Req 10):
   render a plain link to the glossary anchor and hide the popover panel so no
   definition prints inline. */
.term-trigger {
	appearance: none;
	display: none;
	padding: 0.3rem 0;
	margin: -0.3rem 0;
	border: 0;
	background: transparent;
	font: inherit;
	letter-spacing: inherit;
	line-height: inherit;
	text-align: inherit;
	text-transform: inherit;
	color: inherit;
	cursor: pointer;
	text-decoration-line: underline;
	text-decoration-style: dotted;
	text-decoration-thickness: 1.5px;
	text-underline-offset: 0.2em;
	text-decoration-color: var(--blue);
	border-radius: 2px;
}

.term-trigger:hover {
	color: var(--blue);
	text-decoration-style: solid;
}

.term-fallback-link {
	display: inline;
	color: inherit;
	text-decoration-line: underline;
	text-decoration-style: dotted;
	text-decoration-thickness: 1.5px;
	text-underline-offset: 0.2em;
	text-decoration-color: var(--blue);
	border-radius: 2px;
}

.term-fallback-link:hover {
	color: var(--blue);
	text-decoration-style: solid;
}

.term-popover {
	display: none;
	margin: auto;
	padding: 0.85rem 1rem;
	width: max-content;
	max-width: min(22rem, calc(100vw - 1.5rem));
	border: 1px solid var(--arbo-border-strong);
	border-radius: var(--radius-box);
	background: var(--surface);
	color: var(--muted);
	box-shadow: var(--arbo-shadow-soft);
	font-family: var(--body);
	font-size: 0.88rem;
	font-weight: 420;
	line-height: 1.5;
	letter-spacing: normal;
	text-transform: none;
	text-align: left;
	white-space: normal;
	overflow-wrap: anywhere;
}

@supports selector(:popover-open) {
	.term-trigger {
		display: inline;
	}

	.term-fallback-link {
		display: none;
	}

	.term-popover:popover-open {
		display: grid;
		gap: 0.35rem;
	}
}

.term-popover::backdrop {
	background: transparent;
}

@supports (position-area: block-end) {
	.term-popover:popover-open {
		inset: auto;
		position-area: block-end span-inline-end;
		position-try-fallbacks:
			flip-block,
			flip-inline,
			flip-block flip-inline;
		margin: 0.35rem 0 0;
	}
}

.term-popover-title {
	display: block;
	font-size: 0.92rem;
	font-weight: 650;
	color: var(--ink);
}

.term-popover-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	width: fit-content;
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.term-popover-link:hover {
	color: var(--blue-hover);
}

@media print {
	.term-trigger {
		text-decoration: none;
	}

	.term-popover {
		/* biome-ignore lint/complexity/noImportantStyles: popovers never print on paper */
		display: none !important;
	}
}
</style>
