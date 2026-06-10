"""
p526.py — ITU-R P.526 knife-edge + Deygout diffraction loss model.

Computes terrain diffraction loss over an elevation profile. This is the
same model used in CNPT — terrain that blocks a radio link also blocks a
jammer path. The physics doesn't care about intent.

References:
  - ITU-R P.526-15 (2019) — Propagation by diffraction
  - Deygout model for multiple knife edges
"""

from __future__ import annotations
import math
from typing import Optional


# ── Knife-edge diffraction ───────────────────────────────────────────────────

def _fresnel_param(d1_m: float, d2_m: float, h_m: float, f_mhz: float) -> float:
    """
    Compute the Fresnel–Kirchhoff diffraction parameter ν.
    d1_m = distance from TX to obstruction
    d2_m = distance from obstruction to RX
    h_m  = excess height above line-of-sight (positive = blocks)
    f_mhz = frequency in MHz
    """
    lam = 299_792_458 / (f_mhz * 1e6)  # wavelength in metres
    d = d1_m * d2_m / (d1_m + d2_m)
    if d <= 0:
        return 0.0
    return h_m * math.sqrt(2.0 / (lam * d))


def _knife_edge_loss(nu: float) -> float:
    """
    ITU-R P.526 single knife-edge diffraction loss in dB.
    For ν ≤ -1: approximately 0 dB (no obstruction)
    For ν > -1: uses the standard approximation.
    """
    if nu < -0.78:
        return 0.0  # effectively no loss

    # P.526 Eq. 9 approximation
    J = 6.9 + 20 * math.log10(math.sqrt((nu - 0.1) ** 2 + 1) + nu - 0.1)
    return max(0.0, J)


# ── Line-of-sight check ─────────────────────────────────────────────────────

def _los_clearance(profile: list[dict], tx_height_m: float, rx_height_m: float,
                   f_mhz: float) -> tuple[bool, Optional[float], Optional[dict]]:
    """
    Check if line-of-sight is clear across the profile.
    Returns (is_clear, max_los_clearance_m, worst_obstruction).
    tx_height_m and rx_height_m are heights ABOVE the profile elevation.
    """
    if len(profile) < 2:
        return True, None, None

    total_d = profile[-1]["distance_m"]
    if total_d <= 0:
        return True, None, None

    worst_clearance = float('inf')
    worst_point = None

    for pt in profile[1:-1]:  # skip TX and RX endpoints
        d = pt["distance_m"]
        elev = pt["elevation_m"]

        # Height of LOS line at this distance
        frac = d / total_d
        los_height = (tx_height_m * (1 - frac) + rx_height_m * frac)

        # Elevation at endpoints for reference
        elev_tx = profile[0]["elevation_m"] + tx_height_m
        elev_rx = profile[-1]["elevation_m"] + rx_height_m
        los_h = elev_tx * (1 - frac) + elev_rx * frac

        clearance = los_h - elev
        if clearance < worst_clearance:
            worst_clearance = clearance
            worst_point = pt

    # First Fresnel zone radius at worst point for reference
    is_clear = worst_clearance > 0
    return is_clear, worst_clearance, worst_point


# ── Deygout multiple-edge model ──────────────────────────────────────────────

def _deygout_main_edge(profile: list[dict], tx_height_m: float,
                       rx_height_m: float, f_mhz: float) -> tuple[int, float]:
    """
    Find the main (dominant) diffraction edge using the Deygout method.
    Returns (index, nu) of the point with the highest positive ν.
    """
    total_d = profile[-1]["distance_m"]
    if total_d <= 0:
        return -1, 0.0

    elev_tx = profile[0]["elevation_m"] + tx_height_m
    elev_rx = profile[-1]["elevation_m"] + rx_height_m

    best_idx = -1
    best_nu = -999.0

    for i in range(1, len(profile) - 1):
        d1 = profile[i]["distance_m"]
        d2 = total_d - d1
        frac = d1 / total_d

        los_h = elev_tx * (1 - frac) + elev_rx * frac
        h = profile[i]["elevation_m"] - los_h  # excess height

        if d1 > 0 and d2 > 0:
            nu = _fresnel_param(d1, d2, max(h, 0), f_mhz)
            if nu > best_nu:
                best_nu = nu
                best_idx = i

    return best_idx, best_nu


def diffraction_loss(profile: list[dict], tx_height_m: float,
                     rx_height_m: float, f_mhz: float) -> float:
    """
    Compute total diffraction loss using Deygout model.

    1. Find the main edge (highest ν)
    2. Compute loss for that edge
    3. Recursively find sub-edges on each side
    4. Sum all losses (capped at typical maximum)

    Returns loss in dB (≥ 0).
    """
    if len(profile) < 3:
        return 0.0

    # Check LOS first
    is_clear, clearance, _ = _los_clearance(profile, tx_height_m, rx_height_m, f_mhz)
    if is_clear and clearance is not None and clearance > 0:
        # Check first Fresnel zone clearance
        # If clearance > 0.6 * first Fresnel radius, negligible diffraction
        total_d = profile[-1]["distance_m"]
        if total_d > 0:
            return 0.0  # Clear LOS

    # Deygout: find main edge
    idx, nu = _deygout_main_edge(profile, tx_height_m, rx_height_m, f_mhz)

    if idx < 0 or nu < -0.78:
        return 0.0  # no significant edge

    main_loss = _knife_edge_loss(nu)

    # Sub-edges: TX to main edge
    sub_profile_tx = profile[:idx + 1]
    sub_loss_tx = 0.0
    if len(sub_profile_tx) > 2:
        _, sub_nu = _deygout_main_edge(sub_profile_tx, tx_height_m, 0, f_mhz)
        if sub_nu > 0:
            sub_loss_tx = _knife_edge_loss(sub_nu) * 0.25  # Deygout correction

    # Sub-edges: main edge to RX
    sub_profile_rx = profile[idx:]
    sub_loss_rx = 0.0
    if len(sub_profile_rx) > 2:
        _, sub_nu = _deygout_main_edge(sub_profile_rx, 0, rx_height_m, f_mhz)
        if sub_nu > 0:
            sub_loss_rx = _knife_edge_loss(sub_nu) * 0.25  # Deygout correction

    total = main_loss + sub_loss_tx + sub_loss_rx

    # Cap at realistic maximum for V/UHF
    return min(total, 40.0)


def terrain_loss_on_profile(lat1: float, lon1: float,
                            lat2: float, lon2: float,
                            tx_agl_m: float, rx_agl_m: float,
                            f_mhz: float,
                            profile: Optional[list[dict]] = None) -> tuple[float, str]:
    """
    Convenience: compute terrain diffraction loss between two points.
    If profile is None, it will be extracted using srtm.
    Returns (loss_dB, source_tag).
    """
    if profile is None:
        from srtm import terrain_profile
        profile, src = terrain_profile(lat1, lon1, lat2, lon2)
    else:
        src = "DOC"

    loss = diffraction_loss(profile, tx_agl_m, rx_agl_m, f_mhz)
    return loss, src
