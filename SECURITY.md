# Security policy

Quirebook can start Claude Code and, with `qb serve --remote`, give a signed-in device a
terminal on your machine. Security reports are welcome and taken seriously.

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's private reporting instead:
**Security → Report a vulnerability** on this repository. Include what you found, how to
reproduce it and the commit you tested (`git rev-parse --short HEAD`).

You will get an answer as soon as possible; a fix comes first, then a public note.

## Supported versions

Quirebook is at an early stage (0.x): only the latest commit on `master` gets fixes.

## Scope

Most relevant:

- remote access: sign-in, device tokens, host checks, the browser terminal, read-only devices
  doing anything but read;
- anything reaching the local web UI from another site or machine without signing in;
- content from other machines or people (shared cards, team board) that can run code or
  escape its place (paths, HTML);
- secrets or private data leaving the machine other than as described in the README's
  *Privacy* section.

Out of scope: problems that need an attacker already able to run commands as your user, and
Claude Code itself (report those to Anthropic).
