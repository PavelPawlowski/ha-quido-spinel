# Counters and temperature

> Technical reference (ledger rules, estimator details, managed edge). For practical settings such as the rate window, see [counters.md](../en/counters.md); all guides: [index.md](../en/index.md).

## Counter ledger

The Quido counts pulses in hardware (first 60 inputs, width reported in the response). The integration **reads** the counter (`0x60`, never with the reset bit, never `0x61`) together
with the device uptime (`0xF1`) and accumulates validated increments in a ledger: `raw_checkpoint`, `total_pulses`, converted `unit_total`, coefficient, unit kind, epochs, `gaps`, quality.

Per read the increment is classified (see `metering.py`):

| Situation | Result |
| --- | --- |
| first reading | **baseline**: checkpoint = raw, total 0 (not a lifetime value) |
| uptime went backwards | **reset** — never a delta, even if the new raw is higher; gap |
| raw dropped, uptime continuous, wrap provable | **wrap** — `raw + 2^bits − checkpoint` |
| raw dropped without uptime evidence | **ambiguous** (wrap vs reset) — gap |
| `max_rate × elapsed ≥ 2^bits` | **ambiguous** (several wraps cannot be excluded, even if new ≥ old) — gap |
| increment > `max_rate × elapsed` | **implausible** — gap |
| width or counter mode changed | baseline restarted — gap |

`elapsed` is the largest of the monotonic, device-uptime and wall-clock intervals, so downtime of Home Assistant can only make the check stricter. A gap keeps the last total, takes a new baseline and
increments `data_gaps`; it never invents pulses. `max_rate` defaults to 50 edges/s (20 ms default input filter, both edges); set it per input. With an 8-bit counter and a 30 s poll the default bound makes every read
ambiguous — the integration says so instead of guessing.

**Coefficient / unit change.** A confirmed change starts a new metrology epoch with an explicit boundary: the next counted interval spans the change, so its pulses are added to the native total but are **not** converted with either factor (reason `coefficient`, a recorded data gap); converted history before the change is kept; conversion with the new factor resumes from the next interval. A change of unit kind (energy ↔ volume) additionally starts a new unit total and a new `unit_epoch`; the converted sensors of epoch > 1 get a new unique id *and* a distinct name/entity id ("Energy (profile 3)") so Home Assistant statistics never silently continue a history that was reset in between. No separately recorded result exists for operational Energy-dashboard behaviour.

**Unrepresentable conversion.** If a counted interval's converted increment would not be finite, the finite converted history and the native total/checkpoint are still saved together, but the interval is recorded as a quality gap (reason `conversion`, `data_gaps` +1) and the derived converted power/flow of that interval is unknown (never 0 or infinity).

**Stored ledger validation.** Every persisted field (type, range, finiteness, owner fingerprint/channel, epochs, schema) is validated on load. A malformed record is never overwritten and never coerced: that counter is paused (`corrupt`, Repairs issue) while digital I/O and other counters continue.

**Persistence.** Checkpoint and total are one record, all channels of a poll cycle one save, performed *before* the new total is published. On a save failure the last consistent pair stays and the
sensor reports `save_pending`; the next read continues from the old checkpoint (nothing lost, nothing counted twice).

**Rate** is an estimate, see *Rate estimator (power / flow)* below. After a restart, reconnect, failed read or gap the first valid read is only a new baseline and the rate is unknown; before a full window `W` has passed it stays unknown until a count is detected (then counts divided by the actual elapsed time). After a full clean window `W` the next successful read publishes the covered value, which is exactly `0` when no increase was detected in the window (also if none was ever detected since the baseline). Only the overflow-recovery lock keeps it unknown until a complete clean window.

**Units.** *Energy* total in kWh (`total_increasing`), *Power* in W (`measurement`) = `3 600 000 × rate / coefficient` (rate in counts/s, coefficient in pulses per kWh); *Volume* m³ and *Flow* m³/h = `3 600 × rate / pulses_per_m³`. A coefficient change
applies from the next increment (history is not recalculated, `metrology_epoch` increases); a change of unit kind starts a new unit total (`unit_epoch`). The options flow requires an explicit confirmation for such changes.
No separately recorded result exists for Energy-dashboard behaviour (statistics, resets); the owner's general report of testing on a real Quido ETH is not disputed.

## Rate estimator (power / flow)

Per counter input option **Rate calculation window / timeout** (`rate_window_s`, whole seconds 10..3600, default 60; 120 = 2 minutes; the averaging window and the zero timeout; existing entries without it use 60, nothing is rewritten). It is separate from the hardware counter interval (default 5 s), which it neither changes nor needs to follow: a long window needs no faster or slower polling. The range is a documented engineering choice (not tied to the poll interval).

What the *Pulse rate*, *Power* and *Flow* sensors show is a **rolling estimate of the counts detected by successful reads over the window `W`** (`rate_window_s`), which is also the timeout to zero. It is an estimate of detected counts, not a physical measurement, and it never invents pulse timestamps:

1. The first valid read is a baseline; the rate is **unknown** (no invented pulse). `elapsed` is the real monotonic time since that baseline.
2. While `elapsed < W`: unknown until a count is detected, then `detected counts since the baseline / elapsed` (several counts between two reads are added together, never assumed to be one pulse). The held count therefore decays as `1/elapsed` while the load stops.
3. From `elapsed >= W`: `counts detected by the reads of the last W seconds / W`. Each successful read updates the value; when the load stops the value drops in steps as each detecting read leaves the window, and the **next successful** read after the last detecting read is `W` old publishes exactly `0`. Without any increase since the baseline: unknown until `W`, then `0`. The first count after a zero is divided by the full `W` (`1 count = 1/W`), never by a short elapsed time.
4. Everything is measured with the monotonic clock of the Home Assistant host, per input, independently, kept only in RAM. Expiry, coverage and zero all use the same `difference >= W` comparison of monotonic readings; at extreme rounding of the timestamps a count can expire at the very read that first covers `W`, so continuity at that instant is not guaranteed.
5. Memory is bounded: if more increase-reads than `2 × ceil(W / counter interval) + 2` would be needed, nothing is dropped silently: the estimator re-baselines and stays **unknown** until a complete clean `W` has passed (the lock survives holes, a child disable/enable and the internal rebootstrap or reconnect that follows, even one whose counter-mode read fails; only a restart or reload of the config entry clears it). The overflow count and the recovery state appear per channel in the Home Assistant diagnostics.

Boundaries: a failed read (after the transport's own bounded read retry), group unavailability or a reconnect discards the estimate; the **next successful read** is only the new baseline (its increment is not used, even if the counter increased meanwhile). A successfully read sample that the ledger classifies as a gap (reset, wrap ambiguity, implausible increment, width/mode/coefficient change, edge write window) also discards the estimate, but **that sample itself is the new baseline**, so a positive increment on the very next read already gives a rate. A missing continuity longer than `2 × counter interval + 3 × request timeout + 1 s` is a hole (the sample after it is the baseline), as are a save failure of the sample, a window, coefficient, unit, edge or profile change, or disabling/re-enabling the child. Totals still reconcile by the ledger rules, which are unchanged. Zero is never asserted across a period without confirmed reads. The estimator never touches totals, the Store (no write is made only to advance it), the counter traffic or any output, and never writes to the Quido. The Home Assistant diagnostics download shows per counter channel `rate`: `window_s`, `phase` (`none`, `warmup`, `ok` or `recovering`), the lifetime `overflows` count and the `recovering` lock; it adds no entity or setting and contains no timestamps, addresses or raw values.

Limits, honestly: the counter is polled, so individual edge times are unknown. Counts are attributed to the read that saw them, which gives a quantisation error of up to one counter interval at each end of an interval (at 5 s polling and 150 s between pulses that is about ±3 %), and counts are quantised: one count equals `1/W` of rate (at `W` = 60 s and 2000 pulses/kWh that is 30 W; 1 count in a window is 30 W, 4 counts at once after a zero are 120 W), so low loads alternate between `1/W` and 0. Shortly after a baseline `counts/elapsed` is deliberately not limited, so one count a few seconds after the baseline can show a high value (1 count after 5 s = 360 W at 2000 pulses/kWh). Averaging over `W` is not proven to be physically lossless in energy: the counts are placed at the reads that detected them (a pulse can shift by up to one read interval), the value is not the physical mean of the same wall-clock window. A window shorter than the counter interval (or the continuity limit) divides a whole interval's counts by `W` and is not an average over `W`; this is documented, not blocked. These are limits of the method, not guarantees of accuracy. A timeout `0` is an estimate, not proof that the power or flow is really zero: **12 W on a 2000 pulses/kWh meter gives one pulse about every 150 s, so a 120 s window can report `0` between two pulses**; choose a window longer than the slowest interval you want to resolve.

Examples (rate in counts/s; `P = 3 600 000 × rate / pulses_per_kWh`): 1 count in 10 s = 0.1/s → 900 W at 400, 360 W at 1000, 180 W at 2000 pulses/kWh; 1 count in 150 s at 2000 pulses/kWh = 12 W. Gas: `m³/h = 3 600 × rate / pulses_per_m³`, e.g. 0.5/s at 100 pulses/m³ = 18 m³/h. The default coefficient 1000 stays; the coefficient is counts per unit of the **selected hardware edge mode**. With *both edges* counted one physical pulse cycle can give two counts, so set the coefficient for the way the counter counts.

No separate real-hardware acceptance result for the estimator (physical meters, timing, Energy dashboard) is recorded; the owner's general report of testing on a real Quido ETH is not disputed, and no estimator accuracy or timing figure is claimed.

## Reading cadence

Counters have their own timer: *Hardware counter interval* (`counter_poll_interval`, whole seconds 1..60, default 5), independent of the general poll interval (5..300 s, default 30). Only active counter inputs are read (counting not off, or managed); with none, no periodic counter traffic exists. A shorter interval loads the Quido and Home Assistant more; 30 s / 5 s is a starting proposal, not a certification.
Unchanged counter values are not rewritten to the Store on every read (any increment, state change or an old durable checkpoint is saved); see architecture §11. Every counter read is paired with the device uptime and a measured monotonic sample time.

## Temperature

`0x58` returns per slot a status (`V` valid, `H` overflow, `L` underflow) and signed tenths. Only `V=1` and no overflow/underflow yields a value; `-9999` is a documented sentinel and never a value. `0x51` is used when `0x58`
answers "unknown instruction". The unit comes from `0x1D` (C/F/K); if it cannot be read the sensor is unavailable. A failing slot affects only itself; the digital groups are independent. Sensor detection can take ≈ 10 s (manual).

## Explicit manual actions (HA side only)

Options → *Counter: offset / adjustment / reset* (counter-profile inputs only, first 60). Each action needs a confirmation checkbox and writes **only** Home Assistant's own ledger — never the hardware counter, its mode or the raw checkpoint.

| Action | Effect |
| --- | --- |
| Initial offset | adds the starting reading of your meter to the converted total, **once only** (a second attempt is refused) |
| Adjustment | sets the converted total to a reading you enter (pulse total untouched) |
| Reset total | sets the pulse total and the converted total to zero; the raw checkpoint stays, so later pulses are not lost or counted twice |

Values must be finite and ≥ 0 and a unit (energy/volume + coefficient) must be configured (except reset). The action, the checkpoint and the total are saved in **one** record before it is published; on a save failure
nothing changes and the same confirmation can be repeated safely — every confirmation carries an operation id, so a repeated or replayed confirmation is applied at most once (the last 16 ids are kept in the ledger).
Statistics: a lowered total (adjustment down, reset) is seen by Home Assistant as a new `total_increasing` cycle; history before it is not rewritten or mixed. Sensors expose `offset_applied`, `manual_adjustments`, `resets`.

## Managed counter edge

Per counter input: `counter_management` = `preserve` (default, also for missing/legacy values; the mode is only read) or `managed` with `counter_edge` = `rising`/`falling`/`both` (no raw or "off" choice). Choosing the counter profile is never consent; the options flow shows channel, the edge currently read (or *unknown*), the requested edge and the warning that applying a counter mode may reset the hardware count, lose continuity and affect other consumers, and requires an explicit confirmation (also when a managed edge is changed). Abandoning the dialog changes nothing; leaving managed later keeps the device as it is.

Only the running persisted entry applies it, after verified identity: read `0x6B` first; if the channel already reports the edge nothing is written (also after every reconnect). Otherwise **before** the single `0x6A` write (one channel 1..min(60, input count), no retry) the ledger is saved with a `pending_edge` marker, an advanced metrology epoch and the consistent totals/checkpoint — if that save fails nothing is sent. After the write (or after any failure, timeout, crash or restart) fresh reads close the window: mode read back, a **fresh raw baseline** taken, the marker cleared atomically, totals and converted history retained, rate/period unknown until continuous valid samples. A raw value after a possible reset is never compared with the old checkpoint (no wrap, no fake delta). A persistent refusal/mismatch is a translated issue (Repairs retry) and gets one automatic attempt per bootstrap/application (each new connection, and a same-connection re-bootstrap after a child device is re-enabled or the device uptime decreases, re-arms it; an explicit Repairs retry is separate), not one on every poll. Leaving the counter profile and coming back starts from a fresh baseline (`baseline_required`). Hardware filter, subtract/reset, selector 0, unlock and everything else stay unreachable. Physical behaviour of the target firmware (reset on mode write, edge semantics) is **not verified**.

## Profile evidence, serialised samples and stale operations

* **Profile away/back and missing evidence.** Every counter-profile input carries a stable **positive** per-input `counter_generation` in the options (config entry storage, independent of the meter store); the options flow never creates or advances it: every profile change **invalidates** it (the key is removed, unknown) atomically with the profile, and only the setup allocator, which holds the loaded store, creates a fresh positive value. A counter ledger remembers the generation it last counted under (`profile_generation`). At counter setup the away interval is never integrated when the evidence is missing or different: an **unversioned** configuration (generation 0 or absent) cannot prove that no away/back transition happened between runtime instances, so it keeps all HA totals/history, records a quality gap with a fresh raw baseline (reason `profile`), advances the metrology epoch and leaves the rate unknown — no stale delta, no hardware action. A **matching positive** generation is ordinary restart/downtime continuity (offline pulses are counted, no rebaseline). Legacy or invalid native options (counter profile without a valid positive generation: missing, `null`, text, 0, `false`) are migrated **once** at entry setup, after the meter store is loaded, to a **fresh** generation that always differs from the generation the channel's loaded ledger holds (ledger generation + 1, or 1 when there is none), so a constant can never collide with an existing ledger and fake continuity; healthy positive options are never touched (no reload, no hardware action, no managed permission, no device I/O); that first run takes the one-time conservative gap baseline and later unchanged versioned restarts keep continuity. The best-effort `baseline_required` marker remains a secondary marker; a failed save of it is remembered (`profile_boundary_unsaved` in diagnostics). There is no exception for programmatic/unversioned profile transitions.
* **Serialized samples.** The raw/uptime reads of a poll and their commit run under the same counter lock as the managed-edge transaction, so a sample captured before a reset can never be applied after the fresh baseline (otherwise a stale pre-reset value could corrupt the post-reset checkpoint).
* **Operation identity.** A managed-edge operation captures (connection epoch, application generation, child lifecycle counter) before its first await and re-checks it after the lock, after the reads, before staging the pending marker and in the last-moment send guard; a disable/re-enable of the child, an explicit retry or a reconnect makes the older operation stale (no staging, no write).
* **Error replies.** An error ACK frame carries no data; one with a payload violates the error schema and is discarded like any schema-invalid frame (no completion, no liveness). Only a clean ACK 02 is "unknown instruction".
* **Notification discovery.** Every configuration write needs a complete successful fresh discovery first (including after a disable): a failed `0x16`/`0x11` readback after the disable stops with `read_failed`, never an enable.
