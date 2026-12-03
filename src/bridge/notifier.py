"""In-process wakeups for long-polling. Only valid with a single replica."""

import asyncio
from collections.abc import Callable


class Notifier:
    """Every change bumps a generation; waiters re-check their predicate on each bump."""

    def __init__(self) -> None:
        self._event = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind to the server's event loop so notify() is safe from worker threads."""
        self._loop = loop

    def notify(self) -> None:
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if self._loop is not None and running is not self._loop:
            self._loop.call_soon_threadsafe(self._bump)
        else:
            self._bump()

    def _bump(self) -> None:
        event, self._event = self._event, asyncio.Event()
        event.set()

    async def wait_for[T](self, check: Callable[[], T], timeout: float) -> T:
        """Return the first truthy result of `check()`, or its last (falsy) result after `timeout`."""
        self._loop = asyncio.get_running_loop()
        deadline = self._loop.time() + timeout
        while True:
            event = self._event
            result = check()
            remaining = deadline - self._loop.time()
            if result or remaining <= 0:
                return result
            try:
                await asyncio.wait_for(event.wait(), remaining)
            except TimeoutError:
                return check()
