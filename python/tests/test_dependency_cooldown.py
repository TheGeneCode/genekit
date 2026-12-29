"""Guards the supply-chain cooldown shared by Dependabot and uv.

Every app pins a genekit tag, so a hijacked dependency merged here reaches all of them. A release
must therefore age before it can reach the lockfile: ``cooldown`` in ``.github/dependabot.yml`` and
``exclude-newer`` in ``python/pyproject.toml``. If Dependabot waits less than uv does, it opens PRs
that uv refuses to lock.
"""

import re
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

REPO_ROOT = Path(__file__).resolve().parents[2]
PYTHON_ROOT = Path(__file__).resolve().parents[1]

# No YAML parser is a dependency here, so the entries are read by shape. ``[ \t]`` rather than
# ``\s``: the value must sit on the key's own line, and a commented-out key must not count.
_ENTRY = re.compile(r"^[ \t]*-[ \t]+package-ecosystem:[ \t]*[\"']?([\w-]+)", re.MULTILINE)
_COOLDOWN = re.compile(
    r"^[ \t]+cooldown:[ \t]*\n[ \t]+default-days:[ \t]*(\d+)[ \t]*$", re.MULTILINE
)


def _cooldown_days(config: str) -> list[tuple[str, int]]:
    """Return ``(ecosystem, days)`` for each Dependabot entry, 0 days where no cooldown is set."""
    entries = list(_ENTRY.finditer(config))
    ends = [entry.start() for entry in entries[1:]] + [len(config)]
    result: list[tuple[str, int]] = []
    for entry, end in zip(entries, ends, strict=True):
        cooldown = _COOLDOWN.search(config[entry.end() : end])
        result.append((entry.group(1), int(cooldown.group(1)) if cooldown else 0))
    return result


def _repo_cooldowns() -> list[tuple[str, int]]:
    config = REPO_ROOT / ".github" / "dependabot.yml"
    return _cooldown_days(config.read_text(encoding="utf-8"))


def _uv_cooldown_days() -> int:
    pyproject = tomllib.loads((PYTHON_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    span = pyproject["tool"]["uv"]["exclude-newer"]
    match = re.fullmatch(r"(\d+) days?", span)
    assert match is not None, f"exclude-newer {span!r} is not a whole-day span like '7 days'"
    return int(match.group(1))


def test_every_dependabot_entry_has_a_cooldown() -> None:
    cooldowns = _repo_cooldowns()
    assert {"github-actions", "uv"} <= {ecosystem for ecosystem, _ in cooldowns}
    missing = [ecosystem for ecosystem, days in cooldowns if days < 1]
    assert not missing, f"Dependabot entries without a cooldown: {missing}"


def test_dependabot_uv_cooldown_covers_uv_exclude_newer() -> None:
    uv_days = _uv_cooldown_days()
    assert uv_days >= 1
    for ecosystem, days in _repo_cooldowns():
        if ecosystem == "uv":
            assert days >= uv_days, "Dependabot's uv cooldown is shorter than uv's exclude-newer"


def test_entry_without_a_cooldown_does_not_borrow_its_neighbours() -> None:
    config = (
        "updates:\n"
        '  - package-ecosystem: "github-actions"\n'
        '    directory: "/"\n'
        "    # cooldown:\n"
        "    #   default-days: 7\n"
        "  - package-ecosystem: uv\n"
        "    cooldown:\n"
        "      default-days: 14\n"
    )
    assert _cooldown_days(config) == [("github-actions", 0), ("uv", 14)]
