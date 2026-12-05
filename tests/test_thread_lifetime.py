"""Regression tests for QThread object lifetime.

Background: the packaged app aborted with Windows exception code
0xC0000409 (``abort()``). The crash dump showed the Qt fatal message
``QThread: Destroyed while thread '%ls' is still running`` reached through
``QThread::~QThread`` -> ``QMessageLogger::fatal`` -> ``abort()``. Qt cannot
recover from that condition, so *any* code path that lets the last reference
to a running QThread go away — or that schedules ``deleteLater()`` on one —
is a crash rather than a warning.

Qt 6 changed the *symptom*, not the rule. ``~QThread`` now waits for a thread
in state ``Finishing`` instead of calling ``qFatal``, and that wait deadlocks
under CPython: the deferred delete of a worker that lives in the QThread is
executed by ``QThreadPrivate::finish()`` (in the finishing thread, holding the
QThread's mutex) and destroying its sip wrapper needs the GIL, while the GUI
thread destroying the QThread holds the GIL and waits for that mutex. The
window simply freezes — "Not Responding", 0 % CPU, no traceback, no dump. The
flush happens as soon as a nested event loop pumps events (a modal message box,
or ``DoDragDrop`` while dragging a batch row), which is why it looked random.
"""

import os
import re
import time
import weakref

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("WOL_HEADLESS", "1")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QObject, QThread, pyqtSignal  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from wol_app import app_core  # noqa: E402
from wol_app import host_service_installer as hsi  # noqa: E402
from wol_app.app_core import release_finished_thread, retire_thread  # noqa: E402
from wol_app.config import ConfigManager  # noqa: E402
from wol_app.translations import Translations  # noqa: E402

WOL_APP_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "wol_app")


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _translations():
    Translations().load("de")


@pytest.fixture(autouse=True)
def _clean_retirement_registry():
    """Keep the process-wide retirement registry per-test."""
    app_core._retiring.clear()
    yield
    for entry in app_core._retiring:
        entry["thread"] = entry["worker"] = None
    app_core._retiring.clear()


def parked() -> list:
    """Objects whose destruction ``retire_thread()`` is still postponing."""
    return [e["thread"] for e in app_core._retiring]


def pump(app, seconds: float = 0.5) -> None:
    """Spin the event loop for a while (a modal message box does the same)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)


# ── host service installer: holder released while the thread runs ──────────

class TrackedHolder(dict):
    """Dict that records every QThread released while it was still running."""

    def __init__(self):
        super().__init__()
        self.released_while_running = []

    def pop(self, key, *args):
        obj = self.get(key)
        if isinstance(obj, QThread) and obj.isRunning():
            self.released_while_running.append(obj)
        return super().pop(key, *args)


class _SlowWorker(QObject):
    """Emits ``finished`` and then keeps its thread's event loop alive.

    Real installs behave the same way: ``run()`` emits ``finished`` as its
    last statement, so the worker thread is still running (it only exits on
    the ``quit()`` posted from the GUI thread) while the GUI-side handler —
    which opens a modal ``QMessageBox`` — runs.
    """

    finished = pyqtSignal(str, str)

    def __init__(self, action: str, texts: dict) -> None:
        super().__init__()
        self.action = action

    def run(self) -> None:
        self.finished.emit("2.4.0", "")
        time.sleep(0.3)


def test_privileged_action_never_releases_a_running_thread(qapp, monkeypatch):
    """The holder must keep the QThread alive until it has actually finished."""
    monkeypatch.setattr(hsi, "make_worker_class", lambda: _SlowWorker)

    holder = TrackedHolder()
    results = []

    def on_result(outcome: str, message: str) -> None:
        # Stand-in for QMessageBox.information(): spins a nested event loop.
        pump(qapp, 0.6)
        results.append((outcome, message))

    hsi.run_privileged_action("install", {}, on_result, holder)
    pump(qapp, 1.5)

    assert holder.released_while_running == [], (
        "QThread was released from the holder while still running")
    assert dict(holder) == {}, "holder was not cleaned up after finishing"
    assert results == [("2.4.0", "")]


# ── views: stale ``finished`` handlers must not touch the current thread ───

class _SlotRecorder:
    """Stands in for ``QThread.finished`` so the test picks delivery time."""

    def __init__(self):
        self.slots = []

    def connect(self, slot) -> None:
        self.slots.append(slot)


class FakeThread(QThread):
    """QThread whose lifecycle the test controls completely."""

    def __init__(self):
        super().__init__()
        self.running = True
        # Shadows QThread.finished: nothing is delivered until deliver_finished().
        self.finished = _SlotRecorder()

    def start(self, priority=None) -> None:
        self.running = True

    def isRunning(self) -> bool:  # noqa: N802
        return self.running

    def isFinished(self) -> bool:  # noqa: N802
        return not self.running

    def quit(self) -> None:
        pass

    def wait(self, msecs: int = -1) -> bool:
        self.running = False
        return True

    def deliver_finished(self) -> None:
        """Deliver the queued ``finished`` signal to every connected slot."""
        self.running = False
        for slot in list(self.finished.slots):
            slot()


class FakeStatusWorker(QObject):
    finished = pyqtSignal(list)
    progress = pyqtSignal(str, int, int)

    def __init__(self, engine=None):
        super().__init__()

    def run(self) -> None:
        pass

    def cancel(self) -> None:
        pass


@pytest.fixture
def devices_view(qapp, tmp_path, monkeypatch):
    from wol_app.views import devices_view as dv

    threads: list[FakeThread] = []

    def make_thread() -> FakeThread:
        thread = FakeThread()
        threads.append(thread)
        return thread

    # refresh_statuses() is skipped in headless mode; the test drives the
    # threading bookkeeping itself, so no real worker/ping is started.
    monkeypatch.setattr(dv, "HEADLESS_MODE", False)
    monkeypatch.setattr(dv, "QThread", make_thread)
    monkeypatch.setattr(dv, "StatusWorker", FakeStatusWorker)

    view = dv.DevicesView(ConfigManager(str(tmp_path / "devices.json")))
    yield view, threads
    view.cancel_workers()


def test_stale_finished_handler_does_not_release_current_sweep(devices_view):
    """A finished sweep must not tear down the sweep that replaced it.

    ``QThread.finished`` is emitted from the worker thread and delivered to
    the GUI thread as a *queued* event, so it can be delivered after a newer
    sweep already took over the view attribute. The old handler read
    ``self._status_thread`` at call time and tore down the running thread —
    Qt then aborted the process.
    """
    view, threads = devices_view

    view.refresh_statuses()
    first = threads[0]
    first.running = False        # thread ended; queued handler not delivered

    view.refresh_statuses()      # a second sweep takes over
    second = threads[1]
    assert view._status_thread is second

    first.deliver_finished()     # the stale handler runs now
    assert parked() == [first], (
        "stale finished handler did not retire exactly the finished sweep")
    assert view._status_thread is second, (
        "stale finished handler cleared the attribute of the current sweep")

    second.deliver_finished()
    assert parked() == [first, second]
    assert view._status_thread is None


# ── the shared helper itself ───────────────────────────────────────────────

class _Owner:
    def __init__(self):
        self.thread = None


def test_release_finished_thread_only_clears_the_current_attribute():
    owner = _Owner()
    old, current = FakeThread(), FakeThread()

    owner.thread = old
    assert release_finished_thread(owner, "thread", old) is True
    assert owner.thread is None
    assert parked() == [old]

    # A stale handler for `old` must leave the running `current` untouched.
    owner.thread = current
    assert release_finished_thread(owner, "thread", old) is False
    assert owner.thread is current
    assert parked() == [old, old]      # `old` retired again, `current` not

    assert release_finished_thread(owner, "thread", current) is True
    assert owner.thread is None
    assert parked()[-1] is current


# ── retirement: no deleteLater(), wait for isFinished() ────────────────────

def test_release_retired_threads_frees_only_finished_threads():
    """A parked thread is freed once it ended — never while it is running."""
    running, done = FakeThread(), FakeThread()
    done.running = False

    retire_thread(running)
    retire_thread(done)

    assert app_core.release_retired_threads() == 1
    assert parked() == [running]

    running.running = False
    assert app_core.release_retired_threads() == 1
    assert parked() == []


class _BriefThread(QThread):
    """Real OS thread that ends shortly after start()."""

    def run(self) -> None:  # noqa: N802 (Qt naming)
        time.sleep(0.05)


def test_retirement_keeps_the_wrapper_alive_until_the_thread_ends(qapp):
    """The registry, not the view, holds the reference until the thread ends.

    Letting the last reference go while the OS thread runs is what Qt has
    always punished — with ``qFatal``/``abort()`` in older versions, and by
    waiting forever for a thread that can no longer finish in Qt 6.
    """
    thread = _BriefThread()
    ref = weakref.ref(thread)
    thread.start()
    retire_thread(thread)
    del thread                        # only the registry keeps it alive now

    assert ref() is not None, "retired thread was collected while running"

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and ref() is not None:
        pump(qapp, 0.05)              # lets the polling timer do the release
    assert ref() is None, "retired thread was never released"


# ── source-wide guard: the lethal wiring must stay gone ────────────────────

_LETHAL = re.compile(r"\b\w*(?:thread|worker)\w*\.deleteLater\b")


def test_no_thread_or_moved_worker_is_scheduled_for_delete_later():
    """No QThread — and no QObject moved into one — may use ``deleteLater()``.

    Qt delivers such a deferred delete inside ``QThreadPrivate::finish()``,
    i.e. in the finishing thread while it holds the QThread's mutex, where
    releasing the sip wrapper needs the GIL. The GUI thread destroying the
    QThread then blocks on that mutex while holding the GIL: the application
    freezes (see the module docstring). Use ``app_core.retire_thread()``.
    """
    offenders = []
    for root, _dirs, files in os.walk(WOL_APP_DIR):
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            with open(path, encoding="utf-8") as fh:
                for lineno, line in enumerate(fh, 1):
                    code = line.split("#", 1)[0]
                    if _LETHAL.search(code):
                        offenders.append(
                            f"{os.path.relpath(path, WOL_APP_DIR)}:{lineno}: "
                            f"{code.strip()}")
    assert offenders == [], "deleteLater() on a QThread/worker:\n" + "\n".join(
        offenders)
