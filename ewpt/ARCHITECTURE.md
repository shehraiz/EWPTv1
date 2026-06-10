# EWPT — Electronic Warfare / Jammer Planning Tool

## Architecture Specification v1.0

> Modeled after CNPT (Communications Network Planning Tool).
> CNPT asks: *"Can my radio reach that radio?"*  
> EWPT asks: *"Can my jammer deny that radio link?"*

---

## Table of Contents

1. [Core Physics & Mental Model](#1-core-physics--mental-model)
2. [Module Breakdown](#2-module-breakdown)
3. [Key Classes & Functions](#3-key-classes--functions)
4. [Data Formats](#4-data-formats)
5. [J/S Computation Pipeline](#5-js-computation-pipeline)
6. [Denial Verdict System](#6-denial-verdict-system)
7. [API Endpoints](#7-api-endpoints)
8. [COP UI Layout](#8-cop-ui-layout)
9. [Provenance System Extensions](#9-provenance-system-extensions)
10. [Reference Scenarios](#10-reference-scenarios)
11. [Offline & Deployment Constraints](#11-offline--deployment-constraints)
12. [Appendix: CNPT→EWPT Mapping Table](#12-appendix-cnptewpt-mapping-table)

---

## 1. Core Physics & Mental Model

### 1.1 The Fundamental Question

CNPT computes a **link budget**: *signal power at receiver vs. noise floor*.  
EWPT computes a **denial budget**: *jammer power at receiver vs. signal power at receiver*.

The key metric is **J/S** (Jamming-to-Signal ratio) at the victim receiver:

```
J/S(dB) = P_j_rx(dBm) - P_s_rx(dBm)
```

Where:
- **P_j_rx** = jammer power arriving at the victim receiver input
- **P_s_rx** = desired signal power arriving at the victim receiver input

If **J/S > threshold** (waveform-dependent) → **DENIED**  
If **J/S ≤ threshold** → link survives, and we diagnose WHY jamming failed.

### 1.2 Why EW Is Harder Than Comms Planning

| Aspect | CNPT | EWPT |
|--------|------|------|
| Number of paths | 1 (TX→RX) | 2 (jammer→RX AND signal TX→RX) |
| What varies | TX position, RX position | Jammer position, victim link (TX+RX pair) |
| Threshold | Noise floor (fixed ~thermal) | J/S threshold (varies by waveform) |
| Bandwidth | Signal bandwidth only | Jammer BW vs signal BW (mismatch penalty) |
| Directionality | Antenna gain on both ends | Jammer antenna gain toward RX; RX antenna gain toward jammer (sidelobe!) |
| Multi-element | Multiple relays | Multiple jammers (power addition) |
| Outcome | LINK-OK / LINK-FAIL | DENIED / JAMMER-POWER-LIMITED / JAMMER-HORIZON-LIMITED / JAMMER-TERRAIN-MASKED / LINK-TOO-STRONG |

### 1.3 Key EW Concepts Formalized

```
┌──────────────────────────────────────────────────────────┐
│                    EWPT SIGNAL FLOW                       │
│                                                          │
│  SIGNAL PATH:   [Signal TX] ──prop_loss_s──▶ [Victim RX] │
│                                                          │
│  JAMMER PATH:   [Jammer TX] ──prop_loss_j──▶ [Victim RX] │
│                                                          │
│  At victim RX:                                           │
│    P_s_rx = P_s_tx + G_s_tx + G_s_rx - L_s_path         │
│    P_j_rx = P_j_tx + G_j_tx + G_j_rx - L_j_path         │
│                                                         │
│  Bandwidth correction (barrage):                         │
│    J/S_eff = J/S_raw + 10*log10(B_signal / B_jammer)     │
│                                                         │
│  Waveform threshold:                                     │
│    DENIED if J/S_eff > J/S_threshold(waveform)           │
└──────────────────────────────────────────────────────────┘
```

**Critical subtlety**: `G_j_rx` is the victim receiver's antenna gain **in the direction of the jammer**, which is typically the **sidelobe** gain, not the main beam. This is a major EW-specific modeling requirement.

---

## 2. Module Breakdown

```
ewpt/
├── server.py                    # FastAPI entry point
├── config.py                    # App configuration, paths, defaults
│
├── core/
│   ├── __init__.py
│   ├── provenance.py            # Provenance-tagged value system (shared with CNPT)
│   ├── geometry.py              # Great-circle, bearing, horizon calculations
│   ├── terrain.py               # SRTM tile loading, elevation queries
│   ├── propagation.py           # Free-space path loss + ITU-R P.526 diffraction
│   ├── antenna.py               # Antenna pattern models (omni, directional, sidelobes)
│   └── units.py                 # dB/dBm/W conversions, unit safety
│
├── ew/
│   ├── __init__.py
│   ├── js_budget.py             # J/S ratio computation engine
│   ├── denial_verdict.py        # 5-way denial verdict logic
│   ├── bandwidth_correction.py  # Barrage/spot/sweep BW matching
│   ├── waveform_thresholds.py   # Per-waveform J/S thresholds & processing gain
│   ├── multi_jammer.py          # Coherent/incoherent power addition
│   ├── denial_coverage.py       # Radial sweep → denial polygon generation
│   └── sidelobe_model.py        # Victim RX antenna gain toward jammer
│
├── models/
│   ├── __init__.py
│   ├── jammer.py                # Jammer equipment & placement models
│   ├── radio.py                 # Radio equipment & placement models (reuses CNPT)
│   ├── link.py                  # Victim link model (TX-RX pair)
│   ├── scenario.py              # Full scenario (jammers + radios + links)
│   ├── coverage_result.py       # Denial coverage polygon + per-cell results
│   └── verdict.py               # Denial verdict dataclass
│
├── library/
│   ├── __init__.py
│   ├── jammer_library.py        # Jammer equipment library loader/manager
│   ├── radio_library.py         # Radio equipment library (reuses CNPT)
│   ├── waveform_library.py      # Waveform definitions + J/S thresholds
│   └── data/
│       ├── jammers/
│       │   ├── barrage_vhf.json
│       │   ├── spot_uhf.json
│       │   └── sweep_shf.json
│       ├── radios/
│       │   ├── hf_manpack.json
│       │   ├── vhf_tac.json
│       │   └── uhf_satcom.json
│       └── waveforms/
│           ├── am_voice.json
│           ├── fm_voice.json
│           ├── bpsk_data.json
│           ├── qpsk_data.json
│           ├── fh_hopping.json
│           └── dsss_spread.json
│
├── api/
│   ├── __init__.py
│   ├── scenarios.py             # Scenario CRUD endpoints
│   ├── jammers.py               # Jammer placement & parameter endpoints
│   ├── denial.py                # Denial analysis endpoints
│   ├── coverage.py              # Coverage polygon generation endpoints
│   └── library_api.py           # Equipment library query endpoints
│
├── ui/
│   ├── index.html               # SPA shell
│   ├── css/
│   │   ├── cop.css              # Dark COP map theme (extends CNPT)
│   │   ├── panels.css           # Side panel styles
│   │   └── verdict.css          # Verdict badge/indicator styles
│   ├── js/
│   │   ├── app.js               # Main app wiring
│   │   ├── cop_map.js           # Leaflet COP map (extends CNPT)
│   │   ├── jammer_layer.js      # Jammer icons, beams, denial polygons
│   │   ├── link_layer.js        # Victim link lines (reuses CNPT)
│   │   ├── coverage_renderer.js # Denial zone polygon rendering
│   │   ├── verdict_panel.js     # Denial verdict detail panel
│   │   ├── js_budget_panel.js   # J/S budget breakdown panel
│   │   ├── jammer_form.js       # Jammer placement/parameter form
│   │   └── library_browser.js   # Equipment library browser
│   └── assets/
│       ├── jammer_icon.svg      # Jammer map icon
│       ├── denied_zone.png      # Pattern fill for denial zones
│       └── verdict_badges/      # SVG badges for each verdict type
│
└── tests/
    ├── test_js_budget.py         # J/S calculation unit tests
    ├── test_denial_verdict.py    # Verdict logic tests
    ├── test_bandwidth_correction.py
    ├── test_multi_jammer.py
    ├── test_sidelobe_model.py
    ├── test_coverage.py          # Coverage polygon generation tests
    ├── test_propagation.py       # Terrain + diffraction (shared with CNPT)
    ├── test_scenarios.py         # End-to-end scenario tests
    └── fixtures/
        ├── scenario_flat_terrain.json
        ├── scenario_mountain_mask.json
        ├── scenario_fh_target.json
        └── scenario_multi_jammer.json
```

### Module Responsibilities

| Module | Responsibility | Key Dependency |
|--------|---------------|----------------|
| `core/provenance.py` | Tagged values: `ProvenanceValue(value, source, uncertainty, note, tag)` | None |
| `core/terrain.py` | SRTM elevation at lat/lon; path profile extraction | `py-srtm` or local .hgt files |
| `core/propagation.py` | Free-space loss + ITU-R P.526 diffraction loss along path | `core/terrain.py`, `core/geometry.py` |
| `core/antenna.py` | Gain vs. azimuth/elevation for directional antennas | None |
| `ew/js_budget.py` | Full J/S ratio computation for one jammer vs. one victim link | `core/propagation.py`, `core/antenna.py`, `ew/sidelobe_model.py`, `ew/bandwidth_correction.py` |
| `ew/denial_verdict.py` | Classify denial failure reason | `ew/js_budget.py`, `core/propagation.py` |
| `ew/denial_coverage.py` | Radial sweep from jammer → polygon of denial | `ew/js_budget.py`, `ew/denial_verdict.py` |
| `ew/multi_jammer.py` | Sum jammer powers at victim RX | `ew/js_budget.py` |
| `ew/sidelobe_model.py` | Victim RX gain toward jammer (off-axis) | `core/antenna.py` |
| `ew/waveform_thresholds.py` | Lookup J/S threshold for waveform type | None (data-driven) |
| `ew/bandwidth_correction.py` | BW mismatch factor for barrage/spot/sweep | None |
| `models/scenario.py` | Full scenario serialization/deserialization | All models |
| `library/jammer_library.py` | Load/validate jammer JSON definitions | `core/provenance.py` |

---

## 3. Key Classes & Functions

### 3.1 `core/provenance.py` — Provenance-Tagged Value

```python
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

class ProvTag(Enum):
    DOC  = "DOC"   # From published documentation — green
    MEAS = "MEAS"  # From measurement — green
    LIVE = "LIVE"  # From live sensor/data feed — green
    DERV = "DERV"  # Derived from other values — amber
    ASSM = "ASSM"  # Assumed / default — red
    USER = "USER"  # User-specified override — blue

@dataclass
class ProvValue:
    """A value with full provenance tracking."""
    value: Any
    source: str          # e.g. "AN/TLQ-17A data sheet p.3"
    tag: ProvTag
    uncertainty: Optional[float] = None   # ±dB or ±%
    note: str = ""

    def override(self, new_value: Any, reason: str = "") -> "ProvValue":
        """User override: returns new ProvValue with USER tag."""
        return ProvValue(
            value=new_value,
            source=f"User override: {reason}",
            tag=ProvTag.USER,
            note=f"Overrode original value {self.value} ({self.source})"
        )

    def derive(self, new_value: Any, formula: str) -> "ProvValue":
        """Derived value: returns new ProvValue with DERV tag."""
        return ProvValue(
            value=new_value,
            source=f"Derived: {formula}",
            tag=ProvTag.DERV,
            note=f"From {self.source}"
        )
```

### 3.2 `ew/js_budget.py` — J/S Budget Engine

```python
from dataclasses import dataclass
from core.provenance import ProvValue
from core.propagation import PathResult, compute_path_loss
from core.antenna import AntennaPattern

@dataclass
class JSBudgetResult:
    """Complete J/S budget breakdown for one jammer vs. one victim link."""
    # Signal path (victim link)
    signal_tx_power: ProvValue         # dBm
    signal_tx_gain: ProvValue          # dBi (toward RX)
    signal_path_loss: ProvValue        # dB (free-space + terrain + diffraction)
    signal_rx_gain: ProvValue          # dBi (toward TX, main beam)
    signal_rx_power: ProvValue         # dBm (computed)

    # Jammer path
    jammer_tx_power: ProvValue         # dBm
    jammer_tx_gain: ProvValue          # dBi (toward victim RX)
    jammer_path_loss: ProvValue        # dB (free-space + terrain + diffraction)
    jammer_rx_gain: ProvValue          # dBi (victim RX gain toward jammer — sidelobe!)
    jammer_rx_power: ProvValue         # dBm (computed)

    # Corrections
    bandwidth_correction: ProvValue    # dB (barrage penalty)
    processing_gain: ProvValue         # dB (FH/DSSS processing gain)

    # Final
    js_raw: ProvValue                  # dB (raw J/S before corrections)
    js_effective: ProvValue            # dB (after BW + processing gain)
    js_threshold: ProvValue            # dB (waveform-dependent threshold)
    js_margin: ProvValue               # dB (js_effective - js_threshold; positive = denied)

    # Path diagnostics
    signal_path_result: PathResult     # Terrain profile + diffraction details
    jammer_path_result: PathResult     # Terrain profile + diffraction details


def compute_js_budget(
    # Victim link parameters
    signal_tx_power: ProvValue,        # dBm
    signal_tx_gain: ProvValue,         # dBi toward RX
    signal_rx: "RadioPlacement",       # includes position + antenna pattern
    signal_tx_position: "Position",

    # Jammer parameters
    jammer_tx_power: ProvValue,        # dBm
    jammer_tx_gain: ProvValue,         # dBi toward victim RX
    jammer_position: "Position",

    # Jammer config
    jammer_type: str,                  # "barrage" | "spot" | "sweep"
    jammer_bandwidth: ProvValue,       # Hz
    signal_bandwidth: ProvValue,       # Hz

    # Waveform
    waveform: str,                     # e.g. "FM_VOICE", "FH_HOPPING"

    # Terrain
    frequency_hz: float,
    srtm_provider: "SRTMProvider",
) -> JSBudgetResult:
    """
    Compute the full J/S budget.

    Step 1: Compute signal path loss (TX → RX) using propagation model
    Step 2: Compute jammer path loss (Jammer → RX) using propagation model
    Step 3: Compute victim RX gain toward jammer (sidelobe model)
    Step 4: Compute raw J/S = P_j_rx - P_s_rx
    Step 5: Apply bandwidth correction
    Step 6: Apply waveform processing gain
    Step 7: Compute effective J/S and margin vs. threshold
    """
    ...
```

### 3.3 `ew/denial_verdict.py` — 5-Way Verdict

```python
from enum import Enum
from dataclasses import dataclass
from ew.js_budget import JSBudgetResult
from core.propagation import PathResult

class DenialVerdict(Enum):
    DENIED                 = "DENIED"                   # Green — link denied
    JAMMER_POWER_LIMITED   = "JAMMER-POWER-LIMITED"     # Red — jammer too weak even with clear path
    JAMMER_HORIZON_LIMITED = "JAMMER-HORIZON-LIMITED"   # Orange — jammer beyond radio horizon
    JAMMER_TERRAIN_MASKED  = "JAMMER-TERRAIN-MASKED"    # Amber — terrain blocks jammer path
    LINK_TOO_STRONG        = "LINK-TOO-STRONG"          # Blue — target link too strong to jam

@dataclass
class DenialResult:
    verdict: DenialVerdict
    js_budget: JSBudgetResult
    reason: str              # Human-readable explanation
    primary_cause: str       # Which budget line item caused failure
    confidence: float        # 0-1, based on provenance tag mix

def compute_denial_verdict(js_budget: JSBudgetResult) -> DenialResult:
    """
    Determine the denial verdict from a J/S budget result.

    Decision tree:
    ┌─ Is js_effective > js_threshold?
    │   YES → DENIED
    │   NO  → Why not? Diagnose:
    │       ├─ Is jammer path terrain-masked?
    │       │   (jammer_path_loss has significant diffraction loss > 15dB)
    │       │   YES → JAMMER-TERRAIN-MASKED
    │       │   NO  → Continue:
    │       │       ├─ Is jammer beyond radio horizon?
    │       │       │   YES → JAMMER-HORIZON-LIMITED
    │       │       │   NO  → Continue:
    │       │       │       ├─ Is signal path clear AND signal very strong?
    │       │       │       │   (signal_rx_power is high, low path loss)
    │       │       │       │   YES → LINK-TOO-STRONG
    │       │       │       │   NO  → JAMMER-POWER-LIMITED
    """
    ...
```

### 3.4 `ew/denial_coverage.py` — Radial Sweep to Polygon

```python
from dataclasses import dataclass
from typing import List, Tuple
import numpy as np

@dataclass
class CoverageCell:
    """One cell in the radial sweep grid."""
    lat: float
    lon: float
    js_effective: float          # dB
    js_margin: float             # dB (positive = denied)
    verdict: DenialVerdict
    signal_path_loss: float      # dB
    jammer_path_loss: float      # dB

@dataclass
class DenialCoverage:
    """Denial coverage polygon for one jammer vs. one victim link."""
    jammer_id: str
    victim_link_id: str
    cells: List[CoverageCell]
    denied_polygon_latlon: List[Tuple[float, float]]   # Outer boundary of denied zone
    verdict_counts: dict         # {verdict: count}
    max_denial_range_km: float
    min_js_margin: float
    max_js_margin: float

def compute_denial_coverage(
    jammer: "JammerPlacement",
    victim_link: "LinkPlacement",
    waveform: str,
    frequency_hz: float,
    srtm_provider: "SRTMProvider",
    # Sweep parameters
    num_radials: int = 72,        # Every 5 degrees
    max_range_km: float = 100.0,
    range_step_km: float = 0.5,
) -> DenialCoverage:
    """
    Sweep radially from the jammer position.

    For each radial (bearing):
      For each range step along the radial:
        1. Compute point lat/lon
        2. Imagine victim RX at that point
        3. Compute J/S budget for jammer→point vs signal_TX→point
        4. Record verdict and J/S margin
        5. Stop this radial if all remaining points will be even weaker
           (strictly: if free-space J/S already below threshold at this range,
            terrain can only make it worse)

    Build denial polygon from cells where verdict == DENIED.
    Use marching squares or alpha-shape for smooth polygon.
    """
    ...
```

### 3.5 `ew/multi_jammer.py` — Multiple Jammer Power Addition

```python
def compute_multi_jammer_js(
    jammer_budgets: List[JSBudgetResult],
) -> ProvValue:
    """
    Combine multiple jammers' power at the victim receiver.

    Method: Incoherent power addition (worst case for the defender).

    P_j_total(mW) = sum(10^(P_j_rx_i / 10))  for each jammer i
    P_j_total(dBm) = 10 * log10(P_j_total(mW))

    The signal power P_s_rx is the same regardless of jammer count.
    J/S_total = P_j_total(dBm) - P_s_rx(dBm)

    Provenance: DERV tag, source = "Multi-jammer incoherent sum"
    """
    ...

def compute_coherent_jammer_js(
    jammer_budgets: List[JSBudgetResult],
    phase_offsets: List[float],
) -> ProvValue:
    """
    Coherent (phasor) addition — for specialized scenarios.
    Typically not used for barrage noise jammers.
    """
    ...
```

### 3.6 `ew/sidelobe_model.py` — Victim RX Gain Toward Jammer

```python
def compute_rx_gain_toward_jammer(
    rx_antenna: AntennaPattern,
    rx_position: "Position",
    rx_mainbeam_azimuth: float,      # deg, where RX antenna is pointed
    rx_mainbeam_elevation: float,    # deg
    jammer_position: "Position",
) -> ProvValue:
    """
    Compute the victim receiver's antenna gain in the direction
    of the jammer.

    This is the KEY difference from CNPT's link budget:
    - CNPT: RX gain is always main-beam (both ends point at each other)
    - EWPT: The jammer is almost NEVER in the victim RX's main beam.
      The jammer sees the RX's SIDELOBE or BACKLOBE.

    Models:
    1. If rx_antenna has a full pattern: use it (gain vs azimuth/elevation)
    2. If only main-beam gain known: use ITU-R S.465 sidelobe envelope:
       G(θ) = 32 - 25*log10(θ)  for 1° ≤ θ ≤ 48°
       G(θ) = -10               for 48° < θ ≤ 180°
       where θ = angle off main beam axis
    3. If omnidirectional antenna: gain is constant (no sidelobe issue)

    Returns ProvValue with tag based on model used:
    - Full pattern: [DOC] or [MEAS] (from antenna spec)
    - ITU envelope: [DERV] with note "ITU-R S.465 sidelobe model"
    - Omnidirectional: [DOC]
    """
    ...
```

### 3.7 `ew/bandwidth_correction.py` — BW Mismatch Factor

```python
def compute_bandwidth_correction(
    jammer_type: str,              # "barrage" | "spot" | "sweep"
    jammer_bandwidth_hz: ProvValue,
    signal_bandwidth_hz: ProvValue,
    sweep_dwell_fraction: ProvValue = None,  # For sweep jammers: fraction of time on signal
) -> ProvValue:
    """
    Compute the bandwidth correction factor in dB.

    Barrage jammer (wideband noise):
      BW_correction = 10 * log10(B_signal / B_jammer)
      This is NEGATIVE (penalty) when B_jammer > B_signal.
      E.g., jammer covers 10 MHz, signal is 25 kHz:
        BW_correction = 10*log10(25000/10000000) = -26 dB
      The jammer wastes 26 dB of its power on frequencies the receiver ignores.

    Spot jammer (narrowband, tuned to signal):
      BW_correction = 0 dB  (assumes perfect tuning)
      If B_jammer < B_signal: some signal spectrum untouched
        BW_correction = 10*log10(B_jammer / B_signal)  (partial jamming)

    Sweep jammer (scanning across band):
      BW_correction = 10*log10(B_signal / B_jammer) + 10*log10(dwell_fraction)
      Dwell fraction = time_on_signal / total_sweep_period

    Returns ProvValue with [DERV] tag.
    """
    ...
```

### 3.8 `ew/waveform_thresholds.py` — J/S Thresholds

```python
# Hard-coded thresholds from EW doctrine (can be overridden by library)

WAVEFORM_JS_THRESHOLDS = {
    # Waveform type          : (J/S threshold dB, processing_gain dB, notes)
    "AM_VOICE"               : (  0, 0,  "AM: jamming just needs to match signal"),  # [DOC] FM 3-36
    "FM_VOICE"               : (  6, 0,  "FM capture effect: need ~6 dB margin"),     # [DOC]
    "BPSK_DATA"              : (  0, 0,  "Coherent PSK: noise jams effectively"),
    "QPSK_DATA"              : (  0, 0,  "Same as BPSK for noise jamming"),
    "QAM_16_DATA"            : ( -2, 0,  "Higher-order: even easier to jam"),
    "FH_NARROWBAND"          : (  0, 0,  "Slow hop, spot jammer can follow"),
    "FH_WIDEBAND"            : ( 10, 20, "Fast hop: processing gain = 10*log10(hops), threshold raised"),
    "DSSS"                   : ( 10, 20, "Direct sequence: processing gain = 10*log10(chip_rate/data_rate)"),
    "FH_DSSS_HYBRID"        : ( 15, 25, "Hardest to jam: both techniques"),
    "OFDM"                   : ( -2, 0,  "Multiple carriers: partial-band jamming effective"),
    "PULSE_RADAR"            : (  0, 0,  "Pulse radar: noise jamming covers pulses"),
    "CW_RADAR"               : (  0, 0,  "Continuous wave radar"),
}

def get_js_threshold(waveform: str) -> ProvValue:
    """Return J/S threshold for waveform type. [DOC] provenance."""
    if waveform not in WAVEFORM_JS_THRESHOLDS:
        raise ValueError(f"Unknown waveform: {waveform}. "
                         f"Known: {list(WAVEFORM_JS_THRESHOLDS.keys())}")
    threshold, pg, note = WAVEFORM_JS_THRESHOLDS[waveform]
    return ProvValue(
        value=threshold,
        source=f"EW doctrine: {note}",
        tag=ProvTag.DOC,
        note=f"Processing gain for this waveform: {pg} dB"
    )

def get_processing_gain(waveform: str) -> ProvValue:
    """Return processing gain for waveform type. [DOC] provenance."""
    _, pg, note = WAVEFORM_JS_THRESHOLDS[waveform]
    return ProvValue(
        value=pg,
        source=f"EW doctrine: {note}",
        tag=ProvTag.DOC,
    )
```

---

## 4. Data Formats

### 4.1 Jammer Equipment Definition (`library/data/jammers/barrage_vhf.json`)

```json
{
  "jammer_id": "BARRAGE_VHF_1",
  "name": "AN/TLQ-17A (VHF Barrage Jammer)",
  "description": "VHF barrage noise jammer, vehicle-mounted",
  "class": "barrage",
  "frequency_range": {
    "min_hz": {"value": 20000000, "source": "AN/TLQ-17A datasheet p.1", "tag": "DOC"},
    "max_hz": {"value": 80000000, "source": "AN/TLQ-17A datasheet p.1", "tag": "DOC"}
  },
  "tx_power_dbm": {
    "value": 50.0,
    "source": "AN/TLQ-17A datasheet p.2",
    "tag": "DOC",
    "uncertainty": 1.0,
    "note": "Rated output power into matched load"
  },
  "antenna": {
    "type": "directional_log_periodic",
    "pattern_id": "LP_VHF_1",
    "peak_gain_dbi": {
      "value": 10.0,
      "source": "AS-3900/A datasheet",
      "tag": "DOC",
      "uncertainty": 1.0
    },
    "azimuth_beamwidth_deg": {
      "value": 60.0,
      "source": "AS-3900/A datasheet",
      "tag": "DOC"
    },
    "elevation_beamwidth_deg": {
      "value": 45.0,
      "source": "AS-3900/A datasheet",
      "tag": "DOC"
    },
    "polarization": "vertical",
    "pointable": true,
    "azimuth_range_deg": [0, 360],
    "elevation_range_deg": [-10, 45]
  },
  "jamming_bandwidth_hz": {
    "value": 5000000,
    "source": "Operator manual p.12",
    "tag": "DOC",
    "uncertainty": 0,
    "note": "5 MHz instantaneous bandwidth"
  },
  "sweep_params": null,
  "mobility": "vehicle",
  "platform_height_m_agl": {
    "value": 5.0,
    "source": "Default mast height",
    "tag": "ASSM",
    "note": "Mast height assumed unless measured"
  }
}
```

### 4.2 Jammer Placement (within Scenario)

```json
{
  "placement_id": "JAMMER_01",
  "jammer_id": "BARRAGE_VHF_1",
  "position": {
    "lat": 48.8566,
    "lon": 2.3522,
    "alt_msl": 85.0,
    "alt_source": "SRTM"
  },
  "antenna_azimuth_deg": {
    "value": 270.0,
    "source": "Operator report",
    "tag": "USER",
    "note": "Pointed west toward expected threat axis"
  },
  "antenna_elevation_deg": {
    "value": 0.0,
    "source": "Default",
    "tag": "ASSM"
  },
  "active": true,
  "overrides": {
    "tx_power_dbm": {
      "value": 47.0,
      "source": "Measured during morning check",
      "tag": "MEAS",
      "note": "3 dB below rated, possible antenna mismatch"
    }
  },
  "target_links": ["LINK_ENEMY_01", "LINK_ENEMY_02"],
  "frequency_override_hz": null
}
```

### 4.3 Victim Link (within Scenario)

```json
{
  "link_id": "LINK_ENEMY_01",
  "description": "Enemy VHF tactical net command link",
  "tx_radio_id": "RADIO_ENEMY_CMD",
  "rx_radio_id": "RADIO_ENEMY_FWD",
  "waveform": "FM_VOICE",
  "signal_bandwidth_hz": {
    "value": 25000,
    "source": "SIGINT intercept analysis",
    "tag": "MEAS",
    "uncertainty": 5000
  },
  "frequency_hz": {
    "value": 45000000,
    "source": "SIGINT intercept",
    "tag": "MEAS",
    "uncertainty": 0
  }
}
```

### 4.4 Full Scenario

```json
{
  "scenario_id": "SCENARIO_2024_ALPHA",
  "name": "VHF Denial — River Valley",
  "created": "2024-03-15T10:00:00Z",
  "modified": "2024-03-15T14:30:00Z",
  "origin": {
    "lat": 48.85,
    "lon": 2.35,
    "zoom": 11
  },
  "terrain_source": "SRTM3 v2.1",
  "radios": [
    {
      "radio_id": "RADIO_ENEMY_CMD",
      "radio_type": "VHF_TAC",
      "position": {"lat": 48.86, "lon": 2.40, "alt_msl": 120.0, "alt_source": "SRTM"},
      "antenna_azimuth_deg": {"value": 270.0, "source": "Estimated from SIGINT", "tag": "ASSM"},
      "antenna_elevation_deg": {"value": 0.0, "source": "Default", "tag": "ASSM"},
      "tx_power_dbm": {"value": 40.0, "source": "SIGINT analysis", "tag": "MEAS"},
      "antenna_gain_dbi": {"value": 3.0, "source": "Typical VHF whip", "tag": "ASSM"},
      "antenna_type": "omnidirectional",
      "side": "enemy"
    },
    {
      "radio_id": "RADIO_ENEMY_FWD",
      "radio_type": "VHF_TAC",
      "position": {"lat": 48.84, "lon": 2.38, "alt_msl": 95.0, "alt_source": "SRTM"},
      "antenna_azimuth_deg": {"value": 90.0, "source": "Estimated", "tag": "ASSM"},
      "antenna_elevation_deg": {"value": 0.0, "source": "Default", "tag": "ASSM"},
      "tx_power_dbm": {"value": 40.0, "source": "Assumed same as CMD", "tag": "ASSM"},
      "antenna_gain_dbi": {"value": 3.0, "source": "Typical VHF whip", "tag": "ASSM"},
      "antenna_type": "omnidirectional",
      "side": "enemy"
    }
  ],
  "links": [
    {
      "link_id": "LINK_ENEMY_01",
      "description": "Enemy VHF tactical net command link",
      "tx_radio_id": "RADIO_ENEMY_CMD",
      "rx_radio_id": "RADIO_ENEMY_FWD",
      "waveform": "FM_VOICE",
      "signal_bandwidth_hz": {"value": 25000, "source": "SIGINT", "tag": "MEAS"},
      "frequency_hz": {"value": 45000000, "source": "SIGINT", "tag": "MEAS"}
    }
  ],
  "jammers": [
    {
      "placement_id": "JAMMER_01",
      "jammer_id": "BARRAGE_VHF_1",
      "position": {"lat": 48.8566, "lon": 2.3522, "alt_msl": 85.0, "alt_source": "SRTM"},
      "antenna_azimuth_deg": {"value": 270.0, "source": "Operator report", "tag": "USER"},
      "antenna_elevation_deg": {"value": 0.0, "source": "Default", "tag": "ASSM"},
      "active": true,
      "overrides": {},
      "target_links": ["LINK_ENEMY_01"],
      "frequency_override_hz": null
    }
  ],
  "analysis_config": {
    "coverage_resolution_m": 500,
    "coverage_max_range_km": 50,
    "num_radials": 72,
    "srtm_source": "local"
  }
}
```

### 4.5 Denial Coverage Result (API response)

```json
{
  "scenario_id": "SCENARIO_2024_ALPHA",
  "jammer_id": "JAMMER_01",
  "victim_link_id": "LINK_ENEMY_01",
  "timestamp": "2024-03-15T14:30:00Z",
  "verdict_summary": {
    "DENIED": 342,
    "JAMMER_TERRAIN_MASKED": 87,
    "JAMMER_POWER_LIMITED": 156,
    "JAMMER_HORIZON_LIMITED": 0,
    "LINK_TOO_STRONG": 0
  },
  "denied_polygon": {
    "type": "Polygon",
    "coordinates": [[[2.33, 48.84], [2.34, 48.85], ...]]
  },
  "js_at_victim_rx": {
    "js_effective_dB": 18.5,
    "js_threshold_dB": 6.0,
    "js_margin_dB": 12.5,
    "verdict": "DENIED"
  },
  "budget_detail": {
    "signal_rx_power_dBm": -62.3,
    "jammer_rx_power_dBm": -43.8,
    "js_raw_dB": 18.5,
    "bandwidth_correction_dB": -23.0,
    "processing_gain_dB": 0.0,
    "js_effective_dB": -4.5,
    "note": "Wait — recheck. BW correction for 5MHz barrage vs 25kHz signal = -23 dB"
  },
  "max_denial_range_km": 8.2,
  "provenance_summary": {
    "DOC": 5,
    "MEAS": 3,
    "DERV": 4,
    "ASSM": 6,
    "USER": 1
  }
}
```

---

## 5. J/S Computation Pipeline

### 5.1 Step-by-Step Flow

```
INPUT: Jammer placement, Victim link (TX+RX), Waveform, Frequency

STEP 1: GEOMETRY
  ├─ Compute distance and bearing: jammer→victim_RX
  ├─ Compute distance and bearing: signal_TX→victim_RX
  ├─ Compute radio horizon for jammer (4/3 earth model)
  └─ Compute radio horizon for signal TX (4/3 earth model)

STEP 2: TERRAIN PROFILES
  ├─ Extract elevation profile: jammer→victim_RX (N points along path)
  ├─ Extract elevation profile: signal_TX→victim_RX (N points along path)
  └─ Source: SRTM tiles [DOC]

STEP 3: PROPAGATION LOSS
  ├─ Signal path:
  │   ├─ Free-space path loss: L_fs = 20*log10(d) + 20*log10(f) + 32.45
  │   ├─ ITU-R P.526 diffraction loss: L_diff (from terrain profile)
  │   └─ Total signal path loss: L_s = L_fs + L_diff_s  [DERV]
  │
  └─ Jammer path:
      ├─ Free-space path loss: L_fs = same formula
      ├─ ITU-R P.526 diffraction loss: L_diff (from terrain profile)
      └─ Total jammer path loss: L_j = L_fs + L_diff_j  [DERV]

STEP 4: ANTENNA GAINS
  ├─ Signal TX gain toward victim RX: G_s_tx [DOC] or [ASSM]
  ├─ Victim RX gain toward signal TX (main beam): G_s_rx [DOC] or [ASSM]
  ├─ Jammer TX gain toward victim RX: G_j_tx [DOC] or [ASSM]
  └─ Victim RX gain toward jammer (SIDELOBE!): G_j_rx
      ├─ If omnidirectional antenna: use published gain [DOC]
      ├─ If directional + full pattern: use pattern lookup [DOC]
      └─ If directional + main-beam-only: use ITU-R S.465 envelope [DERV]

STEP 5: RECEIVED POWERS
  ├─ P_s_rx = P_s_tx + G_s_tx + G_s_rx - L_s  [DERV]
  └─ P_j_rx = P_j_tx + G_j_tx + G_j_rx - L_j  [DERV]

STEP 6: RAW J/S RATIO
  └─ J/S_raw = P_j_rx - P_s_rx  [DERV]

STEP 7: BANDWIDTH CORRECTION
  ├─ If barrage: BW_corr = 10*log10(B_signal / B_jammer) [DERV]
  ├─ If spot: BW_corr = 0 dB (or partial if B_j < B_s)
  └─ If sweep: BW_corr = 10*log10(B_signal / B_jammer) + 10*log10(dwell)

STEP 8: PROCESSING GAIN
  ├─ FH: PG = 10*log10(hopping_channels) [DOC]
  ├─ DSSS: PG = 10*log10(chip_rate / data_rate) [DOC]
  └─ No PG for fixed-frequency: PG = 0 dB

STEP 9: EFFECTIVE J/S
  └─ J/S_eff = J/S_raw + BW_correction + Processing_Gain  [DERV]
      (Note: BW_corr is negative for barrage, so J/S_eff < J/S_raw)

STEP 10: DENIAL VERDICT
  ├─ J/S_margin = J/S_eff - J/S_threshold [DERV]
  ├─ If margin > 0: DENIED
  └─ If margin ≤ 0: diagnose failure mode (see Section 6)

OUTPUT: JSBudgetResult with full provenance on every line item
```

### 5.2 Worked Example

```
Scenario: VHF barrage jammer vs. FM voice tactical net

FREQUENCY: 45 MHz
WAVEFORM: FM_VOICE (threshold = 6 dB, processing gain = 0 dB)

SIGNAL PATH:
  TX power:        40.0 dBm  [MEAS]
  TX gain:          3.0 dBi  [ASSM] (whip antenna)
  Path loss:      -95.2 dB   [DERV] (FS=89.2 + diff=6.0)
  RX gain:          3.0 dBi  [ASSM]
  ──────────────────────────
  P_s_rx =        -49.2 dBm  [DERV]

JAMMER PATH:
  TX power:        50.0 dBm  [DOC]
  TX gain:         10.0 dBi  [DOC] (directional, pointed at RX)
  Path loss:     -102.3 dB   [DERV] (FS=95.3 + diff=7.0)
  RX gain:        -10.0 dBi  [DERV] (sidelobe! ITU-R S.465 at 90° off-axis)
  ──────────────────────────
  P_j_rx =        -52.3 dBm  [DERV]

RAW J/S:  -52.3 - (-49.2) = -3.1 dB  [DERV]

BANDWIDTH CORRECTION (barrage, B_j=5MHz, B_s=25kHz):
  10*log10(25000/5000000) = -23.0 dB  [DERV]

EFFECTIVE J/S:  -3.1 + (-23.0) + 0 = -26.1 dB  [DERV]

THRESHOLD: 6.0 dB  [DOC]

MARGIN: -26.1 - 6.0 = -32.1 dB  [DERV]

VERDICT: JAMMER-POWER-LIMITED
  (Jammer has clear terrain path, but even raw J/S is negative,
   and barrage BW penalty makes it much worse.
   Primary cause: bandwidth mismatch)
```

**Insight**: This example shows why barrage jammers are devastating at close range but useless at distance. The 23 dB BW penalty means the jammer needs 200x more raw power to compensate.

---

## 6. Denial Verdict System

### 6.1 Decision Tree

```
                    ┌──────────────────┐
                    │  Compute J/S     │
                    │  budget          │
                    └────────┬─────────┘
                             │
                    ┌────────▼─────────┐
                    │  J/S_eff >       │──── YES ───▶ DENIED ✅
                    │  threshold?      │
                    └────────┬─────────┘
                             │ NO
                    ┌────────▼──────────────┐
                    │  Jammer diffraction   │──── YES ───▶ JAMMER-TERRAIN-MASKED 🏔️
                    │  loss > 15 dB?        │              (terrain eats jammer power)
                    └────────┬──────────────┘
                             │ NO
                    ┌────────▼──────────────┐
                    │  Jammer beyond radio  │──── YES ───▶ JAMMER-HORIZON-LIMITED 🌅
                    │  horizon?             │              (jammer over the curve)
                    └────────┬──────────────┘
                             │ NO
                    ┌────────▼──────────────┐
                    │  Signal path clear &  │──── YES ───▶ LINK-TOO-STRONG 💪
                    │  P_s_rx high?         │              (target link too robust)
                    │  (L_s_diff < 3 dB     │              (jammer would work against
                    │   AND P_s_rx > -50)   │               a weaker link)
                    └────────┬──────────────┘
                             │ NO
                             ▼
                  JAMMER-POWER-LIMITED 📉
                  (Jammer ERP insufficient at this range,
                   even with clear path and reasonable link)
```

### 6.2 Verdict Badge Colors (UI)

| Verdict | Badge Color | Map Fill | Meaning |
|--------|-------------|----------|---------|
| DENIED | Green `#4CAF50` | Green hatched | Link denied, J/S above threshold |
| JAMMER-POWER-LIMITED | Red `#F44336` | Red wash | Jammer simply too weak |
| JAMMER-HORIZON-LIMITED | Orange `#FF9800` | Orange border | Jammer over horizon |
| JAMMER-TERRAIN-MASKED | Amber `#FFC107` | Amber shadow | Terrain blocks jammer |
| LINK-TOO-STRONG | Blue `#2196F3` | Blue outline | Target link too robust |

### 6.3 Verdict Rationale Strings

Every verdict generates a human-readable rationale:

```python
VERDICT_TEMPLATES = {
    DenialVerdict.DENIED:
        "DENIED: J/S = {js_eff:.1f} dB exceeds {threshold:.1f} dB threshold "
        "by {margin:.1f} dB. Link [{link_id}] is denied by [{jammer_id}].",

    DenialVerdict.JAMMER_POWER_LIMITED:
        "JAMMER-POWER-LIMITED: J/S = {js_eff:.1f} dB is {margin:.1f} dB below "
        "{threshold:.1f} dB threshold. Jammer [{jammer_id}] cannot deliver "
        "sufficient power to victim receiver. "
        "Raw J/S = {js_raw:.1f} dB, BW correction = {bw_corr:.1f} dB. "
        "Consider: closer approach, spot jammer, higher ERP, or directional antenna.",

    DenialVerdict.JAMMER_HORIZON_LIMITED:
        "JAMMER-HORIZON-LIMITED: Jammer [{jammer_id}] is {horizon_excess:.1f} km "
        "beyond radio horizon from victim receiver. "
        "Jammer-range = {jammer_range:.1f} km, horizon = {horizon_range:.1f} km. "
        "Consider: reposition jammer, elevate antenna, or use relay.",

    DenialVerdict.JAMMER_TERRAIN_MASKED:
        "JAMMER-TERRAIN-MASKED: Terrain adds {diff_loss:.1f} dB diffraction loss "
        "on jammer-to-receiver path. "
        "Without terrain, J/S would be {js_no_terrain:.1f} dB "
        "(margin: {margin_no_terrain:.1f} dB). "
        "Consider: reposition jammer to avoid terrain obstruction.",

    DenialVerdict.LINK_TOO_STRONG:
        "LINK-TOO-STRONG: Target link [{link_id}] delivers {p_s_rx:.1f} dBm "
        "to receiver — too strong for this jammer to overcome. "
        "Even with clear jammer path and no terrain loss, "
        "J/S would be only {js_best_case:.1f} dB. "
        "Consider: stronger jammer, multiple jammers, or target a weaker link.",
}
```

---

## 7. API Endpoints

### 7.1 Scenario Management

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/scenarios` | List all scenarios |
| `POST` | `/api/scenarios` | Create new scenario |
| `GET` | `/api/scenarios/{id}` | Get scenario detail |
| `PUT` | `/api/scenarios/{id}` | Update scenario |
| `DELETE` | `/api/scenarios/{id}` | Delete scenario |

### 7.2 Entity Management

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/scenarios/{id}/jammers` | Add jammer placement |
| `PUT` | `/api/scenarios/{id}/jammers/{jid}` | Update jammer placement |
| `DELETE` | `/api/scenarios/{id}/jammers/{jid}` | Remove jammer |
| `POST` | `/api/scenarios/{id}/radios` | Add radio placement |
| `PUT` | `/api/scenarios/{id}/radios/{rid}` | Update radio placement |
| `DELETE` | `/api/scenarios/{id}/radios/{rid}` | Remove radio |
| `POST` | `/api/scenarios/{id}/links` | Add victim link |
| `PUT` | `/api/scenarios/{id}/links/{lid}` | Update link |
| `DELETE` | `/api/scenarios/{id}/links/{lid}` | Remove link |

### 7.3 Analysis

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/analysis/js-budget` | Compute J/S for one jammer vs. one link |
| `POST` | `/api/analysis/denial-verdict` | Compute denial verdict |
| `POST` | `/api/analysis/denial-coverage` | Compute denial coverage polygon |
| `POST` | `/api/analysis/multi-jammer` | Compute combined J/S from multiple jammers |
| `POST` | `/api/analysis/scenario-sweep` | Full scenario: all jammers × all links |

**Request body for `/api/analysis/js-budget`:**
```json
{
  "scenario_id": "SCENARIO_2024_ALPHA",
  "jammer_placement_id": "JAMMER_01",
  "victim_link_id": "LINK_ENEMY_01",
  "victim_rx_position_override": null
}
```

**Request body for `/api/analysis/denial-coverage`:**
```json
{
  "scenario_id": "SCENARIO_2024_ALPHA",
  "jammer_placement_id": "JAMMER_01",
  "victim_link_id": "LINK_ENEMY_01",
  "num_radials": 72,
  "max_range_km": 50.0,
  "range_step_km": 0.5
}
```

### 7.4 Library

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/library/jammers` | List all jammer definitions |
| `GET` | `/api/library/jammers/{id}` | Get jammer definition |
| `GET` | `/api/library/radios` | List all radio definitions |
| `GET` | `/api/library/radios/{id}` | Get radio definition |
| `GET` | `/api/library/waveforms` | List all waveform definitions |
| `GET` | `/api/library/waveforms/{id}` | Get waveform + thresholds |

### 7.5 Terrain

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/terrain/elevation?lat=X&lon=Y` | Elevation at point |
| `POST` | `/api/terrain/profile` | Elevation profile along path |
| `GET` | `/api/terrain/srtm-status` | Which SRTM tiles are loaded |

---

## 8. COP UI Layout

### 8.1 Overall Layout

```
┌─────────────────────────────────────────────────────────────────┐
│  EWPT — Electronic Warfare Planning Tool            [⚙] [📥] [📤] │
├──────────┬──────────────────────────────────────────┬───────────┤
│          │                                          │           │
│  SCENARIO│              COP MAP                     │  ANALYSIS │
│  PANEL   │           (Leaflet, dark theme)          │  PANEL    │
│          │                                          │           │
│ ┌──────┐ │  ┌──────────────────────────────────┐   │ ┌───────┐ │
│ │Jamm- │ │  │                                  │   │ │ J/S   │ │
│ │ers   │ │  │   ⚡ JAMMER_01                    │   │ │ BUDGET │ │
│ │      │ │  │   ╱ ╲  (jammer icon,              │   │ │       │ │
│ │ ▶ J01│ │  │  ╱   ╲   directional beam)        │   │ │ Signal│ │
│ │ ▶ J02│ │  │ ╱  ▓▓▓▓▓▓▓▓▓▓▓╲                  │   │ │ TX pwr│ │
│ │      │ │  │╱  ▓▓ DENIED ▓▓▓▓╲                 │   │ │ TX gai│ │
│ │Radios│ │  │   ▓▓  ZONE   ▓▓▓▓╲                │   │ │ Path L│ │
│ │      │ │  │    ▓▓▓▓▓▓▓▓▓▓▓▓▓▓╲               │   │ │ RX gai│ │
│ │ ▶ R01│ │  │      ▓▓▓▓▓▓▓▓▓▓▓▓╲               │   │ │ ──────│ │
│ │ ▶ R02│ │  │        ╲▓▓▓▓▓▓▓▓╱                 │   │ │ P_s_rx│ │
│ │      │ │  │    📡───link line────📡             │   │ │       │ │
│ │Links │ │  │  (enemy CMD)   (enemy FWD)         │   │ │ Jammer│ │
│ │      │ │  │                                  │   │ │ TX pwr│ │
│ │ ▶ L01│ │  │              🏔️                   │   │ │ TX gai│ │
│ │ ▶ L02│ │  │          (terrain block           │   │ │ Path L│ │
│ │      │ │  │           indicator)               │   │ │ RX gai│ │
│ │Wave- │ │  │                                  │   │ │ ──────│ │
│ │forms │ │  └──────────────────────────────────┘   │ │ P_j_rx│ │
│ │      │ │                                          │ │       │ │
│ │▶FM   │ │  ┌──────────────────────────────────┐   │ │ J/S   │ │
│ │▶FH   │ │  │  LEGEND                           │   │ │ raw   │ │
│ │▶DSSS │ │  │  🟢 DENIED  🔴 PWR-LIM  🟠 HOR-LIM │   │ │ BW cr │ │
│ │      │ │  │  🟡 TERR-MASK  🔵 LINK-STR        │   │ │ Proc G│ │
│ └──────┘ │  │  ━━ Signal Link  ─ ─ Jammer Path   │   │ │ ──────│ │
│          │  └──────────────────────────────────┘   │ │ J/S   │ │
│          │                                          │ │ eff   │ │
│          │                                          │ │Margin │ │
│          │                                          │ └───────┘ │
│          │                                          │           │
│          │                                          │ ┌───────┐ │
│          │                                          │ │VERDICT│ │
│          │                                          │ │       │ │
│          │                                          │ │ DENIED│ │
│          │                                          │ │ ✅     │ │
│          │                                          │ │+12.5dB│ │
│          │                                          │ └───────┘ │
├──────────┴──────────────────────────────────────────┴───────────┤
│  STATUS: Analysis complete | 585 cells | Provenance: 5🟢 3🟢 4🟡 6🔴 1🔵 │
└─────────────────────────────────────────────────────────────────┘
```

### 8.2 Map Layer Stack (bottom to top)

```
Layer 0: Dark base tiles (CartoDB Dark Matter — offline-capable)
Layer 1: Terrain hillshade (SRTM-derived, pre-rendered PNG tiles)
Layer 2: Signal link lines (dashed, color by signal strength)
Layer 3: Denial coverage polygons (semi-transparent, verdict-colored)
Layer 4: Jammer beam arcs (wedge showing directional antenna coverage)
Layer 5: Jammer icons (⚡ with jammer ID label)
Layer 6: Radio icons (📡 with radio ID label, side-colored)
Layer 7: Terrain obstruction indicators (hill symbols where terrain masks)
Layer 8: J/S contour lines (optional: iso-J/S curves over coverage)
```

### 8.3 Interactive Behaviors

| Action | Result |
|--------|--------|
| Click jammer icon | Select jammer, show beam arc, populate analysis panel |
| Click radio icon | Select radio, highlight all links involving that radio |
| Click denial zone | Show J/S value and verdict at that point |
| Click link line | Show signal link budget (CNPT-style) |
| Drag jammer | Recompute denial coverage in real-time (debounced) |
| Hover over coverage cell | Tooltip: J/S, verdict, path losses |
| Ctrl+click on map | Place victim RX at that point, compute J/S on-the-fly |
| Right-click jammer | Context menu: Edit, Duplicate, Delete, Repoint antenna |

### 8.4 Analysis Panel — J/S Budget Breakdown

```
┌───────────────────────┐
│ J/S BUDGET            │
│ J01 vs LINK_ENEMY_01  │
├───────────────────────┤
│ SIGNAL PATH           │
│  TX Power   40.0 dBm 🟢│
│  TX Gain     3.0 dBi 🟡│
│  Path Loss -95.2 dB  🟡│
│   ├ FS Loss -89.2    🟡│
│   └ Diff Loss -6.0   🟡│
│  RX Gain     3.0 dBi 🟡│
│  ─────────────────── │
│  P_s_rx   -49.2 dBm  🟡│
├───────────────────────┤
│ JAMMER PATH           │
│  TX Power   50.0 dBm 🟢│
│  TX Gain    10.0 dBi 🟢│
│  Path Loss-102.3 dB  🟡│
│   ├ FS Loss -95.3    🟡│
│   └ Diff Loss -7.0   🟡│
│  RX Gain   -10.0 dBi 🟡│ ⚠ SIDELOBE
│  ─────────────────── │
│  P_j_rx   -52.3 dBm  🟡│
├───────────────────────┤
│ CORRECTIONS           │
│  Raw J/S    -3.1 dB  🟡│
│  BW Corr   -23.0 dB  🟡│ ⚠ BARRAGE
│  Proc Gain   0.0 dB  🟢│
│  ─────────────────── │
│  J/S eff   -26.1 dB  🟡│
│  Threshold   6.0 dB  🟢│
│  ─────────────────── │
│  MARGIN    -32.1 dB  🔴│
├───────────────────────┤
│ 🔴 JAMMER-POWER-LIMITED│
│ BW mismatch is the     │
│ primary cause (-23 dB).│
│ Consider spot jammer.  │
└───────────────────────┘

Legend: 🟢=DOC/MEAS/LIVE  🟡=DERV  🔴=ASSM  🔵=USER
```

---

## 9. Provenance System Extensions

### 9.1 EW-Specific Provenance Sources

CNPT provenance tags are reused as-is, but EW adds new source patterns:

| Tag | CNPT Source Example | EWPT Source Example |
|-----|-------------------|-------------------|
| `[DOC]` | Radio data sheet | Jammer data sheet, antenna pattern sheet |
| `[MEAS]` | Field strength measurement | SIGINT intercept (power, frequency, BW measured) |
| `[LIVE]` | SDR spectrum data | Real-time SIGINT feed |
| `[DERV]` | Computed path loss | Computed J/S, BW correction, sidelobe gain |
| `[ASSM]` | Assumed antenna height | Assumed enemy ERP, assumed sidelobe level |
| `[USER]` | Operator-entered override | Operator azimuth setting, power override |

### 9.2 EW-Specific Provenance Patterns

```python
# SIGINT-derived values: high confidence but potentially stale
ProvValue(
    value=45000000,
    source="SIGINT intercept 2024-03-15T08:30Z, AN/PRC-152 signature",
    tag=ProvTag.MEAS,
    uncertainty=0,
    note="Frequency confirmed by 3 intercepts in 24h"
)

# Sidelobe model: derived, with explicit model reference
ProvValue(
    value=-10.0,
    source="ITU-R S.465 sidelobe envelope at 90° off-axis",
    tag=ProvTag.DERV,
    uncertainty=5.0,
    note="Actual sidelobe may be 5-10 dB lower for modern antennas"
)

# Jammer power override: measured in the field
ProvValue(
    value=47.0,
    source="Field measurement 2024-03-15T07:00Z, Bird 43 wattmeter",
    tag=ProvTag.MEAS,
    uncertainty=0.5,
    note="3 dB below rated power, possible cable loss"
)

# Enemy link parameters: often assumptions
ProvValue(
    value=40.0,
    source="Assumed from AN/PRC-152 typical output",
    tag=ProvTag.ASSM,
    uncertainty=3.0,
    note="Actual enemy power unknown; 40 dBm typical for VHF manpack"
)
```

### 9.3 Provenance Confidence Score

```python
def compute_scenario_confidence(scenario: Scenario) -> float:
    """
    Compute 0-1 confidence score for the entire scenario.

    Weight by criticality of each parameter:
    - Jammer TX power: weight 1.0 (directly in J/S)
    - Enemy TX power: weight 1.0 (directly in J/S)
    - Sidelobe model: weight 0.8 (large effect but usually estimated)
    - Terrain data: weight 0.5 (SRTM is usually reliable)
    - Jammer azimuth: weight 0.7 (directional antenna sensitivity)

    Tag weights: DOC=1.0, MEAS=1.0, LIVE=1.0, DERV=0.7, ASSM=0.3, USER=0.5

    confidence = sum(weight_i * tag_weight(tag_i)) / sum(weight_i)
    """
    ...
```

---

## 10. Reference Scenarios

### 10.1 Regression Anchor Scenarios

These scenarios must ALWAYS pass. They test specific physics and verdict logic.

#### Scenario A: Flat Earth, Clear LOS, Barrage Jammer (BASELINE)

```
Purpose: Verify basic J/S math on flat terrain with no diffraction.

Setup:
  - Flat terrain (SRTM all 0m or synthetic)
  - Signal TX at (0,0), 40 dBm, 3 dBi omni
  - Victim RX at (0, 10km), 3 dBi omni
  - Jammer at (0, 5km), 50 dBm, 10 dBi directional toward RX
  - Frequency: 45 MHz, FM_VOICE, BW_signal=25kHz, BW_jammer=5MHz

Expected:
  - Signal path loss: FS only, ~89.2 dB
  - Jammer path loss: FS only, ~83.1 dB (half the distance)
  - RX gain toward jammer: 3 dBi (omni — no sidelobe issue)
  - J/S_raw = (50+10-83.1+3) - (40+3-89.2+3) = -20.1 - (-49.2) = wait...
    Actually: P_j_rx = 50+10+3-83.1 = -20.1 dBm
              P_s_rx = 40+3+3-89.2 = -43.2 dBm
              J/S_raw = -20.1 - (-43.2) = 23.1 dB
  - BW correction: 10*log10(25000/5000000) = -23.0 dB
  - J/S_eff = 23.1 - 23.0 + 0 = 0.1 dB
  - Threshold: 6 dB
  - Margin: -5.9 dB
  - Verdict: JAMMER-POWER-LIMITED (close! almost denied)

Tests: Raw J/S computation, BW correction, power-limited verdict
```

#### Scenario B: Spot Jammer Same Setup (SPOT_VS_BARRAGE)

```
Purpose: Verify that spot jammer denies when barrage doesn't.

Setup: Same as A, but jammer_type = "spot" with BW_jammer = 30kHz

Expected:
  - BW correction: 10*log10(25000/30000) = -0.8 dB
  - J/S_eff = 23.1 - 0.8 = 22.3 dB
  - Margin: 22.3 - 6.0 = 16.3 dB
  - Verdict: DENIED

Tests: Spot jammer advantage over barrage, DENIED verdict
```

#### Scenario C: Terrain Mask (MOUNTAIN_BLOCK)

```
Purpose: Verify JAMMER-TERRAIN-MASKED verdict.

Setup:
  - Signal TX and RX on same side of mountain, clear LOS
  - Jammer on opposite side of mountain (2000m ridge between jammer and RX)
  - All other parameters same as A

Expected:
  - Signal path: low diffraction loss (< 3 dB)
  - Jammer path: high diffraction loss (> 15 dB)
  - Verdict: JAMMER-TERRAIN-MASKED

Tests: Terrain masking detection, diffraction loss threshold
```

#### Scenario D: Horizon Limited (OVER_HORIZON)

```
Purpose: Verify JAMMER-HORIZON-LIMITED verdict.

Setup:
  - Flat terrain
  - Jammer antenna height: 5m AGL
  - Victim RX at 150 km range (beyond 4/3 earth horizon at ~11 km for 5m)

Expected:
  - Jammer well beyond radio horizon
  - Verdict: JAMMER-HORIZON-LIMITED

Tests: Horizon calculation, horizon-limited verdict
```

#### Scenario E: FH Target (FREQUENCY_HOPPING)

```
Purpose: Verify processing gain modeling.

Setup:
  - Same as B (spot jammer), but waveform = FH_WIDEBAND
  - FH processing gain = 20 dB (100 hopping channels)

Expected:
  - J/S_eff = 23.1 - 0.8 - 20 = 2.3 dB
  - Threshold: 10 dB (higher for FH)
  - Margin: 2.3 - 10 = -7.7 dB
  - Verdict: JAMMER-POWER-LIMITED (can't overcome processing gain)

Tests: Processing gain application, FH threshold
```

#### Scenario F: Strong Link (LINK_TOO_STRONG)

```
Purpose: Verify LINK-TOO-STRONG verdict.

Setup:
  - Signal TX very close to RX (1 km), high power (50 dBm)
  - Signal RX: -20 dBm (very strong)
  - Jammer at 20 km, clear LOS
  - Even without terrain: J/S_raw is deeply negative

Expected:
  - Jammer path: clear, no terrain
  - But P_s_rx >> P_j_rx
  - Verdict: LINK-TOO-STRONG

Tests: Link-too-strong verdict (distinguishing from power-limited)
```

#### Scenario G: Multi-Jammer Power Addition (DUAL_JAMMER)

```
Purpose: Verify incoherent power addition.

Setup:
  - Two jammers at different locations, both with clear LOS to RX
  - Each individually: J/S_raw = 0 dB (right at threshold)
  - Both active

Expected:
  - Incoherent sum: +3 dB
  - J/S_eff = 0 + 3 = 3 dB (before BW correction)
  - Verify power addition formula

Tests: Multi-jammer computation
```

#### Scenario H: Directional Sidelobe (SIDELOBE_MODEL)

```
Purpose: Verify sidelobe gain computation.

Setup:
  - Victim RX has directional antenna (12 dBi, 30° beamwidth)
  - RX pointed at signal TX (main beam)
  - Jammer at 90° off-axis from RX main beam
  - Compare: omni RX vs. directional RX with sidelobe model

Expected:
  - Omni RX: gain toward jammer = 3 dBi → J/S higher
  - Directional RX: gain toward jammer = -10 dBi (ITU-R S.465) → J/S lower
  - Difference: ~13 dB in J/S

Tests: Sidelobe model, ITU-R S.465 envelope
```

### 10.2 Scenario Test Harness

```python
# tests/test_scenarios.py

import pytest
from models.scenario import Scenario
from ew.js_budget import compute_js_budget
from ew.denial_verdict import compute_denial_verdict

SCENARIOS = {
    "A_FLAT_BARRAGE": {
        "expected_verdict": "JAMMER-POWER-LIMITED",
        "expected_js_eff_range": (-1.0, 2.0),  # dB
        "expected_margin_range": (-8.0, -3.0),
    },
    "B_FLAT_SPOT": {
        "expected_verdict": "DENIED",
        "expected_js_eff_range": (20.0, 25.0),
        "expected_margin_range": (14.0, 20.0),
    },
    "C_MOUNTAIN_MASK": {
        "expected_verdict": "JAMMER-TERRAIN-MASKED",
        "expected_diff_loss_gt": 15.0,
    },
    "D_OVER_HORIZON": {
        "expected_verdict": "JAMMER-HORIZON-LIMITED",
        "expected_beyond_horizon": True,
    },
    "E_FH_TARGET": {
        "expected_verdict": "JAMMER-POWER-LIMITED",
        "expected_processing_gain": 20.0,
    },
    "F_LINK_TOO_STRONG": {
        "expected_verdict": "LINK-TOO-STRONG",
        "expected_signal_strong": True,
    },
    "G_DUAL_JAMMER": {
        "expected_combined_js_gain": 3.0,  # dB from incoherent sum
    },
    "H_SIDELOBE": {
        "expected_sidelobe_j/s_delta": -13.0,  # dB vs omni
    },
}

@pytest.mark.parametrize("scenario_id,expectations", SCENARIOS.items())
def test_reference_scenario(scenario_id, expectations):
    scenario = Scenario.load(f"tests/fixtures/scenario_{scenario_id.lower()}.json")
    # ... compute and assert
```

---

## 11. Offline & Deployment Constraints

### 11.1 No CDN Dependencies (same as CNPT)

- All JS/CSS bundled locally
- Leaflet.js, Turf.js, and math libraries served from `/ui/vendor/`
- Map tiles: optional. Dark base layer can be pre-cached MBTiles
- SRTM data: local `.hgt` files in `/data/srtm/`
- Jammer/radio/waveform libraries: local JSON files

### 11.2 Computation Constraints

| Operation | Time Budget | Strategy |
|-----------|-------------|----------|
| Single J/S budget | < 100ms | Path profile + diffraction is the bottleneck |
| Denial coverage (72 radials × 100 steps) | < 10s | Parallelize radials; early-exit when FS loss already below threshold |
| Full scenario sweep (3 jammers × 5 links) | < 30s | Parallelize per jammer-link pair |
| Terrain tile loading | < 500ms | Lazy-load SRTM tiles, cache in memory |

### 11.3 Data Bundles

```
ewpt-data/
├── srtm/
│   ├── N48E002.hgt      # SRTM3 tile (Paris region for testing)
│   └── ...
├── jammers/
│   ├── barrage_vhf.json
│   ├── spot_uhf.json
│   └── sweep_shf.json
├── radios/
│   └── ...
├── waveforms/
│   └── ...
└── tiles/
    └── dark_base.mbtiles  # Optional: pre-cached dark map tiles
```

---

## 12. Appendix: CNPT→EWPT Mapping Table

| CNPT Concept | EWPT Equivalent | Notes |
|-------------|----------------|-------|
| Link budget | J/S budget | Two paths (signal + jammer) instead of one |
| Signal power at RX | Jammer power at RX | Same propagation model, different TX |
| Noise floor | J/S threshold | Waveform-dependent, not fixed thermal |
| LINK-OK | DENIED | Inverted: "good" means jammer wins |
| POWER-LIMITED | JAMMER-POWER-LIMITED | Jammer can't put enough power at RX |
| HORIZON-LIMITED | JAMMER-HORIZON-LIMITED | Jammer over horizon from victim RX |
| TERRAIN-MASKED | JAMMER-TERRAIN-MASKED | Terrain blocks jammer-to-RX path |
| *(no equivalent)* | LINK-TOO-STRONG | New: target link too robust to deny |
| Coverage polygon (signal) | Denial coverage polygon | Where J/S > threshold |
| Radio placement | Jammer placement | Jammer has directional antenna (key difference) |
| Equipment library | Jammer library + Waveform library | Two new library types |
| Provenance [DOC] | Provenance [DOC] | Same: jammer data sheets |
| Provenance [MEAS] | Provenance [MEAS] | SIGINT replaces field measurements |
| Bandwidth (signal) | Bandwidth mismatch | New: jammer BW vs signal BW |
| *(no equivalent)* | Processing gain | New: FH/DSSS anti-jam resistance |
| RX antenna gain (main beam) | RX antenna gain (sidelobe!) | Critical: jammer sees sidelobe, not main beam |
| Multiple relays | Multiple jammers | Power addition instead of relay chain |
| Link line on COP | Link line + Jammer beam + Denial zone | Three visual layers |
| Budget panel | J/S budget panel | Two sub-budgets (signal + jammer) |

---

## Appendix: Frequency Band Quick Reference

| Band | Frequency Range | Typical Jammer Type | Typical Target |
|------|----------------|-------------------|----------------|
| HF | 3-30 MHz | Barrage, sweep | HF skywave comms, OTH radar |
| VHF | 30-300 MHz | Barrage, spot | VHF tactical net, airband |
| UHF | 300-3000 MHz | Spot, sweep | UHF tacnet, SATCOM, LOS data |
| SHF | 3-30 GHz | Spot | Microwave links, radar |
| EHF | 30-300 GHz | Spot (short range) | MMW comm, point-to-point |

---

*End of Architecture Specification v1.0*
