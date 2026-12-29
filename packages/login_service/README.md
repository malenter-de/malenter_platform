# login_service

Runs the platform's one login service: [Pocket ID](https://pocket-id.org) with a
Postgres of its own and [Anubis](https://anubis.techaro.lol) as the public door, from
[deploy/login/](../../deploy/login/compose.yml).

Signing in, sessions, passkeys and tokens are Pocket ID's. This package starts the
containers, brings the service to what the instance's `login.toml` declares, creates
the first admin, and makes and restores backups. It never decides who gets in.

- How to run it: [docs/development/login-service.md](../../docs/development/login-service.md)
- What an application may rely on: [spec/login/README.md](../../spec/login/README.md)
- What it is protected against:
  [docs/development/login-service-security.md](../../docs/development/login-service-security.md)
