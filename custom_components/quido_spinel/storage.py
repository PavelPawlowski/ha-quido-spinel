"""Versioned persistent storage with save-before-act semantics.

One document per config entry holds requested output targets, pulse guards, mode
transitions, meter ledgers and imported-name metadata.  ``save`` applies a mutation to a
*copy*, awaits the backend and only then swaps it in, so a failed save leaves both memory
and disk on the previous consistent state and the caller must not act on the change.
A corrupt, newer-schema or foreign-device document makes the store read-only and is never
overwritten.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Callable
from typing import Any, Protocol

from .metering import LedgerSchemaError, MeterLedger
from .models import StoreDoc, doc_from_dict, doc_to_dict

SCHEMA_VERSION = 1


class StoreSaveError(Exception):
    """The backend refused or failed the save; the change was NOT applied."""


class StoreReadOnly(Exception):
    """The stored document is unusable; saving would overwrite evidence."""


class Backend(Protocol):
    async def async_load(self) -> Any: ...
    async def async_save(self, data: dict[str, Any]) -> None: ...


class QuidoStorage:
    def __init__(self, backend: Backend, fingerprint: str) -> None:
        self._backend = backend
        self.fingerprint = fingerprint
        self._lock = asyncio.Lock()
        self.doc = StoreDoc()
        self.problem: str | None = None  # corrupt | too_new | foreign
        self.adopted_from: str | None = None  # set when this load took over the document of a replaced device

    async def async_load(self) -> None:
        raw = await self._backend.async_load()
        self.doc = StoreDoc()
        self.problem = None
        self.adopted_from = None
        if raw is None:
            return
        if not isinstance(raw, dict):
            self.problem = "corrupt"
            return
        version = raw.get("schema_version")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            self.problem = "corrupt"
            return
        if version > SCHEMA_VERSION:
            self.problem = "too_new"
            return
        owner = raw.get("fingerprint")
        marker = raw.get("replacement")
        adopting = (
            owner != self.fingerprint
            and isinstance(marker, dict)
            and marker.get("from") == owner
            and marker.get("to") == self.fingerprint
        )
        if owner != self.fingerprint and not adopting:
            self.problem = "foreign"
            return
        try:
            self.doc = doc_from_dict(raw)
        except (ValueError, KeyError, TypeError):
            self.doc = StoreDoc()
            self.problem = "corrupt"
            return
        if adopting:
            self._adopt(owner)

    def _adopt(self, old_fingerprint: str) -> None:
        """Take over the document of the replaced device (in memory; persisted by the next save, and derived again from
        the unchanged document if that save never happens). Targets, names and totals stay; every valid meter ledger
        is moved to the new device with a fresh-baseline requirement. Corrupt ledgers are left untouched (fail closed)."""
        for ch, rec in list(self.doc.meters.items()):
            try:
                led = MeterLedger.from_dict(rec, old_fingerprint, ch)
            except LedgerSchemaError:
                continue
            self.doc.meters[ch] = led.to_replaced(self.fingerprint).to_dict()
        self.doc.replacement = None
        self.adopted_from = old_fingerprint

    async def begin_replacement(self, new_fingerprint: str) -> None:
        """Durable first step of a replacement: record "from -> to" in the document, still owned by this device.
        Raises StoreSaveError/StoreReadOnly with nothing changed. Everything else happens when the new entry adopts it."""
        marker = {"from": self.fingerprint, "to": new_fingerprint}

        def mutate(doc: StoreDoc) -> None:
            doc.replacement = marker

        await self.save(mutate)

    async def save(self, mutate: Callable[[StoreDoc], None]) -> None:
        if self.problem:
            raise StoreReadOnly(self.problem)
        async with self._lock:
            candidate = copy.deepcopy(self.doc)
            mutate(candidate)
            payload = {"schema_version": SCHEMA_VERSION, "fingerprint": self.fingerprint, **doc_to_dict(candidate)}
            try:
                await self._backend.async_save(payload)
            except Exception as err:  # any backend failure means "not saved"
                raise StoreSaveError(str(err)) from err
            self.doc = candidate
