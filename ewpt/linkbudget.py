"""
linkbudget.py — Provenance-tagged link budget engine for EWPT.

Core philosophy (from CNPT): every number has a source. The P (Parameter)
class carries value + source + uncertainty + note through every calculation.
The three-way verdict (POWER / HORIZON / TERRAIN) tells you *why* a link
fails, not just that it does.

This module provides:
  - Source enum & P (provenance parameter) class
  - Physics helpers (free-space path loss, horizon distance, etc.)
  - LinkBudgetResult with the 3-way verdict
  - run_link_budget() — the main entry point
"""

from __future__ import annotations
import math, json, enum
from dataclasses import dataclass, field
from typing import Optional


# ── Provenance tags ─────────────────────────────────────────────────────────

class Source(enum.Enum):
    """Where a parameter value comes from. Never bypassed."""
    DOC   = "DOC"    # Manufacturer datasheet / published spec
    MEAS  = "MEAS"   # Field measurement
    LIVE  = "LIVE"   # Real-time telemetry
    DERV  = "DERV"   # Derived from other provenanced values
    ASSM  = "ASSM"   # Assumption (clearly labelled, uncalibrated)
    USER  = "USER"   # User-entered override
    CALC  = "CALC"   # Computed from physics formulas


# Colour mapping for the UI
SOURCE_COLOURS = {
    Source.DOC:  "#2ecc71",   # green
    Source.MEAS: "#2ecc71",   # green
    Source.LIVE: "#2ecc71",   # green
    Source.DERV: "#f39c12",   # amber
    Source.ASSM: "#e74c3c",   # red
    Source.USER: "#3498db",   # blue
    Source.CALC: "#f39c12",   # amber (same as derived)
}


@dataclass
class P:
    """A provenance-tagged parameter. Value + source + uncertainty + note."""
    value: float
    source: Source
    uncertainty: float = 0.0     # ±dB or ±units
    note: str = ""

    def __post_init__(self):
        if self.note == "" and self.source == Source.ASSM:
            self.note = "ASSUMED — not calibrated"

    @property
    def tag(self) -> str:
        return self.source.value

    @property
    def colour(self) -> str:
        return SOURCE_COLOURS.get(self.source, "#95a5a6")

    def to_dict(self) -> dict:
        return {
            "value": self.value,
            "source": self.tag,
            "uncertainty": self.uncertainty,
            "note": self.note,
            "colour": self.colour,
        }

    def __repr__(self) -> str:
        unc = f" ±{self.uncertainty}" if self.uncertainty else ""
        return f"P({self.value}{unc} [{self.tag}] {self.note})"


# ── Physics helpers ─────────────────────────────────────────────────────────

C = 299_792_458  # m/s


def free_space_path_loss_mhz(d_m: float, f_mhz: float) -> float:
    """FSPL in dB. d in metres, f in MHz."""
    if d_m <= 0 or f_mhz <= 0:
        return 0.0
    return 20 * math.log10(d_m) + 20 * math.log10(f_mhz) + 32.44 - 27.55
    # Simplification: FSPL(dB) = 20log10(d_m) + 20log10(f_MHz) + 32.44
    # where d is in km form already handled below
    # Correct formula: FSPL(dB) = 20*log10(d_km) + 20*log10(f_MHz) + 32.44


def free_space_path_loss(d_m: float, f_mhz: float) -> float:
    """FSPL in dB. d in metres, f in MHz. Returns positive dB."""
    if d_m <= 0 or f_mhz <= 0:
        return 0.0
    d_km = d_m / 1000.0
    return 20 * math.log10(d_km) + 20 * math.log10(f_mhz) + 32.44


def radio_horizon_km(h_m: float, k: float = 4.0 / 3.0) -> float:
    """Radio horizon in km for antenna height h_m (metres).
    Uses standard 4/3 Earth radius model.
    d_km = 3.57 * sqrt(k) * sqrt(h_m) ≈ 4.12 * sqrt(h_m) for k=4/3.
    """
    if h_m <= 0:
        return 0.0
    return 3.57 * math.sqrt(k) * math.sqrt(h_m)


def wavelength_m(f_mhz: float) -> float:
    return C / (f_mhz * 1e6)


def db_to_linear(db: float) -> float:
    return 10 ** (db / 10.0)


def linear_to_db(lin: float) -> float:
    if lin <= 0:
        return -999.0
    return 10 * math.log10(lin)


def dbm_to_watts(dbm: float) -> float:
    return 10 ** ((dbm - 30) / 10.0)


def watts_to_dbm(w: float) -> float:
    if w <= 0:
        return -999.0
    return 10 * math.log10(w) + 30


# ── Verdict ─────────────────────────────────────────────────────────────────

class Verdict(enum.Enum):
    """Three-way link verdict — tells you WHY a link fails."""
    POWER_LIMITED   = "POWER-LIMITED"
    HORIZON_LIMITED = "HORIZON-LIMITED"
    TERRAIN_MASKED  = "TERRAIN-MASKED"
    CLOSES          = "CLOSES"


VERDICT_COLOURS = {
    Verdict.POWER_LIMITED:   "#e67e22",
    Verdict.HORIZON_LIMITED: "#9b59b6",
    Verdict.TERRAIN_MASKED:  "#e74c3c",
    Verdict.CLOSES:          "#2ecc71",
}


# ── Link budget result ──────────────────────────────────────────────────────

@dataclass
class LinkBudgetResult:
    """Full provenanced link budget with 3-way verdict."""
    # Inputs
    tx_power_dbm: P        # TX power
    tx_gain_dbi: P         # TX antenna gain
    rx_gain_dbi: P         # RX antenna gain
    rx_sensitivity_dbm: P  # RX noise floor / sensitivity
    frequency_mhz: P       # Carrier frequency
    distance_m: P          # Path length
    tx_agl_m: P            # TX antenna above ground level
    rx_agl_m: P            # RX antenna above ground level
    required_margin_db: P  # Required fade margin

    # Computed
    fspl_db: P             # Free-space path loss
    terrain_loss_db: P     # P.526 diffraction loss (0 if no terrain data)
    horizon_tx_km: P       # TX radio horizon
    horizon_rx_km: P       # RX radio horizon
    horizon_total_km: P    # Combined horizon

    # Results
    received_power_dbm: P  # RX power at antenna terminal
    margin_db: P           # Margin above sensitivity
    verdict: Verdict = Verdict.POWER_LIMITED

    # Budget breakdown for display
    breakdown: list = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {}
        for fld in self.__dataclass_fields__:
            val = getattr(self, fld)
            if isinstance(val, P):
                d[fld] = val.to_dict()
            elif isinstance(val, Verdict):
                d[fld] = val.value
            elif isinstance(val, list):
                d[fld] = val
        d["verdict_colour"] = VERDICT_COLOURS.get(self.verdict, "#95a5a6")
        return d


def run_link_budget(
    tx_power_dbm: P,
    tx_gain_dbi: P,
    rx_gain_dbi: P,
    rx_sensitivity_dbm: P,
    frequency_mhz: P,
    distance_m: P,
    tx_agl_m: P,
    rx_agl_m: P,
    required_margin_db: P,
    terrain_loss_db: float = 0.0,
    terrain_loss_source: Source = Source.ASSM,
) -> LinkBudgetResult:
    """
    Run a full provenanced link budget.

    Returns LinkBudgetResult with 3-way verdict:
      - HORIZON-LIMITED: distance > combined radio horizon
      - TERRAIN-MASKED: terrain loss breaks a link the budget could close
      - POWER-LIMITED: budget runs out before horizon (more power helps)
      - CLOSES: margin >= required_margin
    """
    d_m = distance_m.value
    f_mhz = frequency_mhz.value

    # Free-space path loss
    fspl = free_space_path_loss(d_m, f_mhz)
    fspl_p = P(fspl, Source.CALC, 1.0, "FSPL = 20log10(d_km) + 20log10(f_MHz) + 32.44")

    # Terrain loss
    terrain_p = P(terrain_loss_db, terrain_loss_source, 3.0,
                  "ITU-R P.526 Deygout diffraction" if terrain_loss_db > 0 else "No terrain obstruction")

    # Horizon distances
    h_tx = radio_horizon_km(tx_agl_m.value)
    h_rx = radio_horizon_km(rx_agl_m.value)
    h_total = h_tx + h_rx

    horizon_tx_p = P(h_tx, Source.CALC, 0.5, "4/3 Earth model")
    horizon_rx_p = P(h_rx, Source.CALC, 0.5, "4/3 Earth model")
    horizon_total_p = P(h_total, Source.CALC, 1.0, "TX + RX horizon")

    # Received power
    rx_power = (tx_power_dbm.value + tx_gain_dbi.value + rx_gain_dbi.value
                - fspl - terrain_loss_db)
    rx_power_p = P(rx_power, Source.DERV, 2.0, "TX+Gtx+Grx-FSPL-terrain")

    # Margin
    margin = rx_power - rx_sensitivity_dbm.value
    margin_p = P(margin, Source.DERV, 2.0, "RX power - sensitivity")

    # ── 3-way verdict ────────────────────────────────────────────────
    verdict = Verdict.CLOSES
    d_km = d_m / 1000.0

    # Check horizon first
    if d_km > h_total:
        verdict = Verdict.HORIZON_LIMITED
    # Then check if terrain masks
    elif terrain_loss_db > 0 and margin < required_margin_db.value:
        # Would it close without terrain?
        margin_no_terrain = margin + terrain_loss_db
        if margin_no_terrain >= required_margin_db.value:
            verdict = Verdict.TERRAIN_MASKED
        else:
            verdict = Verdict.POWER_LIMITED
    # Check if power-limited
    elif margin < required_margin_db.value:
        verdict = Verdict.POWER_LIMITED
    else:
        verdict = Verdict.CLOSES

    # Build breakdown for display
    breakdown = [
        {"label": "TX Power",      "value": tx_power_dbm.value,  "unit": "dBm", "source": tx_power_dbm.to_dict()},
        {"label": "TX Ant Gain",    "value": tx_gain_dbi.value,   "unit": "dBi", "source": tx_gain_dbi.to_dict()},
        {"label": "RX Ant Gain",    "value": rx_gain_dbi.value,   "unit": "dBi", "source": rx_gain_dbi.to_dict()},
        {"label": "FSPL",           "value": -fspl,               "unit": "dB",  "source": fspl_p.to_dict()},
        {"label": "Terrain Loss",   "value": -terrain_loss_db,    "unit": "dB",  "source": terrain_p.to_dict()},
        {"label": "RX Power",       "value": rx_power,            "unit": "dBm", "source": rx_power_p.to_dict()},
        {"label": "Sensitivity",    "value": rx_sensitivity_dbm.value, "unit": "dBm", "source": rx_sensitivity_dbm.to_dict()},
        {"label": "Margin",         "value": margin,              "unit": "dB",  "source": margin_p.to_dict()},
        {"label": "Required Margin","value": required_margin_db.value, "unit": "dB",  "source": required_margin_db.to_dict()},
    ]

    return LinkBudgetResult(
        tx_power_dbm=tx_power_dbm,
        tx_gain_dbi=tx_gain_dbi,
        rx_gain_dbi=rx_gain_dbi,
        rx_sensitivity_dbm=rx_sensitivity_dbm,
        frequency_mhz=frequency_mhz,
        distance_m=distance_m,
        tx_agl_m=tx_agl_m,
        rx_agl_m=rx_agl_m,
        required_margin_db=required_margin_db,
        fspl_db=fspl_p,
        terrain_loss_db=terrain_p,
        horizon_tx_km=horizon_tx_p,
        horizon_rx_km=horizon_rx_p,
        horizon_total_km=horizon_total_p,
        received_power_dbm=rx_power_p,
        margin_db=margin_p,
        verdict=verdict,
        breakdown=breakdown,
    )
