"""Keep the newest N files that carry a time stamp in their name, and delete the older ones.

The decision this module encodes: how old a backup is comes from the stamp **in its name**, never
from its modification time, and a file is only ever deleted when its **whole name** fits. Copying or
restoring a folder resets every mtime, after which "newest by mtime" deletes the wrong files. A
loose match is worse: ``app-*.db`` also fits ``app-before-the-move.db``, the one copy somebody made
by hand to keep.

The standard library has the pieces, and the usual line is ``sorted(folder.glob("app-*.db"))[:-n]``
followed by ``unlink``. What that line gets wrong is what is added here:

* the name is matched in full, the stamp's digits included, and the stamp must be a real date.
  Anything else in the folder is not ours: not listed, not counted, not deleted.
* ``keep`` must be at least 1. A setting of ``0`` makes the slice empty and deletes nothing, while a
  "fixed" version of it deletes every backup; neither is what a caller means.
* a file that cannot be deleted (open in another program, read-only folder) does not stop the
  others from going, and by default it does not stop the caller either: failing to free disk space
  is rarely a reason to fail the backup or the migration that has just succeeded.
* a file that another process deleted first is not an error.
* a folder that cannot be read raises. :meth:`pathlib.Path.glob` hides that on some Python versions,
  and retention that silently does nothing fills the disk.

A pattern describes the whole name. ``{stamp}`` stands for the stamp and must appear exactly once;
``*`` stands for any text; everything else is literal, so ``?``, ``[`` and other braces mean
themselves. ``"app-{stamp}.db.gz"``, ``"env.{stamp}"`` and ``"{stamp}-*.db"`` are all patterns. If
``*`` allows more than one place for the stamp, the leftmost one counts.

Limits worth knowing:

* Only the name is read, so a truncated or empty file counts as a backup and pushes a good one out.
  Prune after the new file is complete and never while another process is writing one, or write
  under a name that does not fit the pattern and rename (:mod:`genekit.atomic_write`). A snapshot
  from :mod:`genekit.sqlite_snapshot` has its final name from the start.
* A ``*`` at either end also takes in what other tools leave beside a backup: ``.failed``, ``.part``
  and ``.tmp`` files, ``-wal`` files. Each uses up one of ``keep``. A ``*`` before the stamp also
  puts several series under a single ``keep``.
* Files with equal stamps are ordered by path, which says nothing about their age and compares case
  differently on Windows. Use a stamp fine enough that two files never share one.
* A stamp in local time repeats an hour when the clocks go back, and files from that hour can sort
  in the wrong order. A stamp in the future, from a clock that was wrong, counts as the newest until
  the clock passes it.
* Only regular files directly in the folder are considered. A symbolic link is neither counted nor
  deleted: counting one could delete the file it points to and keep the link.
* Two prunes of one folder at the same time leave the right files, but on Windows both may report
  the same file as deleted, and one may be refused access to a file the other is deleting; that is
  then a failed delete like any other.
* There is no limit by age or by size.
"""

from __future__ import annotations

import logging
import re
import stat
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Final, Literal, NamedTuple

from genekit.sqlite_snapshot import STAMP_FORMAT

__all__ = ["StampedFile", "prune_stamped", "stamped_files"]

logger = logging.getLogger(__name__)

_PLACEHOLDER: Final = "{stamp}"
# Fixed-width directives only: the digits a stamp takes up must not depend on its value.
_DIRECTIVES: Final = {"Y": 4, "m": 2, "d": 2, "H": 2, "M": 2, "S": 2}
_REQUIRED: Final = ("Y", "m", "d")


class StampedFile(NamedTuple):
    """A file and the time its name carries. Sorts by time, then by path.

    Args:
        stamp: The time in the name, as an aware :class:`~datetime.datetime`.
        path: The file.

    Example:
        >>> from datetime import datetime, timezone
        >>> from pathlib import Path
        >>> from genekit.stamp_retention import StampedFile
        >>> old = StampedFile(datetime(2025, 1, 1, tzinfo=timezone.utc), Path("b.db"))
        >>> new = StampedFile(datetime(2026, 1, 1, tzinfo=timezone.utc), Path("a.db"))
        >>> max(new, old).path.name
        'a.db'
    """

    stamp: datetime
    path: Path


def stamped_files(
    folder: Path,
    pattern: str,
    *,
    stamp_format: str = STAMP_FORMAT,
    tz: tzinfo = timezone.utc,
) -> list[StampedFile]:
    """List the files in ``folder`` whose whole name fits ``pattern``, oldest first.

    Args:
        folder: Where to look; subfolders are not searched. A missing folder gives an empty list.
        pattern: The whole file name, with ``{stamp}`` exactly once and ``*`` for any text; see the
            module docstring. Matching is case-sensitive on every platform.
        stamp_format: The stamp's :meth:`~datetime.datetime.strptime` format. Defaults to
            :data:`genekit.sqlite_snapshot.STAMP_FORMAT` (``20260102T030405Z``). It may use ``%Y``,
            ``%m``, ``%d``, ``%H``, ``%M`` and ``%S``, each at most once, the first three always.
        tz: The time zone the stamps were written in. The default fits the default format; pass the
            right zone with a local-time format, or the returned times are off by its UTC offset.
            The order does not depend on it.

    Returns:
        The matching files with their stamps, oldest first; equal stamps are ordered by path. The
        last item is the newest file.

    Raises:
        ValueError: If ``pattern`` does not hold ``{stamp}`` exactly once or holds a path separator,
            or if ``stamp_format`` is not of the kind described above.
        OSError: If ``folder`` exists but cannot be read, or is not a folder.

    Example:
        >>> import tempfile
        >>> from pathlib import Path
        >>> from genekit.stamp_retention import stamped_files
        >>> with tempfile.TemporaryDirectory() as name:
        ...     folder = Path(name)
        ...     for file in ("app-20260102T000000Z.db", "app-20250102T000000Z.db", "app-mine.db"):
        ...         (folder / file).touch()
        ...     for stamp, path in stamped_files(folder, "app-{stamp}.db"):
        ...         print(stamp.date(), path.name)
        ...     stamped_files(folder / "missing", "app-{stamp}.db")
        2025-01-02 app-20250102T000000Z.db
        2026-01-02 app-20260102T000000Z.db
        []
    """
    matcher = _matcher(pattern, stamp_format)
    try:
        entries = list(folder.iterdir())
    except FileNotFoundError:
        return []
    found: list[StampedFile] = []
    for path in entries:
        match = matcher.fullmatch(path.name)
        if match is None:
            continue
        try:
            stamp = datetime.strptime(match["stamp"], stamp_format).replace(tzinfo=tz)
        except ValueError:  # the right digits, but no such date
            continue
        # Not is_file(): it follows links, and from Python 3.14 it hides an unreadable folder.
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:  # deleted since the folder was read
            continue
        if stat.S_ISREG(mode):
            found.append(StampedFile(stamp, path))
    return sorted(found)


def prune_stamped(
    folder: Path,
    pattern: str,
    *,
    keep: int,
    stamp_format: str = STAMP_FORMAT,
    on_error: Literal["log", "raise"] = "log",
) -> list[Path]:
    """Delete all but the newest ``keep`` files in ``folder`` whose whole name fits ``pattern``.

    Which files are considered, and which is newest, is :func:`stamped_files`'s answer.

    Args:
        folder: Where to look; subfolders are not touched. A missing folder is fine.
        pattern: The whole file name, with ``{stamp}`` exactly once and ``*`` for any text.
        keep: How many of the newest files to leave; at least 1.
        stamp_format: The stamp's format; see :func:`stamped_files`.
        on_error: What to do when a file cannot be deleted. Either way each failure is logged as a
            warning and the other files are still tried. ``"log"`` (the default) then returns, so
            the call never fails for that reason; ``"raise"`` raises the first error.

    Returns:
        The files this call deleted, oldest first. One that was already gone is not in it.

    Raises:
        ValueError: If ``keep`` is below 1, ``on_error`` is not one of the two values, or
            ``pattern`` or ``stamp_format`` is invalid. Nothing is deleted.
        TypeError: If ``keep`` is not an int. Nothing is deleted.
        OSError: If ``folder`` cannot be read, whatever ``on_error`` says; or, with
            ``on_error="raise"``, if a file could not be deleted.

    Example:
        >>> import tempfile
        >>> from pathlib import Path
        >>> from genekit.stamp_retention import prune_stamped
        >>> with tempfile.TemporaryDirectory() as name:
        ...     folder = Path(name)
        ...     for day in ("01", "02", "03"):
        ...         (folder / f"app-202601{day}T000000Z.db").touch()
        ...     (folder / "app-before-the-move.db").touch()
        ...     removed = prune_stamped(folder, "app-{stamp}.db", keep=2)
        ...     print([path.name for path in removed])
        ...     print(sorted(path.name for path in folder.iterdir()))
        ['app-20260101T000000Z.db']
        ['app-20260102T000000Z.db', 'app-20260103T000000Z.db', 'app-before-the-move.db']
    """
    if keep < 1:
        raise ValueError(f"keep must be at least 1, got {keep!r}")
    if on_error not in ("log", "raise"):
        raise ValueError(f"on_error must be 'log' or 'raise', not {on_error!r}")
    removed: list[Path] = []
    first_error: OSError | None = None
    for _, path in stamped_files(folder, pattern, stamp_format=stamp_format)[:-keep]:
        try:
            path.unlink()
        except FileNotFoundError:  # another process pruned it first
            continue
        except OSError as exc:
            logger.warning("Could not delete old file %s: %s", path, exc)
            first_error = first_error or exc
        else:
            removed.append(path)
    if first_error is not None and on_error == "raise":
        raise first_error
    return removed


def _matcher(pattern: str, stamp_format: str) -> re.Pattern[str]:
    """The regex for a whole file name, with the stamp's text in the group ``stamp``."""
    if pattern.count(_PLACEHOLDER) != 1:
        raise ValueError(f"pattern must contain {_PLACEHOLDER} exactly once: {pattern!r}")
    if "/" in pattern or "\\" in pattern:
        raise ValueError(f"pattern is a file name, not a path: {pattern!r}")
    before, after = (
        ".*?".join(re.escape(text) for text in part.split("*"))
        for part in pattern.split(_PLACEHOLDER)
    )
    # DOTALL: a file name may contain a newline on POSIX.
    return re.compile(f"{before}(?P<stamp>{_stamp_regex(stamp_format)}){after}", re.DOTALL)


def _stamp_regex(stamp_format: str) -> str:
    """The regex for exactly the text ``strftime(stamp_format)`` writes."""
    parts: list[str] = []
    seen: list[str] = []
    characters = iter(stamp_format)
    for character in characters:
        if character != "%":
            parts.append(re.escape(character))
            continue
        directive = next(characters, "")
        if directive not in _DIRECTIVES or directive in seen:
            raise ValueError(f"unsupported or repeated %{directive} in {stamp_format!r}")
        seen.append(directive)
        parts.append(f"[0-9]{{{_DIRECTIVES[directive]}}}")
    if any(directive not in seen for directive in _REQUIRED):
        raise ValueError(f"stamp_format needs %Y, %m and %d: {stamp_format!r}")
    return "".join(parts)
