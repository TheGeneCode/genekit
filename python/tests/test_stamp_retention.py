"""Tests for genekit.stamp_retention.

Boundary Matrix
===============

Dimension A — happy path
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| A1   | four files, keep 2                    | two oldest go, returned in order  |
| A2   | stamp last, first, bare, local format | each pattern shape is pruned      |
| A3   | mtime order opposite to stamp order   | the stamp decides                 |
| A4   | tz given                              | aware stamp in that zone          |

Dimension B — what is not ours
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| B1   | hand-made, longer, partial, other name| not listed, not deleted           |
| B2   | right digits, no such date            | not listed                        |
| B3   | non-ASCII digits                      | not listed                        |
| B4   | a folder with a matching name         | not listed                        |
| B5   | regex and glob characters in pattern  | literal                           |
| B6   | unicode and spaces in pattern         | matched                           |
| B7   | text around a wildcard is missing     | not listed                        |
| B8   | newline after a matching name         | no match                          |
| B9   | a symbolic link with a matching name  | not listed, its target stays      |

Dimension C — boundaries
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| C1   | missing or empty folder               | []                                |
| C2   | keep equal to or above the count      | nothing deleted                   |
| C3   | keep 1                                | only the newest stays             |
| C4   | two places the stamp could be         | the leftmost counts               |
| C5   | equal stamps                          | ordered by path                   |

Dimension D — validation (nothing is deleted)
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| D1   | keep 0, -1                            | ValueError                        |
| D2   | keep None, 1.5                        | TypeError                         |
| D3   | no, or two, {stamp}; a path separator | ValueError                        |
| D4   | unsupported, repeated, missing parts  | ValueError                        |
| D5   | unknown on_error                      | ValueError                        |

Dimension E — errors and concurrency
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| E1   | one file cannot be deleted, "log"     | warned, the others go             |
| E2   | the same, "raise"                     | the others go, then it raises     |
| E3   | a file vanishes first                 | not an error, not in the result   |
| E4   | folder is a file                      | OSError even with "log"           |
| E5   | eight threads prune one folder        | right files stay                  |
| E6   | an entry cannot be examined           | OSError, nothing deleted          |
| E7   | an entry vanishes after the listing   | skipped                           |

Dimension F — properties (hypothesis)
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| F1   | any stamps, any keep                  | newest keep stay, idempotent      |
| F2   | any prefix, suffix and time           | a written name reads back exactly |

Dimension G — documentation
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| G1   | doctest.testmod on the module         | examples ran, none failed         |
"""

from __future__ import annotations

import doctest
import logging
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from genekit import stamp_retention
from genekit.sqlite_snapshot import STAMP_FORMAT
from genekit.stamp_retention import StampedFile, prune_stamped, stamped_files

PATTERN = "app-{stamp}.db"


def _name(day: int, pattern: str = PATTERN) -> str:
    return pattern.replace("{stamp}", f"202601{day:02}T000000Z")


def _make(folder: Path, *names: str) -> None:
    for name in names:
        (folder / name).write_text(name, encoding="utf-8")


def _names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def _refuse_to_delete(monkeypatch: pytest.MonkeyPatch, name: str, error: OSError) -> None:
    real = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name == name:
            raise error
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)


# --- A: happy path ---------------------------------------------------------------------------


def test_oldest_go_and_are_returned_in_order(tmp_path: Path) -> None:
    _make(tmp_path, *(_name(day) for day in (3, 1, 4, 2)))

    removed = prune_stamped(tmp_path, PATTERN, keep=2)

    assert removed == [tmp_path / _name(1), tmp_path / _name(2)]
    assert _names(tmp_path) == [_name(3), _name(4)]


@pytest.mark.parametrize(
    ("pattern", "stamp_format", "names"),
    [
        ("{stamp}-*.db", STAMP_FORMAT, ["20250101T000000Z-zz.db", "20260101T000000Z-aa.db"]),
        ("env.{stamp}", STAMP_FORMAT, ["env.20250101T000000Z", "env.20260101T000000Z"]),
        ("{stamp}", STAMP_FORMAT, ["20250101T000000Z", "20260101T000000Z"]),
        ("a-{stamp}.db", "%Y%m%d-%H%M%S", ["a-20250101-000000.db", "a-20260101-000000.db"]),
        ("a-{stamp}.db", "%d.%m.%Y", ["a-31.12.2025.db", "a-01.01.2026.db"]),
    ],
    ids=["stamp-first", "no-suffix", "bare", "local-format", "day-first"],
)
def test_pattern_shapes(tmp_path: Path, pattern: str, stamp_format: str, names: list[str]) -> None:
    _make(tmp_path, *names)

    removed = prune_stamped(tmp_path, pattern, keep=1, stamp_format=stamp_format)

    assert [path.name for path in removed] == names[:1]


def test_stamp_decides_not_mtime(tmp_path: Path) -> None:
    _make(tmp_path, _name(1), _name(2))
    os.utime(tmp_path / _name(1), (2e9, 2e9))
    os.utime(tmp_path / _name(2), (1e9, 1e9))

    assert prune_stamped(tmp_path, PATTERN, keep=1) == [tmp_path / _name(1)]


def test_stamp_is_aware_in_the_given_zone(tmp_path: Path) -> None:
    _make(tmp_path, _name(1), "app-20260101-000000.db")
    denver = timezone(timedelta(hours=-7))

    utc = stamped_files(tmp_path, PATTERN)
    local = stamped_files(tmp_path, PATTERN, stamp_format="%Y%m%d-%H%M%S", tz=denver)

    midnight = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert utc == [StampedFile(midnight, tmp_path / _name(1))]
    assert local[0].stamp - midnight == timedelta(hours=7)


# --- B: what is not ours ---------------------------------------------------------------------

_NOT_OURS = [
    "app-before-the-move.db",
    "app-20200101T000000Z.db.gz",
    "app-20200101T000000Z.db.part",
    "my-app-20200101T000000Z.db",
    "APP-20200101T000000Z.db",
    "app-20200101T000000.db",
    "app-020200101T000000Z.db",
    "app-2020011T000000Z.db",  # strptime alone would read this
    "app-20261301T000000Z.db",
    "app-20260230T000000Z.db",
    "app-00000101T000000Z.db",
    "app-２０２００１０１T000000Z.db",
]


@pytest.mark.parametrize("name", _NOT_OURS)
def test_other_files_are_neither_listed_nor_deleted(tmp_path: Path, name: str) -> None:
    _make(tmp_path, name, _name(1), _name(2))

    assert [found.path.name for found in stamped_files(tmp_path, PATTERN)] == [_name(1), _name(2)]
    prune_stamped(tmp_path, PATTERN, keep=1)

    assert _names(tmp_path) == sorted([name, _name(2)])


def test_folder_with_a_matching_name_is_left(tmp_path: Path) -> None:
    (tmp_path / _name(1)).mkdir()
    _make(tmp_path, _name(2), _name(3))

    assert prune_stamped(tmp_path, PATTERN, keep=1) == [tmp_path / _name(2)]
    assert (tmp_path / _name(1)).is_dir()


def test_link_is_not_counted_and_its_target_survives(tmp_path: Path) -> None:
    _make(tmp_path, _name(1))
    try:
        (tmp_path / _name(2)).symlink_to(tmp_path / _name(1))
    except OSError:
        pytest.skip("this account may not create symbolic links")

    assert prune_stamped(tmp_path, PATTERN, keep=1) == []
    assert (tmp_path / _name(2)).read_text(encoding="utf-8") == _name(1)


def test_special_characters_in_the_pattern_are_literal(tmp_path: Path) -> None:
    pattern = "a[1].{x}+(b)-{stamp}.db"
    decoy = "a1x{x}+(b)-20200101T000000Z.db"
    _make(tmp_path, decoy, _name(1, pattern), _name(2, pattern))

    assert prune_stamped(tmp_path, pattern, keep=1) == [tmp_path / _name(1, pattern)]
    assert decoy in _names(tmp_path)


def test_unicode_and_spaces_in_the_pattern(tmp_path: Path) -> None:
    pattern = "notes café 日記 {stamp}.db"
    _make(tmp_path, _name(1, pattern), _name(2, pattern))

    assert prune_stamped(tmp_path, pattern, keep=1) == [tmp_path / _name(1, pattern)]


def test_text_around_a_wildcard_is_still_required(tmp_path: Path) -> None:
    ours = "app-x-20260101T000000Z.db"
    others = [
        "app-20200101T000000Z.db",
        "web-x-20200101T000000Z.db",
        "app-x-20200101T000000Z.db.bak",
    ]
    _make(tmp_path, ours, *others)

    assert [found.path.name for found in stamped_files(tmp_path, "app-*-{stamp}.db")] == [ours]


def test_name_with_a_trailing_newline_does_not_match() -> None:
    # Asked of the matcher: Windows cannot create such a file.
    matcher = stamp_retention._matcher(PATTERN, STAMP_FORMAT)

    assert matcher.fullmatch(_name(1) + "\n") is None


# --- C: boundaries ---------------------------------------------------------------------------


def test_missing_and_empty_folder(tmp_path: Path) -> None:
    for folder in (tmp_path, tmp_path / "missing"):
        assert stamped_files(folder, PATTERN) == []
        assert prune_stamped(folder, PATTERN, keep=1, on_error="raise") == []
    assert not (tmp_path / "missing").exists()


@pytest.mark.parametrize(("keep", "left"), [(1, 1), (2, 2), (3, 3), (4, 3), (10**9, 3)])
def test_keep_boundaries(tmp_path: Path, keep: int, left: int) -> None:
    _make(tmp_path, *(_name(day) for day in (1, 2, 3)))

    removed = prune_stamped(tmp_path, PATTERN, keep=keep)

    assert len(removed) == 3 - left
    assert _names(tmp_path) == [_name(day) for day in (1, 2, 3)][-left:]


def test_leftmost_stamp_counts(tmp_path: Path) -> None:
    _make(tmp_path, "a-20250101T000000Z-20270101T000000Z.db")

    (found,) = stamped_files(tmp_path, "*{stamp}*")

    assert found.stamp.year == 2025


def test_equal_stamps_are_ordered_by_path(tmp_path: Path) -> None:
    names = ["20260101T000000Z-a.db", "20260101T000000Z-b.db"]
    _make(tmp_path, *reversed(names))

    assert [found.path.name for found in stamped_files(tmp_path, "{stamp}-*.db")] == names


# --- D: validation ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "error", "message"),
    [
        ({"keep": 0}, ValueError, "keep"),
        ({"keep": -1}, ValueError, "keep"),
        ({"keep": None}, TypeError, None),
        ({"keep": 1.5}, TypeError, None),
        ({"pattern": "app-*.db"}, ValueError, "exactly once"),
        ({"pattern": ""}, ValueError, "exactly once"),
        ({"pattern": "{stamp}-{stamp}"}, ValueError, "exactly once"),
        ({"pattern": "sub/{stamp}"}, ValueError, "not a path"),
        ({"pattern": "sub\\{stamp}"}, ValueError, "not a path"),
        ({"stamp_format": ""}, ValueError, "needs"),
        ({"stamp_format": "%Y%m"}, ValueError, "needs"),
        ({"stamp_format": "%Y%m%d%f"}, ValueError, "%f"),
        ({"stamp_format": "%Y%m%d%Y"}, ValueError, "repeated %Y"),
        ({"stamp_format": "%Y%m%d%"}, ValueError, "unsupported"),
        ({"on_error": "ignore"}, ValueError, "on_error"),
    ],
)
def test_invalid_arguments_delete_nothing(
    tmp_path: Path, changes: dict, error: type[Exception], message: str | None
) -> None:
    _make(tmp_path, _name(1), _name(2))
    arguments = {"pattern": PATTERN, "keep": 1, **changes}

    with pytest.raises(error, match=message):
        prune_stamped(tmp_path, **arguments)

    assert _names(tmp_path) == [_name(1), _name(2)]


# --- E: errors and concurrency ---------------------------------------------------------------


def test_locked_file_is_logged_and_the_others_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _make(tmp_path, *(_name(day) for day in (1, 2, 3)))
    _refuse_to_delete(monkeypatch, _name(1), PermissionError("in use"))

    with caplog.at_level(logging.WARNING, logger="genekit.stamp_retention"):
        removed = prune_stamped(tmp_path, PATTERN, keep=1)

    assert removed == [tmp_path / _name(2)]
    assert _names(tmp_path) == [_name(1), _name(3)]
    (record,) = caplog.records
    assert _name(1) in record.getMessage()
    assert "in use" in record.getMessage()


def test_raise_still_tries_every_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _make(tmp_path, *(_name(day) for day in (1, 2, 3)))
    _refuse_to_delete(monkeypatch, _name(1), PermissionError("in use"))

    with pytest.raises(PermissionError, match="in use"):
        prune_stamped(tmp_path, PATTERN, keep=1, on_error="raise")

    assert _names(tmp_path) == [_name(1), _name(3)]
    assert _name(1) in caplog.text


def test_file_that_vanished_first_is_not_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _make(tmp_path, *(_name(day) for day in (1, 2, 3)))
    _refuse_to_delete(monkeypatch, _name(1), FileNotFoundError())

    removed = prune_stamped(tmp_path, PATTERN, keep=1, on_error="raise")

    assert removed == [tmp_path / _name(2)]
    assert caplog.records == []


@pytest.mark.parametrize("gone", [False, True], ids=["unreadable", "vanished"])
def test_entry_that_cannot_be_examined(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gone: bool
) -> None:
    # Unreadable: a folder that may be listed but not searched.
    _make(tmp_path, *(_name(day) for day in (1, 2, 3)))
    real = Path.lstat

    def lstat(self: Path) -> os.stat_result:
        if self.name == _name(3):
            raise FileNotFoundError if gone else PermissionError("no search permission")
        return real(self)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "lstat", lstat)
        if gone:
            assert prune_stamped(tmp_path, PATTERN, keep=1) == [tmp_path / _name(1)]
        else:
            with pytest.raises(PermissionError, match="search"):
                prune_stamped(tmp_path, PATTERN, keep=1)

    assert _names(tmp_path) == [_name(day) for day in ((2, 3) if gone else (1, 2, 3))]


def test_folder_that_is_a_file_raises(tmp_path: Path) -> None:
    _make(tmp_path, "file")

    with pytest.raises(OSError):
        prune_stamped(tmp_path / "file", PATTERN, keep=1)


def test_concurrent_prunes_agree(tmp_path: Path) -> None:
    names = [_name(day) for day in range(1, 29)]
    _make(tmp_path, *names)

    with ThreadPoolExecutor(8) as pool:
        runs = [pool.submit(prune_stamped, tmp_path, PATTERN, keep=5) for _ in range(8)]
        removed = [path.name for run in runs for path in run.result()]

    assert _names(tmp_path) == names[-5:]
    # Not "each exactly once": on Windows two deletes of one file can both succeed.
    assert set(removed) == set(names[:-5])


# --- F: properties ---------------------------------------------------------------------------

_TIMES = st.datetimes(min_value=datetime(1000, 1, 1)).map(
    lambda value: value.replace(microsecond=0)
)


@settings(max_examples=50, deadline=None)
@given(times=st.sets(_TIMES, max_size=12), keep=st.integers(min_value=1, max_value=14))
def test_exactly_the_newest_stay(times: set[datetime], keep: int) -> None:
    ordered = [f"app-{time.strftime(STAMP_FORMAT)}.db" for time in sorted(times)]
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        _make(folder, "app-mine.db", *ordered)

        removed = prune_stamped(folder, PATTERN, keep=keep)

        assert [path.name for path in removed] == ordered[:-keep]
        assert _names(folder) == sorted(["app-mine.db", *ordered[-keep:]])
        assert prune_stamped(folder, PATTERN, keep=keep) == []


# No digits: next to the stamp they could form an earlier stamp-shaped text. No characters that
# Windows refuses in a file name, and no "*", which is not literal.
_TEXT = st.text(st.sampled_from("abcXYZ-_. +()[]{}$^&é日"), max_size=8)


@settings(max_examples=200, deadline=None)
@given(prefix=_TEXT, suffix=_TEXT, time=_TIMES)
def test_written_name_reads_back(prefix: str, suffix: str, time: datetime) -> None:
    matcher = stamp_retention._matcher(f"{prefix}{{stamp}}{suffix}", STAMP_FORMAT)

    match = matcher.fullmatch(f"{prefix}{time.strftime(STAMP_FORMAT)}{suffix}")

    assert match is not None
    assert datetime.strptime(match["stamp"], STAMP_FORMAT) == time


# --- G: documentation ------------------------------------------------------------------------


def test_docstring_examples_run() -> None:
    result = doctest.testmod(stamp_retention)
    assert result.attempted > 0
    assert result.failed == 0
