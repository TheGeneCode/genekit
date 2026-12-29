# genekit Charter

> **On the voice.** The first person here is one person: genekit is a personal library, and this is a
> working instrument I hold myself and my agents to during real tasks — not a proposal, not a
> governance template, and not an invitation to negotiate. The flat imperatives and the absence of
> hedging are the point. It is deliberately harder on additions than a general-purpose library would
> be, because the failure mode it defends against is my own convenience.

This document is the authority on what may enter genekit and the bar it must clear. It binds agents
and humans equally. When a request conflicts with this charter, the charter wins: say so, cite the
rule, and stop. "The user asked me to add it" is not an exemption — the charter exists precisely to
survive the moment when adding something feels convenient.

---

## Admission (rule of three)

A capability enters genekit only after **three independent sightings across at least two repos**,
each recorded in [ledger/CANDIDATES.md](ledger/CANDIDATES.md) with its repo, path, line range, and
date. Independent means three places that genuinely solved the same problem on their own — not one
implementation imported three times, and not three call sites of the same function. Until the third
sighting lands, the capability stays `candidate` and no module is written.

**Ripe is a judgment, not a row count.** Before an entry is marked `ripe`, check each sighting
against the others. It counts only if it solves the same problem at the same shape: a helper that
shares one library call with the others but answers a different question is a neighbour, not a
sighting. Sightings may be in any language, because the capability is what is counted, but at least
one sighting repo must be in a language genekit has a language dir for. A promotion needs a consumer
to migrate, and one with none is a speculative helper. The `ripe` mark records this check in the
entry's notes: which sightings count, and which repo will consume the module.

There are **no speculative helpers and no "while I'm here" additions**. If a function looks certain
to be needed by a future app, that certainty costs nothing to test: leave it in the app, and let the
third sighting prove it. Code that enters on prediction rather than evidence is the exact material
that turns a decisions library into a grab-bag, and it is far harder to delete later than to decline
now.

**Never reimplement what the standard library or a mature third-party library already does well.**
Before proposing a promotion, name the stdlib or library alternative and state why it is
insufficient. If no such statement can be made honestly, the answer is to use the existing library.

A thin wrapper is admissible **only when it encodes a decision** — a set of defaults, a configuration
choice, a composition of several calls that must always happen together. "Our logging setup" is a
decision: it fixes handlers, formats, and routing that would otherwise be re-argued in every app. A
wrapper that renames an API, reorders its arguments, or saves a line of typing encodes no decision
and is rejected on sight.

---

## Generalization rules

**Public API names must be app-agnostic.** The litmus test is `season_logging` → `scoped_logging`:
if a name only makes sense to someone who knows the app it came from, it is the wrong name. Strip
domain vocabulary from the promoted API even when the originating code will keep using it locally;
the module belongs to every future consumer, not to the app that happened to write it first.

**Parameters over hardcoded values.** Every opinionated default must be overridable by keyword
argument. Defaults are what makes genekit a decisions library, so keep them opinionated and useful —
but a default that cannot be overridden is a constraint on every consumer forever, and the consumer
that needs to override it is the one who cannot afford to fork.

**Zero hard runtime dependencies.** The base package imports stdlib only. Optional integrations go
behind extras (`genekit[rich]`) and every such integration must **degrade gracefully with a
documented fallback** when the extra is absent — importing genekit must never raise because an
optional package is missing. Adding a hard dependency imposes it on all consumers at once and is a
charter change, not a code change.

**No environment assumptions.** No absolute paths, no user- or machine-specific environment
variables, no assumption about repo layout, OS, or where a config file lives. Anything
environment-shaped is an argument the caller supplies. Code that works only on my machine is not
shared code.

---

## Ledger hygiene

The ledger is public. Most repos it cites are private. That makes
[ledger/CANDIDATES.md](ledger/CANDIDATES.md) a public document whose content is mostly evidence
about closed source, and it is written by agents mid-task *inside* those repos — the moment
disclosure is least likely to be noticed. This section binds that moment. It applies to sighting
notes, migration notes, and every other line of prose in the ledger. It applies the same way when
the cited repo is public: visibility changes, and a rule that depends on it has to be checked every
time.

A sighting is `<repo>/<path>:<lines> — <YYYY-MM-DD> — <note>`. **The coordinates always stay.** Repo
name, path, and line range are the evidence the rule of three runs on; redacting them would leave
admission unauditable, and the consumers registry already names these repos in public. The note is
the part under discipline.

A note describes **the shape of the solution**, in vocabulary a reader who will never see that repo
can still use. It may name the mechanism and the data structures, the stdlib or third-party API
being wrapped, the app-local symbol being sighted, and the behavioural variation that makes this
sighting independent of the others — that variation is the parameter space a future promotion
designs against, and it is the only reason the note exists at all.

A note may **not** carry:

- **Verbatim code.** No snippets, no fenced blocks, no pasted signature with its defaults. An
  identifier in backticks is a name; a line of code is a disclosure.
- **Configuration or credential names.** No env-var names, no config keys, no config filenames, no
  secret material of any kind — not redacted, not truncated, not "obviously harmless". Write *an
  env-var override naming the config location*; never the name itself.
- **Infrastructure identifiers.** No hostnames, internal URLs, endpoints, database or table names,
  account or user identifiers, absolute filesystem paths, machine names.
- **Business logic.** No thresholds, pricing, vendor or site names, customer or personal data, or
  any statement of what the app does commercially. The utility is the subject; the app is only its
  address.
- **Scale metrics about a private codebase.** No counts of tests, lines, modules, files, importers,
  or call sites. They are free intelligence about something nobody can read.
- **Unfixed defects.** A latent bug named here is disclosed to no one it helps and everyone it does
  not. File it in the repo that owns it.
- **New private repo names.** Beyond a sighting's own coordinates and the consumers registry, do not
  introduce one. *One further repo* says everything the ledger needs to say.

Migration and `adopt-pending` notes obey all of the above and one rule more: **three lines, 400
characters.** Such a note records the consumer, done-or-pending with a date, which genekit symbols
it now calls, whether it landed as a shim or as call-site edits, and any behaviour change accepted
— all stated in genekit's vocabulary, not the app's. Longer reasoning belongs in that consumer's own
repo, where the people it concerns will look for it. A sighting note is capped at 400 characters for
the same reason: past that length a note has stopped describing the capability and started
describing the app.

The test, applied before saving: **would this note still be useful to a reader who has never seen
that repo, and does it disclose anything they could not already infer from the path?** If the first
answer is no, the note is not about the capability. If the second is yes, cut that part.

`python/tests/test_ledger_hygiene.py` enforces the mechanical half and fails the suite that gates
every tag. It is a backstop, not the rule: passing it is not evidence a note is clean.

---

## Quality gate

This gate applies to **every public symbol** and is enforced **before any release tag is cut**. It is
not a checklist to be argued down when a change feels small: the entire justification for centralizing
this code is that it gets written to a standard no single app would pay for.

- **Types and lint.** Full type hints on every public signature. The package ships `py.typed`.
  `uv run ruff check .` reports **0 findings** — not "only warnings", zero.
  `uv run ruff format --check .` passes. `uv run basedpyright` reports **0 errors** (config in
  `python/pyproject.toml`); CI runs all three.
- **Local gate.** `.githooks/pre-commit` runs the same three commands before a commit is created.
  Enable it once per clone or worktree with `git config core.hooksPath .githooks` — CI alone only
  catches drift after a push, and a fresh clone or worktree has no gate until this is set.
- **Docstrings.** Every public function carries Args / Returns / Raises and **at least one runnable
  example**. Runnable means it works when pasted into a REPL, with no invented variables.
- **Tests.** Happy path plus an edge matrix: empty, `None`, unicode, boundary values, and
  concurrency where the code can be reached concurrently. **Hypothesis property tests are required
  for all pure logic** — if a function is deterministic and side-effect-free, its invariants get
  stated as properties, not sampled by three hand-picked cases.
- **Agent review.** A **qa-boundary-tester agent review** of the new or changed module, with its
  findings addressed, before the tag. Addressed means fixed or explicitly rejected with a reason in
  the pull of the promotion commit — not silently ignored.
- **Changelog.** A `CHANGELOG.md` entry in the language directory.

---

## Releases & consumers

Versioning is **semver per language**, with annotated tags prefixed by the language: `py-vX.Y.Z`.
Each language dir versions independently; a Python release says nothing about any other language.

A **breaking change requires a major bump plus migration notes** in that language's `CHANGELOG.md`,
and those notes must **name every consumer** listed in the consumers registry
([python/README.md](python/README.md)). If naming the affected consumers is too tedious to do, the
break is too expensive to make — that friction is deliberate.

**Every promotion or migration updates the consumers registry in the same commit.** A registry that
lags reality is worse than no registry, because the next breaking change will trust it.
