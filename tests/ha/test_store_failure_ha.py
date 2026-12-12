"""CHARACTERIZATION of the standard Home Assistant ``Store`` (owner decision, fix03) - real Store, real failing I/O.

The owner decided to stay on the standard Store and to ACCEPT its known limit: ``Store.async_save`` logs a write error
and returns normally (verified in HA 2026.11.0 and 2026.11.3).  These tests pin that real behaviour so nobody mistakes
it for a guarantee: they do NOT assert that a failed persistence prevents a hardware action in that scenario.  Failures
that ARE propagated as exceptions stay fail-closed (fake-backend tests in test_storage.py and the controller/runtime
suites; one real-Store example below).  The earlier stricter contract (fix01/fix02: write verification, own writer) was not
approved; its RED logs are kept in the evidence folders.
"""

import json
import os
import pathlib

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import CoreState
from homeassistant.helpers.storage import Store

from custom_components.quido_spinel.storage import QuidoStorage, StoreSaveError

KEY = "quido_spinel.fix03"


def put(name, value):
    return lambda d: d.names.update({name: {"hw": value}})


def file_of(hass) -> pathlib.Path:
    return pathlib.Path(Store(hass, 1, KEY).path)


async def fresh(hass):
    st = QuidoStorage(Store(hass, 1, KEY), "fp")
    await st.async_load()
    await st.save(put(1, "before"))
    return st


def stored_name(file):
    return json.loads(file.read_text())["data"]["names"]["1"]["hw"]


class ReadOnlyDisk:
    def __init__(self, directory):
        self.d = directory

    def __enter__(self):
        os.chmod(self.d, 0o500)

    def __exit__(self, *exc):
        os.chmod(self.d, 0o700)


async def test_known_limit_a_real_failed_disk_write_is_logged_but_not_raised_by_the_store(hass):
    st = await fresh(hass)
    file = file_of(hass)
    with ReadOnlyDisk(file.parent):
        await st.save(put(1, "after"))  # NOT raised: this is the accepted limit, not a guarantee
    assert st.doc.names[1]["hw"] == "after"  # memory moved on ...
    assert stored_name(file) == "before"  # ... while the disk still holds the old state
    await st.save(put(1, "later"))  # the next healthy save writes the full document again
    assert stored_name(file) == "later"


async def test_known_limit_while_home_assistant_stops_the_store_defers_the_write_to_its_final_write(hass):
    """Exact boundary: during STOPPING ``async_save`` only records the data (nothing is raised, nothing written yet);
    Home Assistant's FINAL_WRITE event then writes it.  The integration cannot cancel an accepted save."""
    st = await fresh(hass)
    file = file_of(hass)
    hass.set_state(CoreState.stopping)
    await st.save(put(1, "accepted-while-stopping"))
    assert stored_name(file) == "before"  # deferred
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert stored_name(file) == "accepted-while-stopping"


async def test_an_exception_that_is_propagated_stays_fail_closed_on_the_real_store_path(hass):
    class Failing(Store):
        async def async_save(self, data):
            raise OSError("propagated backend error")

    st = QuidoStorage(Failing(hass, 1, KEY), "fp")
    await st.async_load()
    with pytest.raises(StoreSaveError):
        await st.save(put(1, "x"))
    assert st.doc.names == {}  # memory not committed


async def test_existing_files_of_the_standard_store_load_unchanged(hass):
    legacy = QuidoStorage(Store(hass, 1, KEY), "fp")
    await legacy.async_load()
    await legacy.save(lambda d: d.names.update({1: {"hw": "old"}}))
    again = QuidoStorage(Store(hass, 1, KEY), "fp")
    await again.async_load()
    assert again.problem is None and again.doc.names[1]["hw"] == "old"
    foreign = QuidoStorage(Store(hass, 1, KEY), "someone-else")
    await foreign.async_load()
    assert foreign.problem == "foreign"
