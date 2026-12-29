# Promotion Ledger

One `##` section per capability. Statuses: `candidate` (<3 sightings) → `ripe` (passes the
ripeness check in [CHARTER.md § Admission](../CHARTER.md#admission-rule-of-three), awaiting /genekit promote) → `promoted` (module + first tag) or `rejected` (with reason).
Agents append sightings during normal app work; only /genekit promote changes status to promoted.

```markdown
## <slug> — <one-line capability description>
- status: candidate | ripe | promoted (genekit.<module>, py-vX.Y.Z) | rejected (<reason>)
- language: python
- sightings:
  - <repo>/<path>:<lines> — <YYYY-MM-DD> — <one-line note>
- notes: <generalization concerns, API sketch, migration leftovers>
```

A sighting is an *independent* solution to the same problem — not a second call site of the same
function. Admission rules and the quality gate live in [../CHARTER.md](../CHARTER.md).

> **This file is public. Repos it cites are primarily private. Read this before you append.**
>
> The **coordinates always stay** — `<repo>/<path>:<lines>` and the date are the evidence the rule
> of three runs on. The **note** is what is disciplined: describe the *shape of the solution* in
> words a reader who will never see that repo can use. Name the mechanism, the data structure, the
> stdlib or third-party API being wrapped, the symbol being sighted, and the behavioural variation
> that makes this sighting independent of the others.
>
> A note must not carry: verbatim code (a fence, a snippet, a pasted signature with defaults);
> env-var names, config keys, config filenames, or any secret material; hostnames, URLs, endpoints,
> database or table names, account ids, absolute paths; business logic — thresholds, pricing, vendor
> or site names, customer data; counts of tests, lines, modules, files, importers or call sites in a
> private codebase; an unfixed defect; or a private repo name beyond this entry's own coordinates.
> Write *an env-var override naming the config location*, not the name.
>
> **Sighting notes: 400 characters. Migration and `adopt-pending` notes: three lines, 400
> characters.** Consumer, done-or-pending + date, the genekit symbols now called, shim vs. call-site
> edits, behaviour changes accepted — in genekit's vocabulary. Longer reasoning goes in that
> consumer's own repo.
>
> Before saving, ask: *would this note still be useful to someone who has never seen that repo, and
> does it disclose anything they could not infer from the path?* Full rule:
> [../CHARTER.md § Ledger hygiene](../CHARTER.md#ledger-hygiene).
> `python/tests/test_ledger_hygiene.py` catches the mechanical half only, and passing it is not
> evidence a note is clean.

---

## logging-setup — one-call logger configuration (console + file routing) for a CLI app
- status: promoted (genekit.logging, py-v0.1.0)
- language: python
- sightings:
  - remove-the-bloat/src/remove_the_bloat/logging_setup.py — 2026-07-16 — rich console handler plus
    scoped file routing; the most developed of the three.
  - Plex/randomNextEpisode.py:15 — 2026-07-16 — `logging.basicConfig` one-liner.
  - Starling/articleReader.py:48-70,204-210 — 2026-07-16 — dedicated usage logger alongside a
    `basicConfig` call.
- notes: Promoted 2026-07-16 as `genekit.logging` (py-v0.1.0). The originating app's domain
  vocabulary was stripped for the library API; rich sits behind the `genekit[rich]` extra with a
  silent plain-stream fallback when absent; a dedicated usage logger seen in one sighting was folded
  in as `dedicated_file_logger`.
  - migrate: remove-the-bloat done 2026-07-16 — consumed through a re-export shim keeping the app's
    original names, so no call site changed.
  - migrate: Plex done 2026-10-21 — `configure_logging` at each setup site, no shim; plain
    console, and a file-only site uses `console="none"`. Records gained the library's timestamp,
    level and logger columns.
  - migrate: Starling done 2026-07-16 — `dedicated_file_logger` replaces the app's usage logger, no shim.
  - migrate: MeadowLark done 2026-07-17 — `configure_logging` at both setup sites, no shim: the
    app's own exception and timestamp helpers are app decisions genekit does not cover. Required
    raising `requires-python`; records gained the library's level and logger columns.
  - migrate: personal-agents (price-tracker) done 2026-07-17 at py-v0.2.0 — adopting its daemon
    logging drove adding optional size-based rotation (`rotate_bytes` / `backup_count`,
    both-or-neither) to the released module.
  - migrate: quicknote done 2026-09-16 — adopted directly by a new worker entry point with no prior
    app-local setup: `configure_logging` with size rotation, no shim.
  - migrate: whatToWatch done 2026-11-28 at py-v0.6.0 — the adopt-pending repo found 2026-07-17.
    `configure_logging` once at the entry point (file-only, size rotation), `get_logger` in modules,
    no shim; the import-time root config is gone. An external fork was surveyed and excluded.

## tz-helpers — timezone-aware datetime construction and conversion
- status: promoted (genekit.tz, py-v0.3.0)
- language: python
- sightings:
  - personal-agents/packages/agents-core/src/agents_core/tz.py — 2026-07-16 — battle-tested in
    production use.
  - remove-the-bloat/src/remove_the_bloat/activity.py:31-45 — 2026-07-17 — hand-rolled
    Denver-local timestamp helper (`_DENVER = ZoneInfo(...)` + `_timestamp()` construction/format).
  - MeadowLark/src/podcast_filtering.py:119-137 — 2026-09-16 — epoch-to-local-calendar-day display
    formatter. Independent variation: input is a POSIX float rather than a datetime, and a missing
    value renders as a sentinel string instead of raising. Converts via `astimezone()` before
    `strftime`, and threads an injectable tzinfo (default `None` = system local) so the
    UTC-vs-local conversion is testable without depending on the host machine's zone.
- notes: Promoted 2026-09-17 as `genekit.tz` (py-v0.3.0). `zoneinfo` and `astimezone` keep the tz
  database, the DST arithmetic and the conversion; what was admissible is the policy around them,
  which all three sightings hand-rolled — an unresolvable zone name degrades instead of raising, a
  naive datetime means UTC rather than system local, and a missing instant renders as a placeholder.
  Shipped as `local_tz`, `resolve_tz`, `to_tz`, `format_timestamp`. A `now_in(tz)` helper was
  designed and dropped: `datetime.now(resolve_tz(name))` is already correct and a wrapper for it
  would only save typing. MeadowLark's `src/logging_utils.py:get_local_timestamp` stayed adjacent
  and uncounted. The IANA database is absent on Windows, so zone lookup sits behind a `tzdata`
  extra with the documented fallback.
  - migrate: MeadowLark done 2026-09-17 at py-v0.3.0 — `format_timestamp` behind a thin shim that
    keeps the app's own name and placeholder, so no call site changed. Accepted: an unrepresentable
    timestamp no longer routes through the app's own exception log.
  - migrate: personal-agents done 2026-09-17 at py-v0.3.1 — `resolve_tz` behind a re-export shim;
    `to_tz` and `format_timestamp` replace hand-rolled display conversions at call sites. Accepted:
    an unknown zone in the web layer falls back instead of raising; the warning text changed.
  - migrate: remove-the-bloat done 2026-09-25 at py-v0.4.0 — `resolve_tz` (strict) for the fixed
    zone plus `format_timestamp` on an aware UTC "now", no shim; the hand-rolled formatter is gone.

## url-helpers — URL normalization and comparison
- status: candidate
- language: python
- sightings:
  - personal-agents/packages/agents-core/src/agents_core/urls.py — 2026-07-16 — normalization used
    across agent tooling.
  - personal-agents/apps/price-tracker/src/price_tracker/utils.py:8-18 — 2026-07-17 —
    `site_label` (hostname extraction + www-strip for display) and `href_safe` (bracket
    percent-encoding). Same repo as the first sighting — repo count stays 1 of 2.
  - personal-agents/packages/agents-core/src/agents_core/urls.py:61-76 — 2026-09-25 —
    `host_matches`: dot-bounded host-equals-or-subdomain test, case-insensitive, root dot
    stripped, empty domain never matches; consolidates hand-rolled `endswith("." + d)` checks
    behind domain allowlists. Same repo — repo count stays 1 of 2.
- notes: 3 sightings, 1 repo — needs a sighting in a second repo. Surveyed 2026-07-17: MeadowLark
  `src/url_utils.py` (per-service id extraction) and a second app's URL filter both encode
  app-specific inclusion decisions, not generic normalization — not counted. `urllib.parse` does
  the parsing; the admissible part is
  whatever *decisions* sit on top (which components to strip, how to compare). Name the stdlib gap
  explicitly at promotion time.

## structured-logging — structured/JSON log records with consistent app fields
- status: candidate
- language: python
- sightings:
  - personal-agents/packages/agents-core/src/agents_core/structured_logger.py — 2026-07-16 —
    structured record emission.
  - personal-agents/packages/agents-core/src/agents_core/base_app_log.py — 2026-07-16 — shared app
    log base.
- notes: Both sightings are in one repo, so it needs an independent sighting in a second repo, not
  a third file in `agents-core`. **The relationship to `logging-setup` must be resolved at promotion time**: one
  module with a structured mode, or two modules with a shared core. Do not promote either in a way
  that prejudges that decision. `genekit.logging` (py-v0.1.0) shipped without a structured mode and
  without a formatter-injection seam, so the decision remains open — but it is now a *change* to
  `genekit.logging`, not a greenfield choice.

## rate-smoother — time-windowed rolling average of a transfer rate, window growing with elapsed time
- status: candidate
- language: python
- sightings:
  - MeadowLark/src/progress_smoothing.py — 2026-08-26 — `ProgressSmoother`: deque of
    (timestamp, cumulative bytes) samples pruned to a window that is a fixed fraction of
    elapsed time, clamped between a floor and a ceiling; derives speed and ETA, EMA-smooths a noisy total
    estimate, and throttles UI repaints. Cumulative series spans file boundaries so the
    rate survives yt-dlp's video-stream → audio-stream switch.
- notes: 1 of 3 sightings. Generalisation concerns: the byte-count/ETA vocabulary is
  transfer-specific — a library version would want a neutral `observe(value, now)` /
  `rate()` API with the ETA and total-estimate smoothing layered on top as optional
  helpers. The repaint throttle is a separate concern and should not be promoted with it.

## config-loading — file + env-var config discovery and merge
- status: candidate
- language: python
- sightings:
  - remove-the-bloat/src/remove_the_bloat/cli/__init__.py:84-94 — 2026-07-16 — app config file plus
    an env-var override naming its location (coordinates added 2026-12-03).
  - personal-agents/packages/agents-core/src/agents_core/config.py — 2026-07-16 — config loading for
    agent apps.
  - Plex/plex_common.py:28-64 — 2026-10-21 — frozen dataclass built from a defaults dict, overlaid
    by python-dotenv `dotenv_values` of a dotenv file beside the module, then by os.environ per
    key; empty values skipped; one module-level instance. Written independently for standalone
    scripts.
- notes: Ripeness checked 2026-10-21 at 3 sightings across 3 repos — not ripe. The agents-core and
  Plex sightings share a shape (per-key env over a dotenv file over defaults), but each is a thin
  layer on a mature library (pydantic-settings, python-dotenv); a genekit module would only
  re-wrap them. The remove-the-bloat sighting is a neighbour: an env var picks the file location.
  Earlier note: 2 sightings across 2 repos — one short of ripe. The app-specific file name and env-var
  prefix must become parameters — hardcoding either is exactly the kind of thing the charter
  forbids. Compare against `tomllib` + `os.environ` before promoting. Partial match
  surveyed 2026-07-17: MeadowLark `src/config.py:_resolve_path` is env-var override with hardcoded
  defaults but no config-file layer — a subset of this capability, not counted as a sighting; if
  promotion scopes the API to make the file layer optional, recount it.

## user-state-dir — platform-appropriate directory for an app's machine-local state
- status: candidate
- language: python
- sightings:
  - Starling/src/starling/update_check.py — 2026-09-02 — sys.platform branch returning a
    pathlib.Path under the Windows local-appdata variable, the macOS Application Support
    folder, or the XDG state dir, each suffixed with an app name; deliberately separate
    from the app's user-facing data root, which may live in a synced folder. Hand-rolled
    to avoid a new wheel.
  - MeadowLark/src/user_dirs.py:20-30 — 2026-11-28 — sys.platform branch returning a
    pathlib.Path for the app's per-user settings root: a roaming-profile folder under the home
    dir on Windows, Application Support on macOS, the XDG config dir elsewhere (its override
    honoured only when absolute), suffixed with an app name. Hand-rolled so the Windows result
    stays identical to an earlier hard-coded path and no wheel joins a frozen bundle.
- notes: platformdirs covers this; the open question is whether a small stdlib helper
  beats a dependency for apps that need only one of its directories. Second sighting is a
  config root, not a state dir — same shape, different XDG/Windows base; a promoted helper
  would take the kind as a parameter. Below the 3-sighting threshold: stays candidate.

## capped-backoff — capped exponential backoff delay for a poll loop
- status: promoted (genekit.backoff, py-v0.6.0)
- language: python
- sightings:
  - quicknote/backend/src/quicknote/tagger/worker.py:39-41 — 2026-09-16 — pure function
    base*2**n capped; paired with warn-once/debug-while-failing/info-on-recovery log
    transitions in an asyncio poll loop.
  - potd/backend/src/potd/backoff.py:6-21 — 2026-10-17 — pure base*2**n capped, base and cap
    both parameters; used for a short in-request retry ladder that skips non-idempotent calls
    and for a per-item worker delay with a different cap per state.
  - potd/backend/src/potd/publish/job.py:486-546 — 2026-10-24 — reuses the in-repo base*2**n
    capped helper for a feed-follower loop; warn-once/info-on-recovery transitions.
  - personal-agents/packages/agents-core/src/agents_core/llm_queue/schema.py:91-94 — 2026-11-10 — pure base*2**(n-1) capped helper returning a timedelta; exponent clamped so huge attempt counts cannot build a giant int; schedules the next eligible time of a persisted retry row rather than sleeping in a loop.
- notes: Promoted 2026-11-10 as `genekit.backoff` (py-v0.6.0). Counted: quicknote, potd and personal-agents; the later potd sighting calls the earlier one. The stdlib has no helper, and tenacity and backoff are retry-controller frameworks plus a hard dependency, while every sighting owns its loop and needs only the delay. What was admissible is the policy: a zero-based failure count, the cap winning even over the base, an exponent clamp so an unbounded stored counter never overflows, and negative or non-finite input rejected. Shipped as `backoff_seconds`, seconds only; a timedelta twin and jitter were dropped.
  - migrate: quicknote done 2026-11-10 at py-v0.6.0 — `backoff_seconds` behind the worker's own fixed-base helper, which keeps its name and signature. Accepted: a negative count now raises.
  - migrate: potd done 2026-11-10 at py-v0.6.0 — `backoff_seconds` imported at each caller, no shim; the local module and its test are gone. Accepted: a negative count raises instead of halving the base.
  - migrate: personal-agents done 2026-11-10 at py-v0.6.0 — `backoff_seconds` inside the queue's attempt-based delay, which keeps its timedelta return and 1-based count; its own exponent clamp is gone.

## atomic-write — write a small file so a reader never sees a half-written result
- status: promoted (genekit.atomic_write, py-v0.4.0)
- language: python
- sightings:
  - Starling/src/starling/update_check.py:150-165 — 2026-09-18 — sibling temp file named with
    the writer's pid, `write_text` then `os.replace`; every `OSError` swallowed and the temp
    unlinked, because the caller is a best-effort throttle cache.
  - MeadowLark/src/failed_downloads.py:76-90 — 2026-09-18 — fixed `.tmp` suffix sibling,
    `Path.replace`; failure is logged through the app's exception logger and the temp removed,
    never raised.
  - evertold/backend/src/evertold/datadir_file.py:60-80 — 2026-09-18 — `NamedTemporaryFile`
    in the target's directory with a unique name, then `Path.replace`, under a mint lock; unique
    name chosen because Windows refuses to replace a file another thread still holds open.
    Errors propagate.
  - remove-the-bloat/src/remove_the_bloat/cache.py:42-56 — 2026-09-18 — `tempfile.mkstemp` in
    the target's directory, `os.fdopen` write, `Path.replace`; on any `BaseException` the temp
    is unlinked and the error re-raised. Written for concurrent readers.
- notes: Promoted 2026-09-19 as `genekit.atomic_write` (py-v0.4.0). `os.replace` (atomic rename
  on POSIX and Windows) and `tempfile` do the mechanics; what was admissible is the policy all four
  sightings hand-rolled around them — a same-directory temp so the rename never crosses a
  filesystem, a unique temp name always (a fixed suffix collides under concurrent writers and fails
  on Windows while a reader holds the file), cleanup of the temp on any exception, and raise-or-
  swallow as a parameter. Shipped as `atomic_write_text` and an `atomic_write_bytes` twin, each
  with an opt-in parent `mkdir` and `on_error="raise" | "ignore"`, returning `False` only when an
  ignored `OSError` left the target untouched. JSON serialisation stays caller-side; the
  swallow-and-log variants become `on_error="ignore"` or the caller logging the raised error.
  - migrate: Starling done 2026-09-19 at py-v0.4.0 — `atomic_write_text` replaces the throttle
    cache's inline temp-write; call-site edit, no shim; `on_error="ignore"` keeps the original
    swallow-silently behaviour.
  - migrate: MeadowLark done 2026-09-19 at py-v0.4.0 — `atomic_write_text` replaces the app's local
    helper at its call sites, no shim; `on_error="raise"` so the app's exception logging still gets
    the real error.
  - migrate: evertold done 2026-09-19 at py-v0.4.0 — `atomic_write_bytes` replaces an inline
    named-temp-file write; call-site edit, no shim; still propagates on failure, now with the temp
    cleanup it lacked. First genekit dependency for this repo.
  - migrate: remove-the-bloat done 2026-09-19 at py-v0.4.0 — `atomic_write_text` replaces the
    deleted local helper; call-site edits, no shim; the default `on_error="raise"` reproduces its
    always-re-raise behaviour.

## release-update-check — throttled check of a project's published releases from a running app
- status: candidate
- language: python
- sightings:
  - MeadowLark/src/version_utils.py — 2026-09-02 — regex-digit version tuple compared
    against the first entry of a forge's releases listing; requests with a timeout, every
    transport error folded to None; a GUI thread surfaces the result in a dialog.
  - Starling/src/starling/update_check.py — 2026-09-02 — same comparison, but for a
    short-lived CLI: an on-disk JSON throttle stamped before a daemon thread refreshes it,
    so the notice comes from cache and the process start path never blocks on the network.
- notes: the version-tuple comparison and the "any failure is None" fetch are the shared
  core; presentation and throttling differ per app shape and should stay caller-side.

## sqlite-wal-enable — switch a SQLite file shared across processes to WAL without racing
- status: candidate
- language: python
- sightings:
  - personal-agents/packages/agents-core/src/agents_core/sqlite_wal.py:6-44 — 2026-09-24 —
    `enable_wal` over stdlib sqlite3: read the journal mode first; try the switch; on
    a busy error (the switch's read-to-write lock upgrade bypasses the busy handler) wait out
    the holder with BEGIN IMMEDIATE, roll back, re-read, switch again only if still not WAL.
    Refuses an open transaction, where the switch is silently ignored.
- notes: returns the resulting mode rather than raising for in-memory databases.

## sql-like-literal-escape — escape user text for a literal "contains" SQL LIKE match
- status: candidate
- language: php
- sightings:
  - diet/searchParser.php:28-69 — 2026-11-25 — static helpers:
    single-pass strtr map escapes the escape char, percent and underscore (escape-only form split
    out so anchored patterns reuse it), a wrapper adds percent signs; companion emits the predicate
    with an explicit ESCAPE clause using a non-backslash char, independent of backslash-escape SQL mode.
- notes: a Python port would take the escape char as a parameter; driver-agnostic.

## http-json-get — GET-only JSON fetch over stdlib urllib with header-borne auth
- status: candidate
- language: python
- sightings:
  - remove-the-bloat/src/remove_the_bloat/pipeline/plex.py:49-64,99-128 — 2026-09-25 — opener with proxies disabled and redirects refused; credential sent in a request header and scrubbed from every error message; transport, HTTP-status and decode errors normalised into one app exception raised without chaining; injectable fetch callable for tests.
  - MeadowLark/scripts/ffmpeg_pin.py:403-434 — 2026-11-07 — stdlib urllib GET returning raw bytes (JSON decoding left to the caller); https-only scheme guard, fixed timeout; optional bearer credential sent as an unredirected header so a redirect never forwards it; transport and HTTP-status errors normalised into one app exception raised without chaining; module-level seam monkeypatched by tests.
  - whatToWatch/api_functions.py:27-54 — 2026-11-29 — the app's private GET helper over third-party requests, not urllib: base URL plus path, bearer header, overridable default timeout; a missing credential raises a dedicated exception before any request; non-200 logged once and returned as None rather than raised; decoded JSON on success. No redirect or scrubbing policy of its own.
  - followup/src/followup/wiki.py:111-126 — 2026-12-27 — stdlib urllib GET returning decoded JSON, no credential; fixed timeout and generic client name; on a rate-limit reply waits the server-stated delay, capped, and retries once; status, transport and decode errors become one app exception; injectable opener and sleep. No auth, so a neighbour of this shape.
- notes: second sighting differs on redirects (followed here, credential kept off the redirected request) and returns bytes rather than decoded JSON; a port would likely take a decode flag or return bytes plus a JSON helper. Third sighting (2026-11-29) judged a neighbour, not ripe: it wraps requests, which already owns redirects and auth headers, and returns None instead of one normalised exception; it does not count toward admission.

## verified-download — fetch a release archive over HTTPS, prove its SHA256, extract only named members
- status: candidate
- language: python
- sightings:
  - MeadowLark/scripts/ffmpeg_pin.py:454-492 — 2026-11-07 — whole body fetched through an injectable getter, hashed in fixed-size chunks while staged to a temp dir; digest compared case-insensitively and a mismatch raises naming both digests; zip members chosen by trailing path components, written by basename (never extractall) and moved into the destination only after every check passes.
- notes: single sighting so far; the hash check and the safe member extraction would likely split into two functions.

## mapped-drive-unc — spell a Windows mapped-drive path by its UNC share root
- status: candidate
- language: python
- sightings:
  - remove-the-bloat/src/remove_the_bloat/pipeline/plex.py:299-321 — 2026-09-29 — resolves only the drive root with os.path.realpath (per-drive functools.cache, root kept on OSError) and re-attaches the unresolved remainder, so symlinks below the root are never followed; returns ordered, de-duplicated lookup keys, the as-typed spelling first.
- notes: 1 of 3 sightings. Alternative mechanism: ctypes WNetGetConnectionW.

## ip-network-key — normalize a client IP to a stable trust identity
- status: candidate
- language: php
- sightings:
  - diet/authPolicy.php:10-37 — 2026-10-10 — pure function; validates with the stdlib IP filter (rejects zone ids and padding), folds IPv4-mapped IPv6 to the IPv4 key, truncates other IPv6 to its /64 prefix via inet_pton/inet_ntop canonical text; invalid input yields null.
  - potd/backend/src/potd/viewer/auth/ratelimit.py:121-150 — 2026-10-24 — stdlib ipaddress port: mapped IPv6 folds to IPv4, other IPv6 to its /64 network; invalid yields a fixed sentinel; used as a rate-limit bucket key.
- notes: 2 sightings in 2 repos, not ripe. Python port uses the stdlib ipaddress module.

## split-token-persistent-login — remember-me cookie as selector + hashed validator with rotation grace
- status: candidate
- language: php
- sightings:
  - diet/authPolicy.php:39-115 — 2026-10-10 — cookie is a lookup selector plus a random validator stored only as a SHA-256; pure decision function (expired / mismatch / rotate / ok) kept apart from the DB I/O; validator rotates at most daily with a short grace for the previous one; a wrong validator deletes the row as theft; idle and absolute lifetimes.
  - potd/backend/src/potd/viewer/auth/sessions.py:150-460 — 2026-10-24 — Python/async port: pure decide() over a row snapshot (expired / revoked / rotate / grace / theft) kept apart from SQLAlchemy I/O; rotation only at one boot endpoint; previous validator honoured for a short grace; mismatch revokes as theft; idle and absolute lifetimes.
- notes: 2 sightings in 2 repos, not ripe; its cookie and DB I/O half sits in diet/auth.php:124-215. The
  decision/I-O split is the reusable part; storage and cookie plumbing stay app-side.

## oauth-loopback-receiver — installed-app OAuth redirect receiver on a loopback socket
- status: candidate
- language: php
- sightings:
  - personal-dashboard/app/Dashboard/Sources/GoogleHealth/SocketCallbackListener.php:32-101 — 2026-10-12 — stream socket bound to an ephemeral loopback port; accepts until a request carries the expected state (constant-time compare) plus a code or error, answers strays 404/400 and keeps waiting; every read capped by one overall deadline. PKCE S256 pair from random bytes sits in a separate helper.
- notes: 1 of 3 sightings. The listener sits behind a start/await/stop interface so flows test with a fake.

## civil-date-windows — split an inclusive civil-date span into bounded half-open windows on zone-local midnights
- status: candidate
- language: php
- sightings:
  - personal-dashboard/app/Dashboard/Support/CivilWindows.php:30-72 — 2026-11-21 — consolidates the two earlier same-repo sightings: one private walk taking a "window end for a start" closure, with public N-day (addDays, N below 1 raises) and calendar-year (addYear, month overflow on Feb 29) steppers. Zone-local midnights, end exclusive, last window clamped to the day after the last date; first after last gives none.
  - potd/android/app/src/main/java/com/thegenecode/potd/media/DayWindow.kt:24-32 — 2026-10-20 — one civil day to half-open instant bounds via the zone-aware start of day for the day and for day+1 (calendar arithmetic, so a DST day is 23 or 25 hours and a skipped midnight resolves forward); a second, wider pair pads the span by a fixed duration. Kotlin, java.time.
- notes: Re-examined 2026-10-20, not ripe. The span-splitting sighting consolidates two earlier
  helpers from one repo; the other bounds a single day, which java.time's zone-aware start of day already does in one call, so
  it is a different problem. No sighting is in a language genekit ships, so a promotion would have
  no consumer to migrate. Needs a span-splitting sighting in a second repo.

## locale-number-parse — displayed numeric string (grouping, percent, chosen decimal mark) to a float
- status: candidate
- language: php
- sightings:
  - personal-dashboard/app/Dashboard/Sources/Sheets/LocaleNumber.php:12-47 — 2026-10-13 — static parse of a spreadsheet's displayed number: strips space-like and apostrophe grouping, one leading or trailing percent sign and the Unicode minus; caller names the decimal mark and the other mark is accepted only as strict three-digit grouping, so ambiguous input returns null instead of a guess. Regex-validated before the float cast.
- notes: 1 of 3 sightings. Returns null rather than guessing; callers log the rejected cell.

## oauth-refresh-token-store — persist a rotating OAuth refresh token under a lock before using the access token
- status: candidate
- language: php
- sightings:
  - personal-dashboard/app/Dashboard/Sources/GoogleHealth/GoogleTokenStore.php:53-180 — 2026-10-13 — fresh-token check outside a cache lock; inside it re-reads the stored row so a token rotated by another process is never resent; a terminal grant error flags the row so later runs fail fast with zero requests; the new payload is written in one upsert before the access token is returned; bound to a single provider's client.
- notes: 1 of 3 sightings.

## json-redact — replace secret-bearing keys anywhere in a decoded JSON tree before it is logged or saved
- status: candidate
- language: python
- sightings:
  - potd/backend/scripts/spikes/synospike.py:61-79 — 2026-10-16 — recursive walk over dicts and lists replacing values under a fixed key-name set with a marker, applied before a response is written to disk; paired with a stable-placeholder anonymiser (per-kind alias tables, extension kept on file names, path segments aliased unless structural) for turning captures into test fixtures.
- notes: single sighting so far. Spike script, not app code. A library version would take the key set and marker as parameters.


## spa-static-fallback — serve a built single-page app from a web framework, falling back to the shell for client routes
- status: candidate
- language: python
- sightings:
  - quicknote/backend/src/quicknote/app.py:39-66 — 2026-10-18 — catch-all path route registered after the API router; API-prefixed paths stay 404; resolve-then-is_relative_to containment before FileResponse; the shell is served with no-cache so a stale index never points at vanished hashed assets.
  - evertold/backend/src/evertold/main.py:248-290 — 2026-10-18 — standalone helper rather than a nested route; also catches ValueError/OSError from resolve and is_file (NUL bytes, over-long segments, revoked permissions) and answers 503 when the static root itself stops resolving.
  - potd/backend/src/potd/viewer/spa.py:23-81 — 2026-10-26 — mounted by a function taking the app and static root; API prefix 404s before any filesystem access; resolve-then-is_relative_to containment with ValueError/OSError guards; no-cache shell, immutable cache for hashed asset paths.
- notes: remake/backend/src/remake/app.py is a copy of the first sighting with the second's resolve guard folded in, so it is a consumer, not an independent sighting. API sketch: a function taking the app, the static root and the reserved API prefix. The potd sighting is a port of the second sighting's guard logic (adding the cache split), so it is a consumer, not independent: 2 independent sightings, still `candidate`.

## uuid7 — time-ordered version-7 UUID generator
- status: candidate
- language: python
- sightings:
  - remake/backend/src/remake/makes/ids.py:15-32 — 2026-10-21 — hand-rolled because the stdlib `uuid` has no v7 before 3.14: 48-bit millisecond timestamp shifted over random bytes, then version and RFC 4122 variant bits forced; paired with a validator that parses and checks `.version == 7`.
  - potd/backend/src/potd/ids.py:11-22 — 2026-10-23 — hand-rolled v7 (stdlib uuid has none before 3.14): ms timestamp over random bits, version and variant forced; shared by an operator smoke command and a bulk importer.
- notes: 2 of 3 sightings, 2 repos. A TypeScript twin exists in another app, which does not count toward a Python candidate. Revisit when the interpreter floor reaches a stdlib `uuid7`; promotion then reduces to the validator.

## sqlite-add-missing-columns — additive schema migration for a stdlib sqlite3 table
- status: candidate
- language: python
- sightings:
  - Plex/vidSpaceIndexer.py:120-125 — 2026-10-21 — reads existing column names with PRAGMA table_info, then ALTER TABLE ADD COLUMN for each name in a declared tuple that is absent; nullable, one affinity, never renames, drops or retypes. Runs after CREATE TABLE IF NOT EXISTS so fresh and legacy files share one path, and before the indexes and views that reference the added columns.
- notes: single sighting so far. A library version would take the table and a name-to-type mapping.

## ssrf-safe-fetch — fetch a user-supplied URL so DNS and redirects can't reach private networks
- status: candidate
- language: python
- sightings:
  - remake/backend/src/remake/importing/fetch.py:96-312 — 2026-10-22 — resolve inside the HTTP transport's network backend; refuse unless every answer is global after unwrapping mapped/6to4/Teredo/NAT64 forms; connect to the vetted address so TLS still checks the hostname; re-vet each hand-followed redirect; stream the body against a size cap under one deadline; ignore proxy env.
  - personal-agents/packages/agents-core/src/agents_core/ssrf.py:56-239 — 2026-11-28 — sync httpx: a transport subclass swaps its pool's network backend for one that resolves, refuses unless every answer is global (mapped/NAT64/6to4/Teredo unwrapped), dials the vetted IP; redirects re-vetted free; proxy env off. Adds a DNS-free stored-URL precheck and a headless-browser route guard. Independent: sync stack, no size cap.
- notes: 2 of 3 sightings. API sketch: an address predicate plus a transport and a page-fetch function taking timeout, size cap and redirect limit.

## sqlite-verified-snapshot — copy a live WAL SQLite database consistently and prove the copy is sound
- status: promoted (genekit.sqlite_snapshot, py-v0.5.0)
- language: python
- sightings:
  - quicknote/backend/src/quicknote/ops/migrate.py:25-52 — 2026-10-22 — single `VACUUM INTO` statement on a closing() connection (safe beside a WAL writer, compacted, refuses an existing target so a stamp collision fails loudly); `PRAGMA integrity_check` runs on the copy, not the source; raises on anything but ok; used as a gate before migrations.
  - potd/backend/src/potd/ops/migrate.py:26-67 — 2026-10-22 — same shape as the first: `VACUUM INTO` a stamped file, integrity check on the copy, RuntimeError on failure; also gates a pre-migration step, with the target path quoted into the statement as a literal.
  - evertold/backend/src/evertold/checkpoint/store.py:168-224 — 2026-10-22 — independent variation: stdlib `sqlite3` online backup API instead of `VACUUM INTO`, integrity check on the copy, a failed copy kept as evidence; named restorable checkpoints with metadata and an automatic safety copy before restore.
  - remake/backend/src/remake/ops/snapshot.py:26-124 — 2026-10-22 — one function behind a pre-migration gate, a nightly backup and a restore safety copy; `VACUUM INTO` a UTC-stamped name, integrity check on the copy, a bad copy removed; gzip through an atomic write; retention and newest-backup lookup both read the stamp from the file name.
- notes: Promoted 2026-10-23 as `genekit.sqlite_snapshot` (py-v0.5.0); ripeness re-checked: all
  four count — three `VACUUM INTO`, one online-backup variant, each verifying the copy.
  `VACUUM INTO` and the backup API do the copying; what was admissible is the policy each
  sighting hand-rolled around them — a read-only source open so a missing file is never created,
  a destination that is never overwritten, verification of the copy rather than the source, and
  a failed copy removed or set aside so retention never picks it. Shipped as `stamped_snapshot`,
  `verified_snapshot`, `verify_sqlite`; `method` keeps the page-exact backup for evidence copies
  and old SQLite. Compression, retention and restore stay caller-side.
  - migrate: potd done 2026-10-23 at py-v0.5.0 — `stamped_snapshot` behind the app's own snapshot function, kept as the gate's test seam. Accepted: a stamp collision raises FileExistsError, and a copy that fails verification is removed.
  - migrate: quicknote done 2026-10-23 at py-v0.5.0 — `stamped_snapshot` behind the app's own snapshot function, kept as the gate's test seam; pin moved up from py-v0.3.1. Accepted: a stamp collision raises FileExistsError, and a failed copy is removed.
  - migrate: remake done 2026-10-23 at py-v0.5.0 — `stamped_snapshot` behind the app's snapshot helper (signature kept), `verify_sqlite` in its restore check, the stamp-format constant re-exported for its retention code. Accepted: a stamp collision raises FileExistsError.
  - migrate: evertold done 2026-10-23 at py-v0.5.0 — `verified_snapshot` with method="backup", foreign-key check and keep_failed at both copy sites; `verify_sqlite` behind its (ok, detail) adapter. Accepted: a failed copy is kept as <name>.failed; a collision refuses instead of overwriting.

## dotenv-merge — line-preserving dotenv compare and merge with per-key classification
- status: candidate
- language: python
- sightings:
  - potd/backend/src/potd/ops/envfile.py:55-232 — 2026-10-28 — line-preserving dotenv parse + per-key classification (added/changed/blanked/removed/owner-side) rendering names only; merged text keeps source layout, owner-side keys appended under a header
- notes: Pure functions over text, no I/O; parse errors carry line numbers, never line text.

## process-hard-deadline — kill the whole process if a one-shot run outlives a time budget
- status: candidate
- language: python
- sightings:
  - personal-agents/packages/agents-core/src/agents_core/scheduler/watchdog.py:221-260 — 2026-11-08 — `arm_hard_deadline`: daemon threading.Timer whose callback runs an optional on-expire hook (errors suppressed), flushes root logging handlers, then os._exit(1); returns the timer so the caller cancels on success; rejects non-positive budgets. Guards a cron-fired single-cycle CLI against a wedged browser.
- notes: os._exit is deliberate (wedged threads block normal shutdown). API sketch: budget seconds + optional hook in, cancellable handle out; a context-manager form is the obvious generalization.

## win-child-dies-with-parent — kill a child process tree on Windows when the parent ends for any reason
- status: candidate
- language: python
- sightings:
  - llmpool/src/llmpool/winjob.py:1-105 — 2026-12-27 — `ChildJob`: ctypes job object with the kill-on-close limit, assigned by pid right after the start; closing either kills what is left or lifts the limit first so a deliberate leftover survives; a setup failure is logged, not raised. Covers a hard-terminated parent, which no in-process cleanup can.
- notes: descendants started before the assignment are not covered; starting the child suspended would close that gap.

## sqlite-lease-queue — persistent job queue with leases, fencing and expiry on SQLite
- status: candidate
- language: python
- sightings:
  - personal-agents/packages/agents-core/src/agents_core/llm_queue/store.py:155-535 — 2026-11-10 — stdlib sqlite3 table unique per (namespace, dedupe key); each transition runs in BEGIN IMMEDIATE; lease = owner + expiry, attempt counted at lease time; complete/fail fenced on owner; expired leases requeued lazily at the next lease with capped backoff, dead after N attempts. Same-file named-lock table with TTL.
- notes: API sketch: enqueue/lease/renew/complete/fail/release; aware-UTC fixed-width ISO text so SQL compares order correctly.

## fts5-user-query-fallback — pass user-typed text to an FTS5 MATCH without raising on plain-word punctuation
- status: candidate
- language: python
- sightings:
  - personal-agents/packages/agents-core/src/agents_core/sqlite_fts.py:4-52 — 2026-11-10 — classify the stdlib sqlite3 OperationalError text as a malformed-query error, retry once with every whitespace token as a quoted FTS5 string (inner quotes doubled); skip the retry when the query already uses phrase or column syntax.
  - remake/backend/src/remake/search/query.py:101-127 — 2026-11-19 — prevention rather than fallback: extract word-character terms (input length and term count capped), double-quote every term so FTS5 reads typed operators and stray quotes as literal strings, `*` on the last term only for as-you-type prefix matching; None when nothing word-like remains. No error classification or retry.
- notes: three small pure helpers; caller owns the execute/retry loop. 2 of 3 sightings, 2 repos, two shapes (retry-on-error vs always-quote); a port might offer both, the always-quote builder doubling as the retry's second attempt.


## robust-baseline-stats — robust z-score and Poisson upper-tail helpers for "is this observation unusual for its own history"
- status: candidate
- language: python
- sightings:
  - personal-agents/apps/civic-watch/src/civic_watch/flags/stats.py:10-70 — 2026-11-11 — pure stdlib helpers: statistics.median, unscaled MAD, robust z with 0.6745 scaling returning None on zero spread, lgamma-based Poisson survival function clamped to [0, 1], nearest-rank percentile; callers pick the baseline window.
- notes: Pure functions over float sequences. API sketch: mad, robust_z, poisson_sf, percentile; add-half smoothing of the rate stays caller-side.


## log-first-only-filter — pass the first log record matching a message prefix, drop the repeats
- status: candidate
- language: python
- sightings:
  - personal-agents/apps/civic-watch/src/civic_watch/ingest/extract.py:30-49 — 2026-11-11 — stdlib logging.Filter subclass holding a prefix and a seen flag, attached to a third-party library emitting child logger to keep one copy of a per-object warning per process.
- notes: Filter must sit on the emitting logger, not a parent. API sketch: FirstOnlyFilter(prefix).

## strict-civil-date-parse — parse a strict YYYY-MM-DD string to zone-local midnight, rejecting overflow dates
- status: candidate
- language: php
- sightings:
  - personal-dashboard/app/Dashboard/Support/CivilDate.php:24-86 — 2026-11-21 — consolidates the two earlier same-repo sightings: Carbon createFromFormat with a reset-fields format in a caller-named zone plus a format round trip (Feb 31 gives null, parse exception caught to null); boolean and throwing variants; {year, month, day} int parts formatted then parsed the same way; inclusive day walk as a generator.
- notes: Same-repo sightings; needs a second repo. Python analogue would be date.fromisoformat plus a length/pattern guard, since fromisoformat accepts extended forms.

## cli-runner — run an external CLI, capture text output, turn non-zero exit into one app exception
- status: candidate
- language: python
- sightings:
  - home/claude/scripts/check_public_repo_baseline.py:99-111 — 2026-11-13 — subprocess.run wrapper for a forge CLI: argument list (no shell), UTF-8 text capture, optional stdin, non-zero exit raised as a dedicated exception carrying trimmed stderr; a missing executable propagates untouched; callers take the runner as an injectable callable so tests use a dict-backed fake.
  - home/claude/scripts/workspace_status.py:88-107 — 2026-11-13 — same wrapper for git with a per-call working directory: undecodable bytes replaced, a timeout converted to the same exception, an environment flag turning off credential prompts so a headless run cannot hang; stderr falling back to stdout, then to the exit code, as the message.
- notes: 2 sightings, both in one repo (repo count 1); coordinates moved 2026-12-03 when the
  scripts moved into that repo. Port would take program name, cwd, timeout and extra env as parameters; the exception type should be per-caller or a shared base.

## glob-capture-rewrite — rewrite a string with a star-glob whose wildcards are captured and reused by position
- status: candidate
- language: php
- sightings:
  - diet/foodReplace.php:47-109 — 2026-11-25 — star is the only metachar, pattern anchored to the whole value: compiled once to a case-insensitive UTF-8 PCRE with lazy capture groups (literal parts via preg_quote) plus an anchored SQL LIKE prefilter from the same parts; replacement's i-th star takes capture i by plain concatenation, never preg_replace, so dollar/backslash stay literal; flags dropped non-empty captures.
- notes: Python port: fnmatch.translate captures nothing, so build the regex from re.escape'd parts; parameterize case folding and the prefilter dialect.

## path-env-append — append existing directories to a PATH-style variable without duplicates
- status: candidate
- language: python
- sightings:
  - MeadowLark/src/platform_runtime.py:54-80 — 2026-11-28 — pure helper: split the value on os.pathsep, exact-string dedupe, injectable existence predicate, order-preserving append; returns the input unchanged when nothing qualifies.
- notes: Caller owns the environ write; a thin wrapper applies it to a mapping.

## json-array-stream — iterate one large JSON array's items without loading the whole document
- status: candidate
- language: python
- sightings:
  - personal-dashboard/scripts/timeline_homes.py:109-141 — 2026-11-29 — generator over a text handle: reads fixed-size chunks until the quoted key and its opening bracket, then json.JSONDecoder.raw_decode per item, skipping whitespace/commas; a decode error before EOF means a split item, so it appends the next chunk and retries; the buffer is trimmed to the unread tail. Works on zipfile handles via a TextIOWrapper.
- notes: Key match is a plain substring (first occurrence); a port would take a path of keys or a top-level-array mode, and bytes input.

## container-memory-peak — read a process's own container memory peak, limit and limit-hit counters from cgroup files, returning nothing off-Linux or when unlimited
- status: candidate
- language: python
- sightings:
  - personal-agents/packages/agents-core/src/agents_core/container_memory.py:1-109 — 2026-12-01 — frozen dataclass over the container's own cgroup v1 memory files (peak, limit, fail counter, optional swap-inclusive counter); every read error, a missing directory, or the kernel's unlimited sentinel yields None. A reporter formats one summary line, flags near-limit or any hit, and never raises.
- notes: cgroup v2 (peak/max/events files) not covered; a port would probe both layouts.

## qt-call-thread — run a callable on a Qt worker thread and deliver its result on the GUI thread
- status: candidate
- language: python
- sightings:
  - MeadowLark/src/qt_threads.py:1-100 — 2026-12-02 — one-shot callable on a QThread; result delivered through a GUI-thread relay object so delivery thread is guaranteed; failure yields None; caller-owned registry keeps workers alive; bounded quit-then-terminate shutdown helper.
- notes: PyQt6-specific; keep logging injectable.

## pwa-icon-set — render one SVG source into the standard PWA icon set
- status: candidate
- language: js
- sightings:
  - evertold/frontend/scripts/generate-icons.mjs:1-56 — 2026-12-22 — headless-browser screenshot of the SVG at each size; square any-purpose icons, a maskable variant with the art inset on a padded background, an apple touch icon; background comes from the SVG itself.
  - quicknote/frontend/scripts/gen-icons.mjs:1-32 — 2026-12-22 — sharp rasterizes the SVG into the same outputs; the script paints the opaque background and sets the maskable inset ratio.
  - remake/frontend/scripts/gen-icons.mjs:1-32 — 2026-12-22 — sharp variant of the same; differs only in a tighter maskable inset ratio.
- notes: 2026-12-22 admission check: not ripe, since every sighting is JS and genekit has no JS language dir. A port would take the inset ratio and background as parameters and must keep the output opaque (transparent apple touch icons render as black squares on iOS).

## same-origin-write-guard — refuse state-changing browser requests that did not come from the app's own pages
- status: promoted (genekit.same_origin, py-v1.1.0)
- language: python
- sightings:
  - potd/backend/src/potd/viewer/security.py:163-200 — 2026-12-23 — raw ASGI middleware on API paths: a present `Origin` must equal one configured public origin, else fetch metadata must say same-origin; neither header refuses; duplicated headers refuse; a fixed set of exempt paths.
  - personal-agents/apps/web-ui/src/web_ui/security.py:49-135 — 2026-12-23 — same guard inside a wider middleware: cross-site fetch metadata refuses, then `Origin`, then `Referer`, is compared to `Host`; a request with none of them passes as a non-browser client.
  - evertold/backend/src/evertold/middleware/cross_origin.py:1-69 — 2026-12-23 — fetch metadata only, modelled on Go's CrossOriginProtection without its `Origin` fallback; a missing header passes, since non-browser clients hold no ambient cookie.
  - remake/backend/src/remake/identity/origin.py:1-76 — 2026-12-23 — fetch metadata decides when present, so a proxy that rewrites `Host` is harmless; else `Origin` against `Host`; neither header refuses, and scripted clients send the metadata header themselves.
  - whatToWatch/web/top_movies_api.py:18-37 — 2026-12-24 — Flask (WSGI) request hook for a loopback-only page: a changing request needs an `Origin` equal to the request's own host URL, so a missing one refuses; a host-name allowlist stops DNS rebinding; framing is denied.
- notes: Promoted 2026-12-27 as `genekit.same_origin` (py-v1.1.0). Counted: potd, personal-agents and evertold (same problem, same raw ASGI shape); remake was written after reading two of them, and whatToWatch does it in a WSGI hook, so both are consumers. Starlette ships no such guard, and token-based CSRF packages need a form or cookie round trip that a JSON API lacks. Two token-free packages exist (asgi-cross-origin-protection, modern-csrf), but both were new in 2026, need a newer Python than genekit's floor, and document no mode where a configured origin replaces the `Host` comparison. Dropped: a `Referer` fallback and a WSGI class.
  - migrate: remake done 2026-12-27 at py-v1.1.0 — `SameOriginWriteGuard`; call sites edited, no shim. Accepted change: a user-started request (`Sec-Fetch-Site: none`) now passes.
  - migrate: evertold done 2026-12-27 at py-v1.1.0 — `SameOriginWriteGuard`; call sites edited, no shim. Accepted change: without fetch metadata, a present `Origin` must match `Host`.
  - migrate: potd done 2026-12-27 at py-v1.1.0 — `SameOriginWriteGuard`; call sites edited, no shim. Accepted change: a user-started request without `Origin` passes, and every non-safe method is guarded.
  - migrate: personal-agents done 2026-12-27 at py-v1.1.0 — `SameOriginWriteGuard`. Accepted change: `same-site` is refused, `Referer` is unread, `same-origin` metadata beats a mismatched `Host`.
  - migrate: whatToWatch done 2026-12-27 at py-v1.1.0 — `is_same_origin`. Accepted change: without `Origin`, metadata saying `same-origin` or `none` now passes.

## bash-from-pytest-windows — run a POSIX shell script under Git Bash from pytest on Windows
- status: candidate
- language: python
- sightings:
  - evertold/backend/tests/script_support.py:11-39 — 2026-12-23 — resolves the Git for Windows shell while avoiding the WSL launcher stub, and converts Windows paths to MSYS form for variables the shell does not translate itself.

## safe-display-filename — turn free text into a short filename that is legal on Windows
- status: candidate
- language: python
- sightings:
  - potd/backend/src/potd/viewer/mail/kinds/_shared.py:21-62 — 2026-12-26 — `image_filename`: Windows-reserved and unprintable characters become spaces, whitespace collapses, stdlib textwrap cuts at a word boundary, edge punctuation is stripped; an ISO date prefix means an empty result is still a valid name.
- notes: Reserved device names need no handling when a prefix is always present; a general version must handle them.

## sqlite-immediate-tx — all-or-nothing writes and versioned schema creation on stdlib sqlite3
- status: candidate
- sightings:
  - followup/src/followup/store.py:252-281 — 2026-12-27 — autocommit connection; a context manager opens an immediate or deferred transaction and rolls back on any exception; schema created statement by statement inside it, the user version re-read under the lock and set before commit; a newer version is refused.
- notes: the transaction helper and the version gate could be separate; upgrade steps not yet seen.

## stamp-retention — delete old stamp-named files, keeping the newest ones
- status: promoted (genekit.stamp_retention, py-v1.2.0)
- language: python
- sightings:
  - followup/src/followup/cli.py:176-192 — 2026-12-27 — only names fully matching a stamped pattern are candidates, so hand-made files are never touched; newest chosen by name order, not mtime; a file that cannot be deleted is warned about and skipped.
  - evertold/backend/src/evertold/ops/prebackup.py:106-125 — 2026-12-28 — `prune`: the stamp comes first in the name and a free tail follows, so name order is time order; matches by extension only; a failed delete is logged and skipped, so it can never refuse the step it guards; returns what it removed.
  - potd/backend/src/potd/ops/nasstore.py:36-65 — 2026-12-28 — POSIX shell, sent over a remote shell: names sorted in reverse and everything past the kept count removed; the stamp ends the name; a count below one is rejected before the call; two writes in one second wait, so names stay unique.
  - remake/backend/src/remake/ops/snapshot.py:66-83 — 2026-12-28 — `prune`: keeps the last names matching a glob, so a hand-made file that fits the glob counts as one of ours; returns what it removed; a failed delete propagates.
- notes: Promoted 2026-12-28 as `genekit.stamp_retention` (py-v1.2.0). Counted: followup, evertold and potd. Not counted: remake, whose slicing matches evertold's older code; it is a consumer. The stdlib has the pieces, but the usual sorted glob plus unlink also takes hand-made files, misreads a count of zero and stops at the first locked file; the log handlers only manage their own files. Dropped: folders as entries, and building the stamped name.
  - migrate: personal-agents done 2026-12-28 at py-v1.2.0 — `stamped_files` to decide if a copy is due, `prune_stamped` after it is written, at both backup sites; call sites edited, no shim.
  - migrate: followup pending — `prune_stamped` with a local-time `stamp_format`.
  - migrate: evertold pending — `prune_stamped` with the stamp first and a free tail.
  - migrate: remake pending — `prune_stamped` for its files; its lookup of the newest export folder stays local, since folders are not listed.
  - migrate: potd none — its version runs in a remote shell, where the package is not installed.

## child-tree-kill-on-timeout — run a child process under a time limit and end its whole tree when it expires
- status: candidate
- language: python
- sightings:
  - llmpool/src/llmpool/runner.py:125-209 — 2026-12-27 — `_kill_tree` and `_stop`: the Windows tree-kill tool, by full path and before the parent dies because it finds descendants through it, then a plain kill, a bounded reap and pipe close. A watchdog timer backs up the pipe read, whose stdin write has no limit on Windows; the timeout is raised outside the handler so the argument list never reaches a traceback.
  - personal-agents/apps/job-desk/src/job_desk/claude.py:158-275 — 2026-12-28 — `_run` and `_kill_tree`: stdin comes from a temporary file, so no write can block; a daemon thread queues output lines and the caller polls the queue against one deadline, which keeps an interrupt responsive. Any exception, also one raised while judging a line that just arrived, ends the tree.
- notes: subprocess timeouts end only the direct child. Pairs with win-child-dies-with-parent, which covers the parent dying first. A POSIX port would use a new session and a process-group signal.

## which-without-cwd — find a program on PATH without searching the current directory
- status: candidate
- language: python
- sightings:
  - llmpool/src/llmpool/runner.py:59-72 — 2026-12-27 — `find_claude`: calls shutil.which once per absolute PATH folder, because a bare name also searches the current directory first on Windows; empty and relative entries are skipped; a batch shim is refused, since its arguments would pass through the command interpreter.
  - personal-agents/apps/job-desk/src/job_desk/claude.py:88-98 — 2026-12-28 — `find_claude`: no shutil.which; joins the full file name, extension included, to each absolute PATH folder and tests for a file. A batch shim earlier on PATH is passed over instead of ending the search, unreadable folders are skipped, and it behaves the same on every platform.
- notes: a general version takes the program name and whether batch shims are allowed.

## jsonl-lenient-parse — parse JSON Lines output from a tool that also prints other text
- status: candidate
- language: python
- sightings:
  - llmpool/src/llmpool/runner.py:112-122 — 2026-12-27 — `_parse_events`: undecodable bytes replaced, split on newline only because splitlines also breaks at Unicode separators that JSON strings may hold raw; lines that are not JSON objects are skipped silently, including ones nested too deeply.
  - personal-agents/apps/job-desk/src/job_desk/claude.py:178-183 — 2026-12-28 — `_parse_event`: one line of bytes in, an object or nothing out, so it serves a live stream; the caller iterates a binary pipe, which splits on newline only, and can act on a line before the process has ended. Undecodable bytes are replaced; lines that are not JSON objects are dropped silently.
- notes: whether to skip or report a bad line should be a parameter.

## single-instance-lock — let only one copy of a program run at a time
- status: candidate
- language: python
- sightings:
  - personal-agents/apps/job-desk/src/job_desk/runner.py — 2026-12-28 — `single_instance`: context manager over a non-blocking OS lock on one byte of a lock file, with the Windows and POSIX primitives chosen by platform; yields whether the lock was won instead of raising. The operating system drops the lock when the process dies, so a crash leaves nothing to clean up.
- notes: wait-or-skip would be a parameter.

## atomic-stream-write — write a large file piece by piece, then swap it into place
- status: candidate
- language: python
- sightings:
  - personal-agents/apps/web-ui/src/web_ui/db/backups.py:86-96 — 2026-12-28 — `_write_gzip`: copies a file through gzip in chunks into a fixed-name partial file beside the target, then renames it, so memory use does not grow with the input. The partial file is removed on failure, and one left by a killed process is overwritten by the next run.
- notes: `genekit.atomic_write` takes the whole content in memory; a context manager that yields the open handle would cover both.
