"""In-memory store backend with fault injection (same surface as homeassistant Store)."""

from __future__ import annotations

import asyncio
import copy


class FakeBackend:
    def __init__(self, data=None):
        self.data = copy.deepcopy(data)
        self.saves = 0
        self.fail_next = 0
        self.fail_always = False
        self.fail_if = None  # callable(data) -> bool: fail only the saves it selects (fault injection)
        self.delay = 0.0
        self.log: list[str] = []

    async def async_load(self):
        return copy.deepcopy(self.data)

    async def async_save(self, data):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail_always or self.fail_next or (self.fail_if is not None and self.fail_if(data)):
            if self.fail_next:
                self.fail_next -= 1
            self.log.append("save-failed")
            raise OSError("injected storage failure")
        self.data = copy.deepcopy(data)
        self.saves += 1
        self.log.append("save")
