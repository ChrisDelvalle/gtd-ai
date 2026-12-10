# Dependency review

Run `cargo deny check`, both `npm audit` commands, and the full deterministic
suite when updating dependencies. Direct JavaScript versions and the Keycloak
build inputs are pinned; lockfiles pin the full dependency graphs. CI does not
silently update them. Treat dictionary data and icons as assets with licensing
requirements as well as library code.

`scripts/check-repository.py` also checks every package in both JavaScript
lockfiles against the reviewed SPDX license set. Missing or newly introduced
licenses fail CI and need a deliberate compatibility and attribution review.

## OpenID Connect security updates

GTD pins OpenID Connect to the [upstream revision `9edc936b`](https://github.com/ramosbugs/openidconnect-rs/commit/9edc936b331641cf3e4841bd192c9268ad70e004).
It contains the [RSA 0.10 upgrade](https://github.com/ramosbugs/openidconnect-rs/pull/259)
and the HMAC signature length fix, both merged after release 4.1.0. RSA 0.10
resolves [RUSTSEC-2023-0071](https://rustsec.org/advisories/RUSTSEC-2023-0071.html).
The updated elliptic curve and Curve25519 libraries also supersede the versions
covered by RUSTSEC-2026-0387 and RUSTSEC-2026-0620. These three exceptions have
been removed. GTD uses OpenID Connect for website sign-in and verifies Keycloak
signatures with the provider's public keys.

Use a crates.io release when it contains both upstream fixes, then remove the
Git source allowance in `deny.toml`. Check website sign-in, session renewal, and
MCP audience isolation with the candidate.

## Calendar library maintenance

The November 20, 2026 review found two new maintenance notices:
[chrono (RUSTSEC-2026-0543)](https://rustsec.org/advisories/RUSTSEC-2026-0543.html)
and [chrono-tz (RUSTSEC-2026-0555)](https://rustsec.org/advisories/RUSTSEC-2026-0555.html).
Neither reports a vulnerability or offers a patched version. The exact locked
versions, `chrono 0.4.45` and `chrono-tz 0.10.4`, are temporarily excepted by
advisory ID and guarded by the repository check. New vulnerability advisories
still fail the audit.

Replacement is follow-up work, not resolved by this exception. GTD uses these
types throughout recurrence, date-only constraints, work blocks, ranking, and
OAuth; `rrule`, `openidconnect`, and other dependencies also use them. Assess a
maintained replacement such as Jiff, including upstream dependency support,
before the next dependency review (by December 20, 2026). Migration must preserve
stored formats, timezone and DST behavior, recurrence results, and frozen
snapshots. Timezone database updates are a particular concern now that upstream
maintenance has ended; do not treat the current bundled rules as permanently
current. Remove these exceptions once the dependency graph no longer includes the affected crates.

## Redistributed notices

The frontend build emits `THIRD_PARTY_NOTICES.txt` and preserves inline legal
comments. Rust notices are assembled from the locked crates and the checked-in,
commit-pinned upstream license files in `third_party/licenses/`. Dictionary
notices are included too. The identity patch retains its own Apache-2.0 license
and upstream notices under `deploy/keycloak/`.
