"""Opinionated logging setup: console + file handlers, context-scoped file routing.

The decision this module encodes: console records go to **stderr** (so machine-readable output on
stdout stays clean and pipeable), file records get a verbose, greppable format, and concurrent units
of work can each own a log file without contaminating one another. Every log file is size-limited
unless the caller opts out with ``rotate_bytes=0``. The one exception is
:func:`dedicated_file_logger`, whose files are trails to keep. A limit can hide a runaway logger, so
a file that has to delete records younger than ``min_history`` says so in its own first line.

`rich` is optional. Install the ``genekit[rich]`` extra for the rich console; without it,
``console="rich"`` degrades silently to ``console="plain"``.
"""

import contextvars
import logging
import os
import sys
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Literal

VERBOSE_FMT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
"""Verbose, greppable format used by every file handler in this module."""

VERBOSE_DATEFMT = "%Y-%m-%d %H:%M:%S"
"""Sortable timestamp format paired with :data:`VERBOSE_FMT`."""

DEFAULT_ROTATE_BYTES = 5_000_000
"""Size at which a log file rolls over when the caller does not choose one."""

DEFAULT_BACKUP_COUNT = 3
"""Rotated backups kept when the caller does not choose a number (about 20 MB in all)."""

DEFAULT_MIN_HISTORY = timedelta(days=7)
"""How far back a size-limited log should reach; deleting younger records logs a warning."""

_CONSOLE_DATEFMT = "%H:%M:%S"
_RICH_FMT = "%(message)s"
_RICH_DATEFMT = "[%X]"

ConsoleMode = Literal["rich", "plain", "none"]

current_scope_label: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "genekit_scope_label", default=None
)
"""Label of the scope whose work the current context is doing, or ``None`` outside any scope.

Set by :func:`scoped_logging`. Because it is a :class:`~contextvars.ContextVar`, the label is
carried into workers started from a captured ``contextvars.copy_context()``, so records emitted deep
inside a nested thread still know which scope they belong to.
"""


def _validate_rotation(rotate_bytes: int, backup_count: int) -> None:
    """Reject rotation arguments that are negative or that quietly disable rotation.

    Rotation is either fully on or fully off: it is on only when **both** ``rotate_bytes`` and
    ``backup_count`` are positive. A positive ``backup_count`` with ``rotate_bytes == 0`` never
    rolls over, and a positive ``rotate_bytes`` with ``backup_count == 0`` cannot bound the file
    either — the stdlib :class:`~logging.handlers.RotatingFileHandler` reopens the same path in
    append mode on rollover, so the file grows without limit. Both mismatches promise bounded logs
    the config cannot deliver, so — like ``console="none"`` without a ``log_file`` — the silent
    no-op is surfaced as an error instead. To bound a log file, keep at least one backup.

    Args:
        rotate_bytes: Rollover threshold in bytes. 0 means "never rotate". Must be >= 0.
        backup_count: Number of rotated backups to keep. Must be >= 0, and positive if and only if
            ``rotate_bytes`` is positive.

    Returns:
        None.

    Raises:
        ValueError: If ``rotate_bytes`` or ``backup_count`` is negative, or if exactly one of them
            is positive (rotation half-configured).

    Example:
        >>> from genekit.logging import _validate_rotation
        >>> _validate_rotation(5_000_000, 3)
    """
    if rotate_bytes < 0:
        raise ValueError(f"rotate_bytes must be >= 0, got {rotate_bytes!r}")
    if backup_count < 0:
        raise ValueError(f"backup_count must be >= 0, got {backup_count!r}")
    if backup_count > 0 and rotate_bytes == 0:
        raise ValueError(
            "backup_count > 0 requires rotate_bytes > 0 — with rotate_bytes=0 the file never "
            "rotates and no backups are ever kept"
        )
    if rotate_bytes > 0 and backup_count == 0:
        raise ValueError(
            "rotate_bytes > 0 requires backup_count > 0 — with backup_count=0 the stdlib handler "
            "reopens the file in append mode on rollover and never bounds its size"
        )


def _resolve_rotation(rotate_bytes: int | None, backup_count: int | None) -> tuple[int, int]:
    """Fill in the default size limit, then validate the pair.

    A log file is bounded unless the caller says otherwise, so forgetting the arguments is safe and
    an unbounded file takes a deliberate ``rotate_bytes=0``.

    Args:
        rotate_bytes: Rollover threshold in bytes, 0 for no limit, or ``None`` for
            :data:`DEFAULT_ROTATE_BYTES`.
        backup_count: Backups to keep, or ``None`` for :data:`DEFAULT_BACKUP_COUNT` (0 when
            ``rotate_bytes`` is 0, so opting out takes one argument). An explicit 0 needs an
            explicit ``rotate_bytes=0`` beside it.

    Returns:
        The concrete ``(rotate_bytes, backup_count)`` pair: both positive, or both 0.

    Raises:
        ValueError: If the resulting pair fails :func:`_validate_rotation`.

    Example:
        >>> from genekit.logging import _resolve_rotation
        >>> _resolve_rotation(0, None)
        (0, 0)
        >>> _resolve_rotation(1_000, None)
        (1000, 3)
    """
    if backup_count is None:
        backup_count = 0 if rotate_bytes == 0 else DEFAULT_BACKUP_COUNT
    if rotate_bytes is None:
        rotate_bytes = DEFAULT_ROTATE_BYTES
    _validate_rotation(rotate_bytes, backup_count)
    return rotate_bytes, backup_count


def _resolve_level(level: str) -> int:
    """Resolve a level name, case-insensitively, to its numeric value — before anything is built.

    Validating up front keeps a bad name from failing *after* a side effect: a file handler opens
    its stream in the constructor, so a later ``setLevel`` failure would leak an open file (locked
    on Windows until GC), and ``basicConfig(force=True)`` closes the old handlers and attaches the
    new ones before it applies the level, so a late failure leaves root half-reconfigured. Names
    registered with :func:`logging.addLevelName` resolve too.

    Args:
        level: Level name, case-insensitive (e.g. ``"INFO"``, ``"debug"``).

    Returns:
        The numeric level.

    Raises:
        ValueError: If ``level`` is not a registered level name.

    Example:
        >>> from genekit.logging import _resolve_level
        >>> _resolve_level("debug")
        10
    """
    # A str argument maps name -> number (documented legacy behaviour, stable since 3.4.2);
    # getLevelNamesMapping() would be the explicit API but needs 3.11.
    resolved = logging.getLevelName(level.upper())
    if not isinstance(resolved, int):
        raise ValueError(f"Unknown level: {level!r}")
    return resolved


def _describe_age(seconds: float) -> str:
    """Render a duration in the largest unit that keeps the number at 2 or more, rounded down.

    Args:
        seconds: The duration. Anything under two minutes gives the same text.

    Returns:
        For example ``"9 hours"``.

    Example:
        >>> from genekit.logging import _describe_age
        >>> _describe_age(9.5 * 3600)
        '9 hours'
    """
    for size, unit in ((86_400, "days"), (3_600, "hours"), (60, "minutes")):
        if seconds >= 2 * size:
            return f"{int(seconds // size)} {unit}"
    return "under 2 minutes"


class _LosslessRotatingFileHandler(RotatingFileHandler):
    """A size-rotating handler that postpones a rollover it cannot finish instead of losing records.

    Windows refuses to rename a file that anything else holds open: a viewer, a second handler,
    another process. The stdlib handler shifts the backups before it finds that out, so every failed
    attempt drops the record and destroys a backup. This one renames the live file first and deletes
    the oldest backup last. If any step fails it undoes the others, keeps appending, and tries again
    after some more growth. Should even the undo fail, the records wait in ``<name>.rolling`` for
    the next rollover.

    When a rollover deletes records younger than ``min_history``, the new file starts with a warning
    that names the logger that wrote the most. That is one line for each file, so it cannot add to
    the flood, and the newest file always carries it while the flood lasts.
    """

    _retry_size = 0
    """After a failed rollover: the file size below which not to try again."""

    _formatted = 0
    """Length of the text most recently formatted."""

    def __init__(
        self, path: Path, *, max_bytes: int, backup_count: int, min_history: timedelta
    ) -> None:
        super().__init__(path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8")
        self._min_history = min_history.total_seconds()
        self._written: Counter[str] = Counter()  # characters per logger since the last rollover

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        self._formatted = len(text)
        return text

    def emit(self, record: logging.LogRecord) -> None:
        self._formatted = 0
        super().emit(record)
        self._written[record.name] += self._formatted

    def shouldRollover(self, record: logging.LogRecord) -> bool:  # noqa: N802
        if self._retry_size and self.stream is not None:
            self.stream.seek(0, os.SEEK_END)
            if self.stream.tell() < self._retry_size:
                return False
        return bool(super().shouldRollover(record))

    def doRollover(self) -> None:  # noqa: N802
        # Cleared before anything can fail: the next record reopens a None stream, but a closed one
        # would refuse every record from then on.
        stream, self.stream = self.stream, None  # type: ignore[assignment]
        if stream is not None:
            stream.close()
        deleted_up_to: float | None = None
        try:
            deleted_up_to = self._roll()
        except OSError:
            rolled = False
        else:
            rolled = True
        self.stream = self._open()
        self.stream.seek(0, os.SEEK_END)
        self._retry_size = 0 if rolled else self.stream.tell() + max(self.maxBytes // 10, 1)
        if rolled:
            if deleted_up_to is not None:
                self._warn_if_history_is_short(time.time() - deleted_up_to)
            self._written.clear()

    def _warn_if_history_is_short(self, age: float) -> None:
        """Say in the log that it no longer reaches back ``min_history``, and who filled it.

        Written straight to this file: going through a logger would take the locks of the other
        handlers while holding this one's, and two files rolling over at once could then deadlock.
        """
        # A negative age means the clock was set back, which says nothing about the log.
        if not 0 <= age < self._min_history:
            return
        message = (
            f"log history is down to {_describe_age(age)} "
            f"(expected {_describe_age(self._min_history)}): records are being deleted too soon"
        )
        total = sum(self._written.values())
        if total:
            name, size = self._written.most_common(1)[0]
            share = size * 100 // total
            message += (
                f"; logger {name!r} wrote {share}% of the text since the last rollover or start"
            )
        record = logging.LogRecord(__name__, logging.WARNING, __file__, 0, message, None, None)
        logging.StreamHandler.emit(self, record)

    def _roll(self) -> float | None:
        """Start a new live file; return when the newest deleted record was written, if any was."""
        live = Path(self.baseFilename)
        rolling = Path(f"{live}.rolling")
        deleted_up_to: float | None = None
        if rolling.exists():  # a previous process died mid-rollover: finish that one first
            deleted_up_to = self._shift_in(rolling)
        live.rename(rolling)
        try:
            newer = self._shift_in(rolling)
        except OSError:
            rolling.rename(live)
            raise
        return deleted_up_to if newer is None else newer

    def _shift_in(self, newest: Path) -> float | None:
        """Move every backup up one place, dropping the oldest, and make ``newest`` number 1.

        Returns the time of the last write to the dropped backup, or ``None`` if none was dropped.
        """
        backups = [Path(f"{self.baseFilename}.{n}") for n in range(1, self.backupCount + 1)]
        dropped = Path(f"{self.baseFilename}.dropped")
        chain = [newest, *backups, dropped]
        moved: list[tuple[Path, Path]] = []
        try:
            for source, target in reversed(list(zip(chain, chain[1:], strict=False))):
                if source.exists():
                    source.replace(target)
                    moved.append((source, target))
        except OSError:
            for source, target in reversed(moved):
                target.replace(source)
            raise
        try:
            deleted_up_to = dropped.stat().st_mtime
        except FileNotFoundError:
            return None
        with suppress(OSError):  # held open: the next rollover replaces it
            dropped.unlink()
        return deleted_up_to


def _make_file_handler(
    path: Path,
    level: str,
    *,
    fmt: str = VERBOSE_FMT,
    datefmt: str = VERBOSE_DATEFMT,
    rotate_bytes: int | None = None,
    backup_count: int | None = None,
    min_history: timedelta = DEFAULT_MIN_HISTORY,
) -> logging.Handler:
    """Build a UTF-8 file handler with a verbose, greppable (non-rich) formatter.

    The handler rotates by size, at the default limits unless told otherwise; ``rotate_bytes=0``
    yields a plain file handler that grows without bound. The level, rotation and history arguments
    are validated before the directory is created or the file opened, so a bad argument leaves
    nothing behind — no directory, no open stream — and every caller is protected regardless of its
    own checks.
    """
    numeric_level = _resolve_level(level)
    rotate_bytes, backup_count = _resolve_rotation(rotate_bytes, backup_count)
    if min_history < timedelta(0):
        raise ValueError(f"min_history must be >= 0, got {min_history!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    handler: logging.Handler
    if rotate_bytes > 0:
        handler = _LosslessRotatingFileHandler(
            path, max_bytes=rotate_bytes, backup_count=backup_count, min_history=min_history
        )
    else:
        handler = logging.FileHandler(path, encoding="utf-8")
    handler.setLevel(numeric_level)
    handler.setFormatter(logging.Formatter(fmt, datefmt=datefmt))
    return handler


def _make_console_handler(console: Literal["rich", "plain"]) -> logging.Handler:
    """Build the stderr console handler, falling back to plain when rich is unavailable."""
    if console == "rich":
        try:
            # Optional extra: unresolvable in the bare env, which is the point of the guard.
            from rich.console import Console  # pyright: ignore[reportMissingImports]
            from rich.logging import RichHandler  # pyright: ignore[reportMissingImports]
        except ImportError:
            pass
        else:
            handler: logging.Handler = RichHandler(
                rich_tracebacks=True, show_path=False, console=Console(stderr=True, emoji=False)
            )
            handler.setFormatter(logging.Formatter(_RICH_FMT, datefmt=_RICH_DATEFMT))
            return handler
    plain = logging.StreamHandler(sys.stderr)
    plain.setFormatter(logging.Formatter(VERBOSE_FMT, datefmt=_CONSOLE_DATEFMT))
    return plain


def configure_logging(
    level: str = "INFO",
    *,
    log_file: Path | None = None,
    console: ConsoleMode = "rich",
    rotate_bytes: int | None = None,
    backup_count: int | None = None,
    min_history: timedelta = DEFAULT_MIN_HISTORY,
) -> None:
    """Configure root logging. Idempotent across calls — later calls replace earlier handlers.

    Console records always go to stderr, leaving stdout free for machine-readable output. When
    ``log_file`` is given, a verbose file handler is attached alongside the console so a run can be
    troubleshot after the fact. That file is size-limited by default, and its oldest records are
    deleted once the backups are full; pass ``rotate_bytes=0`` to keep everything. Use one handler
    in one process per rotating file: elsewhere than Windows, a second writer would carry on into
    the renamed backup. On Windows a rollover waits while anything else holds the file open, so
    the file can pass its limit until then, but no record is lost.

    Args:
        level: Root log level name, case-insensitive (e.g. ``"INFO"``, ``"debug"``).
        log_file: Optional path for a verbose log file. Parent directories are created.
        console: ``"rich"`` for a rich-formatted console (requires the ``genekit[rich]`` extra;
            silently degrades to ``"plain"`` when rich is not installed), ``"plain"`` for a stdlib
            stderr handler with :data:`VERBOSE_FMT`, or ``"none"`` for no console output.
        rotate_bytes: The file rolls over once it reaches this many bytes. ``None`` (default) means
            :data:`DEFAULT_ROTATE_BYTES`; ``0`` turns the limit off, so the file grows forever.
        backup_count: Rotated backups to keep. ``None`` (default) means
            :data:`DEFAULT_BACKUP_COUNT`, or no backups when ``rotate_bytes`` is ``0``. Must be
            positive exactly when the limit is on. Without a ``log_file``, neither argument may be
            positive.
        min_history: How far back a size-limited log should reach. When a rollover deletes records
            younger than this, the new file starts with a warning, ``log history is down to ...``,
            naming the logger that wrote the most. ``timedelta(0)`` turns that off. Has no effect
            on a file without a size limit.

    Returns:
        None.

    Raises:
        ValueError: If ``level`` is not a registered level name (raised before any existing
            handler is touched); if ``console`` is not one of ``"rich"``, ``"plain"``, ``"none"``;
            if ``console="none"`` is combined with ``log_file=None`` (that configuration has zero
            handlers and would silently discard every record); if ``rotate_bytes`` or
            ``backup_count`` is negative, or exactly one of them is positive (rotation
            half-configured); if either is positive without a ``log_file`` to rotate; or if
            ``min_history`` is negative and there is a ``log_file``.

    Example:
        >>> from genekit.logging import configure_logging, get_logger
        >>> configure_logging("DEBUG", console="plain")
        >>> get_logger("demo").info("ready")
    """
    numeric_level = _resolve_level(level)
    if console not in ("rich", "plain", "none"):
        raise ValueError(f"console must be 'rich', 'plain' or 'none', got {console!r}")
    if console == "none" and log_file is None:
        raise ValueError("console='none' requires log_file — that config would drop every record")
    if log_file is not None:
        rotate_bytes, backup_count = _resolve_rotation(rotate_bytes, backup_count)
    else:
        for name, value in (("rotate_bytes", rotate_bytes), ("backup_count", backup_count)):
            if value is not None and value > 0:
                raise ValueError(f"{name} > 0 requires log_file — there is no file to rotate")
        _validate_rotation(rotate_bytes or 0, backup_count or 0)

    handlers: list[logging.Handler] = []
    if console != "none":
        handlers.append(_make_console_handler(console))
    if log_file is not None:
        handlers.append(
            _make_file_handler(
                log_file,
                level,
                rotate_bytes=rotate_bytes,
                backup_count=backup_count,
                min_history=min_history,
            )
        )
    logging.basicConfig(level=numeric_level, handlers=handlers, force=True)


def add_file_handler(
    path: Path,
    level: str = "INFO",
    *,
    rotate_bytes: int | None = None,
    backup_count: int | None = None,
    min_history: timedelta = DEFAULT_MIN_HISTORY,
) -> logging.Handler:
    """Attach an unfiltered file handler to the root logger and return it.

    Every record reaching the root logger lands in this file. Correct when one unit of work runs at
    a time; for concurrent units each wanting their own file, use :func:`add_scoped_file_handler`,
    which admits only the matching scope's records.

    Args:
        path: Log file path. Parent directories are created.
        level: Handler level name, case-insensitive.
        rotate_bytes: The file rolls over once it reaches this many bytes. ``None`` (default) means
            :data:`DEFAULT_ROTATE_BYTES`; ``0`` turns the limit off, so the file grows forever.
        backup_count: Rotated backups to keep. ``None`` (default) means
            :data:`DEFAULT_BACKUP_COUNT`, or no backups when ``rotate_bytes`` is ``0``. Must be
            positive exactly when the limit is on.
        min_history: How far back a size-limited log should reach. When a rollover deletes records
            younger than this, the new file starts with a warning, ``log history is down to ...``,
            naming the logger that wrote the most. ``timedelta(0)`` turns that off. Has no effect
            on a file without a size limit.

    Returns:
        The attached handler, so callers can ``removeHandler``/``close`` it later.

    Raises:
        ValueError: If ``level`` is not a registered level name, if ``rotate_bytes``,
            ``backup_count`` or ``min_history`` is negative, or if exactly one of the first two is
            positive (rotation half-configured). Nothing is created or opened when it raises.

    Example:
        >>> import tempfile
        >>> from pathlib import Path
        >>> from genekit.logging import add_file_handler, configure_logging, get_logger
        >>> configure_logging(console="plain")
        >>> handler = add_file_handler(Path(tempfile.mkdtemp()) / "run.log")
        >>> get_logger("demo").info("captured to console and file")
    """
    handler = _make_file_handler(
        path,
        level,
        rotate_bytes=rotate_bytes,
        backup_count=backup_count,
        min_history=min_history,
    )
    logging.getLogger().addHandler(handler)
    return handler


class _ScopeFilter(logging.Filter):
    """Admit a record only while :data:`current_scope_label` equals this handler's ``label``.

    With concurrent scopes each attaching their own root-logger handler, an unfiltered handler would
    receive *every* scope's records (the root logger fans every record out to all handlers). This
    filter partitions records by the context that emitted them; a record with no active label
    (``None``) belongs to no scope and is dropped from scoped files.
    """

    def __init__(self, label: str) -> None:
        super().__init__()
        self.label = label

    def filter(self, record: logging.LogRecord) -> bool:
        return current_scope_label.get() == self.label


def add_scoped_file_handler(
    path: Path,
    label: str,
    level: str = "INFO",
    *,
    rotate_bytes: int | None = None,
    backup_count: int | None = None,
    min_history: timedelta = DEFAULT_MIN_HISTORY,
) -> logging.Handler:
    """Attach a context-routed file handler to the root logger and return it.

    Identical to :func:`add_file_handler` but filtered so the handler only records lines emitted
    while the active :data:`current_scope_label` is ``label`` — the contamination-free building
    block for concurrent work that each wants its own log file.

    Args:
        path: Log file path. Parent directories are created.
        label: Scope label this handler accepts, as passed to :func:`scoped_logging`.
        level: Handler level name, case-insensitive.
        rotate_bytes: The file rolls over once it reaches this many bytes. ``None`` (default) means
            :data:`DEFAULT_ROTATE_BYTES`; ``0`` turns the limit off, so the file grows forever.
        backup_count: Rotated backups to keep. ``None`` (default) means
            :data:`DEFAULT_BACKUP_COUNT`, or no backups when ``rotate_bytes`` is ``0``. Must be
            positive exactly when the limit is on.
        min_history: How far back a size-limited log should reach. When a rollover deletes records
            younger than this, the new file starts with a warning, ``log history is down to ...``,
            naming the logger that wrote the most. ``timedelta(0)`` turns that off. Has no effect
            on a file without a size limit.

    Returns:
        The attached handler, so callers can ``removeHandler``/``close`` it later.

    Raises:
        ValueError: If ``level`` is not a registered level name, if ``rotate_bytes``,
            ``backup_count`` or ``min_history`` is negative, or if exactly one of the first two is
            positive (rotation half-configured). Nothing is created or opened when it raises.

    Example:
        >>> import tempfile
        >>> from pathlib import Path
        >>> from genekit.logging import add_scoped_file_handler, configure_logging, scoped_logging
        >>> from genekit.logging import get_logger
        >>> configure_logging(console="plain")
        >>> handler = add_scoped_file_handler(Path(tempfile.mkdtemp()) / "job-a.log", "job-a")
        >>> with scoped_logging("job-a"):
        ...     get_logger("demo").info("goes to job-a.log")
    """
    handler = _make_file_handler(
        path,
        level,
        rotate_bytes=rotate_bytes,
        backup_count=backup_count,
        min_history=min_history,
    )
    handler.addFilter(_ScopeFilter(label))
    logging.getLogger().addHandler(handler)
    return handler


@contextmanager
def scoped_logging(label: str) -> Iterator[None]:
    """Set :data:`current_scope_label` to ``label`` for the duration of the block.

    The previous label is restored on exit (via a contextvar token), so nesting works. Wrap a unit
    of work in this so every record it — and any worker running a ``copy_context()`` captured
    inside it — emits is routed to the matching :func:`add_scoped_file_handler` file.

    Args:
        label: The scope label to make active inside the block.

    Yields:
        None.

    Example:
        >>> from genekit.logging import current_scope_label, scoped_logging
        >>> with scoped_logging("job-a"):
        ...     current_scope_label.get()
        'job-a'
    """
    token = current_scope_label.set(label)
    try:
        yield
    finally:
        current_scope_label.reset(token)


def dedicated_file_logger(
    name: str, path: Path, *, level: str = "INFO", fmt: str = VERBOSE_FMT
) -> logging.Logger:
    """Return a named logger that writes only to ``path`` and never propagates to the root.

    For side-channel logs — usage/audit trails — that must stay out of the console and out of the
    root log file. The file is never rotated: a trail is a record to keep, and callers may read it
    back, so dropping old lines would lose data. Re-calling with the same ``name`` replaces (and
    closes) the previous handler rather than duplicating it, so re-initialization is safe.

    Args:
        name: Logger name, e.g. ``"usage"``. Reusing a name re-initializes that logger.
        path: Log file path. Parent directories are created.
        level: Level name applied to both the logger and its handler, case-insensitive.
        fmt: Formatter string for the file. Defaults to :data:`VERBOSE_FMT`; a usage trail often
            wants something terser such as ``"%(asctime)s | %(message)s"``.

    Returns:
        The configured logger, with exactly one file handler and ``propagate`` disabled.

    Example:
        >>> import tempfile
        >>> from pathlib import Path
        >>> from genekit.logging import dedicated_file_logger
        >>> usage = dedicated_file_logger(
        ...     "usage", Path(tempfile.mkdtemp()) / "usage.log", fmt="%(asctime)s | %(message)s"
        ... )
        >>> usage.info("1200 characters synthesized")
    """
    logger = logging.getLogger(name)
    logger.setLevel(level.upper())
    logger.propagate = False
    for existing in list(logger.handlers):
        logger.removeHandler(existing)
        existing.close()
    logger.addHandler(_make_file_handler(path, level, fmt=fmt, rotate_bytes=0))
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a module logger by name.

    Args:
        name: Logger name, conventionally the caller's ``__name__``.

    Returns:
        The logger registered under ``name``.

    Example:
        >>> from genekit.logging import get_logger
        >>> get_logger("demo").name
        'demo'
    """
    return logging.getLogger(name)
