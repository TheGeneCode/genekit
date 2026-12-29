# genekit (Python)

The Python language dir. Tags are prefixed `py-vX.Y.Z`. Admission rules and the quality gate live in
[CHARTER.md](https://github.com/TheGeneCode/genekit/blob/main/CHARTER.md); promotion candidates live in [ledger/CANDIDATES.md](https://github.com/TheGeneCode/genekit/blob/main/ledger/CANDIDATES.md).

Both tables below are filled in by promotions — see [the repo README](https://github.com/TheGeneCode/genekit/blob/main/README.md) for the consumer
install recipe.

A personal library, published rather than offered: the `py-vX.Y.Z` tags are the only contract, and
`main` is a working branch. See the
[repo README](https://github.com/TheGeneCode/genekit/blob/main/README.md) for what that means and
[CONTRIBUTING.md](https://github.com/TheGeneCode/genekit/blob/main/CONTRIBUTING.md) for why issues and
pull requests are not being taken.

## Module inventory
| Module | Provides | Since |
|---|---|---|
| `logging` | opinionated root config (rich/plain/none console on stderr), log files size-limited by default, scoped per-file routing, dedicated file loggers | py-v0.1.0 |
| `tz` | timezone resolution that degrades instead of crashing, explicit naive-input policy, epoch/datetime display formatting that always converts first | py-v0.3.0 |
| `atomic_write` | write-then-replace so a reader never sees a half-written file; unique temp name always, cleanup on any failure, raise-or-ignore as a parameter | py-v0.4.0 |
| `sqlite_snapshot` | consistent copy of a live (WAL) SQLite database, trusted only after the copy passes integrity_check: read-only source, never overwrites, failed copy removed or set aside, VACUUM INTO or page-exact backup | py-v0.5.0 |
| `backoff` | capped exponential delay for a caller-owned retry loop: zero-based failure count, the cap always wins, exponent clamped so an unbounded counter never overflows, invalid input rejected | py-v0.6.0 |
| `same_origin` | refuse state-changing browser requests from another site's page, without tokens: fetch metadata first, `Origin` as the fallback or as the rule when the app's own address is configured; ASGI middleware plus the bare decision for other frameworks | py-v1.1.0 |
| `stamp_retention` | keep the newest N files that carry a time stamp in their name: the name decides the age, never the mtime; only a full match is ever deleted, so hand-made copies survive; a locked file is logged or raised as a parameter | py-v1.2.0 |

The rich console needs the `rich` extra — `uv add "genekit[rich] @ git+..."`. Without it,
`console="rich"` degrades silently to a plain stderr handler.

`genekit.tz` needs an IANA tz database to resolve zone names. CPython ships one on Linux and macOS
but not on Windows, where without it *every* lookup fails — including `"UTC"`. Add the `tzdata`
extra there — `uv add "genekit[tzdata] @ git+..."`. Without it, `resolve_tz` logs a warning and
degrades to the system local zone.

## Consumers registry

Every repo that depends on genekit, and the tag it is pinned to. This is a maintenance ledger, not a
directory: a name here does not mean the repo is one you can read. It exists so that a breaking
change has to name, in writing, every caller it breaks before it can be released; a registry that
lags reality is worse than no registry, because the next break will trust it.

| Module | Consumer repo | Pinned tag |
|---|---|---|
| `logging` | remove-the-bloat | py-v0.4.0 |
| `logging` | Starling | py-v0.4.0 |
| `logging` | MeadowLark | py-v0.6.0 |
| `logging` | personal-agents | py-v1.2.0 |
| `logging` | quicknote | py-v0.6.0 |
| `logging` | Plex | py-v0.6.0 |
| `logging` | remake | py-v1.1.0 |
| `logging` | potd | py-v1.1.0 |
| `logging` | whatToWatch | py-v1.1.0 |
| `tz` | MeadowLark | py-v0.6.0 |
| `tz` | personal-agents | py-v1.2.0 |
| `tz` | remove-the-bloat | py-v0.4.0 |
| `atomic_write` | Starling | py-v0.4.0 |
| `atomic_write` | MeadowLark | py-v0.6.0 |
| `atomic_write` | evertold | py-v1.1.0 |
| `atomic_write` | remove-the-bloat | py-v0.4.0 |
| `atomic_write` | potd | py-v1.1.0 |
| `atomic_write` | remake | py-v1.1.0 |
| `atomic_write` | personal-agents (civic-watch) | py-v1.2.0 |
| `atomic_write` | heron (spike) | py-v0.6.0 |
| `sqlite_snapshot` | potd | py-v1.1.0 |
| `sqlite_snapshot` | quicknote | py-v0.6.0 |
| `sqlite_snapshot` | remake | py-v1.1.0 |
| `sqlite_snapshot` | evertold | py-v1.1.0 |
| `sqlite_snapshot` | personal-agents | py-v1.2.0 |
| `backoff` | quicknote | py-v0.6.0 |
| `backoff` | potd | py-v1.1.0 |
| `backoff` | personal-agents | py-v1.2.0 |
| `backoff` | heron (spike) | py-v0.6.0 |
| `backoff` | whatToWatch | py-v1.1.0 |
| `same_origin` | remake | py-v1.1.0 |
| `same_origin` | evertold | py-v1.1.0 |
| `same_origin` | potd | py-v1.1.0 |
| `same_origin` | personal-agents | py-v1.2.0 |
| `same_origin` | whatToWatch | py-v1.1.0 |
| `stamp_retention` | personal-agents | py-v1.2.0 |
