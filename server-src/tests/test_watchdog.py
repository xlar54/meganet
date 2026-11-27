"""systemd's watchdog heartbeat (meganet/watchdog.py): only when systemd asks for it."""
import asyncio
import os
import unittest
from unittest import mock

from meganet import watchdog


class WatchdogTest(unittest.TestCase):
    def test_off_without_systemd(self):
        self.assertIsNone(watchdog.interval({}))
        self.assertIsNone(watchdog.interval({"WATCHDOG_USEC": "60000000"}))   # no socket
        self.assertFalse(watchdog.notify("WATCHDOG=1", {}))
        asyncio.run(asyncio.wait_for(watchdog.run({}), 1))                     # returns at once

    def test_interval(self):
        env = {"NOTIFY_SOCKET": "/run/x", "WATCHDOG_USEC": "60000000"}
        self.assertEqual(watchdog.interval(env), 20)
        self.assertIsNone(watchdog.interval(dict(env, WATCHDOG_PID="1")) if os.getpid() != 1
                          else None)                                           # another process's
        self.assertEqual(watchdog.interval(dict(env, WATCHDOG_PID=str(os.getpid()))), 20)

    def test_notify_sends(self):
        sent = []

        class FakeSocket:
            def __init__(self, *a):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def connect(self, addr):
                sent.append(addr)

            def sendall(self, data):
                sent.append(data)
        with mock.patch.object(watchdog.socket, "socket", FakeSocket), \
                mock.patch.object(watchdog.socket, "AF_UNIX", 1, create=True):
            self.assertTrue(watchdog.notify("WATCHDOG=1", {"NOTIFY_SOCKET": "@meganet"}))
        self.assertEqual(sent, ["\0meganet", b"WATCHDOG=1"])
