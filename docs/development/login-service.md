# Running the login service

> **Status:** built and tested on a workstation since 2026-12-30; no host runs it yet ·
> **Scope:** operators · why it is this way: [the idea](../ideas/accounts.md),
> [the comparison](../research/accounts-2026-12.md)

[Pocket ID](https://pocket-id.org) does the signing in, with a Postgres of its own.
[Anubis](https://anubis.techaro.lol) stands before it as the public door and lets a
browser solve a small task before it signs in or asks for a mail. Both are ready-made; the package
[`login_service`](../../packages/login_service/README.md) starts, configures and backs them up.

- What applications rely on: [spec/login/](../../spec/login/README.md)
- What it is protected against, and what is open: [login-service-security.md](login-service-security.md)

## On a workstation

```bash
just login-service admin <username> <mail address> <first name> <last name>
```

makes the secrets, starts everything and prints a link that signs the admin in once. Use
it to add a passkey. Afterwards:

| Command | Does |
|---|---|
| `just login-service up` | Starts it, in the state `instances/<name>/login.toml` declares |
| `just login-service link <username>` | Signs an admin in once without a passkey, at either door |
| `just login-service status`, `down` | What runs; stop it, the database stays |
| `just login-service backup`, `restore <file>` | See below |
| `just login-service-test` | The security tests against throwaway services, about a minute |

It listens at `http://localhost:8470`; every mail lands at `http://localhost:8472` and is
sent to nobody. Settings are in [`deploy/login/.env.example`](../../deploy/login/.env.example);
a `.env` beside it replaces that file as a whole.

`up`, `admin` and nothing else give Pocket ID an admin key, for a few seconds and with the
public door shut. Running `up` therefore interrupts signing in for about ten seconds. If it
stops with an error, signing in stays shut until `up` has gone through.

## Two doors

| Door | Leads to | For |
|---|---|---|
| `LOGIN_PUBLIC_BIND` | Anubis, then Pocket ID; never the admin's interface nor the first set-up | Everyone |
| `LOGIN_ADMIN_BIND` | Pocket ID directly | Admins. Any address but loopback or the tailnet is refused |

A passkey belongs to the address in `LOGIN_URL`, port included. On a workstation the
admin's door has another port, so an admin enters it with `just login-service link`. On a host
the reverse proxy answers to the same name twice: from the internet it leads to the
public door, from the tailnet to the admin's.

## Letting someone in

Nobody can sign up alone. After an application, or to invite someone:

1. Check that it is a real person, by the
   [rules](../ideas/accounts.md#rules-for-letting-people-in).
2. Under "Verwaltung → Benutzer" add a user with their mail address, marked as verified:
   the link of step 4 reaches nobody else. The display name is a first entry; the
   person may change it. First and last name can stay empty: no application is told them.
3. Tick the groups with their rights. For an organisation, set the custom claim
   `organisation` to its name; only an admin can.
4. On the person's page, make a login code that lives for a week and send it by mail. It
   works once, and the person then adds a passkey.

A further right later is step 3 alone.

Blocking is the switch on the same page: it ends every session at once and tells the
applications. Taking a right away counts within 15 minutes.

## Backups

A backup holds every account. It is written only encrypted, for a key whose private half
is **not** on the host:

```bash
gpg --quick-gen-key login-backup
gpg --output login-backup.pub --export login-backup
```

Name the public file in `LOGIN_BACKUP_KEY`. `just login-service backup` writes to
`LOGIN_BACKUP_DIR` and deletes backups older than 30 days, so that a deleted person does
not live on in them.

**A backup is worthless without the file `encryption_key`** of the secrets folder: it is
kept apart from the backups, in Bitwarden. On a new machine, put it into the secrets folder
first; `restore` refuses to start without it. It replaces the old database only once Pocket
ID runs on the restored one. People sign in with the same passkey afterwards, as long as
`LOGIN_URL` is the same.

**A restore also brings back what was undone since the backup:** blocked and deleted
people, rights taken away. The public door therefore stays shut. Put these right at the
admin's door, then run `just login-service up`.

## On a host

Not done, and each point needs Kyell's word:

- [ ] A host, `LOGIN_URL` with its DNS entry. The name cannot change later without
      everyone making a new passkey.
- [ ] A reverse proxy with TLS and HSTS for both doors; `LOGIN_NO_PROXY=false`. It must
      **replace** `X-Forwarded-For` by the address of whoever connects, never add to what
      the visitor sent: the limits and the robot check count by that header. Nothing but
      the proxy may reach `LOGIN_PUBLIC_BIND`.
- [ ] A mailbox to send from. `smtp_password` in the secrets folder comes from Bitwarden;
      the other secrets are made on the first start.
- [ ] `LOGIN_SECRETS_DIR` outside the checkout, readable for the service's user only.
- [ ] The backup key, a timer for the backup, a copy on another machine, one restore
      there.
- [ ] A look: logo and background instead of Pocket ID's.
- [ ] The open points of [login-service-security.md](login-service-security.md) and the legal
      questions of [the idea](../ideas/accounts.md#questions-for-a-lawyer).

## Updates

The four images are pinned by digest in
[`compose.yml`](../../deploy/login/compose.yml). Security releases are frequent: follow
[Pocket ID's](https://github.com/pocket-id/pocket-id/releases) and
[Anubis's](https://github.com/TecharoHQ/anubis/releases). To update: back up, change tag
and digest, `just login-service-test`, `just login-service up`. The tests exist to catch a release
that behaves differently. Going back needs the backup: a newer version changes the
database.
