# Phase: login

Owner: developer. Agents: read only.

Status: active
Kind: feature
Name: The Ember Crown
Plain: sign in with a name and password; admins change things, viewers look

Goal: the hub asks for a login before it shows or changes anything, with two roles and room for MFA and SSO later. Spec
`docs/architecture/auth-spec.md`, decision `docs/decisions/local-login.md`.

Battles:
- A `af-m9-login`: users, passwords and sessions in the store plus the user command (af-1033), the guard (af-1034), the login and users API (af-1035), the login page (af-1036), the Users page and viewer limits (af-1037). Status: active.

Open questions: none.
