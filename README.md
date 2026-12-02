# Meowlix FreeGP

A clean branch for the Meowlix account. The workflow in main checks daily at 02:37 UTC; manual dispatch is also available. Credentials are only read from Actions Secret `MEOWLIX_API_KEY`. No cookies, secret values or state are committed. The job is at most 15 minutes with no self-dispatch.

The site's frontend defines `GET /api/client/dezerx/server-create/{uuid}/renewal` and `POST /api/client/dezerx/server-create/{uuid}/renew`. Only call renewal when the actual status says `renewable=true`, then re-read `renewAt` and require it to move forward; HTTP 200 is not sufficient. Independently check each owned server's `/resources`; if stopped/offline, issue the panel's `start` power signal and poll for `running`. Do not guess power status or treat `starting` as running. Process every owned server independently, and report errors if either renewal or power cannot be verified. This does not buy, pay or delete anything.

Read-only investigation: on 2026-12-02, service `2e30ba63` was `running` and unsuspended. The renewal endpoint showed `renewAt=2026-12-12T09:04:32+05:30`, `renewable=false`. This means no renewal was submitted during the initial check. The timing of when the site enables renewal, the actual increase on successful renewal, and starting an offline server have not yet been verified on this account.

The schedule may be delayed or missed by GitHub, so continuous uptime or uninterrupted renewal cannot be guaranteed. Test: `python -m unittest -q test_meowlix.py`.
