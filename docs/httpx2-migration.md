# Migrating from httpx to httpx2

## Background

`httpx` stopped seeing active maintenance. Pydantic took over stewardship under a new
name, `httpx2`, rather than publishing new releases under the old package name. The
[announcement](https://gist.github.com/barseghyanartur/d02b6384b401b7d0f3a421075abfbf6f)
frames it as a direct continuation: same API, same design philosophy, only the name
changes. Pydantic uses httpx2 in their own products, which is the stated reason for
expecting it to receive timely security updates going forward.

Source: [pydantic/httpx2 on GitHub](https://github.com/pydantic/httpx2),
[httpx2 on PyPI](https://pypi.org/project/httpx2/).

## What actually changes

Per the [httpx2 changelog](https://github.com/pydantic/httpx2/blob/main/src/httpx2/CHANGELOG.md),
httpx2 2.0.0 forked from httpx 0.28.1 with a rename and nothing else:

- `import httpx` becomes `import httpx2`
- the CLI binary is `httpx2` instead of `httpx`
- the `User-Agent` header is `python-httpx2/<version>`
- the logger name is `httpx2`
- the transitive dependency `httpcore` is renamed and vendored as `httpcore2`

No API surface changed. Anything that worked against `httpx.Client`, `httpx.AsyncClient`,
`httpx.ConnectError`, etc. works identically against the `httpx2` equivalents.

## What changed in yak-shears

Three touch points, in [`c820134`](https://github.com/KyleKing/yak-shears/commit/c820134620446e5a0d7e899765e994c943ba4210):

- `pyproject.toml` and `agent-research-platform/pyproject.toml`: `httpx>=0.28.1` →
  `httpx2>=2.10.0`
- `tests/e2e/conftest.py`: `import httpx` → `import httpx2`, and the two call sites
  (`httpx.AsyncClient`, `httpx.ConnectError`)
- `uv.lock` regenerated via `uv lock`

`uv sync` dropped `httpx` and `httpcore` from the venv entirely and installed `httpx2`,
`httpcore2`, and `truststore` (httpx2 uses the OS trust store instead of `certifi`).
Nothing else in this repo currently pulls in `httpx` directly, so the swap was clean.

### httpx stays in the dependency tree, and that's fine

`uv.lock` still resolves plain `httpx` transitively, pulled in by `pydantic-ai-slim`,
`mcp`, `pydantic-graph`, and `google-genai`, none of which have migrated yet. `openai`
and `genai-prices` have already moved to `httpx2`. Both packages coexist fine since
they're separate PyPI distributions with separate import names, so there's no conflict
to resolve. `.claude/skills/pydantic-ai.md` still shows `httpx.AsyncClient` for a
reason: pydantic-ai's `OpenAIProvider(http_client=...)` contract expects a real
`httpx.Client`, not an `httpx2` one, until pydantic-ai migrates. Don't rename that
reference until it does.

If you use logfire's `opentelemetry-instrumentation-httpx` for tracing anywhere, note
it patches `httpx` internals specifically. There's no `httpx2` equivalent yet, so an
`httpx2.AsyncClient` won't be auto-instrumented. Not an issue for yak-shears today
(nothing here calls `logfire.instrument_httpx()`), but worth checking before migrating
a project that does.

## Checklist for other local projects

Scanned everything under `~/Developer/kyleking/` for `httpx` usage:

- **dagtest** (`examples/demo_app/conftest.py`, `test_registry.py`,
  `scripts/corrupt_user.py`, `scripts/toggle_email.py`) imports `httpx` directly, but
  it isn't declared in `dagtest/pyproject.toml` or `dagtest/uv.lock` at all. That's a
  pre-existing gap independent of this migration (it's presumably reaching a
  transitive install today) and needs its own fix before an `httpx2` swap makes sense
  there.
- **mise-postgres-binary** (`scripts/sync-postgres-versions.py`) and **recipes**
  (`scripts/_update_wayback_links.py`) both declare `httpx` via PEP 723 inline script
  metadata (`# dependencies = ["httpx"]`). These are single-file `uv run --script`
  scripts, so migrating each is a one-line edit to the inline `dependencies` list plus
  the import statement, no lockfile involved.
- **backup-yak-shears-py** is a backup copy of this repo, not an active project, so
  it's not a migration target.
- No other local project declares or imports `httpx`.

None of these are on the critical path for anything in this repo. Migrate them
independently when it's convenient.
