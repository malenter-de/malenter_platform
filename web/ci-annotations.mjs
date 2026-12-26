// A reporter for `node --test` on GitHub: each failed test becomes an annotation of the
// run, which anyone can read; the log itself needs a login. scripts/ci-setup.sh switches
// it on for every portal.

/** Encode a text for a workflow command, where a line break would end it. */
export function escapeAnnotation(text) {
	return text.replaceAll("%", "%25").replaceAll("\r", "%0D").replaceAll("\n", "%0A");
}

export default async function* annotations(source) {
	for await (const { type, data } of source) {
		if (type !== "test:fail") continue;
		const error = data.details?.error;
		// A suite fails because of the tests in it, and those are named already.
		if (error?.failureType === "subtestsFailed") continue;
		const reason = String(error?.cause?.message ?? error?.message ?? "failed").slice(0, 1500);
		yield `\n::error title=node --test::${escapeAnnotation(`${data.name}\n${reason}`)}\n`;
	}
}
