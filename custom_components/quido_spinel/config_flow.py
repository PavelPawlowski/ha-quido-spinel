"""Config flow (read-only probe), reconfigure and options flow.

The flow never writes to the device (read-only probe).  Notification and counter-edge writes are applied
later by the running entry, only under the explicit per-device/per-input opt-in; everything else (TCP
mode, port, filter) is the user's job on the Quido.
"""

from __future__ import annotations

import uuid
from typing import Any

import voluptuous as vol
from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import selector

from . import channel_import as chimp
from . import config as cfgmod
from . import import_text
from . import replacement as repl
from . import replacement_text
from . import flow_text
from . import yaml_io
from .texts import async_load_texts
from .const import (
    CONF_ADDRESS,
    CONF_COUNTS,
    CONF_FINGERPRINT,
    CONF_HOST,
    CONF_HW,
    CONF_LOGICAL_ID,
    CONF_MODEL,
    CONF_PORT,
    CONF_SW,
    CONF_TEXT_COUNTS,
    COUNTER_POLL_RANGE,
    COUNTER_SENSORS,
    DEFAULT_COUNTER_POLL,
    DEFAULT_POLL,
    DOMAIN,
    OPT_INPUTS,
    OPT_NOTIF,
    OPT_COUNTER_POLL,
    OPT_OUTPUTS,
    OPT_POLL,
    POLL_RANGE,
    PROFILES,
)
from .controller import CommandRejected
from .devices import child_identifier, logical_id_of
from .gestures import (
    DEFAULT_GAP_MS,
    DEFAULT_HOLD_MS,
    DEFAULT_MAX_CLICKS,
    FORMATS,
    GAP_MS_RANGE,
    GAP_SELECT_MIN_MS,
    HOLD_SELECT_MIN_MS,
    HOLD_MS_RANGE,
    MAX_CLICKS_RANGE,
    STEP_MS,
    normalize_format,
    retained_legacy_gap,
    validate_gesture_config,
)
from .binary_filter import DEFAULT_DELAY_MS, DEFAULT_MODE, DELAY_MODES, DELAY_RANGE_MS, DELAY_STEP_MS, validate_delay_ms
from .metering import DEFAULT_RATE_WINDOW_S, RATE_WINDOW_RANGE, UNIT_KINDS
from .models import AUTHORITIES, OUTPUT_TYPES, PULSE_MODES
from .probe_lease import ProbeLease
from .replacement_plan import ReplacementPlan, build_plan
from .runtime import TEXT_UNAVAILABLE, WRONG_MODEL, CannotConnect, CounterActionFailed, Identity, ProbeError, probe_device

DEVICE_CLASS_NONE = "none"


def _number(lo, hi, step, unit=None) -> selector.NumberSelector:
    extra = {"unit_of_measurement": unit} if unit else {}
    return selector.NumberSelector(
        selector.NumberSelectorConfig(min=lo, max=hi, step=step, mode=selector.NumberSelectorMode.BOX, **extra)
    )


def _select(options: list[str], key: str, multiple: bool = False) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options, translation_key=key, multiple=multiple, mode=selector.SelectSelectorMode.DROPDOWN
        )
    )


def binary_device_class_options() -> list[str]:
    return [DEVICE_CLASS_NONE] + [c.value for c in BinarySensorDeviceClass]


def _entry_data(ident: Identity, host: str, port: int, text_counts: bool = False) -> dict[str, Any]:
    return {
        CONF_TEXT_COUNTS: text_counts,
        CONF_HOST: host,
        CONF_PORT: port,
        CONF_ADDRESS: ident.address,
        CONF_FINGERPRINT: ident.fingerprint,
        CONF_COUNTS: [ident.inputs, ident.outputs, ident.thermometers],
        CONF_MODEL: ident.model,
        CONF_SW: ident.sw_version,
        CONF_HW: ident.hw_version,
    }


def _valid_port(value: Any) -> int:
    value = cfgmod.as_whole(value)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        raise ValueError("port")
    return value


_PROBE_ERRORS = {TEXT_UNAVAILABLE: "identity_text_unavailable", WRONG_MODEL: "unsupported_model"}

class QuidoConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._ident: Identity | None = None
        self._host = ""
        self._port = 0
        self._text_counts = False

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                port = _valid_port(user_input[CONF_PORT])
                host = str(user_input[CONF_HOST]).strip()
                text_counts = user_input.get(CONF_TEXT_COUNTS) is True
                if not host:
                    raise ValueError("host")
            except ValueError:
                errors["base"] = "invalid_input"
            else:
                try:
                    ident = await probe_device(host, port, text_counts=text_counts)
                except CannotConnect:
                    errors["base"] = "cannot_connect"
                except ProbeError as err:
                    errors["base"] = _PROBE_ERRORS.get(str(err), "unsupported_device")
                else:
                    await self.async_set_unique_id(ident.fingerprint)
                    self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})
                    self._ident, self._host, self._port, self._text_counts = ident, host, port, text_counts
                    return await self.async_step_confirm()
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=(user_input or {}).get(CONF_HOST, "")): selector.TextSelector(),
                vol.Required(CONF_PORT, default=(user_input or {}).get(CONF_PORT, 10001)): _number(1, 65535, 1),
                vol.Required(CONF_TEXT_COUNTS, default=(user_input or {}).get(CONF_TEXT_COUNTS) is True): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        ident = self._ident
        assert ident is not None
        if user_input is not None:
            policy = user_input.get(OPT_NOTIF, "preserve")
            return self.async_create_entry(
                title=ident.model or "Quido",
                data={**_entry_data(ident, self._host, self._port, self._text_counts), CONF_LOGICAL_ID: uuid.uuid4().hex},
                options={OPT_NOTIF: policy},  # applied by the running entry after verified identity; the probe never writes
            )
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({vol.Required(OPT_NOTIF, default="preserve"): _select(["preserve", "automatic"], "notification_management")}),
            description_placeholders={
                "model": ident.model or "Quido",
                "inputs": str(ident.inputs),
                "outputs": str(ident.outputs),
                "thermometers": str(ident.thermometers),
                "poll": str(DEFAULT_POLL),
            },
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the address of the SAME physical unit (the physical fingerprint must match; replacing a unit is the
        separate replacement wizard of the options flow). The entry's own live session is paused only if it blocks
        the probe, and is always restored unless the entry is reloaded with the new address."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                port = _valid_port(user_input[CONF_PORT])
                host = str(user_input[CONF_HOST]).strip()
                text_counts = user_input.get(CONF_TEXT_COUNTS) is True
                if not host:
                    raise ValueError("host")
            except ValueError:
                errors["base"] = "invalid_input"
            else:
                lease = ProbeLease(self.hass, entry)
                succeeded = False
                try:
                    ident = await lease.probe(host, port, text_counts=text_counts)
                except CannotConnect:
                    errors["base"] = "cannot_connect"
                except ProbeError as err:
                    errors["base"] = _PROBE_ERRORS.get(str(err), "unsupported_device")
                else:
                    if ident.fingerprint != entry.data[CONF_FINGERPRINT]:
                        errors["base"] = "different_device"
                    else:
                        succeeded = True
                        lease.discard()
                        return self.async_update_reload_and_abort(
                            entry, data_updates={CONF_HOST: host, CONF_PORT: port, CONF_ADDRESS: ident.address, CONF_TEXT_COUNTS: text_counts}
                        )
                finally:
                    if not succeeded:  # error, wrong device or cancellation: the live session comes back
                        lease.release()
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): selector.TextSelector(),
                vol.Required(CONF_PORT, default=entry.data[CONF_PORT]): _number(1, 65535, 1),
                vol.Required(CONF_TEXT_COUNTS, default=cfgmod.parse_text_counts(entry.data)): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> QuidoOptionsFlow:
        return QuidoOptionsFlow()


class QuidoOptionsFlow(OptionsFlow):
    """Menu: general / one input / one output. Every submit is validated strictly (no rounding)."""

    def __init__(self) -> None:
        self._opts: dict[str, Any] = {}
        self._channel = 0
        self._staged: dict[str, Any] = {}
        self._op_id = ""
        self._staged_counter: dict[str, Any] = {}
        self._requested_edge = ""
        self._import_doc: yaml_io.ChannelsDocument | None = None
        self._import_plan: chimp.ImportPlan | None = None
        self._import_text = ""
        self._lease: ProbeLease | None = None
        self._replace_target: tuple[str, int] | None = None
        self._replace_plan: ReplacementPlan | None = None
        self._replace_ident: Identity | None = None

    @callback
    def async_remove(self) -> None:
        """The flow ended or was abandoned: a runtime paused for a probe is never left paused."""
        if self._lease is not None:
            self._lease.release()

    def _load(self) -> dict[str, Any]:
        o = self.config_entry.options
        return {
            OPT_POLL: o.get(OPT_POLL, DEFAULT_POLL),
            OPT_COUNTER_POLL: cfgmod.parse_counter_poll(o),
            OPT_NOTIF: o.get(OPT_NOTIF, "preserve"),
            OPT_INPUTS: {k: dict(v) for k, v in (o.get(OPT_INPUTS) or {}).items()},
            OPT_OUTPUTS: {k: dict(v) for k, v in (o.get(OPT_OUTPUTS) or {}).items()},
        }

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        self._opts = self._load()
        return self.async_show_menu(step_id="init", menu_options=["general", "input_pick", "output_pick", "counter_action_pick", "export_yaml", "import_yaml", "replace_device"])

    # ---- general
    async def async_step_general(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                self._opts[OPT_POLL] = cfgmod.validate_poll_interval(user_input[OPT_POLL])
            except ValueError:
                errors[OPT_POLL] = "invalid_poll_interval"
            try:
                counter_poll = cfgmod.validate_counter_poll_interval(user_input.get(OPT_COUNTER_POLL, DEFAULT_COUNTER_POLL))
            except ValueError:
                errors[OPT_COUNTER_POLL] = "invalid_counter_poll_interval"
            if not errors:
                self._opts[OPT_COUNTER_POLL] = counter_poll
                self._opts[OPT_NOTIF] = "automatic" if user_input.get(OPT_NOTIF) == "automatic" else "preserve"
                return self.async_create_entry(data=self._opts)
        schema = vol.Schema(
            {
                vol.Required(OPT_POLL, default=self._opts.get(OPT_POLL, DEFAULT_POLL)): _number(POLL_RANGE[0], POLL_RANGE[1], 1, "s"),
                vol.Required(OPT_COUNTER_POLL, default=cfgmod.parse_counter_poll(self._opts)): _number(
                    COUNTER_POLL_RANGE[0], COUNTER_POLL_RANGE[1], 1, "s"
                ),
                vol.Required(OPT_NOTIF, default=cfgmod.parse_notification_policy(self._opts)): _select(["preserve", "automatic"], "notification_management"),
            }
        )
        return self.async_show_form(step_id="general", data_schema=schema, errors=errors)

    # ---- inputs
    def _counts(self) -> tuple[int, int, int]:
        return tuple(self.config_entry.data[CONF_COUNTS])  # type: ignore[return-value]

    def _label(self, kind: str, idx: int) -> str:
        """Channel number + the CURRENT name of its HA sub-device, read at every open of the picker.

        Order: the user's name of the device, then the device name HA holds (imported hardware name or the translated
        fallback), then the runtime's imported name; offline (no runtime) the registry alone is enough."""
        name = None
        area_name = None
        fingerprint = logical_id_of(self.config_entry.data) if self.config_entry.data.get(CONF_FINGERPRINT) else None
        if fingerprint:
            dev = dr.async_get(self.hass).async_get_child_device_by_identifier(
                child_identifier(fingerprint, kind, idx), self.config_entry.entry_id
            )
            if dev is not None:
                name = dev.name_by_user or dev.name
                # the exact child device's own area only; a missing/deleted area leaves the label unchanged
                area = ar.async_get(self.hass).async_get_area(dev.area_id) if dev.area_id else None
                area_name = area.name if area is not None else None
        if not name:
            data = getattr(self.config_entry, "runtime_data", None)
            name = data.runtime.state.names.get((kind, idx)) if data else None
        if not name:
            return str(idx)
        return f"{idx} — {name} ({area_name})" if area_name else f"{idx} — {name}"

    async def async_step_input_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._channel = int(user_input["channel"])
            return await self.async_step_input_profile()
        n_in = self._counts()[0]
        opts = [selector.SelectOptionDict(value=str(i), label=self._label("input", i)) for i in range(1, n_in + 1)]
        schema = vol.Schema({vol.Required("channel"): selector.SelectSelector(selector.SelectSelectorConfig(options=opts))})
        return self.async_show_form(step_id="input_pick", data_schema=schema)

    async def async_step_input_profile(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        cur = self._opts[OPT_INPUTS].get(str(self._channel), {})
        if user_input is not None:
            self._staged = {"profile": user_input["profile"], "invert": bool(user_input["invert"])}
            return await {
                "binary": self.async_step_input_binary,
                "gestures": self.async_step_input_gestures,
                "counter": self.async_step_input_counter,
            }[user_input["profile"]]()
        schema = vol.Schema(
            {
                vol.Required("profile", default=cur.get("profile", "binary")): _select(list(PROFILES), "input_profile"),
                vol.Required("invert", default=bool(cur.get("invert", False))): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id="input_profile", data_schema=schema, description_placeholders={"channel": str(self._channel)}
        )

    def _save_input(self, extra: dict[str, Any]) -> ConfigFlowResult:
        cur = self._opts[OPT_INPUTS].get(str(self._channel), {})
        new = {**self._staged, **extra}
        raw = cur.get("counter_generation")
        gen = raw if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 1 else 0
        # The flow never inspected the stored ledger, so it never creates or advances positive proof. A real
        # profile change invalidates it (absent = unknown); the setup allocator, which holds the validated
        # store, is the only producer of a new positive generation. An unchanged profile keeps a valid one.
        if gen and new.get("profile") == cur.get("profile", "binary"):
            new["counter_generation"] = gen
        self._opts[OPT_INPUTS][str(self._channel)] = new
        return self.async_create_entry(data=self._opts)

    async def async_step_input_binary(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        cur = self._opts[OPT_INPUTS].get(str(self._channel), {})
        errors: dict[str, str] = {}
        if user_input is not None:
            mode = user_input.get("binary_delay_mode", DEFAULT_MODE)
            try:
                delay = validate_delay_ms(user_input.get("binary_delay_ms", DEFAULT_DELAY_MS))
            except ValueError:
                errors["binary_delay_ms"] = "invalid_binary_delay_ms"
            if mode not in DELAY_MODES:
                errors["binary_delay_mode"] = "invalid_binary_delay_mode"
            if not errors:
                dc = user_input["device_class"]
                extra: dict[str, Any] = {"device_class": None if dc == DEVICE_CLASS_NONE else dc}
                if delay != DEFAULT_DELAY_MS or mode != DEFAULT_MODE:  # defaults are never written (absent = 0 ms, fixed)
                    extra.update({"binary_delay_ms": delay, "binary_delay_mode": mode})
                return self._save_input(extra)
        d = user_input or cur
        cfg_in = cfgmod.parse_input(cur)
        schema = vol.Schema(
            {
                vol.Required("device_class", default=d.get("device_class") or DEVICE_CLASS_NONE): _select(
                    binary_device_class_options(), "binary_device_class"
                ),
                vol.Optional("binary_delay_ms", default=d.get("binary_delay_ms", cfg_in.binary_delay_ms)): _number(
                    DELAY_RANGE_MS[0], DELAY_RANGE_MS[1], DELAY_STEP_MS, "ms"
                ),
                vol.Optional("binary_delay_mode", default=d.get("binary_delay_mode", cfg_in.binary_delay_mode)): _select(
                    list(DELAY_MODES), "binary_delay_mode"
                ),
            }
        )
        return self.async_show_form(
            step_id="input_binary", data_schema=schema, errors=errors, description_placeholders={"channel": str(self._channel)}
        )

    async def async_step_input_gestures(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        cur = self._opts[OPT_INPUTS].get(str(self._channel), {})
        errors: dict[str, str] = {}
        legacy_gap = retained_legacy_gap(cfgmod.as_whole(cur.get("gap_ms")))
        gap_lo = GAP_MS_RANGE[0] if legacy_gap is not None else GAP_SELECT_MIN_MS
        if user_input is not None:
            try:
                g = validate_gesture_config(
                    cfgmod.as_whole(user_input["max_clicks"]),
                    cfgmod.as_whole(user_input["hold_ms"]),
                    cfgmod.as_whole(user_input["gap_ms"]),
                    user_input.get("gesture_format"),
                )
                if g.gap_ms < GAP_SELECT_MIN_MS and g.gap_ms != legacy_gap:
                    raise ValueError("gap_ms")  # a NEW choice below the minimum; only the retained stored value may pass
                if g.hold_ms < HOLD_SELECT_MIN_MS:
                    raise ValueError("hold_ms")  # a hold below the UI minimum is refused (the selector is always 100..10000)
            except ValueError:
                # report each field separately so the UI points at the broken one
                for key, lo_hi, step in (
                    ("max_clicks", MAX_CLICKS_RANGE, None),
                    ("hold_ms", (HOLD_SELECT_MIN_MS, HOLD_MS_RANGE[1]), STEP_MS),
                    ("gap_ms", (gap_lo, GAP_MS_RANGE[1]), STEP_MS),
                ):
                    try:
                        v = cfgmod.as_whole(user_input[key])
                        if key == "gap_ms" and isinstance(v, int) and not isinstance(v, bool) and v < GAP_SELECT_MIN_MS and v != legacy_gap:
                            raise ValueError  # a NEW value below the minimum
                        if key == "hold_ms" and isinstance(v, int) and not isinstance(v, bool) and v < HOLD_SELECT_MIN_MS:
                            raise ValueError  # a NEW value below the minimum
                        if isinstance(v, bool) or not isinstance(v, int) or not lo_hi[0] <= v <= lo_hi[1] or (step and v % step):
                            raise ValueError
                    except (ValueError, KeyError):
                        errors[key] = f"invalid_{key}"
            else:
                return self._save_input(
                    {"max_clicks": g.max_clicks, "hold_ms": g.hold_ms, "gap_ms": g.gap_ms, "gesture_format": g.output}
                )
        d = user_input or cur
        schema = vol.Schema(
            {
                vol.Required("max_clicks", default=d.get("max_clicks", DEFAULT_MAX_CLICKS)): _number(*MAX_CLICKS_RANGE, 1),
                vol.Required("hold_ms", default=d.get("hold_ms", DEFAULT_HOLD_MS)): _number(HOLD_SELECT_MIN_MS, HOLD_MS_RANGE[1], STEP_MS, "ms"),
                vol.Required("gap_ms", default=d.get("gap_ms", DEFAULT_GAP_MS)): _number(gap_lo, GAP_MS_RANGE[1], STEP_MS, "ms"),
                vol.Required("gesture_format", default=normalize_format(d.get("gesture_format"))): _select(
                    list(FORMATS), "gesture_format"
                ),
            }
        )
        return self.async_show_form(
            step_id="input_gestures", data_schema=schema, errors=errors, description_placeholders={"channel": str(self._channel)}
        )

    async def async_step_input_counter(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        cur = self._opts[OPT_INPUTS].get(str(self._channel), {})
        errors: dict[str, str] = {}
        if self._channel > 60:
            return self.async_abort(reason="counter_unsupported_channel")
        if user_input is not None:
            kind = user_input.get("unit_kind", "none")
            kind = None if kind == "none" else kind
            coef: float | None = None
            rate = 50.0
            try:
                coef = cfgmod.validate_coefficient(user_input.get("coefficient")) if kind else None
            except ValueError:
                errors["coefficient"] = "invalid_coefficient"
            try:
                rate = cfgmod.validate_max_rate(user_input.get("max_rate_hz"))
            except ValueError:
                errors["max_rate_hz"] = "invalid_max_rate"
            window = int(DEFAULT_RATE_WINDOW_S)
            try:
                window = cfgmod.validate_rate_window(user_input.get("rate_window_s", window))
            except ValueError:
                errors["rate_window_s"] = "invalid_rate_window"
            changed = (cur.get("unit_kind"), cur.get("coefficient")) != (kind, coef if kind else None) and bool(
                cur.get("unit_kind") or kind
            )
            if not errors and changed and cur.get("unit_kind") and not user_input.get("confirm_metrology_change"):
                errors["confirm_metrology_change"] = "confirm_required"
            mgmt = "managed" if user_input.get("counter_management") == "managed" else "preserve"
            edge = user_input.get("counter_edge") if user_input.get("counter_edge") in ("rising", "falling", "both") else None
            if mgmt == "managed" and edge is None:
                errors["counter_edge"] = "edge_required"
            if not errors:
                extra = {
                    "unit_kind": kind,
                    "coefficient": coef,
                    "max_rate_hz": rate,
                    "rate_window_s": window,
                    "sensors": list(user_input.get("sensors", ["total"])),
                    "counter_management": mgmt,
                    "counter_edge": edge if mgmt == "managed" else None,
                }
                already = cur.get("counter_management") == "managed" and cur.get("counter_edge") == edge
                if mgmt == "managed" and not already:  # new or changed intent: explicit confirmation required
                    self._staged_counter = extra
                    self._requested_edge = edge
                    return await self.async_step_counter_edge_confirm()
                return self._save_input(extra)
        d = user_input or cur
        schema = vol.Schema(
            {
                vol.Required("sensors", default=d.get("sensors", ["total"])): _select(list(COUNTER_SENSORS), "counter_sensor", True),
                vol.Required("unit_kind", default=d.get("unit_kind") or "none"): _select(["none", *UNIT_KINDS], "unit_kind"),
                vol.Optional("coefficient", default=d.get("coefficient") or 1000.0): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0.000001, max=1e9, step="any", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required("max_rate_hz", default=d.get("max_rate_hz", 50.0)): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0.001, max=10000, step="any", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required("rate_window_s", default=cfgmod.parse_input(d).counter.rate_window_s): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=RATE_WINDOW_RANGE[0], max=RATE_WINDOW_RANGE[1], step=1, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional("confirm_metrology_change", default=False): selector.BooleanSelector(),
                vol.Required("counter_management", default=d.get("counter_management", "preserve")): _select(
                    ["preserve", "managed"], "counter_management"
                ),
                vol.Optional("counter_edge", description={"suggested_value": d.get("counter_edge")}): _select(
                    ["rising", "falling", "both"], "counter_edge"
                ),
            }
        )
        return self.async_show_form(
            step_id="input_counter", data_schema=schema, errors=errors, description_placeholders={"channel": str(self._channel)}
        )

    async def async_step_counter_edge_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Explicit consent for a managed edge (it may reset the hardware count and affect other consumers).
        Merely selecting the counter profile is never consent; abandoning this step changes nothing."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("confirm"):
                return self._save_input(self._staged_counter)
            errors["confirm"] = "confirm_required"
        data = getattr(self.config_entry, "runtime_data", None)
        view = data.runtime.state.counters.get(self._channel) if data else None
        texts = await self._texts()
        return self.async_show_form(
            step_id="counter_edge_confirm",
            data_schema=vol.Schema({vol.Required("confirm", default=False): selector.BooleanSelector()}),
            errors=errors,
            description_placeholders={
                "channel": str(self._channel),
                "current": flow_text.edge_label(texts, view.edge if view else None),
                "requested": flow_text.edge_label(texts, self._requested_edge),
            },
        )

    # ---- YAML export / import of the channel configuration (see docs/en/import-export.md)
    async def _texts(self) -> dict[str, str]:
        """The translated wording for Home Assistant's configured language (flows have no per-user language)."""
        return await async_load_texts(self.hass, self.hass.config.language)

    async def async_step_export_yaml(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the whole channel configuration as YAML in a copyable text box (Home Assistant flows cannot offer a download)."""
        if user_input is not None:
            return self.async_abort(reason="export_done")
        text = chimp.export_text(self.hass, self.config_entry)
        schema = vol.Schema({vol.Required("yaml", default=text): selector.TextSelector(selector.TextSelectorConfig(multiline=True))})
        return self.async_show_form(step_id="export_yaml", data_schema=schema)

    async def _read_upload(self, file_id: str) -> str:
        def read() -> bytes:
            from homeassistant.components.file_upload import process_uploaded_file

            with process_uploaded_file(self.hass, file_id) as path:
                if path.stat().st_size > yaml_io.MAX_BYTES:  # never load an oversized upload into memory
                    return b"\x00" * (yaml_io.MAX_BYTES + 1)
                return path.read_bytes()

        raw = await self.hass.async_add_executor_job(read)
        return raw.decode("utf-8-sig", errors="replace")

    def _import_schema(self, suggested: str = "") -> vol.Schema:
        fields: dict[Any, Any] = {
            vol.Optional("yaml_text", description={"suggested_value": suggested}): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            )
        }
        if "file_upload" in self.hass.config.components:  # the upload endpoint exists only when that component is set up
            fields[vol.Optional("file")] = selector.FileSelector(selector.FileSelectorConfig(accept=".yaml,.yml,text/yaml,text/plain"))
        return vol.Schema(fields)

    async def async_step_import_yaml(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        texts = await self._texts()
        placeholders = {"problems": flow_text.none_text(texts)}
        text_in = ""
        if user_input is not None:
            text_in = user_input.get("yaml_text") or ""
            file_id = user_input.get("file")
            if bool(text_in.strip()) == bool(file_id):
                errors["base"] = "import_one_source"
            else:
                try:
                    text = text_in if text_in.strip() else await self._read_upload(file_id)
                    doc = chimp.parse_text(text)
                except yaml_io.DocumentError as err:
                    errors["base"] = "import_invalid"
                    placeholders["problems"] = import_text.issues_text(err.issues, texts)
                except Exception:  # noqa: BLE001 - an unreadable upload must be a form error, never a traceback
                    errors["base"] = "import_unreadable"
                else:
                    self._import_doc = doc
                    return await self._show_import_preview()
        return self.async_show_form(
            step_id="import_yaml", data_schema=self._import_schema(text_in), errors=errors, description_placeholders=placeholders
        )

    async def _show_import_preview(self, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        assert self._import_doc is not None
        plan = chimp.build_plan(self.hass, self.config_entry, self._import_doc)
        self._import_plan = plan
        texts = await self._texts()
        if plan.blocking:
            return self.async_show_form(
                step_id="import_yaml",
                data_schema=self._import_schema(),
                errors={"base": "import_blocked"},
                description_placeholders={"problems": import_text.issues_text(plan.blocking, texts)},
            )
        if not plan.has_changes:
            return self.async_abort(reason="import_no_change", description_placeholders={"preview": import_text.preview_text(plan, texts)})
        fields: dict[Any, Any] = {vol.Required("confirm", default=False): selector.BooleanSelector()}
        if plan.needs_hardware_confirmation:
            fields[vol.Required("confirm_hardware", default=False)] = selector.BooleanSelector()
        return self.async_show_form(
            step_id="import_preview",
            data_schema=vol.Schema(fields),
            errors=errors or {},
            description_placeholders={"preview": import_text.preview_text(plan, texts)},
        )

    async def async_step_import_preview(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        plan = self._import_plan
        if user_input is None or plan is None or self._import_doc is None:
            return await self._show_import_preview()
        errors: dict[str, str] = {}
        if not user_input.get("confirm"):
            errors["confirm"] = "confirm_required"
        if plan.needs_hardware_confirmation and not user_input.get("confirm_hardware"):
            errors["confirm_hardware"] = "confirm_required"
        if errors:
            return await self._show_import_preview(errors)
        texts = await self._texts()  # load wording before the write so a lookup problem cannot follow it
        result = await chimp.apply_import(
            self.hass, self.config_entry, self._import_doc, plan.token, hardware_confirmed=bool(user_input.get("confirm_hardware"))
        )
        saved = result.saved
        info = {
            "stage": flow_text.stage_label(texts, result.stage),
            "detail": flow_text.verbatim(texts, result.detail),
            "transitions": flow_text.list_text(texts, saved.get("outputs_transitions", [])),
            "registry": (str(saved.get("registry", 0)) if not saved.get("registry_unknown") else f"{saved.get('registry', 0)}+?"),
            "baselines": flow_text.list_text(texts, saved.get("baselines", [])),
            "unverified": flow_text.list_text(texts, saved.get("unverified", [])),
            "registry_channels": flow_text.list_text(texts, saved.get("registry_channels", [])),
            "registry_unknown": flow_text.list_text(texts, saved.get("registry_unknown", [])),
            "options": flow_text.yes_no(texts, saved.get("options")),
            "preview": import_text.preview_text(result.plan, texts) if result.plan else "",
        }
        if result.status == "stale":
            self._import_plan = result.plan
            return await self._show_import_preview({"base": "import_stale"})
        if result.status == "blocked":
            return await self._show_import_preview({"base": "import_blocked"})
        reason = {
            "done": "import_done",
            "done_unverified": "import_done_unverified",
            "no_change": "import_no_change",
            "failed": "import_failed",
            "saved_reload_failed": "import_saved_reload_failed",
        }[result.status]
        return self.async_abort(reason=reason, description_placeholders=info)

    # ---- device replacement wizard (separate from the address reconfiguration; see docs/en/replacement.md)
    async def async_step_replace_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Step 1: where is the replacement device? Read-only probe only; nothing is changed or written."""
        entry = self.config_entry
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                port = _valid_port(user_input[CONF_PORT])
                host = str(user_input[CONF_HOST]).strip()
                if not host:
                    raise ValueError("host")
            except ValueError:
                errors["base"] = "invalid_input"
            else:
                data = getattr(entry, "runtime_data", None)
                if (
                    data is not None
                    and data.runtime.connected
                    and (host, port) == (entry.data[CONF_HOST], entry.data[CONF_PORT])
                ):
                    errors["base"] = "replace_live_here"  # the configured device is answering at this very address
                else:
                    self._lease = self._lease or ProbeLease(self.hass, entry)
                    try:
                        ident = await self._lease.probe(host, port, pause_when_connected=False)
                    except CannotConnect:
                        errors["base"] = "cannot_connect"
                    except ProbeError as err:
                        errors["base"] = _PROBE_ERRORS.get(str(err), "unsupported_device")
                    else:
                        self._replace_target, self._replace_ident = (host, port), ident
                        return await self._show_replace_preview()
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=(user_input or {}).get(CONF_HOST, entry.data[CONF_HOST])): selector.TextSelector(),
                vol.Required(CONF_PORT, default=(user_input or {}).get(CONF_PORT, entry.data[CONF_PORT])): _number(1, 65535, 1),
            }
        )
        return self.async_show_form(step_id="replace_device", data_schema=schema, errors=errors)

    async def _replace_build(self) -> tuple[ReplacementPlan | None, str | None]:
        assert self._replace_target is not None and self._replace_ident is not None
        storage = await repl.load_storage(self.hass, self.config_entry)
        if storage.problem:
            return None, "replace_store_problem"
        host, port = self._replace_target
        plan = build_plan(self.config_entry.data, self.config_entry.options, storage.doc, self._replace_ident, host, port)
        if plan.blocked:
            return None, "replace_same_device"
        if repl.target_owner(self.hass, self.config_entry, plan.new_fp):
            return None, "replace_target_owned"
        return plan, None

    async def _show_replace_preview(self, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        plan, problem = await self._replace_build()
        if plan is None:
            return self.async_show_form(
                step_id="replace_device",
                data_schema=vol.Schema(
                    {
                        vol.Required(CONF_HOST, default=self._replace_target[0] if self._replace_target else ""): selector.TextSelector(),
                        vol.Required(CONF_PORT, default=self._replace_target[1] if self._replace_target else 10001): _number(1, 65535, 1),
                    }
                ),
                errors={"base": problem or "unsupported_device"},
            )
        self._replace_plan = plan
        return self.async_show_form(
            step_id="replace_preview",
            data_schema=vol.Schema({vol.Required("confirm", default=False): selector.BooleanSelector()}),
            errors=errors or {},
            description_placeholders={"preview": replacement_text.preview_text(plan, await self._texts())},
        )

    async def async_step_replace_preview(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Step 2: explicit confirmation. Everything is re-verified first; a changed target, ownership or configuration
        shows a new preview instead of applying the old one."""
        previewed = self._replace_plan
        if user_input is None or previewed is None or self._replace_target is None:
            return await self._show_replace_preview()
        if not user_input.get("confirm"):
            return await self._show_replace_preview({"confirm": "confirm_required"})
        host, port = self._replace_target
        self._lease = self._lease or ProbeLease(self.hass, self.config_entry)
        try:
            self._replace_ident = await self._lease.probe(host, port, pause_when_connected=False)
        except CannotConnect:
            return await self._show_replace_preview({"base": "replace_target_gone"})
        except ProbeError:
            return await self._show_replace_preview({"base": "replace_target_changed"})
        plan, problem = await self._replace_build()
        if plan is None:
            return await self._show_replace_preview()
        if plan.token != previewed.token:
            self._replace_plan = plan
            return await self._show_replace_preview({"base": "replace_stale"})
        texts = await self._texts()  # load wording before the replacement so a lookup problem cannot follow it
        outcome = await repl.apply(self.hass, self.config_entry, plan, self._replace_ident)
        if outcome.status in ("done", "saved_reload_failed", "saved_storage_unusable"):
            self._lease.discard()  # the entry reloads with the new identity
        else:
            self._lease.release()  # nothing changed: a runtime paused for the probe comes back
        placeholders = {
            "status": flow_text.status_label(texts, outcome.status),
            "detail": flow_text.verbatim(texts, outcome.detail),
            "steps": flow_text.steps_text(texts, outcome.steps),
        }
        reason = {
            "done": "replace_done",
            "saved_reload_failed": "replace_saved_reload_failed",
            "saved_storage_unusable": "replace_storage_unusable",
            "blocked": "replace_blocked",
            "store_problem": "replace_store_problem",
            "store_failed": "replace_failed",
            "failed": "replace_failed",
        }.get(outcome.status, "replace_failed")
        return self.async_abort(reason=reason, description_placeholders=placeholders)

    # ---- explicit counter actions (HA side only; the hardware counter is never written)
    async def async_step_counter_action_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        n_in = self._counts()[0]
        _, inputs, _ = cfgmod.parse_options(self.config_entry.options, n_in, 0)
        chans = [i for i, c in inputs.items() if c.profile == "counter" and i <= 60]
        if not chans:
            return self.async_abort(reason="no_counter_inputs")
        if user_input is not None:
            self._channel = int(user_input["channel"])
            self._op_id = uuid.uuid4().hex  # repeating the same confirmation can never apply twice
            return await self.async_step_counter_action()
        opts = [selector.SelectOptionDict(value=str(i), label=self._label("input", i)) for i in chans]
        schema = vol.Schema({vol.Required("channel"): selector.SelectSelector(selector.SelectSelectorConfig(options=opts))})
        return self.async_show_form(step_id="counter_action_pick", data_schema=schema)

    async def async_step_counter_action(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            action = user_input["action"]
            value = user_input.get("value")
            if not user_input.get("confirm"):
                errors["confirm"] = "confirm_required"
            elif action != "reset_total" and value is None:
                errors["value"] = "invalid_value"
            else:
                data = getattr(self.config_entry, "runtime_data", None)
                if data is None:
                    return self.async_abort(reason="entry_not_loaded")
                try:
                    await data.runtime.counter_action(self._channel, action, value, self._op_id)
                except CounterActionFailed as err:
                    errors["base"] = err.code
                else:
                    return self.async_abort(reason="counter_action_done")
        schema = vol.Schema(
            {
                vol.Required("action", default="adjust"): _select(["initial_offset", "adjust", "reset_total"], "counter_action"),
                vol.Optional("value"): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=1e12, step="any", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required("confirm", default=False): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id="counter_action", data_schema=schema, errors=errors, description_placeholders={"channel": str(self._channel)}
        )

    # ---- outputs
    async def async_step_output_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._channel = int(user_input["channel"])
            return await self.async_step_output_edit()
        n_out = self._counts()[1]
        opts = [selector.SelectOptionDict(value=str(i), label=self._label("output", i)) for i in range(1, n_out + 1)]
        schema = vol.Schema({vol.Required("channel"): selector.SelectSelector(selector.SelectSelectorConfig(options=opts))})
        return self.async_show_form(step_id="output_pick", data_schema=schema)

    async def async_step_output_edit(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        cur = self._opts[OPT_OUTPUTS].get(str(self._channel), {})
        errors: dict[str, str] = {}
        if user_input is not None:
            new_type, new_auth = user_input["type"], user_input["authority"]
            pulse = user_input.get("pulse_s", cur.get("pulse_s", 0.5))
            if new_type == "button":
                try:
                    pulse = cfgmod.validate_pulse_length(pulse)
                except ValueError:
                    errors["pulse_s"] = "invalid_pulse_s"
            mode = user_input.get("pulse_mode", cur.get("pulse_mode", "wait"))
            if mode not in PULSE_MODES:
                mode = "wait"
            if not errors:
                try:
                    return await self._apply_output(cur, new_type, new_auth, pulse, mode)
                except CommandRejected as err:
                    errors["base"] = f"output_change_{err.reason}"
        d = user_input or cur
        schema = vol.Schema(
            {
                vol.Required("type", default=d.get("type", "switch")): _select(list(OUTPUT_TYPES), "output_type"),
                vol.Required("authority", default=d.get("authority", "ha")): _select(list(AUTHORITIES), "output_authority"),
                vol.Optional("pulse_s", default=d.get("pulse_s", 0.5)): _number(0.5, 127.5, 0.5, "s"),
                vol.Optional("pulse_mode", default=d.get("pulse_mode", "wait")): _select(list(PULSE_MODES), "pulse_mode"),
            }
        )
        return self.async_show_form(
            step_id="output_edit", data_schema=schema, errors=errors, description_placeholders={"channel": str(self._channel)}
        )

    async def _apply_output(self, cur: dict, new_type: str, new_auth: str, pulse: float, mode: str = "wait") -> ConfigFlowResult:
        data = getattr(self.config_entry, "runtime_data", None)
        ch = self._channel
        old_type, old_auth = cur.get("type", "switch"), cur.get("authority", "ha")
        epoch = cur.get("mode_epoch", 1)
        if data is not None:
            ctrl = data.runtime.controller
            if new_type != old_type:
                plan = await ctrl.begin_type_change(ch, new_type)  # tombstone + marker first
                epoch = plan.new_epoch
            if new_auth != old_auth and new_type != "button":
                await ctrl.set_authority(ch, new_auth)
        self._opts[OPT_OUTPUTS][str(ch)] = {
            "type": new_type,
            "authority": new_auth,
            "mode_epoch": epoch,
            "pulse_s": pulse,
            "pulse_mode": mode,
        }
        return self.async_create_entry(data=self._opts)
