# AcoreHost

The code lives on the isolated `acorehost` branch; the main workflow runs every six hours, with a 15-minute timeout and no self-dispatch. The credential is the GitHub Secret `ACORE_API_KEY`.

At the user's updated request, each check attempts renewal once and lets the site's renewal window decide eligibility. If the panel says the window is not yet open, the script skips renewal. It does not automatically restore suspended services, whose effects on expiry are not verified. The client API currently does not expose a plan expiry: an affirmative `renewed=true` response without before/after expiry is reported as accepted but **not independently verified**, not as a proven renewal. If both dates are available, require the expiry to increase.

Whether or not renewal is possible, inspect each server and attempt start as appropriate. `starting` satisfies the user's non-stopped condition but is not described as `running`. Suspended services may reject `storage/start` with 422 requiring storage transfer; no blind retry or restore is used. Errors remain visible. The previous 48-hour restriction was explicitly replaced by the user's direction to renew whenever the site permits.

Tests: `python -m unittest -q test_renew_acorehost.py`.
