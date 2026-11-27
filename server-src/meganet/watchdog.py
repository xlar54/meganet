"""systemd's watchdog: the server says "I'm alive" while its event loop runs, so a hang (the
process alive but stuck: nobody can connect) gets it killed and restarted.

Off unless systemd asks for it: with `WatchdogSec=60` and `NotifyAccess=main` in the service
(a drop-in: private/docs/SERVER.md), systemd sets NOTIFY_SOCKET and WATCHDOG_USEC, and kills
the service when no "WATCHDOG=1" comes for that long. run() sends one every third of it from
the event loop itself, so a blocked loop stops them. Elsewhere (Windows, tests, plain
`python -m meganet`) it does nothing.
"""

import asyncio
import os
import socket


def notify(message, environ=os.environ):
    """Send `message` (e.g. "WATCHDOG=1") to systemd. False when not under systemd."""
    addr = environ.get("NOTIFY_SOCKET")
    if not addr:
        return False
    if addr.startswith("@"):                     # (an abstract socket)
        addr = "\0" + addr[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.connect(addr)
        s.sendall(message.encode("ascii"))
    return True


def interval(environ=os.environ):
    """Seconds between heartbeats (a third of WatchdogSec), or None: no watchdog asked for
    (or it's for another process)."""
    try:
        usec = int(environ.get("WATCHDOG_USEC", "0"))
    except ValueError:
        return None
    pid = environ.get("WATCHDOG_PID")
    if usec <= 0 or not environ.get("NOTIFY_SOCKET") or (pid and pid != str(os.getpid())):
        return None
    return usec / 1e6 / 3


async def run(environ=os.environ):
    every = interval(environ)
    if every is None:
        return
    notify("READY=1", environ)
    while True:
        try:
            notify("WATCHDOG=1", environ)
        except OSError:                          # (systemd went away: nothing to tell)
            pass
        await asyncio.sleep(every)
