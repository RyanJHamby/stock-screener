# Security policy

## Reporting a vulnerability

Please report it privately, not in a public issue:
[report a vulnerability](https://github.com/RyanJHamby/stock-screener/security/advisories/new).

Include what you did, what happened, and what an attacker could gain. A small
reproduction helps. This is a one-person project, so replies are best effort.

## Supported versions

Only the latest `main` gets fixes. There are no maintained release branches.

## Good to know

- The dashboard has no login. It listens on `127.0.0.1` only, so don't expose it through a
  proxy or a public tunnel.
- Keep credentials in `.env` (ignored by Git) or in GitHub Actions secrets.
- Wrong scores or signals are bugs, not vulnerabilities. Please open a normal issue for those.
