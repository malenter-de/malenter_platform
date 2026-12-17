# LOGBOOK — malenter_platform

What belongs here is decided by one question: does it need a date?
Then it is an incident and belongs here — a rule does not, and belongs in
[`AGENTS.md`](AGENTS.md) with its one-sentence why.

Every entry opens with its date and says what happened, how it was diagnosed,
and the command that proves the finding, so the next reader can check it
instead of believing it.

## 2026-12-17 — The first deploys of the budget portal

Six runs of `haushalt.yml` failed before the portal was online, each for
another reason, none of them in the portal:

- **A run hung ten minutes** on a host secret that did not resolve: lftp
  retries a name without end. The workflow now checks the host's shape
  and that it resolves before it connects, and bounds lftp's retries.
- **Two runs ended in `530 Login incorrect`:** first the user's secret,
  then the password's, each set from a value that was not the FTP
  account's. The hoster's panel shows the account's login beside the
  user's name; the login is what FTP takes.
- **One run refused to upload** because the target folder was not
  empty: the hoster puts a placeholder `index.htm` into a new
  subdomain. The guard counts a lone `index.htm` as empty.
- **One run was cancelled at its 20-minute limit** after 19 minutes of
  upload: 3,211 files over four connections. The limit is 45 minutes
  and the mirror runs eight wide; inlining each table's CSV into its
  page took the count to 1,670.

Proof: `gh run list --workflow haushalt.yml --limit 20` shows the runs
of that day with their conclusions.

## 2026-12-17 — A package built on a clone without its contract

`workpack run hh-years-api` was started while the contract change it
implements was still uncommitted. A package is built in a clone of the
commits, not of the working tree, so its builder would have looked for
a schema that was not there. Stopped and started again after the
commit, it stood on the old commit a second time: the first start had
left the branch `wp/hh-years-api` in the checkout, and a new run takes
an existing branch up where it ends.

Diagnosed by reading the clone's file and its branch head, not its git
status: `grep -c FiscalYear <clone>/spec/api/haushalt.openapi.yaml` gave
0, and `<clone>/.git/refs/heads/wp/hh-years-api` named the commit before
the contract's. Fixed by stopping the run, deleting the clone and the
branch (`git branch -D wp/hh-years-api`, nothing on it), and starting
once more.

Commit what a package is to read before starting it; after an aborted
start, delete the clone and the branch.

