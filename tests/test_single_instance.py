"""Tests for the single-instance lock (wol_app/single_instance.py).

The lock itself (QLockFile + QLocalServer/QLocalSocket) works offscreen;
only the module-level HEADLESS_MODE shortcut is patched where needed.
Each test uses its own tmp config file, so lock/socket names never clash.
"""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("WOL_HEADLESS", "1")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QLockFile  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import wol_app.single_instance as single_instance  # noqa: E402
from wol_app.config import ConfigManager  # noqa: E402
from wol_app.single_instance import (  # noqa: E402
    SingleInstanceGuard,
    _NoopGuard,
    ensure_primary_instance,
    instance_key,
)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def config(tmp_path):
    return ConfigManager(config_path=str(tmp_path / "config.json"))


@pytest.fixture()
def locking(qapp, monkeypatch):
    """Disable the headless bypass so the real lock path runs."""
    monkeypatch.setattr(single_instance, "HEADLESS_MODE", False)
    yield


class TestInstanceKey:
    def test_stable_and_path_specific(self, tmp_path):
        a = tmp_path / "a.json"
        b = tmp_path / "b.json"
        assert instance_key(a) == instance_key(str(a))
        assert instance_key(a) != instance_key(b)
        assert len(instance_key(a)) == 16


class TestBypasses:
    def test_headless_returns_noop(self, qapp, config, monkeypatch):
        # Patch explicitly — other test modules may have imported app_core
        # before WOL_HEADLESS was set, making the import-time value False.
        monkeypatch.setattr(single_instance, "HEADLESS_MODE", True)
        guard = ensure_primary_instance(qapp, config)
        assert isinstance(guard, _NoopGuard)

    def test_allow_multiple_returns_noop(self, qapp, config, locking):
        config.set_allow_multiple_instances(True)
        guard = ensure_primary_instance(qapp, config)
        assert isinstance(guard, _NoopGuard)
        # Even repeatedly — no lock is ever taken.
        assert isinstance(ensure_primary_instance(qapp, config), _NoopGuard)


class TestPrimarySecondary:
    def test_first_launch_is_primary(self, qapp, config, locking):
        guard = ensure_primary_instance(qapp, config)
        try:
            assert isinstance(guard, SingleInstanceGuard)
            lock_path = config.config_path.parent / (
                f"instance-{instance_key(config.config_path)}.lock")
            assert lock_path.exists()
        finally:
            guard.release()

    def test_second_launch_defers_and_raises(
            self, qapp, config, locking):
        primary = ensure_primary_instance(qapp, config)
        try:
            fired: list[int] = []
            primary.set_raise_handler(lambda: fired.append(1))

            second = ensure_primary_instance(qapp, config)
            assert second is None  # caller must exit
            for _ in range(50):
                qapp.processEvents()
                if fired:
                    break
            assert fired == [1]
        finally:
            primary.release()

    def test_different_configs_run_in_parallel(
            self, qapp, config, tmp_path, locking):
        other = ConfigManager(config_path=str(tmp_path / "other" / "config.json"))
        g1 = ensure_primary_instance(qapp, config)
        g2 = ensure_primary_instance(qapp, other)
        try:
            assert isinstance(g1, SingleInstanceGuard)
            assert isinstance(g2, SingleInstanceGuard)
        finally:
            g1.release()
            g2.release()

    def test_release_frees_the_lock(self, qapp, config, locking):
        guard = ensure_primary_instance(qapp, config)
        lock_path = config.config_path.parent / (
            f"instance-{instance_key(config.config_path)}.lock")
        guard.release()
        # A fresh lock can be acquired immediately after release.
        probe = QLockFile(str(lock_path))
        assert probe.tryLock(0)
        probe.unlock()

    def test_release_is_idempotent(self, qapp, config, locking):
        guard = ensure_primary_instance(qapp, config)
        guard.release()
        guard.release()

    def test_about_to_quit_releases(self, qapp, config, locking):
        guard = ensure_primary_instance(qapp, config)
        lock_path = config.config_path.parent / (
            f"instance-{instance_key(config.config_path)}.lock")
        qapp.aboutToQuit.emit()
        probe = QLockFile(str(lock_path))
        assert probe.tryLock(0)
        probe.unlock()


class _FakeConn:
    """QLocalSocket stand-in capturing what the primary answers."""

    def __init__(self):
        self.written = b""

    def write(self, data):
        self.written += bytes(data)
        return len(data)

    def waitForBytesWritten(self, msecs):  # noqa: N802 (Qt naming)
        return True


class _FakeReplySock:
    """QLocalSocket stand-in with scripted reply availability."""

    def __init__(self, payload, readable=True):
        self._payload = payload
        self._readable = readable

    def waitForReadyRead(self, msecs):  # noqa: N802 (Qt naming)
        return self._readable

    def readAll(self):  # noqa: N802 (Qt naming)
        return self._payload


class TestRaiseReplyHandoff:
    """Windows foreground fix: the primary answers ``RAISED <hex-hwnd>``
    so the (user-launched, foreground-right-holding) secondary can bring
    the restored window to the front itself."""

    def test_answer_carries_the_window_handle(self):
        conn = _FakeConn()
        SingleInstanceGuard._answer_raise(conn, 0xABCDEF)
        assert conn.written == b"RAISED abcdef"

    def test_answer_without_handle_stays_plain(self):
        conn = _FakeConn()
        SingleInstanceGuard._answer_raise(conn, None)
        assert conn.written == b"RAISED"

    def test_answer_survives_unparsable_handle(self):
        conn = _FakeConn()
        SingleInstanceGuard._answer_raise(conn, "not-a-handle")
        assert conn.written == b"RAISED"

    def test_apply_reply_delegates_to_foreground_helper(self, monkeypatch):
        import wol_app.utils as utils

        calls: list[int] = []
        monkeypatch.setattr(
            utils, "set_foreign_window_foreground",
            lambda hwnd: calls.append(hwnd) or True)
        single_instance._apply_raise_reply(_FakeReplySock(b"RAISED abcdef\n"))
        assert calls == [0xABCDEF]

    def test_apply_reply_ignores_missing_or_bad_handle(self, monkeypatch):
        import wol_app.utils as utils

        calls: list[int] = []
        monkeypatch.setattr(
            utils, "set_foreign_window_foreground",
            lambda hwnd: calls.append(hwnd) or True)
        single_instance._apply_raise_reply(_FakeReplySock(b"RAISED"))
        single_instance._apply_raise_reply(_FakeReplySock(b"RAISED zz"))
        single_instance._apply_raise_reply(_FakeReplySock(b"", readable=False))
        single_instance._apply_raise_reply(_FakeReplySock(b"GARBAGE 12"))
        assert calls == []

    def test_handler_return_value_is_the_forwarded_handle(
            self, qapp, config, locking, monkeypatch):
        """A window handler returning its handle reaches the helper."""
        import wol_app.utils as utils

        calls: list[int] = []
        monkeypatch.setattr(
            utils, "set_foreign_window_foreground",
            lambda hwnd: calls.append(hwnd) or True)
        primary = ensure_primary_instance(qapp, config)
        try:
            primary.set_raise_handler(lambda: 0xABCDEF)
            # In-process the reply cannot arrive before the event loop
            # runs — shrink the wait so the secondary does not stall.
            monkeypatch.setattr(single_instance, "_REPLY_TIMEOUT_MS", 50)
            assert ensure_primary_instance(qapp, config) is None
            conn = _FakeConn()
            primary._answer_raise(conn, 0xABCDEF)  # what the handler returned
            assert conn.written == b"RAISED abcdef"
            single_instance._apply_raise_reply(
                _FakeReplySock(conn.written))
            assert calls == [0xABCDEF]
        finally:
            primary.release()


class _FakeLock:
    """QLockFile stand-in with scripted tryLock behaviour."""

    def __init__(self, results, stale_clears=False):
        self._results = list(results)
        self._stale_clears = stale_clears
        self.unlocked = False

    def tryLock(self, timeout=-1):  # noqa: N802 (Qt naming)
        if self._results:
            return self._results.pop(0)
        return self._stale_clears

    def removeStaleLockFile(self):  # noqa: N802 (Qt naming)
        return True

    def unlock(self):
        self.unlocked = True


class TestSecondaryAlwaysExits:
    """Lock held by a live process → this launch exits, even if the holder
    never answers the raise request (old fail-open path allowed exactly
    two instances with the default setting — regression guard)."""

    def test_lock_holder_alive_exits_even_without_answer(
            self, qapp, config, monkeypatch):
        monkeypatch.setattr(single_instance, "HEADLESS_MODE", False)
        monkeypatch.setattr(
            single_instance, "QLockFile",
            lambda path: _FakeLock([False], stale_clears=True))

        # No local server is listening → notify fails → must still exit.
        assert ensure_primary_instance(qapp, config) is None

    def test_unreachable_lock_no_longer_fails_open(
            self, qapp, config, monkeypatch):
        monkeypatch.setattr(single_instance, "HEADLESS_MODE", False)
        monkeypatch.setattr(
            single_instance, "QLockFile",
            lambda path: _FakeLock([False, False], stale_clears=False))

        assert ensure_primary_instance(qapp, config) is None


class _FakeServer:
    """QLocalServer stand-in handing out one scripted connection."""

    def __init__(self, conn):
        self._conn = conn

    def nextPendingConnection(self):  # noqa: N802 (Qt naming)
        conn, self._conn = self._conn, None
        return conn

    def close(self) -> None:
        self._conn = None

    def deleteLater(self) -> None:  # noqa: N802 (Qt naming)
        return None


class TestCrossIntegrityRaise:
    """Elevated primary + normally launched second instance (Windows).

    MIC blocks the second process from writing the primary's pipe, so the
    handoff must survive a connection that can only be opened read-only.
    """

    def test_connection_without_data_is_also_a_raise_request(self):
        """A client that may not WRITE sends nothing — the connection itself
        is the request (integrity-level fallback path)."""
        conn = _FakeConn()
        conn.waitForReadyRead = lambda _ms: False
        conn.readAll = lambda: b""
        conn.disconnectFromServer = lambda: None
        conn.deleteLater = lambda: None

        guard = SingleInstanceGuard("WolTest-guard")
        guard._server = _FakeServer(conn)
        calls: list[int] = []
        guard.set_raise_handler(lambda: calls.append(1) or 0x1234)
        guard._on_new_connection()
        assert calls == [1]
        assert conn.written == b"RAISED 1234"
        guard.release()

    def test_connection_with_unrelated_data_stays_ignored(self):
        conn = _FakeConn()
        conn.waitForReadyRead = lambda _ms: True
        conn.readAll = lambda: b"NOTHING-RELEVANT"
        conn.disconnectFromServer = lambda: None
        conn.deleteLater = lambda: None

        guard = SingleInstanceGuard("WolTest-guard")
        guard._server = _FakeServer(conn)
        calls: list[int] = []
        guard.set_raise_handler(lambda: calls.append(1))
        guard._on_new_connection()
        assert calls == []
        assert conn.written == b""
        guard.release()

    def test_hwnd_parsing_of_the_answer(self):
        assert single_instance._hwnd_from_reply(b"RAISED abcdef") == 0xABCDEF
        assert single_instance._hwnd_from_reply("RAISED 10") == 16
        assert single_instance._hwnd_from_reply(b"RAISED") is None
        assert single_instance._hwnd_from_reply(b"RAISED zz") is None
        assert single_instance._hwnd_from_reply(b"GARBAGE 12") is None

    def test_read_only_fallback_uses_the_foreground_helper(self, monkeypatch):
        import wol_app.utils as utils

        seen = []
        monkeypatch.setattr(utils, "read_local_server_reply",
                            lambda name, timeout: seen.append(name)
                            or "RAISED abcdef")
        monkeypatch.setattr(utils, "set_foreign_window_foreground",
                            lambda hwnd: hwnd == 0xABCDEF)
        assert single_instance._raise_read_only("WakeOnLAN-x") is True
        assert seen == [r"\\.\pipe\WakeOnLAN-x"]

    def test_read_only_fallback_without_answer_is_false(self, monkeypatch):
        import wol_app.utils as utils

        monkeypatch.setattr(utils, "read_local_server_reply",
                            lambda name, timeout: "")
        assert single_instance._raise_read_only("WakeOnLAN-x") is False

    def test_notify_falls_back_when_the_socket_is_unreachable(
            self, monkeypatch):
        """Access denied / no writable server → read-only connection instead."""
        called = []
        monkeypatch.setattr(single_instance, "_raise_read_only",
                            lambda name: called.append(name) or True)
        assert single_instance._notify_running_instance(
            f"WakeOnLAN-no-such-server-{os.getpid()}") is True
        assert called == [f"WakeOnLAN-no-such-server-{os.getpid()}"]

    def test_read_only_connection_reaches_a_listening_server(self, qapp):
        """Real QLocalServer: a read-only pipe open still triggers the raise."""
        import threading
        import time

        from PyQt6.QtNetwork import QLocalServer

        from wol_app.utils import read_local_server_reply

        name = f"WolTest-{os.getpid()}-{time.time_ns()}"
        server = QLocalServer()
        if not server.listen(name):
            pytest.skip(f"cannot listen on local server {name}")
        answered = []

        def _on_connection():
            conn = server.nextPendingConnection()
            if conn is None:
                return
            answered.append(bytes(conn.readAll()))
            conn.write(b"RAISED abcdef")
            conn.waitForBytesWritten(500)
            conn.disconnectFromServer()
            conn.deleteLater()

        server.newConnection.connect(_on_connection)
        out: dict = {}
        worker = threading.Thread(
            target=lambda: out.update(
                reply=read_local_server_reply(rf"\\.\pipe\{name}", 3000)))
        worker.start()
        deadline = time.monotonic() + 4.0
        while worker.is_alive() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        worker.join(1)
        server.close()
        QLocalServer.removeServer(name)
        assert out.get("reply") == "RAISED abcdef"
        assert answered  # the connection arrived without any write access


class TestConfigDefaultWrittenToDisk:
    """First run after install/upgrade: the key is persisted explicitly."""

    def test_missing_key_is_persisted_as_false(self, tmp_path):
        cfg_file = tmp_path / "config.json"
        cfg_file.write_text(
            json.dumps({"ui": {"language": "de"}}), encoding="utf-8")

        config = ConfigManager(config_path=str(cfg_file))
        assert config.get_allow_multiple_instances() is False

        on_disk = json.loads(cfg_file.read_text(encoding="utf-8"))
        assert on_disk["ui"]["allow_multiple_instances"] is False

    def test_existing_true_is_not_overwritten(self, tmp_path):
        cfg_file = tmp_path / "config.json"
        cfg_file.write_text(
            json.dumps({"ui": {"allow_multiple_instances": True}}),
            encoding="utf-8")

        config = ConfigManager(config_path=str(cfg_file))
        assert config.get_allow_multiple_instances() is True
        on_disk = json.loads(cfg_file.read_text(encoding="utf-8"))
        assert on_disk["ui"]["allow_multiple_instances"] is True

