# Sources: from a new document to its archived original

> **Status:** Normative · **Scope:** whoever handles a `source-update` issue,
> person or agent

A source that publishes documents on web pages is a TOML file under
`instances/<instance>/sources/`, read by `malenter.discover` (its docstring
says what the file declares). Its state, the `.state.json` beside it, is the
list of documents whose originals are archived. Every Monday
`.github/workflows/sources.yml` compares the source with that state and keeps
one open issue per source, labelled `source-update`, that lists what is new,
changed or no longer served. `just sources` runs the same comparison locally
and writes nothing.

## Handling an issue

1. **Read the report.** Every document in it should be one the source is
   about. One that is not means the TOML's `keywords` are too wide; narrow
   them, commit, and the next run drops it.
2. **Record the new state:**

   ```bash
   uv run python -m malenter.discover instances/<instance>/sources/<id>.toml \
     --state instances/<instance>/sources/<id>.state.json --update
   ```

3. **Archive the originals** in the dataset catalogue,
   `~/code/infra/datasets`, under that repository's `AGENTS.md` (its commit
   default is propose). The entry is named in the TOML's header comment;
   Malente's budget documents are `MALENTE_DE/HAUSHALT`. Copy the new state
   beside the manifest as `<entry>_<date>.json` and add a version whose
   `record` is that file and whose `files` name only the new and changed
   documents; the entry's loader fetches what a version names. Then
   `just fetch <id>`, `just record <id>`, `just index`, `just test` there.
4. **Commit the state here** with `Closes #<issue>` in the message.

A changed document is a new version of the original, never a replacement:
the old one stays in the earlier version, because numbers already published
came from it. A document that is no longer served stays archived as well;
the published row that names it then says the publisher has withdrawn it
(ARCHITECTURE.md, "What stays out of that database").

**Why the state is committed by hand:** the state says what is archived. A
workflow that wrote it would close the gap the issue reports before anyone
archived a file.
