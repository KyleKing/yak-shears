# Release roadmap

Tracks the work between "stacked iOS PRs exist" and "Yak Shears runs on Carve with a hardened server". [PLAN.md](./PLAN.md) stays the sequence for product phases. This file tracks the release, deploy, dependency, security, and format-migration work around them.

Status: `[ ]` open, `[~]` in progress, `[x]` done, `[?]` claim not yet verified.

## Next steps

Order: iOS stack, dependencies, security, Carve. Section 0 is done.

1. Climb the stack from [#18](https://github.com/KyleKing/yak-shears/pull/18) (#15 to #17 are merged forward and pushed). For each PR, merge the base into it, run `swift test --package-path apple/YakShearsKit`, run `xcodegen generate --spec apple/project.yml`, build for iOS Simulator and macOS, then push without force. Order: #18, 06a to 06e ([#19](https://github.com/KyleKing/yak-shears/pull/19) to [#23](https://github.com/KyleKing/yak-shears/pull/23)), then [#24](https://github.com/KyleKing/yak-shears/pull/24). Fix faults at the lowest PR and merge forward
2. Check `gh pr checks` on #15 to #17 after the merge-forward pushes
3. Read the `Freshness` workflow failure on `6aa7fef` and the Dependabot alerts GitHub printed on push
4. Validate signing locally in Xcode with a paid team, then run on a physical device
5. Enroll in the Apple Developer Program, register the bundle IDs and App Group, create the App Store Connect API key, add the CI secrets, and ship a first TestFlight build
6. Merge the stack into `main` bottom-up (`gh stack merge` if it is a native stack, else retarget each PR to `main` and merge `main` forward)
7. Dependency updates (section 2), starting with the majors that carry a changelog risk (`duckdb`, `pillow`, `pygls`)
8. Verify the `[?]` security claims on the box, then apply the ones that hold (section 4)
9. Carve (section 3), gated on library releases and a `djot-fmt` replacement

Open questions for the user are listed in the Decisions table.

## 0. Hetzner deploys the wrong branch

Evidence gathered 2026-12-15 from the repo only (the server was not contacted):

- `cloud-config.yaml:95` sets `BRANCH=yak-shears-py`. `origin` has no such branch (`git ls-remote --heads origin` lists `main`, `yak-shears-go`, and the `claude/*` stack). The default branch is `main`.
- `git fetch origin yak-shears-py` fails under `set -euo pipefail`, so every five-minute run exits non-zero and nothing deploys.
- `cloud-config.yaml` only runs at provisioning. The live `/usr/local/bin/gitops-update.sh` is a copy, so fixing the repo does not change the server.
- Stale references: `docs/PLAN.md:14`, `docs/DEPLOYMENT.md:209`, `docs/DEPLOY_LOG.md:10,129`.

- [x] Confirm the failure on the box (journal: `couldn't find remote ref yak-shears-py`, every run): `ssh yak-shears sudo -u yakshears /usr/local/bin/gitops-update.sh` and `journalctl -u gitops-update -n 20`
- [x] Change `BRANCH` to `main` in `cloud-config.yaml`
- [x] Apply the same change to the live script over SSH (2026-12-15). `uv sync` and a service restart were also needed because the reset made the script see no update
- [x] Update `docs/DEPLOYMENT.md`. PLAN.md and DEPLOY_LOG.md are dated logs and stay as written
- [x] Push to `main` and watch GitOps deploy it (2026-12-15: `dcdbfd7` deployed by the timer after CI went green, `/auth/status` 200)
- [x] The box tracked `yak-shears-py` at `1e25c8f`, a docs-only commit on no remote. Cherry-picked it here as `06f24ee`, reset the box to `origin/main` (`6aa7fef`)

## 1. iOS and macOS app

State: 10 stacked PRs, [#15](https://github.com/KyleKing/yak-shears/pull/15) through [#24](https://github.com/KyleKing/yak-shears/pull/24), each based on the one below. `apple.yml` build and test pass on the top of the stack. The `testflight` job skips because the App Store Connect secrets do not exist yet. [#14](https://github.com/KyleKing/yak-shears/pull/14) is unrelated and targets `main`.

Targets iOS 26 and macOS 26, Xcode 26.6, XcodeGen spec at `apple/project.yml`, bundle prefix `me.kyleking`. Extensions: share, widgets, App Intents.

- [ ] Choose the signing and distribution path (see the decision recorded below)
- [x] Choose how to land the stack (pr-stacking skill: merge-forward, never rebase, merge bottom-up)
- [~] Build and run on the simulator locally, bottom-up, merging forward and pushing as each PR passes. Done through [#17](https://github.com/KyleKing/yak-shears/pull/17) (iPhone 17, iOS 26.4 for #16, build only for #17). Next: #18 and up
  - Merging `main` into #15 (2026-12-26) showed the sync API bypassed the owner and guest roles: a guest could mint a token and read the vault. Fixed in #15 (handlers call `authorize`, token exchange refuses guests) and the origin check now passes cookie-less `/api/v1/` requests, which a native client needs. Regenerate the gitignored template wrapper after any merge (`uv run types-for-jinja wrapper`) or the login e2e tests fail
  - Local tooling: `export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer` (`xcode-select` points at the Command Line Tools), `brew install xcodegen`, and use the iOS 26.4 simulators because the iOS 18.2 ones cannot run the app. Local Xcode is 27.1 against the 26.6 pin
- [ ] Run on a physical device (needs a team for the App Group, widgets, and App Intents entitlements)
- [ ] Enroll in the Apple Developer Program (annual)
- [ ] Register the bundle IDs and the App Group in the developer portal
- [ ] Create an App Store Connect API key (Admin or App Manager role)
- [ ] Add secrets `APP_STORE_CONNECT_API_KEY_ID`, `APP_STORE_CONNECT_API_ISSUER_ID`, `APP_STORE_CONNECT_API_KEY_P8` and variable `APPLE_TEAM_ID`
- [ ] First TestFlight upload from CI, install through the TestFlight app
- [ ] Point the app at `https://yak-shears.kyleking.me` and sync one yak end to end
- [ ] Verify the sync API's token handling and rate limits before exposing it on the internet (see section 4)

## 2. Dependency updates

`uv pip list --outdated` on 2026-12-15. Majors need a read of the changelog. The rest can go in one batch.

- [ ] Majors: `duckdb` 1.5.5 to 2.0.1 (pinned with `==`, and `tests/test_sync_safety.py` asserts a DuckDB behavior that may change), `pillow` 12.3 to 13.0, `pygls` 2.1 to 3.0, `pytest-randomly` 4.1 to 5.1, `syrupy` 5.5 to 7.0
- [ ] Minors: `starlette` 1.6 to 1.10, `anyio`, `beartype`, `pillow-heif` 1.5 to 1.9, `python-multipart`, `ruff` 0.16 to 0.17, `mypy` 2.3 to 2.4, `playwright`, `pytest`, `httpx2`
- [ ] Front-end CDN scripts: `@djot/djot@0.3.2` and Prism 1.29.0 from unpkg and a CDN, with no integrity hashes (see section 4)
- [ ] htmx v4 stays deferred until it reaches npm `latest` ([NEXT_STEPS.md](../NEXT_STEPS.md))
- [ ] The Hetzner box installs with `uv sync --no-dev --frozen`, so commit `uv.lock` with each bump
- [ ] Swift: `apple/YakShearsKit/Package.swift` dependencies, XcodeGen pin (2.44.1) and the Xcode pin in `apple.yml`

## 3. Carve in place of Djot

[Carve](https://markup-carve.github.io/carve/comparison) is a 2026 markup language by Mark Scherer that builds on Djot with a changed surface syntax. Found so far: a PHP implementation ([carve-php](https://packagist.org/packages/markup-carve/carve-php): parser, HTML renderer, linter, formatter, HTML importer, canonical writer, spec 0.2) and a WordPress plugin. The [grammar page](https://markup-carve.github.io/carve/grammar) says "0.1-draft", which conflicts with spec 0.2. No JavaScript, Python, Go, or Swift implementation found yet.

Where Djot lives in this repo today:

- `@djot/djot` in the browser for preview (`edit.html.jinja`, `search.html.jinja`, `yaks/index.html.jinja`)
- Regex copies of list and line rules in `editor.js`, `_yak/lists.py`, `_yak/habits.py`
- `DjotEditing.swift` and `DjotHighlighter.swift` in `YakShearsKit`
- The `.dj` extension on every file in the vault, which syncs with Syncthing and the iOS app
- `djot-fmt` (Go, with Python bindings) and [DJOT_FMT_INTERFACE.md](./DJOT_FMT_INTERFACE.md)

- [ ] Research gate: which Carve implementations exist for JS, Python, Go, and Swift, and which spec version is stable
- [ ] Syntax diff: list what changes for existing notes (Carve versus Djot) and whether a lossless Djot-to-Carve converter exists
- [ ] Decide the extension and the vault migration (rewrite in place, dual-read, or convert on a copy first)
- [ ] `djot-fmt` Carve support, or a successor formatter, and the release that Yak Shears depends on
- [ ] Preview renderer: swap `@djot/djot` for a Carve renderer (server side if no JS library exists)
- [ ] Collapse the regex line rules behind one library call, as DJOT_FMT_INTERFACE.md proposes
- [ ] Update the Swift editor and highlighter
- [ ] Order against the iOS app: the app ships Djot editing today, so a format switch after launch means a coordinated vault migration across devices

## 4. Security

Items marked `[?]` are claims to verify on the box before acting.

Post-quantum:

- [?] Browser to Cloudflare to Caddy: modern browsers and Cloudflare negotiate hybrid ML-KEM key exchange. Verify what the edge-to-origin hop uses (Caddy's Go TLS stack)
- [?] SSH on port 2222: check the server's OpenSSH version and `ssh -Q kex` for `mlkem768x25519-sha256` or `sntrup761x25519-sha512`
- [ ] Password hashing (PBKDF2) is not a quantum exposure, but check the iteration count against current OWASP guidance
- [ ] Bearer tokens for the native sync API: confirm they are random, hashed at rest, and revocable
- [ ] Signing keys and TLS certificates: signatures are the slower post-quantum migration, so only note it

Automated hardening:

- [ ] `unattended-upgrades` with automatic reboot window on the VPS
- [ ] Narrow passwordless sudo to the restart and gitops commands (open since DEPLOY_LOG)
- [ ] Subresource Integrity on the unpkg and Prism CDN scripts, or vendor them (also removes a third-party script from the page)
- [ ] Pin and audit GitHub Actions in `apple.yml` and `ci.yaml` (SHA pins already used)
- [ ] Automated dependency PRs plus a vulnerability scan (`pip-audit` or `osv-scanner`) in CI
- [ ] Host audit with `lynis` or a CIS benchmark run, results recorded in DEPLOY_LOG
- [ ] Snapshot or backup automation (DEPLOY_LOG lists none)
- [ ] Rate limiting on `/auth` and `/api/v1` login
- [ ] CSP console check (open in DEPLOY_LOG smoke test)

## Decisions

Recorded as they are made.

| Date | Decision |
| ---- | -------- |
| 2026-12-15 | Order: Hetzner, iOS, dependencies, security, Carve |
| 2026-12-15 | iOS: paid Apple Developer account, TestFlight upload from CI, signing validated once locally first |
| 2026-12-15 | Stack: follow the pr-stacking skill. Fix each PR at its lowest layer, merge forward one level at a time (never rebase), then merge bottom-up. Build each PR locally to catch faults early |
