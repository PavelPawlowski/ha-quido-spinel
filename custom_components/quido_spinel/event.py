"""Input button gestures as a native EventEntity on the input's child device."""

from __future__ import annotations

import logging

from homeassistant.components.event import ATTR_PRESS_COUNT, EventDeviceClass, EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    EVT_CLICK,
    EVT_HOLD,
    EVT_PRESS,
    EVT_RELEASE,
    HA_HOLD_END,
    HA_HOLD_START,
    HA_MULTI,
    HA_PRESS_END,
    HA_PRESS_START,
    HA_SINGLE,
    KIND_INPUT,
    PROFILE_GESTURES,
)
from .entity import QuidoData, QuidoEntity
from .issues import sync_issues
from .gestures import FORMAT_HA, FORMAT_QUIDO, GestureEvent


_LOGGER = logging.getLogger(__name__)

# Name-mangled last-event slots of homeassistant.components.event.EventEntity. NOT a supported API; structure verified
# only on HA 2026.12.0. Existence of the names proves nothing about their meaning, so every use is verified by behaviour.
_SLOT_NAMES = tuple(f"_EventEntity__last_event_{s}" for s in ("triggered", "type", "attributes"))


def reset_slots(entity: EventEntity) -> None:
    for name in _SLOT_NAMES:
        setattr(entity, name, None)


def is_empty(entity: EventEntity) -> bool:
    """The entity reads like a fresh one: no timestamp state, no event type, no event attributes."""
    attrs = entity.state_attributes
    return entity.state is None and attrs.get("event_type") is None and set(attrs) <= {"event_type"}


class _Probe(EventEntity):
    """Never added to Home Assistant: used only to test the adapter, so nothing is published or fired."""

    _attr_event_types = [HA_PRESS_START]


def adapter_self_test() -> bool:
    """Best-effort structural/behavioural check of the EventEntity internals (a real event registers, a reset empties it)."""
    try:
        probe = _Probe()
        probe._trigger_event(HA_PRESS_START, {"probe": 1})
        if probe.state is None or probe.state_attributes.get("event_type") != HA_PRESS_START:
            return False
        reset_slots(probe)
        return is_empty(probe)
    except Exception:  # any surprise means: not verified
        return False


# unfinished-press events: the press/hold they announce is completed only by a later release of the SAME recogniser run
OPEN_EVENT_TYPES = frozenset({EVT_PRESS, HA_PRESS_START, HA_HOLD_START} | {EVT_HOLD.format(level=k) for k in range(1, 11)})


def event_types(max_clicks: int, output: str = FORMAT_QUIDO) -> list[str]:
    if output == FORMAT_HA:
        # multi_press needs at least two clicks; with N = 1 it could never be emitted, so it is not declared
        return [HA_PRESS_START, HA_PRESS_END, HA_SINGLE, *([HA_MULTI] if max_clicks >= 2 else []), HA_HOLD_START, HA_HOLD_END]
    return (
        [EVT_PRESS, EVT_RELEASE]
        + [EVT_CLICK.format(count=k) for k in range(1, max_clicks + 1)]
        + [EVT_HOLD.format(level=k) for k in range(1, max_clicks + 1)]
    )  # shared N


def to_ha_event(event: GestureEvent, output: str = FORMAT_QUIDO) -> tuple[str, dict] | None:
    """Logical gesture -> (event type, attributes), or None when this format has no event for it.

    Quido format: every logical gesture. Home Assistant format: only what keeps a native hold alive, i.e. no
    ``hold_2..N`` and nothing else between ``long_press_start`` and ``long_press_end``.
    """
    if output == FORMAT_HA:
        if event.kind == "press":
            return HA_PRESS_START, {}
        if event.kind == "release":
            return (HA_HOLD_END if event.level else HA_PRESS_END), {"duration_ms": event.duration_ms}
        if event.kind == "click":
            return (HA_SINGLE, {}) if event.count == 1 else (HA_MULTI, {ATTR_PRESS_COUNT: event.count})
        return (HA_HOLD_START, {}) if event.level == 1 else None
    if event.kind == "press":
        return EVT_PRESS, {}
    if event.kind == "release":
        return EVT_RELEASE, {"duration_ms": event.duration_ms, "hold_level": event.level or 0}
    if event.kind == "click":
        return EVT_CLICK.format(count=event.count), {"count": event.count}
    return EVT_HOLD.format(level=event.level), {"level": event.level}


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    data: QuidoData = entry.runtime_data
    async_add_entities(
        QuidoGestureEvent(data, ch) for ch, icfg in data.inputs.items() if icfg.profile == PROFILE_GESTURES
    )


class QuidoGestureEvent(QuidoEntity, EventEntity):
    _attr_device_class = EventDeviceClass.BUTTON
    _attr_translation_key = "gestures"  # event-type translations only (Quido vocabulary); the name is the device's
    _attr_name = None  # primary entity of the input's child device, like the binary input

    def __init__(self, data: QuidoData, ch: int) -> None:
        super().__init__(data, KIND_INPUT, ch, "gestures", "inputs")
        self._ch = ch
        g = data.inputs[ch].gesture
        self._output = g.output
        self._adapter_ok = True
        self._added = False
        if g.output == FORMAT_HA:
            self._attr_translation_key = "gestures_home_assistant"
        self._attr_event_types = event_types(g.max_clicks, g.output)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # restored history: an unfinished press/hold of the previous run (or an event type of an older release) can
        # never be completed by this fresh, unarmed recogniser. Runs before the first state write, so a stale
        # event is never published as available; an unusable adapter closes the entity before that write.
        if self._output == FORMAT_HA and not adapter_self_test():
            self._fail_closed("self-test")
        try:
            last = self.state_attributes.get("event_type")
            stale = last is not None and (last in OPEN_EVENT_TYPES or last not in self.event_types)
        except Exception:  # restore is an adapter boundary too: an unreadable entity is not verified, setup must not escape
            _LOGGER.exception("%s: reading the restored event failed", self.entity_id)
            if self._output == FORMAT_HA:
                self._fail_closed("restore-read")
            stale = False
        if stale:
            self._clear_last_event()
        self._added = True
        self._data.gesture_sinks[self._ch] = self
        self.async_on_remove(self._forget_sink)

    @callback
    def _forget_sink(self) -> None:
        if self._data.gesture_sinks.get(self._ch) is self:  # a newer entity of a reload may already own the slot
            del self._data.gesture_sinks[self._ch]

    @property
    def available(self) -> bool:
        return self._adapter_ok and super().available

    def forget_open_event(self) -> None:
        """Forget a shown press/hold that can no longer be completed (continuity lost, restart, reload).

        HA has no supported way to clear an EventEntity's last event and a synthetic long_press_end / press_end /
        release would be a fabricated gesture, so the name-mangled last-event slots of ``EventEntity`` are reset:
        the entity then looks like a fresh one (state ``unknown``, no event_type), which is not a held button for the
        native ``button.is_being_held`` condition. A finished event (release, click result) is history and is kept.
        The reset is VERIFIED (the entity must really read as empty afterwards); for the Home Assistant format an
        unverifiable reset closes the entity (see ``_fail_closed``). Verified only on HA 2026.12.0.
        """
        try:
            if self.state_attributes.get("event_type") not in OPEN_EVENT_TYPES:
                return
        except Exception:  # the adapter boundary: an unreadable entity is not verified
            self._fail_closed("read")
            return
        self._clear_last_event()

    def _clear_last_event(self) -> None:
        """Reset + verify at the HA API edge: ANY error (not cancellation) means 'not verified' and closes the entity."""
        try:
            reset_slots(self)
            empty = is_empty(self)
        except Exception:
            _LOGGER.exception("%s: resetting the last event failed", self.entity_id)
            empty = False
        if not empty:
            if self._output == FORMAT_HA:
                self._fail_closed("reset")  # publishes `unavailable` synchronously: the stale event is never shown
            else:
                _LOGGER.warning("%s: could not clear the last event of an unfinished press (cosmetic in the Quido format)", self.entity_id)
            return
        if self.hass is not None and self.available:
            self.async_write_ha_state()

    @callback
    def _fail_closed(self, reason: str) -> None:
        """The EventEntity internals this adapter relies on do not behave as verified: stop, loudly, for this input.

        The entity becomes unavailable (published at once when already added), nothing is dispatched to it or to its
        device triggers, and a Repair issue says what to do. No event is fabricated; only a fresh setup re-checks.
        """
        if not self._adapter_ok:
            return
        self._adapter_ok = False
        self._data.adapter_broken.add(self._ch)
        _LOGGER.error("%s: HA EventEntity adapter incompatible (%s); gestures of input %s are switched off", self.entity_id, reason, self._ch)
        try:
            entry = getattr(self.platform, "config_entry", None) if getattr(self, "platform", None) else None
            if entry is not None and self.hass is not None:
                sync_issues(self.hass, entry, self._data)
        except Exception:
            _LOGGER.exception("%s: could not publish the adapter Repair issue", self.entity_id)
        if self._added and self.hass is not None:
            try:
                self.async_write_ha_state()  # `unavailable` is published before anything else can run
            except Exception:
                _LOGGER.exception("%s: could not publish the unavailable state", self.entity_id)

    def on_gesture(self, event: GestureEvent) -> bool:
        """Apply one recognised gesture to the entity; True = the device triggers may now be fed with it.

        Home Assistant format: the event that was just triggered is validated on THIS entity (type, attributes and a
        timestamp different from the previous one: HA orders events strictly, also under a frozen clock) before the
        device trigger is dispatched; a failed check closes the entity and nothing is dispatched. Gestures without
        an entity event by design (hold levels above 1) only need an available, verified entity. Quido format:
        the entity is cosmetic for the triggers, an entity error never blocks them. Best effort, not exhaustive.
        """
        if not self.available:
            return False
        mapped = to_ha_event(event, self._output)
        if mapped is None:
            return True
        if self._output != FORMAT_HA:
            try:
                self._trigger_event(*mapped)
                self.async_write_ha_state()
            except Exception:
                _LOGGER.exception("%s: could not publish the event", self.entity_id)
            return True
        try:
            before = self.state
            self._trigger_event(*mapped)
            confirmed = self._confirmed(mapped, before)
        except Exception:
            _LOGGER.exception("%s: triggering the event failed", self.entity_id)
            confirmed = False
        if not confirmed:
            self._fail_closed("trigger")
            return False
        self.async_write_ha_state()
        return True

    def _confirmed(self, mapped: tuple[str, dict], before: str | None) -> bool:
        etype, attrs = mapped
        state, shown = self.state, self.state_attributes
        return state is not None and state != before and shown.get("event_type") == etype and all(shown.get(k) == v for k, v in attrs.items())
