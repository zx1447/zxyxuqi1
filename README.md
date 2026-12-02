# AcoreHost

Code lives on the independent `acorehost` branch; the workflow in main checks every six hours and has a 15-minute timeout. It does not self-dispatch. Credentials are read only from Actions Secret `ACORE_API_KEY`.

## Safety and known limitation

- Read each server's plan expiry. Renew only if the expiry is known and no more than 48 hours away. If unknown, **do not renew** and report failure. Some hosts additionally impose an eight-hour server-side renewal window.
- A successful renewal response is not sufficient: independently re-read expiry and require it to increase.
- Whether or not renewal is possible, inspect each server's status and attempt the documented-by-observation `storage/start` when stopped or explicitly suspended. Do not guess an offline state after a generic network failure. `running` and `starting` satisfy the user's non-stopped condition; `starting` is not reported as running. Avoid duplicate power calls after an uncertain outcome.
- `restore` is not used: it changes suspension and may change the plan or expiry, whose exact effect has not been verified. A 422 requiring storage transfer is reported as failure; do not blindly repeat it or bypass it.
- Current client API does not expose the plan expiry. This blocks verified renewal under the user's 48-hour rule. The `nice` server was suspended at the latest read-only check, and historical `storage/start` returned 422 asking to wait for storage transfer. This needs an authenticated panel renewal/expiration view or provider assistance. Merely enabling the workflow does not fix those server-side issues.

Local tests: `python -m unittest -q test_renew_acorehost.py`.
