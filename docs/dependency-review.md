# Dependency review

Run `cargo deny check`, both `npm audit` commands, and the full deterministic
suite when updating dependencies. Direct JavaScript versions and the Keycloak
build inputs are pinned; lockfiles pin the full dependency graphs. CI does not
silently update them. Treat dictionary data and icons as assets with licensing
requirements as well as library code.

`scripts/check-repository.py` also checks every package in both JavaScript
lockfiles against the reviewed SPDX license set. Missing or newly introduced
licenses fail CI and need a deliberate compatibility and attribution review.

## Narrow advisory exceptions

The locked OpenID Connect library (`openidconnect 4.0.1`) depends on `rsa 0.9.10`
and `crypto-bigint 0.5.5`. These versions have private-key timing advisories
[RUSTSEC-2023-0071](https://rustsec.org/advisories/RUSTSEC-2023-0071.html) and
[RUSTSEC-2026-0387](https://rustsec.org/advisories/RUSTSEC-2026-0387.html).
GTD uses the library to verify provider ID-token signatures with public keys.
It does not load RSA private keys, sign tokens, or decrypt RSA ciphertexts with
these crates. Provider signing remains inside Keycloak; bearer verification uses
the separately configured JWT verifier.

The two exceptions in `deny.toml` apply only to that reviewed use. The repository
check pins the affected chain and rejects new private-key use in source. Review
and remove the exceptions when the upstream OIDC library adopts the fixed RSA
major version. Do not copy these exceptions into a signing/decryption service.

All other advisory findings from the preparation audit were resolved by updating
the affected lockfile entries and retesting. This is a point-in-time assessment;
future CI advisory results take precedence.

## Curve25519 backend advisory

[RUSTSEC-2026-0620](https://rustsec.org/advisories/RUSTSEC-2026-0620.html) affects
the AVX-512 backend of `curve25519-dalek`. The locked `4.1.3`, reached through
`openidconnect 4.0.1` and `ed25519-dalek 2.2.0`, enables that backend only with a
nightly compiler. The advisory explicitly lists stable compilation as a
workaround for this version. Supported local, CI, and container builds use stable
Rust 1.93.0 and do not enter the affected backend. Nightly builds are unsupported.

The exact advisory exception is guarded by the locked dependency versions, the
repository toolchain pin, and the container compiler pin. Reassess it before
changing these inputs. Remove it when the upstream OIDC dependency supports a
patched Curve25519 release. The advisory's patched major version cannot replace
this transitive dependency through a compatible lockfile update.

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
current. Keep these two exceptions separate from the RSA usage exceptions and
remove them once the dependency graph no longer includes the affected crates.

## Redistributed notices

The frontend build emits `THIRD_PARTY_NOTICES.txt` and preserves inline legal
comments. Rust notices are assembled from the locked crates and the checked-in,
commit-pinned upstream license files in `third_party/licenses/`. Dictionary
notices are included too. The identity patch retains its own Apache-2.0 license
and upstream notices under `deploy/keycloak/`.
