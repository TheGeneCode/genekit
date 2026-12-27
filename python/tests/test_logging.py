"""Tests for genekit.logging."""

import builtins
import importlib.util
import logging
import os
import re
import threading
import time
from contextvars import copy_context
from datetime import timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from genekit.logging import (
    DEFAULT_BACKUP_COUNT,
    DEFAULT_ROTATE_BYTES,
    VERBOSE_DATEFMT,
    VERBOSE_FMT,
    _describe_age,
    _resolve_level,
    _resolve_rotation,
    _ScopeFilter,
    _validate_rotation,
    add_file_handler,
    add_scoped_file_handler,
    configure_logging,
    current_scope_label,
    dedicated_file_logger,
    get_logger,
    scoped_logging,
)


class _ListHandler(logging.Handler):
    """In-memory handler capturing formatted messages, so property tests skip file I/O."""

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_plain_console_logs_to_stderr(capsys):
    configure_logging(console="plain")
    get_logger("demo").info("hello stderr")
    captured = capsys.readouterr()
    assert "hello stderr" in captured.err
    assert captured.out == ""


def test_rich_missing_falls_back_to_plain(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("rich"):
            raise ImportError(f"No module named {name!r}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    configure_logging(console="rich")
    handlers = logging.getLogger().handlers
    assert len(handlers) == 1
    assert type(handlers[0]) is logging.StreamHandler


def test_rich_console_uses_richhandler_when_rich_is_installed():
    """The ``else:`` branch of ``_make_console_handler`` — reachable only when rich really imports.

    ``test_rich_missing_falls_back_to_plain`` fakes the ImportError and so passes in both CI
    profiles; nothing else in this file reaches the RichHandler construction. Skipped on the
    ``bare`` matrix leg, which is the point: the two profiles cover different branches.
    """
    rich_logging = pytest.importorskip("rich.logging")
    configure_logging(console="rich")
    handlers = logging.getLogger().handlers
    assert len(handlers) == 1
    assert isinstance(handlers[0], rich_logging.RichHandler)


def test_rich_console_degrades_to_plain_when_rich_is_genuinely_absent():
    """The same fallback the monkeypatched test asserts, but with rich actually not installed.

    This is what the ``bare`` CI profile exercises: a real failed import at the real import site,
    rather than a faked one. Skipped on the ``rich`` leg.

    The skip guard deliberately checks ``find_spec("rich")``, not ``find_spec("rich.logging")``:
    ``find_spec`` on a dotted name imports each parent package to resolve the child, so when the
    parent is genuinely missing it raises ``ModuleNotFoundError`` instead of returning ``None`` —
    confirmed empirically (bare env): ``find_spec("rich")`` returns ``None``, but
    ``find_spec("rich.logging")`` raises. The finer-grained check would crash this test's skip
    guard on the very ``bare`` leg it exists to run on, so the coarser top-level check is correct,
    not merely a shortcut.
    """
    if importlib.util.find_spec("rich") is not None:
        pytest.skip("rich is installed; this test asserts the genuinely-absent path")
    configure_logging(console="rich")
    handlers = logging.getLogger().handlers
    assert len(handlers) == 1
    assert type(handlers[0]) is logging.StreamHandler


def test_rich_partial_import_failure_falls_back_to_plain(monkeypatch):
    """`_make_console_handler`'s ``try`` block imports ``rich.console`` then ``rich.logging`` in
    sequence; ``test_rich_missing_falls_back_to_plain`` fakes failure on the *first* import (any
    name starting with ``"rich"``), so the ``except ImportError`` catching a failure of the
    *second* import specifically — parent package present and importable, only the ``rich.logging``
    submodule import raising — was never exercised by any existing test.

    This is also the direct, code-level answer to whether "rich present but ``rich.logging``
    import fails" is a real gap: it is not a gap in the shipped fallback behaviour (this test
    proves that path is handled correctly), only in *which test's skip guard* would have run in
    that scenario — and that guard's own correctness is covered by the note above.
    """
    pytest.importorskip("rich.console")
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "rich.logging" or name.startswith("rich.logging."):
            raise ImportError(f"No module named {name!r}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    configure_logging(console="rich")
    handlers = logging.getLogger().handlers
    assert len(handlers) == 1
    assert type(handlers[0]) is logging.StreamHandler


def test_reconfigure_is_idempotent():
    configure_logging(console="plain")
    first = len(logging.getLogger().handlers)
    configure_logging(console="plain")
    assert len(logging.getLogger().handlers) == first == 1


def test_console_none_without_file_raises():
    with pytest.raises(ValueError, match="requires log_file"):
        configure_logging(console="none")


def test_log_file_parents_created_and_verbose_format(tmp_path):
    log_file = tmp_path / "a" / "b" / "run.log"
    configure_logging(console="none", log_file=log_file)
    get_logger("demo").info("to file")
    assert log_file.exists()
    assert re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} INFO\s+\w", _read(log_file))


def test_add_file_handler_captures_all_loggers(tmp_path):
    configure_logging(console="plain")
    log_file = tmp_path / "all.log"
    add_file_handler(log_file)
    get_logger("one").info("from one")
    get_logger("two").info("from two")
    contents = _read(log_file)
    assert "from one" in contents
    assert "from two" in contents


def test_scoped_handler_routes_only_matching_label(tmp_path):
    configure_logging(console="none", log_file=tmp_path / "root.log")
    file_a = tmp_path / "a.log"
    file_b = tmp_path / "b.log"
    add_scoped_file_handler(file_a, "a")
    add_scoped_file_handler(file_b, "b")
    logger = get_logger("demo")
    with scoped_logging("a"):
        logger.info("only-a")
    with scoped_logging("b"):
        logger.info("only-b")
    assert "only-a" in _read(file_a)
    assert "only-b" not in _read(file_a)
    assert "only-b" in _read(file_b)
    assert "only-a" not in _read(file_b)


def test_records_outside_scope_dropped(tmp_path):
    configure_logging(console="none", log_file=tmp_path / "root.log")
    scoped = tmp_path / "a.log"
    add_scoped_file_handler(scoped, "a")
    get_logger("demo").info("unscoped")
    assert scoped.exists()
    assert _read(scoped) == ""


def test_scope_carries_into_copied_context_thread(tmp_path):
    configure_logging(console="none", log_file=tmp_path / "root.log")
    scoped = tmp_path / "s.log"
    add_scoped_file_handler(scoped, "s")
    logger = get_logger("demo")

    def emit() -> None:
        logger.info("from worker thread")

    with scoped_logging("s"):
        ctx = copy_context()
    thread = threading.Thread(target=ctx.run, args=(emit,))
    thread.start()
    thread.join()
    assert "from worker thread" in _read(scoped)


def test_dedicated_logger_does_not_propagate(tmp_path, capsys):
    root_log = tmp_path / "root.log"
    configure_logging(console="plain")
    add_file_handler(root_log)
    usage_log = tmp_path / "usage.log"
    usage = dedicated_file_logger("usage", usage_log)
    usage.info("1200 characters")
    captured = capsys.readouterr()
    assert "1200 characters" in _read(usage_log)
    assert "1200 characters" not in _read(root_log)
    assert "1200 characters" not in captured.err


def test_dedicated_logger_reinit_single_handler(tmp_path):
    log_file = tmp_path / "usage.log"
    logger = dedicated_file_logger("usage", log_file)
    first = logger.handlers[0]
    dedicated_file_logger("usage", log_file)
    assert len(logger.handlers) == 1
    assert logger.handlers[0] is not first
    # FileHandler.close() drops its stream reference — the old handler is closed, not just detached.
    assert isinstance(first, logging.FileHandler)
    assert first.stream is None


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(outer=st.text(min_size=1), inner=st.text(min_size=1))
def test_scoped_label_set_reset_property(outer, inner):
    """The label is active inside the block and the prior value is restored on exit, nested too."""
    before = current_scope_label.get()
    with scoped_logging(outer):
        assert current_scope_label.get() == outer
        with scoped_logging(inner):
            assert current_scope_label.get() == inner
        assert current_scope_label.get() == outer
    assert current_scope_label.get() == before


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    events=st.lists(
        st.tuples(
            st.sampled_from(["a", "b"]),
            st.text(alphabet=st.characters(blacklist_categories=("Cs", "Cc")), min_size=1),
        ),
        max_size=20,
    )
)
def test_scope_routing_partition_property(events):
    """Uses in-memory capturing handlers (not files) so each example avoids per-example file I/O."""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    handlers: dict[str, _ListHandler] = {}
    try:
        for label in ("a", "b"):
            handler = _ListHandler()
            handler.addFilter(_ScopeFilter(label))
            root.addHandler(handler)
            handlers[label] = handler
        logger = get_logger("prop")
        for label, message in events:
            with scoped_logging(label):
                logger.info(message)
        for label in ("a", "b"):
            assert handlers[label].messages == [m for lbl, m in events if lbl == label]
    finally:
        for handler in handlers.values():
            root.removeHandler(handler)


# --- Boundary matrix additions ---------------------------------------------------------------


def test_verbose_fmt_and_datefmt_constants_pinned():
    """Byte-compatibility contract with the pre-promotion implementation — must not drift."""
    assert VERBOSE_FMT == "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    assert VERBOSE_DATEFMT == "%Y-%m-%d %H:%M:%S"


def test_current_scope_label_default_is_none():
    assert current_scope_label.get() is None


@pytest.mark.parametrize("bad_console", ["Rich", "PLAIN", "loud", ""])
def test_configure_logging_invalid_console_raises(bad_console):
    with pytest.raises(ValueError, match="console must be"):
        configure_logging(console=bad_console)


def test_configure_logging_invalid_level_raises():
    with pytest.raises(ValueError):
        configure_logging(level="not-a-level", console="plain")


def test_configure_logging_lowercase_level_accepted():
    configure_logging(level="debug", console="plain")
    assert logging.getLogger().level == logging.DEBUG


def test_add_file_handler_invalid_level_raises(tmp_path):
    with pytest.raises(ValueError):
        add_file_handler(tmp_path / "x.log", level="not-a-level")


def test_reconfigure_closes_old_file_handler(tmp_path):
    """basicConfig(force=True) must close the old handler, or Windows keeps the file locked."""
    log_file = tmp_path / "run.log"
    configure_logging(console="plain", log_file=log_file)
    first_file_handlers = [
        h for h in logging.getLogger().handlers if isinstance(h, logging.FileHandler)
    ]
    assert len(first_file_handlers) == 1
    old_handler = first_file_handlers[0]
    configure_logging(console="plain", log_file=log_file)
    assert old_handler.stream is None


def test_log_file_parent_is_file_raises(tmp_path):
    """Parent-as-file is an environment error and must surface, not be silently swallowed."""
    blocker = tmp_path / "blocker"
    blocker.write_text("i am a file, not a directory", encoding="utf-8")
    bad_log = blocker / "run.log"
    with pytest.raises((FileExistsError, NotADirectoryError)):
        add_file_handler(bad_log)


def test_unicode_log_file_path(tmp_path):
    log_file = tmp_path / "日本語" / "ログ.log"
    configure_logging(console="none", log_file=log_file)
    get_logger("demo").info("unicode message: café")
    assert log_file.exists()
    assert "unicode message" in _read(log_file)


def test_empty_string_label_is_distinct_scope(tmp_path):
    """label='' is falsy but must be treated as a real, distinct scope, not 'no active label'."""
    configure_logging(console="none", log_file=tmp_path / "root.log")
    empty_log = tmp_path / "empty.log"
    add_scoped_file_handler(empty_log, "")
    logger = get_logger("demo")
    logger.info("unscoped-dropped")
    with scoped_logging(""):
        logger.info("empty-label-admitted")
    contents = _read(empty_log)
    assert "empty-label-admitted" in contents
    assert "unscoped-dropped" not in contents


def test_nested_scoped_logging_routes_to_innermost_label(tmp_path):
    configure_logging(console="none", log_file=tmp_path / "root.log")
    file_a = tmp_path / "a.log"
    file_b = tmp_path / "b.log"
    add_scoped_file_handler(file_a, "a")
    add_scoped_file_handler(file_b, "b")
    logger = get_logger("demo")
    with scoped_logging("a"):
        logger.info("outer-a")
        with scoped_logging("b"):
            logger.info("inner-b")
        logger.info("outer-a-again")
    contents_a = _read(file_a)
    contents_b = _read(file_b)
    assert "outer-a" in contents_a
    assert "outer-a-again" in contents_a
    assert "inner-b" not in contents_a
    assert "inner-b" in contents_b


def test_add_scoped_file_handler_level_filters_below_threshold(tmp_path):
    configure_logging(console="none", log_file=tmp_path / "root.log")
    log_file = tmp_path / "warn.log"
    add_scoped_file_handler(log_file, "a", level="WARNING")
    logger = get_logger("demo")
    with scoped_logging("a"):
        logger.info("info-should-be-filtered")
        logger.warning("warn-should-pass")
    contents = _read(log_file)
    assert "warn-should-pass" in contents
    assert "info-should-be-filtered" not in contents


def test_concurrent_threads_different_scopes_no_cross_contamination(tmp_path):
    configure_logging(console="none", log_file=tmp_path / "root.log")
    file_a = tmp_path / "a.log"
    file_b = tmp_path / "b.log"
    add_scoped_file_handler(file_a, "a")
    add_scoped_file_handler(file_b, "b")
    logger = get_logger("concurrent-demo")
    barrier = threading.Barrier(2)

    def worker(label: str) -> None:
        barrier.wait()
        with scoped_logging(label):
            for i in range(50):
                logger.info(f"{label}-{i}")

    threads = [threading.Thread(target=worker, args=(lbl,)) for lbl in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    contents_a = _read(file_a)
    contents_b = _read(file_b)
    assert all(f"a-{i}" in contents_a for i in range(50))
    assert all(f"b-{i}" in contents_b for i in range(50))
    assert "b-0" not in contents_a
    assert "a-0" not in contents_b


def test_dedicated_logger_custom_fmt_applied(tmp_path):
    log_file = tmp_path / "usage.log"
    usage = dedicated_file_logger("usage-fmt", log_file, fmt="%(message)s | terse")
    usage.info("hello")
    assert _read(log_file).strip() == "hello | terse"


def test_two_dedicated_loggers_same_path_write_independently(tmp_path):
    log_file = tmp_path / "shared.log"
    logger_x = dedicated_file_logger("logger-x", log_file)
    logger_y = dedicated_file_logger("logger-y", log_file)
    logger_x.info("from-x")
    logger_y.info("from-y")
    contents = _read(log_file)
    assert "from-x" in contents
    assert "from-y" in contents


# --- Rotation --------------------------------------------------------------------------------


def _root_file_handler() -> logging.Handler:
    file_handlers = [h for h in logging.getLogger().handlers if isinstance(h, logging.FileHandler)]
    assert len(file_handlers) == 1
    return file_handlers[0]


def _open_via(
    entry: str, path: Path, rotate_bytes: int | None = None, backup_count: int | None = None
) -> logging.Handler:
    """Open a log file through one of the three size-limited entry points."""
    if entry == "configure_logging":
        configure_logging(
            console="none", log_file=path, rotate_bytes=rotate_bytes, backup_count=backup_count
        )
        return _root_file_handler()
    configure_logging(console="plain")
    if entry == "add_file_handler":
        return add_file_handler(path, rotate_bytes=rotate_bytes, backup_count=backup_count)
    return add_scoped_file_handler(
        path, "job", rotate_bytes=rotate_bytes, backup_count=backup_count
    )


_LIMITED_ENTRIES = ["configure_logging", "add_file_handler", "add_scoped_file_handler"]


@pytest.mark.parametrize("entry", _LIMITED_ENTRIES)
def test_log_file_is_size_limited_by_default(tmp_path, entry):
    handler = _open_via(entry, tmp_path / "run.log")
    assert isinstance(handler, RotatingFileHandler)
    assert (handler.maxBytes, handler.backupCount) == (DEFAULT_ROTATE_BYTES, DEFAULT_BACKUP_COUNT)


@pytest.mark.parametrize("entry", _LIMITED_ENTRIES)
@pytest.mark.parametrize("rotation", [{"rotate_bytes": 0}, {"rotate_bytes": 0, "backup_count": 0}])
def test_rotate_bytes_zero_opts_out_of_the_limit(tmp_path, entry, rotation):
    handler = _open_via(entry, tmp_path / "run.log", **rotation)
    assert type(handler) is logging.FileHandler


@pytest.mark.parametrize("entry", _LIMITED_ENTRIES)
def test_one_rotation_argument_takes_the_other_default(tmp_path, entry):
    handler = _open_via(entry, tmp_path / "bytes.log", rotate_bytes=1024)
    assert isinstance(handler, RotatingFileHandler)
    assert (handler.maxBytes, handler.backupCount) == (1024, DEFAULT_BACKUP_COUNT)
    handler = _open_via(entry, tmp_path / "count.log", backup_count=7)
    assert isinstance(handler, RotatingFileHandler)
    assert (handler.maxBytes, handler.backupCount) == (DEFAULT_ROTATE_BYTES, 7)


def _all_text(log_file: Path) -> str:
    return "".join(_read(p) for p in log_file.parent.glob(f"{log_file.name}*"))


def _log_lines(tag: str, count: int) -> list[str]:
    lines = [f"{tag}-{i:03d}-end" for i in range(count)]
    for line in lines:
        get_logger("demo").info(line)
    return lines


@pytest.mark.parametrize("blocked", ["run.log", "run.log.1", "run.log.2", "run.log.3"])
def test_blocked_rollover_keeps_every_record_and_resumes(tmp_path, monkeypatch, blocked):
    """A rename Windows would refuse, simulated so that every OS runs this."""
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=2000, backup_count=3)
    before = _log_lines("before", 140)  # about 7 KB: every backup is in use
    assert (tmp_path / "run.log.3").exists()

    def refuse_blocked(real):
        def move(self, target):
            if self.name == blocked:
                raise PermissionError(13, "held open", str(self))
            return real(self, target)

        return move

    with monkeypatch.context() as patched:
        patched.setattr(Path, "rename", refuse_blocked(Path.rename))
        patched.setattr(Path, "replace", refuse_blocked(Path.replace))
        during = _log_lines("during", 60)
    text = _all_text(log_file)
    assert [line for line in before + during if line not in text] == []

    after = _log_lines("after", 10)
    assert log_file.stat().st_size < 2000  # released: rolled over again
    assert not (tmp_path / "run.log.rolling").exists()
    assert after[-1] in _read(log_file)


def test_failed_reopen_after_rollover_does_not_kill_the_handler(tmp_path, monkeypatch):
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=500, backup_count=3)
    handler = _root_file_handler()
    monkeypatch.setattr(logging, "raiseExceptions", False)  # keep the reported error off stderr

    def refuse():
        monkeypatch.undo()
        raise PermissionError(13, "locked")

    _log_lines("before", 5)
    monkeypatch.setattr(handler, "_open", refuse)
    _log_lines("during", 10)  # the first rollover in here cannot reopen the file
    after = _log_lines("after", 3)
    text = _all_text(log_file)
    assert [line for line in after if line not in text] == []
    configure_logging(console="plain")  # closing the handler must not raise either


def test_log_held_open_by_a_reader_loses_nothing(tmp_path):
    """The real thing: on Windows the open reader blocks the rename; elsewhere it does not."""
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=2000, backup_count=9)
    before = _log_lines("before", 10)
    with log_file.open(encoding="utf-8"):
        during = _log_lines("during", 60)
    text = _all_text(log_file)
    assert [line for line in before + during if line not in text] == []


def test_rollover_interrupted_by_a_crash_is_finished_later(tmp_path):
    log_file = tmp_path / "run.log"
    (tmp_path / "run.log.rolling").write_text("from the dead process\n", encoding="utf-8")
    configure_logging(console="none", log_file=log_file, rotate_bytes=500, backup_count=3)
    _log_lines("x", 12)  # one rollover
    assert _read(tmp_path / "run.log.2") == "from the dead process\n"
    assert not (tmp_path / "run.log.rolling").exists()


def test_rollover_that_cannot_restore_the_live_file_keeps_it_for_later(tmp_path, monkeypatch):
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=500, backup_count=3)

    def refuse_rolling(real):
        def move(self, target):
            if self.name == "run.log.rolling":
                raise PermissionError(13, "held open", str(self))
            return real(self, target)

        return move

    with monkeypatch.context() as patched:
        patched.setattr(Path, "rename", refuse_rolling(Path.rename))
        patched.setattr(Path, "replace", refuse_rolling(Path.replace))
        during = _log_lines("during", 20)
    assert (tmp_path / "run.log.rolling").exists()
    after = _log_lines("after", 12)
    text = _all_text(log_file)
    assert [line for line in during + after if line not in text] == []
    assert not (tmp_path / "run.log.rolling").exists()


_SHORT_HISTORY = "log history is down to"


def _roll_away_a_backup(log_file: Path, age: timedelta, **options) -> list[str]:
    """Make the next rollover delete a backup last written ``age`` ago; return the new live file."""
    backup = log_file.with_name("run.log.1")
    backup.write_text("old\n", encoding="utf-8")
    written = time.time() - age.total_seconds()
    os.utime(backup, (written, written))
    log_file.write_text("x" * 1000 + "\n", encoding="utf-8")
    configure_logging(
        console="none", log_file=log_file, rotate_bytes=1000, backup_count=1, **options
    )
    get_logger("demo").info("next")
    return _read(log_file).splitlines()


@pytest.mark.parametrize(
    ("age", "options", "expected"),
    [
        (timedelta(hours=9, minutes=1), {}, "9 hours (expected 7 days)"),
        (timedelta(days=6, hours=23), {}, "6 days (expected 7 days)"),
        (timedelta(days=7, minutes=1), {}, None),
        (timedelta(days=-1), {}, None),  # the clock was set back
        (timedelta(hours=9), {"min_history": timedelta(0)}, None),
        (timedelta(hours=9), {"min_history": timedelta(hours=8)}, None),
        (timedelta(days=8, minutes=1), {"min_history": timedelta(days=30)}, "8 days (expected 30"),
    ],
)
def test_deleting_young_records_warns_in_the_new_file(tmp_path, age, options, expected):
    lines = _roll_away_a_backup(tmp_path / "run.log", age, **options)
    assert "next" in lines[-1]
    if expected is None:
        assert len(lines) == 1
    else:
        assert len(lines) == 2
        assert "WARNING genekit.logging: " + _SHORT_HISTORY in lines[0]
        assert expected in lines[0]


def test_short_history_warning_names_the_logger_that_wrote_most_text(tmp_path):
    """Counted by size, not by records: one huge message fills a file as well as many small ones."""
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=4000, backup_count=2)
    for _ in range(60):
        for _ in range(2):
            get_logger("chatty").info("x")
        if not log_file.with_name("run.log.2").exists():
            assert _SHORT_HISTORY not in _all_text(log_file)  # nothing deleted yet
        get_logger("flood").info("y" * 400)
    first = _read(log_file).splitlines()[0]
    share = re.search(r"logger 'flood' wrote (\d+)% of the text", first)
    assert share is not None
    assert 60 <= int(share[1]) < 100


def test_short_history_warning_reaches_a_scoped_file_above_its_level(tmp_path):
    log_file = tmp_path / "job.log"
    configure_logging(console="plain")
    add_scoped_file_handler(log_file, "job", "ERROR", rotate_bytes=500, backup_count=1)
    with scoped_logging("job"):
        for _ in range(30):
            get_logger("demo").error("z" * 80)
    assert _SHORT_HISTORY in _read(log_file).splitlines()[0]


@pytest.mark.parametrize("entry", _LIMITED_ENTRIES)
def test_negative_min_history_raises_before_creating_anything(tmp_path, entry):
    log_file = tmp_path / "not-yet" / "run.log"
    bad = timedelta(seconds=-1)
    with pytest.raises(ValueError, match="min_history must be >= 0"):
        if entry == "configure_logging":
            configure_logging(log_file=log_file, min_history=bad)
        elif entry == "add_file_handler":
            add_file_handler(log_file, min_history=bad)
        else:
            add_scoped_file_handler(log_file, "job", min_history=bad)
    assert not log_file.parent.exists()


def test_short_history_warning_after_a_crash_dates_the_newest_deleted_record(tmp_path):
    """Finishing a dead process's rollover deletes two files; the younger one sets the age."""
    leftover = tmp_path / "run.log.rolling"
    leftover.write_text("from the dead process", encoding="utf-8")
    written = time.time() - timedelta(hours=2, minutes=1).total_seconds()
    os.utime(leftover, (written, written))
    lines = _roll_away_a_backup(tmp_path / "run.log", timedelta(days=30))
    assert "2 hours (expected 7 days)" in lines[0]


def test_unformattable_records_are_not_credited_to_their_logger(tmp_path, monkeypatch):
    monkeypatch.setattr(logging, "raiseExceptions", False)  # keep the reported error off stderr
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=2000, backup_count=1)
    for _ in range(40):
        get_logger("writer").info("y" * 300)
        for _ in range(5):
            get_logger("broken").info("%d", "not a number")
    assert "logger 'writer' wrote " in _read(log_file).splitlines()[0]


def test_short_history_share_starts_again_after_each_rollover(tmp_path):
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=4000, backup_count=1)
    for _ in range(100):
        get_logger("earlier").info("y" * 300)
    for _ in range(100):
        get_logger("later").info("y" * 300)
    assert "logger 'later' wrote " in _read(log_file).splitlines()[0]


def test_dropped_backup_that_cannot_be_deleted_loses_no_record(tmp_path, monkeypatch):
    """The last step of a rollover fails after every file has already moved."""
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=2000, backup_count=2)
    real = Path.unlink

    def refuse(self, missing_ok=False):
        if self.name == "run.log.dropped":
            raise PermissionError(13, "held open", str(self))
        real(self, missing_ok=missing_ok)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "unlink", refuse)
        _log_lines("before", 140)
        recent = _log_lines("during", 30)  # less than the live file and backups hold
    recent += _log_lines("after", 10)
    text = _all_text(log_file)
    assert [line for line in recent if line not in text] == []
    assert log_file.stat().st_size < 2000


@pytest.mark.parametrize("entry", _LIMITED_ENTRIES)
def test_min_history_zero_silences_the_warning_through_every_entry(tmp_path, entry):
    log_file = tmp_path / "run.log"
    options = {"rotate_bytes": 500, "backup_count": 1, "min_history": timedelta(0)}
    if entry == "configure_logging":
        configure_logging(console="none", log_file=log_file, **options)
    else:
        configure_logging(console="plain")
        if entry == "add_file_handler":
            add_file_handler(log_file, **options)
        else:
            add_scoped_file_handler(log_file, "job", **options)
    with scoped_logging("job"):
        _log_lines("x", 60)
    assert log_file.with_name("run.log.1").exists()
    assert _SHORT_HISTORY not in _all_text(log_file)


@given(seconds=st.floats(min_value=0, max_value=1e9))
def test_describe_age_property(seconds):
    """Never overstates the age, and rounding never hides more than half of what it shows."""
    text = _describe_age(seconds)
    if text == "under 2 minutes":
        assert seconds < 120
        return
    number, unit = text.split()
    shown = int(number) * {"days": 86_400, "hours": 3_600, "minutes": 60}[unit]
    assert int(number) >= 2
    assert shown <= seconds < shown * 1.5


def test_dedicated_file_logger_is_never_rotated(tmp_path):
    """Its files are trails the caller may read back, so the default limit must not reach them."""
    logger = dedicated_file_logger("trail", tmp_path / "trail.log")
    assert [type(h) for h in logger.handlers] == [logging.FileHandler]


@given(
    rotate_bytes=st.none() | st.integers(min_value=-10, max_value=10**9),
    backup_count=st.none() | st.integers(min_value=-10, max_value=10**6),
)
def test_resolve_rotation_property(rotate_bytes, backup_count):
    """Explicit values survive, omitted ones get a default, and only 0 bytes means no limit."""
    try:
        resolved = _resolve_rotation(rotate_bytes, backup_count)
    except ValueError:
        assert (rotate_bytes or 0) < 0 or backup_count is not None
        return
    assert _rotation_is_valid(*resolved)
    assert rotate_bytes in (None, resolved[0])
    assert backup_count in (None, resolved[1])
    assert (resolved[0] == 0) == (rotate_bytes == 0)


def test_configure_logging_rotating_handler_wired(tmp_path):
    configure_logging(
        console="none", log_file=tmp_path / "run.log", rotate_bytes=1024, backup_count=3
    )
    handler = _root_file_handler()
    assert isinstance(handler, RotatingFileHandler)
    assert handler.maxBytes == 1024
    assert handler.backupCount == 3


def test_configure_logging_rotation_actually_rolls_over(tmp_path):
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=512, backup_count=2)
    logger = get_logger("rot-demo")
    for i in range(200):
        logger.info(f"line {i} padded to force the file past the 512-byte rollover threshold")
    assert log_file.exists()
    assert (tmp_path / "run.log.1").exists()  # at least one backup produced
    backups = list(tmp_path.glob("run.log.*"))
    assert len(backups) <= 2  # backup_count caps retained backups


def test_configure_logging_negative_rotate_bytes_raises(tmp_path):
    with pytest.raises(ValueError, match="rotate_bytes must be >= 0"):
        configure_logging(console="none", log_file=tmp_path / "run.log", rotate_bytes=-1)


def test_configure_logging_negative_backup_count_raises(tmp_path):
    with pytest.raises(ValueError, match="backup_count must be >= 0"):
        configure_logging(
            console="none", log_file=tmp_path / "run.log", rotate_bytes=1024, backup_count=-1
        )


def test_configure_logging_backup_count_with_limit_off_raises(tmp_path):
    with pytest.raises(ValueError, match="backup_count > 0 requires rotate_bytes"):
        configure_logging(
            console="none", log_file=tmp_path / "run.log", rotate_bytes=0, backup_count=3
        )


def test_configure_logging_rotation_without_log_file_raises():
    with pytest.raises(ValueError, match="rotate_bytes > 0 requires log_file"):
        configure_logging(console="plain", rotate_bytes=1024, backup_count=3)
    with pytest.raises(ValueError, match="backup_count > 0 requires log_file"):
        configure_logging(console="plain", backup_count=3)
    with pytest.raises(ValueError, match="rotate_bytes must be >= 0"):
        configure_logging(console="plain", rotate_bytes=-1)
    configure_logging(console="plain", rotate_bytes=0, backup_count=0)  # nothing to limit
    configure_logging(console="plain", backup_count=0)


def test_configure_logging_rotate_bytes_positive_backup_zero_raises(tmp_path):
    """rotate_bytes>0 with backup_count=0 cannot bound the file (stdlib reopens in append mode),
    so it is rejected rather than silently growing unbounded."""
    with pytest.raises(ValueError, match="rotate_bytes > 0 requires backup_count"):
        configure_logging(
            console="none", log_file=tmp_path / "run.log", rotate_bytes=256, backup_count=0
        )


def test_add_file_handler_rotating(tmp_path):
    configure_logging(console="plain")
    log_file = tmp_path / "extra.log"
    handler = add_file_handler(log_file, rotate_bytes=2048, backup_count=1)
    assert isinstance(handler, RotatingFileHandler)
    assert handler.maxBytes == 2048
    assert handler.backupCount == 1


def test_add_file_handler_backup_count_with_limit_off_raises(tmp_path):
    with pytest.raises(ValueError, match="backup_count > 0 requires rotate_bytes"):
        add_file_handler(tmp_path / "x.log", rotate_bytes=0, backup_count=2)


def test_add_file_handler_negative_rotate_bytes_raises(tmp_path):
    """Matrix cell distinct from configure_logging's own negative-value tests: add_file_handler
    has its own call site into _validate_rotation and needs its own coverage."""
    with pytest.raises(ValueError, match="rotate_bytes must be >= 0"):
        add_file_handler(tmp_path / "x.log", rotate_bytes=-1)


def test_add_file_handler_negative_backup_count_raises(tmp_path):
    with pytest.raises(ValueError, match="backup_count must be >= 0"):
        add_file_handler(tmp_path / "x.log", rotate_bytes=10, backup_count=-1)


def test_rotate_bytes_smaller_than_single_message_still_written(tmp_path):
    """rotate_bytes smaller than one message's rendered size must still land the message, not
    drop or corrupt it -- shouldRollover fires against an empty file before the first write
    completes."""
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=1, backup_count=1)
    get_logger("tiny-threshold-demo").info("this single message exceeds the 1-byte threshold")
    assert "this single message exceeds the 1-byte threshold" in _read(log_file)


def test_add_file_handler_rotate_bytes_positive_backup_zero_raises(tmp_path):
    """The reject-half-configured-rotation rule holds through add_file_handler's own call site."""
    with pytest.raises(ValueError, match="rotate_bytes > 0 requires backup_count"):
        add_file_handler(tmp_path / "x.log", rotate_bytes=256, backup_count=0)


def test_concurrent_writes_trigger_rotation_no_message_loss(tmp_path):
    """Race-condition matrix cell for the rotation path specifically (existing concurrency tests
    only cover scope routing, not rollover). stdlib Handler.emit is guarded by a lock shared
    across shouldRollover/doRollover/emit, so concurrent same-process writers should neither lose
    nor corrupt messages across a rollover boundary.

    backup_count is sized generously above what 400 short messages need (~23KB of text against
    ~43KB of retained capacity) so every message should still be retained somewhere across the
    base file + backups; this isolates "did locking lose/corrupt a message" from "did retention
    legitimately evict it", which a smaller backup_count would conflate.
    """
    log_file = tmp_path / "run.log"
    configure_logging(console="none", log_file=log_file, rotate_bytes=2048, backup_count=20)
    logger = get_logger("concurrent-rot-demo")
    n_threads = 4
    n_msgs = 100
    barrier = threading.Barrier(n_threads)

    def worker(tid: int) -> None:
        barrier.wait()
        for i in range(n_msgs):
            logger.info(f"t{tid}-m{i}")

    threads = [threading.Thread(target=worker, args=(tid,)) for tid in range(n_threads)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    all_text = log_file.read_text(encoding="utf-8")
    for path in tmp_path.glob("run.log.*"):
        all_text += path.read_text(encoding="utf-8")
    for tid in range(n_threads):
        for i in range(n_msgs):
            assert f"t{tid}-m{i}" in all_text


@pytest.mark.parametrize(
    ("rotate_bytes", "backup_count"),
    [(0, 0), (1, 1), (1024, 5), (999_999_999, 100)],
)
def test_validate_rotation_accepts_valid_combos(rotate_bytes, backup_count):
    assert _validate_rotation(rotate_bytes, backup_count) is None


def _rotation_is_valid(rotate_bytes: int, backup_count: int) -> bool:
    """Independent spec oracle: rotation is coherent iff both bounds are non-negative and the two
    knobs agree on whether rotation is on (both positive) or off (both zero). Deliberately phrased
    as one boolean expression, not as a copy of the implementation's sequential branches, so a
    shared conceptual slip in the rule cannot pass through both."""
    both_nonnegative = rotate_bytes >= 0 and backup_count >= 0
    rotation_agrees = (rotate_bytes > 0) == (backup_count > 0)
    return both_nonnegative and rotation_agrees


@given(
    rotate_bytes=st.integers(min_value=-(10**9), max_value=10**9),
    backup_count=st.integers(min_value=-(10**9), max_value=10**9),
)
def test_validate_rotation_property(rotate_bytes, backup_count):
    """_validate_rotation raises iff the combo is invalid; otherwise returns None."""
    expected_valid = _rotation_is_valid(rotate_bytes, backup_count)
    if expected_valid:
        assert _validate_rotation(rotate_bytes, backup_count) is None
    else:
        with pytest.raises(ValueError):
            _validate_rotation(rotate_bytes, backup_count)


def _call_with_bad_level(entry: str, log_file: Path, rotate_bytes: int | None = None) -> None:
    """Invoke one public entry point that opens ``log_file`` with an unknown level."""
    if entry == "add_file_handler":
        add_file_handler(log_file, level="nope", rotate_bytes=rotate_bytes)
    elif entry == "add_scoped_file_handler":
        add_scoped_file_handler(log_file, "lbl", level="nope")
    else:
        configure_logging(
            level="nope", console="none", log_file=log_file, rotate_bytes=rotate_bytes
        )


_FILE_ENTRY_POINTS = ["add_file_handler", "add_scoped_file_handler", "configure_logging"]


@pytest.mark.parametrize("entry", _FILE_ENTRY_POINTS)
def test_invalid_level_creates_no_directory_or_file(tmp_path, entry):
    """Level is resolved before mkdir/open: a bad name must not leak a dir or an open file."""
    log_file = tmp_path / "not-yet" / "deeper" / "run.log"
    with pytest.raises(ValueError, match="Unknown level"):
        _call_with_bad_level(entry, log_file)
    assert not (tmp_path / "not-yet").exists()


@pytest.mark.parametrize("entry", ["add_file_handler", "configure_logging"])
def test_invalid_level_beats_invalid_rotation_with_no_side_effects(tmp_path, entry):
    """Level error is raised first even when rotation args are also bad."""
    log_file = tmp_path / "not-yet" / "run.log"
    with pytest.raises(ValueError, match="Unknown level"):
        _call_with_bad_level(entry, log_file, rotate_bytes=-1)
    assert not (tmp_path / "not-yet").exists()


@pytest.mark.parametrize("with_log_file", [False, True])
def test_configure_logging_invalid_level_leaves_root_untouched(tmp_path, with_log_file):
    """basicConfig(force=True) must not run for a bad level: old handlers stay open."""
    old_file = tmp_path / "old.log"
    configure_logging("WARNING", console="plain", log_file=old_file)
    root = logging.getLogger()
    handlers_before = list(root.handlers)
    file_handler = next(h for h in handlers_before if isinstance(h, logging.FileHandler))
    new_file = tmp_path / "sub" / "new.log" if with_log_file else None
    with pytest.raises(ValueError, match="Unknown level"):
        configure_logging("nope", console="plain", log_file=new_file)
    assert root.handlers == handlers_before
    assert root.level == logging.WARNING
    assert file_handler.stream is not None
    assert not (tmp_path / "sub").exists()


@pytest.mark.parametrize("bad", ["", " INFO ", "10", "Level 10", "ß"])
def test_resolve_level_rejects_non_names(bad):
    with pytest.raises(ValueError, match="Unknown level"):
        _resolve_level(bad)


def test_resolve_level_accepts_stdlib_aliases():
    assert _resolve_level("warn") == logging.WARNING
    assert _resolve_level("Fatal") == logging.CRITICAL
    assert _resolve_level("notset") == logging.NOTSET


def test_resolve_level_resolves_custom_registered_name(monkeypatch):
    # Swap in copies of the stdlib's global registries so addLevelName leaves nothing behind.
    monkeypatch.setattr(logging, "_nameToLevel", dict(logging._nameToLevel))
    monkeypatch.setattr(logging, "_levelToName", dict(logging._levelToName))
    logging.addLevelName(25, "NOTICE")
    assert _resolve_level("notice") == 25
    assert _resolve_level("NOTICE") == 25


@given(text=st.text(max_size=20))
def test_resolve_level_property_matches_registry_or_raises(text):
    """Returns the registry value for text.upper() when registered, otherwise ValueError."""
    expected = logging._nameToLevel.get(text.upper())
    if expected is None:
        with pytest.raises(ValueError, match="Unknown level"):
            _resolve_level(text)
    else:
        assert _resolve_level(text) == expected


@given(
    name=st.sampled_from(
        ["DEBUG", "INFO", "WARN", "WARNING", "ERROR", "FATAL", "CRITICAL", "NOTSET"]
    ),
    flips=st.lists(st.booleans(), min_size=8, max_size=8),
)
def test_resolve_level_known_names_case_insensitive_property(name, flips):
    mixed = "".join(
        c.lower() if flip else c.upper() for c, flip in zip(name.ljust(8, "_"), flips, strict=True)
    ).rstrip("_")
    assert _resolve_level(mixed) == logging._nameToLevel[name]


@pytest.mark.parametrize("entry", _LIMITED_ENTRIES)
def test_invalid_rotation_leaves_no_directory_and_root_untouched(tmp_path, entry):
    configure_logging("WARNING", console="plain", log_file=tmp_path / "old.log")
    root = logging.getLogger()
    before = list(root.handlers)
    old_handler = _root_file_handler()
    assert isinstance(old_handler, logging.FileHandler)
    log_file = tmp_path / "not-yet" / "run.log"
    with pytest.raises(ValueError, match="backup_count > 0 requires rotate_bytes"):
        if entry == "configure_logging":
            configure_logging(log_file=log_file, rotate_bytes=0, backup_count=1)
        elif entry == "add_file_handler":
            add_file_handler(log_file, rotate_bytes=0, backup_count=1)
        else:
            add_scoped_file_handler(log_file, "job", rotate_bytes=0, backup_count=1)
    assert not (tmp_path / "not-yet").exists()
    assert root.handlers == before
    assert root.level == logging.WARNING
    assert old_handler.stream is not None


@pytest.mark.parametrize("entry", _LIMITED_ENTRIES)
def test_oversized_existing_log_is_kept_on_open_and_moved_to_backup_on_write(tmp_path, entry):
    """Upgrading onto a file that grew past the limit must not truncate it."""
    log_file = tmp_path / "run.log"
    old = "old record\n" * 100
    log_file.write_text(old, encoding="utf-8")
    _open_via(entry, log_file, rotate_bytes=256)
    assert _read(log_file) == old
    with scoped_logging("job"):
        get_logger("demo").warning("new record")
    assert _read(tmp_path / "run.log.1") == old
    assert "new record" in _read(log_file)


def test_scoped_handlers_keep_routing_by_label_across_rollover(tmp_path):
    configure_logging(console="plain")
    for label in ("a", "b"):
        add_scoped_file_handler(tmp_path / f"{label}.log", label, rotate_bytes=200)
    logger = get_logger("demo")
    for i in range(12):
        for label in ("a", "b"):
            with scoped_logging(label):
                logger.info(f"from-{label}-{i}")
    for label, other in (("a", "b"), ("b", "a")):
        assert (tmp_path / f"{label}.log.1").exists()
        text = "".join(_read(p) for p in tmp_path.glob(f"{label}.log*"))
        assert f"from-{label}-11" in text
        assert f"from-{other}-" not in text
