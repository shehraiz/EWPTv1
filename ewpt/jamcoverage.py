"""
jamcoverage.py — Jammer denial area sweep.

Sweeps radially from a jammer position, computing J/S at each point against
a specific target radio link. Where J/S > threshold, the link is denied.

Produces:
  - Denial boundary polygon (where J/S = threshold)
  - Denial margin grid (J/S - threshold at each point)
  - Per-radial profiles showing how J/S degrades with distance

Mirrors CNPT's coverage.py but for jamming denial instead of signal coverage.
"""

from __future__ import annotations
import math
from dataclasses import dataclass, field
from typing import Optional

from linkbudget import P, Source, free_space_path_loss, radio_horizon_km
from jambudget import (
    JamBudgetResult, DenialVerdict, JammerType, WaveformAJ,
    sidelobe_gain_dbi, bandwidth_correction_db,
    run_jam_budget, WAVEFORM_AJ,
)


# ── Denial sweep result ──────────────────────────────────────────────────────

@dataclass
class DenialRadialResult:
    """Result of one radial from the jammer."""
    azimuth_deg: float
    points: list[dict]  # {distance_m, lat, lon, js_effective_db, denial_margin_db, verdict}
    denial_boundary_m: Optional[float] = None  # distance where J/S = threshold


@dataclass
class DenialCoverageResult:
    """Full denial coverage sweep result."""
    jammer_lat: float
    jammer_lon: float
    target_tx_lat: float
    target_tx_lon: float
    target_rx_lat: float   # Not fixed — varies along radials
    target_rx_lon: float

    radials: list[DenialRadialResult] = field(default_factory=list)
    boundary_polygon: list[tuple[float, float]] = field(default_factory=list)
    margin_grid: list[dict] = field(default_factory=list)

    # Summary stats
    max_denial_radius_m: float = 0.0
    min_denial_radius_m: float = float('inf')
    avg_denial_radius_m: float = 0.0
    denial_area_km2: float = 0.0

    def to_dict(self) -> dict:
        return {
            "jammer_lat": self.jammer_lat,
            "jammer_lon": self.jammer_lon,
            "boundary_polygon": self.boundary_polygon,
            "max_denial_radius_m": self.max_denial_radius_m,
            "min_denial_radius_m": self.min_denial_radius_m if self.min_denial_radius_m != float('inf') else 0,
            "avg_denial_radius_m": self.avg_denial_radius_m,
            "denial_area_km2": self.denial_area_km2,
            "num_radials": len(self.radials),
            "radials": [
                {
                    "azimuth": r.azimuth_deg,
                    "denial_boundary_m": r.denial_boundary_m,
                    "points_sample": r.points[::5] if len(r.points) > 10 else r.points,
                }
                for r in self.radials
            ],
        }


def _destination_point(lat: float, lon: float,
                       bearing_deg: float, distance_m: float) -> tuple[float, float]:
    """Compute destination point given start, bearing, and distance."""
    R = 6_371_000
    lat_r = math.radians(lat)
    lon_r = math.radians(lon)
    brng = math.radians(bearing_deg)
    d_r = distance_m / R

    lat2 = math.asin(
        math.sin(lat_r) * math.cos(d_r) +
        math.cos(lat_r) * math.sin(d_r) * math.cos(brng)
    )
    lon2 = lon_r + math.atan2(
        math.sin(brng) * math.sin(d_r) * math.cos(lat_r),
        math.cos(d_r) - math.sin(lat_r) * math.sin(lat2)
    )

    return math.degrees(lat2), math.degrees(lon2)


def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Bearing from point 1 to point 2 in degrees [0, 360)."""
    lat1r, lon1r = math.radians(lat1), math.radians(lon1)
    lat2r, lon2r = math.radians(lat2), math.radians(lon2)
    dlon = lon2r - lon1r
    x = math.sin(dlon) * math.cos(lat2r)
    y = (math.cos(lat1r) * math.sin(lat2r) -
         math.sin(lat1r) * math.cos(lat2r) * math.cos(dlon))
    return math.degrees(math.atan2(x, y)) % 360


def run_denial_sweep(
    # ── Jammer ──
    jammer_lat: float,
    jammer_lon: float,
    jammer_tx_power_dbm: P,
    jammer_gain_dbi: P,
    jammer_agl_m: P,
    jammer_type: JammerType = JammerType.BARRAGE,
    jammer_bw_hz: float = 1_000_000,
    jammer_azimuth_deg: float = 0.0,    # Directional antenna pointing
    jammer_beamwidth_deg: float = 360.0, # Antenna beamwidth

    # ── Target signal link ──
    target_tx_lat: float = 0.0,
    target_tx_lon: float = 0.0,
    target_tx_power_dbm: P = None,
    target_tx_gain_dbi: P = None,
    target_tx_agl_m: P = None,
    target_rx_gain_dbi: P = None,
    target_rx_agl_m: P = None,
    target_rx_sensitivity_dbm: P = None,
    target_frequency_mhz: P = None,
    signal_bw_hz: float = 25_000,
    waveform_aj: Optional[WaveformAJ] = None,
    signal_margin_required_db: P = None,

    # ── Sweep parameters ──
    num_radials: int = 36,
    max_radius_km: float = 50.0,
    step_m: float = 500.0,

    # ── Terrain ──
    use_terrain: bool = True,
    clutter_loss_db: float = 0.0,
) -> DenialCoverageResult:
    """
    Sweep radially from the jammer, computing J/S at each point.

    For each point on each radial, we treat that point as a potential
    victim RX location and compute:
      1. Signal path: target_TX → point
      2. Jammer path: jammer → point
      3. J/S ratio at that point
      4. Whether the link is denied

    The denial boundary is where J/S_effective = J/S_threshold.
    """
    # Defaults
    if target_tx_power_dbm is None:
        target_tx_power_dbm = P(40.0, Source.ASSM, 3.0, "Default TX power")
    if target_tx_gain_dbi is None:
        target_tx_gain_dbi = P(2.0, Source.ASSM, 1.0, "Whip antenna")
    if target_tx_agl_m is None:
        target_tx_agl_m = P(2.0, Source.ASSM, 0.5, "Manpack height")
    if target_rx_gain_dbi is None:
        target_rx_gain_dbi = P(2.0, Source.ASSM, 1.0, "Whip antenna")
    if target_rx_agl_m is None:
        target_rx_agl_m = P(2.0, Source.ASSM, 0.5, "Manpack height")
    if target_rx_sensitivity_dbm is None:
        target_rx_sensitivity_dbm = P(-116.0, Source.DOC, 2.0, "SDR sensitivity")
    if target_frequency_mhz is None:
        target_frequency_mhz = P(50.0, Source.ASSM, 0.0, "Default VHF freq")
    if signal_margin_required_db is None:
        signal_margin_required_db = P(10.0, Source.ASSM, 5.0, "Fade margin")
    if waveform_aj is None:
        waveform_aj = WAVEFORM_AJ.get("fixed_voice")

    result = DenialCoverageResult(
        jammer_lat=jammer_lat,
        jammer_lon=jammer_lon,
        target_tx_lat=target_tx_lat,
        target_tx_lon=target_tx_lon,
        target_rx_lat=0.0,
        target_rx_lon=0.0,
    )

    max_radius_m = max_radius_km * 1000
    js_threshold = waveform_aj.js_threshold_db if waveform_aj else 0.0

    denial_radii = []

    for i in range(num_radials):
        azimuth = i * (360.0 / num_radials)
        radial_result = DenialRadialResult(azimuth_deg=azimuth, points=[])

        # Jammer directional gain at this azimuth
        angle_from_boresight = abs(azimuth - jammer_azimuth_deg)
        if angle_from_boresight > 180:
            angle_from_boresight = 360 - angle_from_boresight

        if jammer_beamwidth_deg < 360:
            half_bw = jammer_beamwidth_deg / 2
            if angle_from_boresight <= half_bw:
                jam_gain = jammer_gain_dbi.value
            else:
                # Simple cosine taper for sidelobes
                jam_gain = sidelobe_gain_dbi(
                    jammer_gain_dbi.value, angle_from_boresight, "itu_s465")
        else:
            jam_gain = jammer_gain_dbi.value

        prev_denial = False
        denial_boundary = None

        d = step_m
        while d <= max_radius_m:
            # Compute point position
            pt_lat, pt_lon = _destination_point(jammer_lat, jammer_lon, azimuth, d)

            # Distances
            jammer_dist = d
            signal_dist_m = _haversine_m(target_tx_lat, target_tx_lon, pt_lat, pt_lon)

            # Get terrain losses if enabled
            signal_terrain_loss = 0.0
            jammer_terrain_loss = 0.0
            if use_terrain:
                try:
                    from srtm import terrain_profile
                    from p526 import diffraction_loss as p526_loss

                    # Signal path terrain
                    sig_profile, _ = terrain_profile(
                        target_tx_lat, target_tx_lon, pt_lat, pt_lon, n=100)
                    signal_terrain_loss = p526_loss(
                        sig_profile, target_tx_agl_m.value, target_rx_agl_m.value,
                        target_frequency_mhz.value)

                    # Jammer path terrain
                    jam_profile, _ = terrain_profile(
                        jammer_lat, jammer_lon, pt_lat, pt_lon, n=100)
                    jammer_terrain_loss = p526_loss(
                        jam_profile, jammer_agl_m.value, target_rx_agl_m.value,
                        target_frequency_mhz.value)
                except Exception:
                    pass  # Fall back to no terrain loss

            signal_terrain_loss += clutter_loss_db
            jammer_terrain_loss += clutter_loss_db

            # Compute J/S at this point
            jam_result = run_jam_budget(
                tx_power_dbm=target_tx_power_dbm,
                tx_gain_dbi=target_tx_gain_dbi,
                rx_gain_dbi=target_rx_gain_dbi,
                rx_sensitivity_dbm=target_rx_sensitivity_dbm,
                signal_frequency_mhz=target_frequency_mhz,
                signal_distance_m=P(signal_dist_m, Source.CALC, 10.0, "Computed distance"),
                tx_agl_m=target_tx_agl_m,
                rx_agl_m=target_rx_agl_m,
                signal_terrain_loss_db=signal_terrain_loss,
                signal_margin_required_db=signal_margin_required_db,
                jammer_tx_power_dbm=jammer_tx_power_dbm,
                jammer_gain_dbi=P(jam_gain, Source.DERV, 3.0,
                                  f"Jammer gain at {angle_from_boresight:.0f}° off boresight"),
                jammer_frequency_mhz=P(target_frequency_mhz.value, Source.ASSM, 0.0,
                                       "Jammer on signal frequency"),
                jammer_distance_m=P(jammer_dist, Source.CALC, 10.0, "Radial distance"),
                jammer_agl_m=jammer_agl_m,
                jammer_terrain_loss_db=jammer_terrain_loss,
                jammer_type=jammer_type,
                jammer_bw_hz=jammer_bw_hz,
                signal_bw_hz=signal_bw_hz,
                sidelobe_model="itu_s465",
                waveform_aj=waveform_aj,
                tx_lat=target_tx_lat,
                tx_lon=target_tx_lon,
                rx_lat=pt_lat,
                rx_lon=pt_lon,
                jammer_lat=jammer_lat,
                jammer_lon=jammer_lon,
            )

            js_eff = jam_result.js_effective_db.value
            denial_margin = jam_result.denial_margin_db.value
            is_denied = jam_result.denial_verdict == DenialVerdict.DENIED

            # Detect denial boundary crossing
            if is_denied and not prev_denial:
                denial_boundary = d  # First point where denied
            elif not is_denied and prev_denial:
                denial_boundary = d  # Leaving denial zone

            prev_denial = is_denied

            radial_result.points.append({
                "distance_m": d,
                "lat": pt_lat,
                "lon": pt_lon,
                "js_effective_db": js_eff,
                "denial_margin_db": denial_margin,
                "verdict": jam_result.denial_verdict.value,
            })

            d += step_m

        radial_result.denial_boundary_m = denial_boundary
        if denial_boundary:
            denial_radii.append(denial_boundary)
            # Add boundary point to polygon
            b_lat, b_lon = _destination_point(
                jammer_lat, jammer_lon, azimuth, denial_boundary)
            result.boundary_polygon.append((b_lat, b_lon))

        result.radials.append(radial_result)

    # Summary stats
    if denial_radii:
        result.max_denial_radius_m = max(denial_radii)
        result.min_denial_radius_m = min(denial_radii)
        result.avg_denial_radius_m = sum(denial_radii) / len(denial_radii)
        # Approximate area as ellipse
        a = result.max_denial_radius_m / 1000  # km
        b = result.min_denial_radius_m / 1000  # km
        result.denial_area_km2 = math.pi * a * b
    else:
        result.min_denial_radius_m = 0

    return result


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance in metres."""
    R = 6_371_000
    lat1r, lat2r = math.radians(lat1), math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(lat1r) * math.cos(lat2r) * math.sin(dlon / 2) ** 2)
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
