"""
jambudget.py — Jammer-to-receiver link budget + J/S ratio + 5-way denial verdict.

This is the core EW module. While CNPT asks "can my radio reach that radio?",
EWPT asks "can my jammer deny that radio link?" The key difference is that we
compute TWO propagation paths:
  1. Signal path: TX → RX (same as CNPT)
  2. Jammer path: Jammer → RX

The J/S (Jamming-to-Signal) ratio determines whether the link is denied.

Five-way denial verdict:
  DENIED               — J/S exceeds threshold → link is jammed
  JAMMER-POWER-LIMITED — Jammer too weak even with clear path
  JAMMER-HORIZON-LIMITED — Jammer beyond radio horizon from victim
  JAMMER-TERRAIN-MASKED   — Terrain blocks jammer path
  LINK-TOO-STRONG      — Target link too robust to deny (no CNPT equivalent)

Key EW-specific physics:
  - Sidelobe gain: victim antenna's gain toward the jammer (usually sidelobe)
  - Bandwidth correction: barrage jammers waste power outside signal BW
  - Waveform processing gain: FH/DSSS resist jamming
  - J/S threshold: minimum J/S to deny depends on waveform type
"""

from __future__ import annotations
import math, enum
from dataclasses import dataclass, field
from typing import Optional
from linkbudget import (
    P, Source, Verdict, SOURCE_COLOURS,
    free_space_path_loss, radio_horizon_km,
    run_link_budget, LinkBudgetResult,
)


# ── Denial verdict ───────────────────────────────────────────────────────────

class DenialVerdict(enum.Enum):
    """Five-way denial verdict — tells you WHY jamming fails (or succeeds)."""
    DENIED               = "DENIED"
    JAMMER_POWER_LIMITED = "JAMMER-POWER-LIMITED"
    JAMMER_HORIZON_LIMITED = "JAMMER-HORIZON-LIMITED"
    JAMMER_TERRAIN_MASKED  = "JAMMER-TERRAIN-MASKED"
    LINK_TOO_STRONG      = "LINK-TOO-STRONG"


DENIAL_VERDICT_COLOURS = {
    DenialVerdict.DENIED:               "#e74c3c",  # red — link killed
    DenialVerdict.JAMMER_POWER_LIMITED: "#e67e22",  # orange
    DenialVerdict.JAMMER_HORIZON_LIMITED: "#9b59b6",  # purple
    DenialVerdict.JAMMER_TERRAIN_MASKED: "#d35400",  # amber
    DenialVerdict.LINK_TOO_STRONG:      "#3498db",  # blue
}

DENIAL_VERDICT_ICONS = {
    DenialVerdict.DENIED:               "⚡",
    DenialVerdict.JAMMER_POWER_LIMITED: "📉",
    DenialVerdict.JAMMER_HORIZON_LIMITED: "🌅",
    DenialVerdict.JAMMER_TERRAIN_MASKED: "🏔",
    DenialVerdict.LINK_TOO_STRONG:      "🛡",
}


# ── Jammer types ─────────────────────────────────────────────────────────────

class JammerType(enum.Enum):
    BARRAGE = "BARRAGE"   # Wideband noise — covers entire band
    SPOT    = "SPOT"      # Narrowband — targets specific frequency
    SWEEP   = "SWEEP"     # Sweeps across a frequency range


# ── Waveform anti-jam categories ─────────────────────────────────────────────

@dataclass
class WaveformAJ:
    """Anti-jam characteristics of a waveform."""
    name: str
    js_threshold_db: float       # Minimum J/S to deny this waveform
    processing_gain_db: float    # Processing gain (FH/DSSS) that subtracts from J/S
    bandwidth_hz: float          # Signal bandwidth in Hz
    is_fh: bool = False          # Frequency hopping?
    is_dsss: bool = False        # Direct sequence spread spectrum?
    hop_rate_hz: float = 0.0     # FH hop rate
    chip_rate_hz: float = 0.0    # DSSS chip rate
    source: Source = Source.ASSM


# Common waveform AJ parameters
WAVEFORM_AJ = {
    "fixed_voice": WaveformAJ(
        name="Fixed-Freq Voice", js_threshold_db=0.0, processing_gain_db=0.0,
        bandwidth_hz=25_000, source=Source.DOC,
    ),
    "fixed_data_slow": WaveformAJ(
        name="Fixed-Freq Data (slow)", js_threshold_db=-6.0, processing_gain_db=0.0,
        bandwidth_hz=12_500, source=Source.DOC,
    ),
    "fixed_data_fast": WaveformAJ(
        name="Fixed-Freq Data (fast)", js_threshold_db=3.0, processing_gain_db=0.0,
        bandwidth_hz=50_000, source=Source.DOC,
    ),
    "fh_voice_slow": WaveformAJ(
        name="FH Voice (slow hop)", js_threshold_db=3.0, processing_gain_db=15.0,
        bandwidth_hz=25_000, is_fh=True, hop_rate_hz=100,
        source=Source.DOC,
    ),
    "fh_voice_fast": WaveformAJ(
        name="FH Voice (fast hop)", js_threshold_db=6.0, processing_gain_db=25.0,
        bandwidth_hz=25_000, is_fh=True, hop_rate_hz=1000,
        source=Source.DOC,
    ),
    "dsss": WaveformAJ(
        name="DSSS", js_threshold_db=3.0, processing_gain_db=20.0,
        bandwidth_hz=1_000_000, is_dsss=True, chip_rate_hz=1_000_000,
        source=Source.DOC,
    ),
    "acnr_ff_voice": WaveformAJ(
        name="ACNR FF Voice", js_threshold_db=0.0, processing_gain_db=0.0,
        bandwidth_hz=25_000, source=Source.DOC,
    ),
    "acnr_fh_voice": WaveformAJ(
        name="ACNR FH Voice", js_threshold_db=3.0, processing_gain_db=15.0,
        bandwidth_hz=25_000, is_fh=True, hop_rate_hz=500,
        source=Source.DOC,
    ),
    "nbnr_data": WaveformAJ(
        name="NBNR Data", js_threshold_db=-3.0, processing_gain_db=0.0,
        bandwidth_hz=12_500, source=Source.DOC,
    ),
    "wbnr_data": WaveformAJ(
        name="WBNR Data", js_threshold_db=3.0, processing_gain_db=0.0,
        bandwidth_hz=500_000, source=Source.DOC,
    ),
}


# ── Sidelobe model ───────────────────────────────────────────────────────────

def sidelobe_gain_dbi(main_gain_dbi: float, angle_deg: float,
                      model: str = "itu_s465") -> float:
    """
    Estimate victim antenna gain toward the jammer using sidelobe model.

    The victim's antenna is typically pointed at its TX (main beam), so the
    jammer arrives at an off-axis angle. The gain at that angle is usually
    much lower than the main-beam gain.

    Models:
      - 'itu_s465': ITU-R S.465 envelope  G(θ) = 32 - 25·log10(θ)  for θ ≥ 1°
      - 'flat':      Use a fixed sidelobe level
      - 'omni':      Omnidirectional (gain same in all directions)
    """
    if model == "omni":
        return main_gain_dbi

    if model == "flat":
        return min(main_gain_dbi, 0.0)  # typical sidelobe ~0 dBi

    # ITU-R S.465 (default)
    angle = max(angle_deg, 1.0)  # clamp to 1° minimum
    sl_gain = 32.0 - 25.0 * math.log10(angle)
    # Can't exceed main beam gain
    return min(sl_gain, main_gain_dbi)


def jammer_angle_at_receiver(tx_lat: float, tx_lon: float,
                             rx_lat: float, rx_lon: float,
                             jammer_lat: float, jammer_lon: float) -> float:
    """
    Compute the angle at the receiver between the TX direction and the
    jammer direction. This is the off-axis angle for sidelobe calculation.

    Uses the haversine bearing formula. Returns angle in degrees [0, 180].
    """
    def bearing(lat1, lon1, lat2, lon2):
        """Bearing from point 1 to point 2 in degrees [0, 360)."""
        lat1r, lon1r = math.radians(lat1), math.radians(lon1)
        lat2r, lon2r = math.radians(lat2), math.radians(lon2)
        dlon = lon2r - lon1r
        x = math.sin(dlon) * math.cos(lat2r)
        y = math.cos(lat1r) * math.sin(lat2r) - math.sin(lat1r) * math.cos(lat2r) * math.cos(dlon)
        return math.degrees(math.atan2(x, y)) % 360

    bearing_to_tx = bearing(rx_lat, rx_lon, tx_lat, tx_lon)
    bearing_to_jammer = bearing(rx_lat, rx_lon, jammer_lat, jammer_lon)

    diff = abs(bearing_to_tx - bearing_to_jammer)
    if diff > 180:
        diff = 360 - diff
    return diff


# ── Bandwidth correction ─────────────────────────────────────────────────────

def bandwidth_correction_db(signal_bw_hz: float, jammer_bw_hz: float,
                            jammer_type: JammerType) -> float:
    """
    Compute the J/S penalty when jammer bandwidth > signal bandwidth.

    For BARRAGE jammers: only the fraction of jammer power that falls within
    the signal's bandwidth is effective.
      BW_correction = 10·log10(B_signal / B_jammer)   (always ≤ 0 dB)

    For SPOT jammers: the jammer is on-frequency, so no correction (0 dB).
    For SWEEP jammers: partial correction based on dwell time.
    """
    if jammer_type == JammerType.SPOT:
        return 0.0  # spot jammer is on-frequency

    if jammer_type == JammerType.SWEEP:
        # Sweep jammer dwells on each freq for a fraction of time
        # Rough model: assume 25% dwell → -6 dB
        return -6.0

    # BARRAGE (default)
    if jammer_bw_hz <= 0 or signal_bw_hz <= 0:
        return 0.0
    if jammer_bw_hz <= signal_bw_hz:
        return 0.0  # jammer fits within signal BW

    correction = 10.0 * math.log10(signal_bw_hz / jammer_bw_hz)
    return correction  # always ≤ 0 for barrage when BW_jammer > BW_signal


# ── J/S budget result ────────────────────────────────────────────────────────

@dataclass
class JamBudgetResult:
    """Full provenanced J/S budget with 5-way denial verdict."""
    # Signal path (TX → RX)
    signal_budget: LinkBudgetResult
    signal_received_dbm: P

    # Jammer path (Jammer → RX)
    jammer_tx_power_dbm: P
    jammer_gain_dbi: P       # Jammer TX antenna gain
    jammer_fspl_db: P        # Jammer FSPL
    jammer_terrain_loss_db: P
    jammer_rx_gain_dbi: P    # Victim RX gain toward jammer (sidelobe!)
    jammer_received_dbm: P   # Jammer power at victim RX
    jammer_horizon_km: P
    jammer_distance_m: P
    jammer_agl_m: P

    # J/S computation
    js_raw_db: P              # Raw J/S = J_rcv - S_rcv
    bw_correction_db: P       # Bandwidth correction
    processing_gain_db: P     # Waveform processing gain (FH/DSSS)
    js_effective_db: P        # J/S_eff = J/S_raw + BW_correction - Processing_gain
    js_threshold_db: P        # Threshold to deny this waveform

    # Verdict
    denial_verdict: DenialVerdict = DenialVerdict.JAMMER_POWER_LIMITED
    denial_margin_db: P = None  # How far above/below threshold (positive = denied)

    # Jammer metadata
    jammer_type: JammerType = JammerType.BARRAGE
    jammer_bw_hz: float = 1e6
    signal_bw_hz: float = 25_000
    waveform_name: str = ""

    # Breakdown for display
    breakdown: list = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {}
        for fld in self.__dataclass_fields__:
            val = getattr(self, fld)
            if isinstance(val, P):
                d[fld] = val.to_dict()
            elif isinstance(val, (DenialVerdict, JammerType)):
                d[fld] = val.value
            elif isinstance(val, LinkBudgetResult):
                d[fld] = val.to_dict()
            elif isinstance(val, list):
                d[fld] = val
        d["verdict_colour"] = DENIAL_VERDICT_COLOURS.get(self.denial_verdict, "#95a5a6")
        d["verdict_icon"] = DENIAL_VERDICT_ICONS.get(self.denial_verdict, "?")
        return d


def run_jam_budget(
    # ── Signal link parameters (TX → RX) ──
    tx_power_dbm: P,
    tx_gain_dbi: P,
    rx_gain_dbi: P,          # Victim RX main-beam gain
    rx_sensitivity_dbm: P,
    signal_frequency_mhz: P,
    signal_distance_m: P,
    tx_agl_m: P,
    rx_agl_m: P,
    signal_terrain_loss_db: float = 0.0,
    signal_margin_required_db: P = None,
    # ── Jammer parameters ──
    jammer_tx_power_dbm: P = None,
    jammer_gain_dbi: P = None,
    jammer_frequency_mhz: P = None,  # usually same as signal frequency
    jammer_distance_m: P = None,
    jammer_agl_m: P = None,
    jammer_terrain_loss_db: float = 0.0,
    # ── EW-specific ──
    jammer_type: JammerType = JammerType.BARRAGE,
    jammer_bw_hz: float = 1_000_000,
    signal_bw_hz: float = 25_000,
    sidelobe_angle_deg: float = 90.0,   # off-axis angle at victim
    sidelobe_model: str = "itu_s465",
    waveform_aj: Optional[WaveformAJ] = None,
    # ── Positions (for angle calculation) ──
    tx_lat: float = 0.0, tx_lon: float = 0.0,
    rx_lat: float = 0.0, rx_lon: float = 0.0,
    jammer_lat: float = 0.0, jammer_lon: float = 0.0,
) -> JamBudgetResult:
    """
    Run the full J/S budget computation.

    Computes both the signal link budget and the jammer link budget,
    then derives J/S with bandwidth correction and processing gain,
    and produces the 5-way denial verdict.
    """
    # Defaults
    if signal_margin_required_db is None:
        signal_margin_required_db = P(10.0, Source.ASSM, 5.0, "Standard fade margin")
    if jammer_tx_power_dbm is None:
        jammer_tx_power_dbm = P(50.0, Source.ASSM, 3.0, "Default jammer power")
    if jammer_gain_dbi is None:
        jammer_gain_dbi = P(10.0, Source.ASSM, 2.0, "Directional jammer antenna")
    if jammer_frequency_mhz is None:
        jammer_frequency_mhz = P(signal_frequency_mhz.value, Source.ASSM, 0.0, "Same as signal freq")
    if jammer_distance_m is None:
        jammer_distance_m = P(signal_distance_m.value, Source.ASSM, 0.0, "Same as signal distance")
    if jammer_agl_m is None:
        jammer_agl_m = P(10.0, Source.ASSM, 2.0, "Default jammer mast height")

    # ── 1. Signal link budget ────────────────────────────────────────
    signal_budget = run_link_budget(
        tx_power_dbm=tx_power_dbm,
        tx_gain_dbi=tx_gain_dbi,
        rx_gain_dbi=rx_gain_dbi,
        rx_sensitivity_dbm=rx_sensitivity_dbm,
        frequency_mhz=signal_frequency_mhz,
        distance_m=signal_distance_m,
        tx_agl_m=tx_agl_m,
        rx_agl_m=rx_agl_m,
        required_margin_db=signal_margin_required_db,
        terrain_loss_db=signal_terrain_loss_db,
    )
    signal_received = signal_budget.received_power_dbm

    # ── 2. Jammer path budget ────────────────────────────────────────
    jammer_f_mhz = jammer_frequency_mhz.value
    jammer_d_m = jammer_distance_m.value

    # Jammer FSPL
    jam_fspl = free_space_path_loss(jammer_d_m, jammer_f_mhz)
    jam_fspl_p = P(jam_fspl, Source.CALC, 1.0, "Jammer FSPL")

    # Jammer terrain loss
    jam_terrain_p = P(jammer_terrain_loss_db,
                      Source.ASSM if jammer_terrain_loss_db == 0 else Source.DERV,
                      3.0, "Jammer path terrain loss")

    # Victim RX gain toward jammer (sidelobe!)
    # If positions are provided, compute the actual angle
    if tx_lat != 0 or tx_lon != 0:
        actual_angle = jammer_angle_at_receiver(
            tx_lat, tx_lon, rx_lat, rx_lon, jammer_lat, jammer_lon)
    else:
        actual_angle = sidelobe_angle_deg

    jam_rx_gain = sidelobe_gain_dbi(rx_gain_dbi.value, actual_angle, sidelobe_model)
    jam_rx_gain_p = P(jam_rx_gain, Source.DERV, 5.0,
                      f"Victim sidelobe gain at {actual_angle:.0f}° off-axis ({sidelobe_model})")

    # Jammer horizon
    jam_horizon_km = radio_horizon_km(jammer_agl_m.value)
    jam_horizon_rx_km = radio_horizon_km(rx_agl_m.value)
    jam_total_horizon_km = jam_horizon_km + jam_horizon_rx_km

    # Jammer received power at victim RX
    jam_received = (jammer_tx_power_dbm.value + jammer_gain_dbi.value
                    + jam_rx_gain - jam_fspl - jammer_terrain_loss_db)
    jam_received_p = P(jam_received, Source.DERV, 3.0,
                       "J_rcv = J_TX + J_G + RX_SL - FSPL - terrain")

    jam_horizon_p = P(jam_total_horizon_km, Source.CALC, 1.0,
                      "Jammer + victim horizon")
    jam_distance_p = jammer_distance_m
    jam_agl_p = jammer_agl_m

    # ── 3. J/S ratio ─────────────────────────────────────────────────
    js_raw = jam_received - signal_received.value
    js_raw_p = P(js_raw, Source.DERV, 4.0, "J/S_raw = J_rcv - S_rcv")

    # Bandwidth correction
    bw_corr = bandwidth_correction_db(signal_bw_hz, jammer_bw_hz, jammer_type)
    bw_corr_p = P(bw_corr, Source.CALC, 2.0,
                  f"BW correction: 10log10({signal_bw_hz}/{jammer_bw_hz})")

    # Processing gain
    if waveform_aj is not None:
        proc_gain = waveform_aj.processing_gain_db
        wf_name = waveform_aj.name
        js_threshold = waveform_aj.js_threshold_db
    else:
        proc_gain = 0.0
        wf_name = "Unknown"
        js_threshold = 0.0

    proc_gain_p = P(proc_gain, Source.DOC, 3.0,
                    f"Waveform processing gain ({wf_name})")
    threshold_p = P(js_threshold, Source.DOC, 2.0,
                    f"J/S threshold for {wf_name}")

    # Effective J/S
    js_eff = js_raw + bw_corr - proc_gain
    js_eff_p = P(js_eff, Source.DERV, 5.0,
                 "J/S_eff = J/S_raw + BW_corr - Proc_gain")

    # Denial margin (positive = denied, negative = safe)
    denial_margin = js_eff - js_threshold
    denial_margin_p = P(denial_margin, Source.DERV, 5.0,
                        "J/S_eff - threshold (positive = denied)")

    # ── 4. Five-way denial verdict ───────────────────────────────────
    verdict = DenialVerdict.DENIED
    jammer_d_km = jammer_d_m / 1000.0

    if js_eff >= js_threshold:
        # Link is denied — but why?
        verdict = DenialVerdict.DENIED
    else:
        # Link NOT denied — why does jamming fail?
        # Check horizon first
        if jammer_d_km > jam_total_horizon_km:
            verdict = DenialVerdict.JAMMER_HORIZON_LIMITED
        # Check terrain masking
        elif jammer_terrain_loss_db > 0 and js_raw + bw_corr - proc_gain < js_threshold:
            # Would J/S be enough without terrain?
            js_no_terrain = js_raw + jammer_terrain_loss_db + bw_corr - proc_gain
            if js_no_terrain >= js_threshold:
                verdict = DenialVerdict.JAMMER_TERRAIN_MASKED
            else:
                # Even without terrain, jammer can't deny
                # Is it because the signal is too strong?
                if signal_budget.verdict == Verdict.CLOSES:
                    verdict = DenialVerdict.LINK_TOO_STRONG
                else:
                    verdict = DenialVerdict.JAMMER_POWER_LIMITED
        else:
            # No terrain issue, just not enough J/S
            if signal_budget.verdict == Verdict.CLOSES and js_raw < 0:
                verdict = DenialVerdict.LINK_TOO_STRONG
            else:
                verdict = DenialVerdict.JAMMER_POWER_LIMITED

    # ── 5. Build breakdown for UI ────────────────────────────────────
    breakdown = [
        {"section": "SIGNAL PATH (TX → RX)", "items": [
            {"label": "TX Power", "value": tx_power_dbm.value, "unit": "dBm",
             "source": tx_power_dbm.to_dict()},
            {"label": "TX Ant Gain", "value": tx_gain_dbi.value, "unit": "dBi",
             "source": tx_gain_dbi.to_dict()},
            {"label": "RX Ant Gain (main)", "value": rx_gain_dbi.value, "unit": "dBi",
             "source": rx_gain_dbi.to_dict()},
            {"label": "FSPL", "value": -signal_budget.fspl_db.value, "unit": "dB",
             "source": signal_budget.fspl_db.to_dict()},
            {"label": "Terrain Loss", "value": -signal_terrain_loss_db, "unit": "dB",
             "source": {"value": signal_terrain_loss_db, "source": "DERV", "note": "P.526 diffraction"}},
            {"label": "Signal at RX", "value": signal_received.value, "unit": "dBm",
             "source": signal_received.to_dict()},
        ]},
        {"section": "JAMMER PATH (Jammer → RX)", "items": [
            {"label": "Jammer TX Power", "value": jammer_tx_power_dbm.value, "unit": "dBm",
             "source": jammer_tx_power_dbm.to_dict()},
            {"label": "Jammer Ant Gain", "value": jammer_gain_dbi.value, "unit": "dBi",
             "source": jammer_gain_dbi.to_dict()},
            {"label": "RX Sidelobe Gain", "value": jam_rx_gain, "unit": "dBi",
             "source": jam_rx_gain_p.to_dict()},
            {"label": "Jammer FSPL", "value": -jam_fspl, "unit": "dB",
             "source": jam_fspl_p.to_dict()},
            {"label": "Jammer Terrain Loss", "value": -jammer_terrain_loss_db, "unit": "dB",
             "source": jam_terrain_p.to_dict()},
            {"label": "Jammer at RX", "value": jam_received, "unit": "dBm",
             "source": jam_received_p.to_dict()},
        ]},
        {"section": "J/S ANALYSIS", "items": [
            {"label": "J/S (raw)", "value": js_raw, "unit": "dB",
             "source": js_raw_p.to_dict()},
            {"label": "BW Correction", "value": bw_corr, "unit": "dB",
             "source": bw_corr_p.to_dict()},
            {"label": "Processing Gain", "value": -proc_gain, "unit": "dB",
             "source": proc_gain_p.to_dict()},
            {"label": "J/S (effective)", "value": js_eff, "unit": "dB",
             "source": js_eff_p.to_dict()},
            {"label": "J/S Threshold", "value": js_threshold, "unit": "dB",
             "source": threshold_p.to_dict()},
            {"label": "Denial Margin", "value": denial_margin, "unit": "dB",
             "source": denial_margin_p.to_dict()},
        ]},
    ]

    return JamBudgetResult(
        signal_budget=signal_budget,
        signal_received_dbm=signal_received,
        jammer_tx_power_dbm=jammer_tx_power_dbm,
        jammer_gain_dbi=jammer_gain_dbi,
        jammer_fspl_db=jam_fspl_p,
        jammer_terrain_loss_db=jam_terrain_p,
        jammer_rx_gain_dbi=jam_rx_gain_p,
        jammer_received_dbm=jam_received_p,
        jammer_horizon_km=jam_horizon_p,
        jammer_distance_m=jam_distance_p,
        jammer_agl_m=jam_agl_p,
        js_raw_db=js_raw_p,
        bw_correction_db=bw_corr_p,
        processing_gain_db=proc_gain_p,
        js_effective_db=js_eff_p,
        js_threshold_db=threshold_p,
        denial_verdict=verdict,
        denial_margin_db=denial_margin_p,
        jammer_type=jammer_type,
        jammer_bw_hz=jammer_bw_hz,
        signal_bw_hz=signal_bw_hz,
        waveform_name=wf_name,
        breakdown=breakdown,
    )


# ── Multiple jammers ─────────────────────────────────────────────────────────

def run_multi_jam_budget(
    jammer_params: list[dict],  # List of individual jammer parameter dicts
    **common_kwargs,
) -> JamBudgetResult:
    """
    Compute J/S with multiple jammers. Jammer powers add linearly at the
    victim receiver:
      J_total = 10·log10(Σ 10^(J_i/10))
      J/S = J_total - S

    The worst individual jammer verdict is used for the overall verdict,
    but the combined J/S is used for the denial decision.
    """
    if not jammer_params:
        raise ValueError("Need at least one jammer")

    if len(jammer_params) == 1:
        return run_jam_budget(**jammer_params[0], **common_kwargs)

    # Run individual budgets
    individual_results = []
    for jp in jammer_params:
        result = run_jam_budget(**jp, **common_kwargs)
        individual_results.append(result)

    # Sum jammer powers linearly
    from linkbudget import db_to_linear, linear_to_db
    j_total_linear = sum(db_to_linear(r.jammer_received_dbm.value) for r in individual_results)
    j_total_dbm = linear_to_db(j_total_linear)

    # Use the signal from the first result (they're all the same signal path)
    signal_dbm = individual_results[0].signal_received_dbm.value

    # Recompute J/S with combined jammer power
    js_raw = j_total_dbm - signal_dbm

    # Use the first result as template and update
    result = individual_results[0]
    result.jammer_received_dbm = P(j_total_dbm, Source.DERV, 3.0,
                                   f"Combined {len(jammer_params)} jammers (power sum)")
    result.js_raw_db = P(js_raw, Source.DERV, 4.0, "J/S_raw with combined jammers")

    # Recompute effective J/S
    bw_corr = result.bw_correction_db.value
    proc_gain = result.processing_gain_db.value
    js_eff = js_raw + bw_corr - proc_gain
    js_threshold = result.js_threshold_db.value

    result.js_effective_db = P(js_eff, Source.DERV, 5.0,
                               "J/S_eff with combined jammers")
    denial_margin = js_eff - js_threshold
    result.denial_margin_db = P(denial_margin, Source.DERV, 5.0,
                                "Denial margin with combined jammers")

    # Update verdict
    if js_eff >= js_threshold:
        result.denial_verdict = DenialVerdict.DENIED
    elif result.denial_verdict != DenialVerdict.DENIED:
        # Keep the worst individual verdict
        pass  # already set from individual analysis

    return result
