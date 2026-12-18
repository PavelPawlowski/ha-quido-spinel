# Pulse counters, energy, power and flow

**Language:** English · [Česky](../cs/counters.md) &nbsp;|&nbsp; Back to the [documentation index](index.md). Technical ledger rules (wrap, reset, gaps, persistence): [metering.md](../technical/metering.md).


The first 60 inputs of a Quido have a hardware pulse counter. Set the input's profile to **Pulse counter** (*Edit an input*) to get counter sensors for it.
This is **not a billing meter**: it is a Home Assistant view of a polled hardware counter.

## What the integration does with the hardware counter

* By default the hardware counter is only **read**. The integration sends no counter reset or subtract. Counter mode and input filter are set on the device
  (the input filter is not read, shown or managed by the integration).
* Resets, wraps and long outages are detected from the device uptime and a *maximum edge rate* bound you set (default 50 edges/s, range 0.001–10000). Ambiguous
  periods are recorded as **data gaps** instead of guessed; the last total is kept.
* Totals are stored by Home Assistant and survive restarts. Changing the coefficient affects future pulses only; history is not recalculated.

## Counter dialog

<p><a href="../assets/screenshots/en/input-28-pulse-counter-sensors-and-conversion.png"><img src="../assets/screenshots/en/input-28-pulse-counter-sensors-and-conversion.png" width="340" alt="Input 28 pulse counter dialog, top part: sensors chips, converted quantity Energy kWh, pulses per kWh 1000, maximum edge rate 50, rate calculation window 60 s"></a><br>
<sub><strong>Part 1 of 2 — top of the dialog.</strong> Sensors, conversion, maximum edge rate and the rate calculation window. The help text under the window field is cut off at the
bottom edge of this capture; it continues in part 2. <a href="../assets/screenshots/en/input-28-pulse-counter-sensors-and-conversion.png">Full size</a>.</sub></p>

<p><a href="../assets/screenshots/en/input-28-pulse-counter-edge-mode-scrolled.png"><img src="../assets/screenshots/en/input-28-pulse-counter-edge-mode-scrolled.png" width="340" alt="Input 28 pulse counter dialog scrolled to the bottom: full rate window help text, confirm change of coefficient or unit switch, counter edge mode Keep the Quido counter mode"></a><br>
<sub><strong>Part 2 of 2 — the same dialog scrolled to the bottom</strong> (the dialog was scrolled while capturing; <em>Maximum edge rate</em> and <em>Rate calculation window</em> appear again). It
shows the complete window help text, the confirmation switch for a coefficient/unit change and the counter edge mode. <a href="../assets/screenshots/en/input-28-pulse-counter-edge-mode-scrolled.png">Full size</a>.</sub></p>

**Sensors** (choose in the dialog; default *Total pulses*): *Raw hardware counter*, *Total pulses*, *Pulses since last read*, *Pulse rate*, and — only with a unit and coefficient —
*Energy / volume* (kWh or m³) and *Power / flow rate* (W or m³/h).

**Conversion:** *Converted quantity* = Energy (kWh) or Volume (m³); *Pulses per kWh / per m³* is the coefficient (default 1000). The coefficient is counts per unit of the
**hardware edge mode in use**: with *both edges* counted, one physical pulse cycle can give two counts, so set the coefficient for the way the counter counts.
Changing the coefficient or unit needs the confirmation switch. A coefficient change applies from the next interval (the interval spanning the change is recorded as a data gap
and not converted); a change between energy and volume starts a new total and new entity ids so statistics never silently continue a different quantity.

## Practical: the rate window (smooth versus responsive)

*Pulse rate*, *Power* and *Flow* are an **estimate** from the counts that successful counter reads detected during the last **window** W (*Rate calculation window / timeout*,
whole seconds 10–3600, default 60). The same W is the **timeout to zero**. It is independent of the *Hardware counter interval* (default 5 s; see
[configuration.md](configuration.md)), which it neither changes nor needs to follow.

* **Longer window → smoother, slower to react, can resolve slower loads.** A short burst is averaged away and the value falls back slowly after the load stops.
* **Shorter window → more responsive, steppier and more often 0.** Each count is a big step, and a slow load can fall to 0 between two pulses.
* **Once the window is covered** (a full W has passed since the baseline) one counted pulse equals `1/W` of rate; in power terms one count is `3 600 000 / (pulses_per_kWh × W)` watts. During the first W after a baseline the value is the detected counts divided by the **actual elapsed time** instead (so 1 count after 5 s is 0.2 counts/s, not `1/W`). Examples for a covered window at 1000 pulses/kWh:

| Window W | Power per single count | Rough use |
| --- | --- | --- |
| 30 s | 120 W | fast reaction, only for loads of several hundred watts |
| 60 s (default) | 60 W | general purpose |
| 120 s | 30 W | smoother for medium loads |
| 300 s | 12 W | small, slow loads |
| 600 s | 6 W | very small loads; reacts slowly |

### Why a low load shows zeros

A reading of exactly `0` is published after a full window without any detected pulse. That is a **timeout estimate, not proof that the load is really zero.** With
pulse interval = `3 600 000 / (power_W × pulses_per_kWh)` seconds, a load whose interval is longer than W can show `0` between two pulses.
Example from the integration's design notes: **12 W on a 2000 pulses/kWh meter gives one pulse about every 150 s, so a 120 s window can report `0` between two pulses.**
Choose a window clearly longer than the slowest pulse interval you want to resolve (a rule of thumb, not a guarantee: two or three pulses per window give a steadier value).
Low loads may also alternate between `1/W` and 0; that is quantisation, not a fault.

### Other things that affect the value

* After a Home Assistant restart, a reconnect or a failed read the rate is **unknown** and the first valid read is only a baseline. Then, until a full W has passed, it stays unknown until a count is detected (afterwards counts ÷ elapsed time). If no count is detected at all, the **next successful read after one complete clean window W publishes exactly `0`** (it does not stay unknown). Exception: after the internal memory bound was exceeded (shown as `recovering` in the diagnostics) the value stays unknown until a complete clean window has passed.
  Shortly after a baseline one early count can show a high value (1 count after 5 s = 360 W at 2000 pulses/kWh).
* Counts are attributed to the read that saw them (quantisation error of up to one counter interval at each end); a window shorter than the counter interval is not an average.
* Changing the window restarts the estimate of this input (unknown until a new baseline). It does not change the counter, the totals or the reading interval.
* The estimate lives in memory only and never writes to the Quido or the storage. Home Assistant diagnostics show per channel `window_s`, `phase`, the `overflows` count and the recovery lock.
* **Not claimed:** no accuracy or timing figure and no Energy-dashboard result are recorded for this estimator. It is a method with the limits above, not a guaranteed measurement.

## Setting your meter's starting reading (Home Assistant only)

*Configure → Counter: offset / adjustment / reset* (counter-profile inputs only).

<p><a href="../assets/screenshots/en/input-6-counter-action-initial-offset.png"><img src="../assets/screenshots/en/input-6-counter-action-initial-offset.png" width="340" alt="Input 6 counter action dialog: action Initial offset once, reading in kWh or m3 field empty, I confirm this change switch off"></a><br>
<sub>Counter action of input 6 (<em>Initial offset</em>). Nothing is written to the Quido. <a href="../assets/screenshots/en/input-6-counter-action-initial-offset.png">Full size</a>.</sub></p>

| Action | Effect |
| --- | --- |
| Initial offset (once) | adds the starting reading of your meter to the converted total, **once only** (a second attempt is refused) |
| Adjust total | sets the converted total to a reading you enter (pulse total untouched) |
| Reset total | sets the pulse total and the converted total to zero; later pulses are not lost or counted twice |

Each action needs the confirmation switch and changes **only Home Assistant's own total** — never the hardware counter or its mode. Values must be finite and ≥ 0, and a unit and coefficient must
be configured (except for reset). A lowered total is seen by Home Assistant statistics as a new cycle; history before it is not rewritten.

## Managing the counter edge (optional, may reset the hardware count)

*Counter edge mode* in the dialog above is *Keep the Quido counter mode* by default: the mode is only read. Choosing *Manage the counter edge* (rising, falling or both) and confirming
it lets the integration write that **one input's** counted edge (`0x6A`) after a fresh read, only when it differs, at most once per bootstrap (every new connection, a same-connection
re-bootstrap after you re-enable a child device or after the Quido's uptime decreased, and an explicit Repairs retry each start one permitted attempt). It never touches the input filter,
other channels or selector 0.

* **This may reset the hardware count and affects other consumers.** Home Assistant keeps its totals and starts a fresh baseline, but pulses in the uncertain window cannot be recovered
  and rates stay unknown until continuous samples exist. A lost reply does not mean nothing happened; the result is verified by readback.
* Leaving *Manage* keeps the device as it is; there is no automatic undo. The behaviour of your firmware (reset on mode write) is not verified here.

Pointer to rules and recovery: [metering.md](../technical/metering.md), [recovery.md](recovery.md).
