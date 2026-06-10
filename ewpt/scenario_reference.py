"""
scenario_reference.py — EWPT reference case (regression anchor).

Parallel to CNPT's scenario_nrtc_acnr.py. This is the worked example that
every change must preserve. Under-promising vs the datasheet is a feature.

Reference case A — Barrage jammer vs fixed-frequency voice link:
  Target link: NRTC V/UHF SDR, ACNR FF voice, 50 MHz, 10 W TX, 2 m whips
  Jammer: EW-100 barrage, 20 W, 6 dBi log-periodic, 5 MHz BW, 3 m mast

  Geometry: Jammer 5 km from victim RX, target TX 8 km from victim RX.
  All positions in a line: TX ---8km--- RX ---5km--- Jammer

Expected results (flat terrain, free-space, with sidelobe model):
  Signal FSPL @ 8 km, 50 MHz:  20*log10(8) + 20*log10(50) + 32.44 = 84.48 dB
  Signal at RX:  40 + 2 + 2 - 84.48 = -40.48 dBm
  Jammer FSPL @ 5 km, 50 MHz:  20*log10(5) + 20*log10(50) + 32.44 = 80.40 dB
  RX sidelobe gain at 90° (ITU-R S.465): G(90) = 32 - 25*log10(90) ≈ -16.86 dBi
  Jammer at RX (sidelobe):  43 + 6 + (-16.86) - 80.40 = -48.26 dBm
  J/S raw: -48.26 - (-40.48) = -7.78 dB
  BW correction: 10*log10(25000/5000000) = -23.01 dB
  J/S effective: -7.78 - 23.01 = -30.79 dB
  J/S threshold (fixed voice): 0 dB
  Denial margin: -30.79 dB → NOT DENIED (LINK-TOO-STRONG)

Key insights:
  1. The sidelobe model alone costs ~19 dB — the victim's antenna is pointed at
     its TX, not at the jammer. This is the biggest single factor in EW.
  2. A 20W barrage jammer at 5 km CANNOT deny a 10W voice link at 8 km because
     the sidelobe loss (-19 dB) AND barrage BW waste (-23 dB) eat all the margin.
  3. This is the honest answer — the datasheet range claim would be optimistic.

Reference case B — Spot jammer vs same link:
  Jammer: EW-200 spot, 100 W, 12 dBi Yagi, 25 kHz BW (on-frequency)
  RX sidelobe gain at 90°: -16.86 dBi
  Jammer at RX (sidelobe):  50 + 12 + (-16.86) - 80.40 = -35.26 dBm
  J/S raw: -35.26 - (-40.48) = +5.22 dB
  BW correction: 0 dB (spot jammer, on-frequency)
  J/S effective: +5.22 dB
  J/S threshold: 0 dB
  Denial margin: +5.22 dB → DENIED ✓

Spot jamming beats barrage because:
  1. No BW waste (0 dB vs -23 dB)
  2. Higher power (100W vs 20W)
  3. Higher gain antenna (12 dBi vs 6 dBi)
Even with the sidelobe penalty, the spot jammer denies the link.
But the margin is only +5 dB — much tighter than you'd expect from datasheets.
"""

from __future__ import annotations
import math
from linkbudget import P, Source, Verdict, free_space_path_loss, radio_horizon_km
from jambudget import (
    run_jam_budget, JamBudgetResult, DenialVerdict, JammerType,
    WAVEFORM_AJ, sidelobe_gain_dbi,
)


def run_reference_a() -> JamBudgetResult:
    """Reference case A: Barrage jammer vs fixed voice link (flat terrain)."""
    result = run_jam_budget(
        # Target signal link
        tx_power_dbm=P(40.0, Source.DOC, 1.0, "10 W NRTC SDR"),
        tx_gain_dbi=P(2.0, Source.ASSM, 2.0, "2m whip"),
        rx_gain_dbi=P(2.0, Source.ASSM, 2.0, "2m whip"),
        rx_sensitivity_dbm=P(-116.0, Source.DOC, 2.0, "ACNR FF voice sensitivity"),
        signal_frequency_mhz=P(50.0, Source.USER, 0.0, "50 MHz VHF"),
        signal_distance_m=P(8000.0, Source.USER, 0.0, "8 km TX-RX"),
        tx_agl_m=P(2.0, Source.ASSM, 0.5, "Manpack height"),
        rx_agl_m=P(2.0, Source.ASSM, 0.5, "Manpack height"),
        signal_terrain_loss_db=0.0,
        signal_margin_required_db=P(10.0, Source.ASSM, 5.0, "Standard fade margin"),
        # Jammer
        jammer_tx_power_dbm=P(43.0, Source.DOC, 1.0, "20 W barrage jammer"),
        jammer_gain_dbi=P(6.0, Source.DOC, 1.5, "Log-periodic antenna"),
        jammer_frequency_mhz=P(50.0, Source.USER, 0.0, "Tuned to target freq"),
        jammer_distance_m=P(5000.0, Source.USER, 0.0, "5 km Jammer-RX"),
        jammer_agl_m=P(3.0, Source.ASSM, 1.0, "Tripod mount"),
        jammer_terrain_loss_db=0.0,
        # EW-specific
        jammer_type=JammerType.BARRAGE,
        jammer_bw_hz=5_000_000,
        signal_bw_hz=25_000,
        sidelobe_angle_deg=90.0,
        sidelobe_model="itu_s465",
        waveform_aj=WAVEFORM_AJ["acnr_ff_voice"],
    )
    return result


def run_reference_b() -> JamBudgetResult:
    """Reference case B: Spot jammer vs fixed voice link (flat terrain)."""
    result = run_jam_budget(
        # Target signal link (same as A)
        tx_power_dbm=P(40.0, Source.DOC, 1.0, "10 W NRTC SDR"),
        tx_gain_dbi=P(2.0, Source.ASSM, 2.0, "2m whip"),
        rx_gain_dbi=P(2.0, Source.ASSM, 2.0, "2m whip"),
        rx_sensitivity_dbm=P(-116.0, Source.DOC, 2.0, "ACNR FF voice sensitivity"),
        signal_frequency_mhz=P(50.0, Source.USER, 0.0, "50 MHz VHF"),
        signal_distance_m=P(8000.0, Source.USER, 0.0, "8 km TX-RX"),
        tx_agl_m=P(2.0, Source.ASSM, 0.5, "Manpack height"),
        rx_agl_m=P(2.0, Source.ASSM, 0.5, "Manpack height"),
        signal_terrain_loss_db=0.0,
        signal_margin_required_db=P(10.0, Source.ASSM, 5.0, "Standard fade margin"),
        # Jammer — SPOT
        jammer_tx_power_dbm=P(50.0, Source.DOC, 1.0, "100 W spot jammer"),
        jammer_gain_dbi=P(12.0, Source.DOC, 1.5, "High-gain Yagi"),
        jammer_frequency_mhz=P(50.0, Source.USER, 0.0, "Tuned to target freq"),
        jammer_distance_m=P(5000.0, Source.USER, 0.0, "5 km Jammer-RX"),
        jammer_agl_m=P(5.0, Source.ASSM, 2.0, "Vehicle mast"),
        jammer_terrain_loss_db=0.0,
        # EW-specific
        jammer_type=JammerType.SPOT,
        jammer_bw_hz=25_000,
        signal_bw_hz=25_000,
        sidelobe_angle_deg=90.0,
        sidelobe_model="itu_s465",
        waveform_aj=WAVEFORM_AJ["acnr_ff_voice"],
    )
    return result


def run_reference_c() -> JamBudgetResult:
    """Reference case C: Barrage jammer vs FH voice link (flat terrain).

    The FH processing gain (+15 dB) makes the link much harder to deny.
    """
    result = run_jam_budget(
        tx_power_dbm=P(40.0, Source.DOC, 1.0, "10 W NRTC SDR"),
        tx_gain_dbi=P(2.0, Source.ASSM, 2.0, "2m whip"),
        rx_gain_dbi=P(2.0, Source.ASSM, 2.0, "2m whip"),
        rx_sensitivity_dbm=P(-114.0, Source.DOC, 2.0, "FH voice sensitivity"),
        signal_frequency_mhz=P(50.0, Source.USER, 0.0, "50 MHz VHF"),
        signal_distance_m=P(8000.0, Source.USER, 0.0, "8 km TX-RX"),
        tx_agl_m=P(2.0, Source.ASSM, 0.5, "Manpack height"),
        rx_agl_m=P(2.0, Source.ASSM, 0.5, "Manpack height"),
        signal_terrain_loss_db=0.0,
        signal_margin_required_db=P(10.0, Source.ASSM, 5.0, "Standard fade margin"),
        jammer_tx_power_dbm=P(43.0, Source.DOC, 1.0, "20 W barrage jammer"),
        jammer_gain_dbi=P(6.0, Source.DOC, 1.5, "Log-periodic antenna"),
        jammer_frequency_mhz=P(50.0, Source.USER, 0.0, "Tuned to target freq"),
        jammer_distance_m=P(5000.0, Source.USER, 0.0, "5 km Jammer-RX"),
        jammer_agl_m=P(3.0, Source.ASSM, 1.0, "Tripod mount"),
        jammer_terrain_loss_db=0.0,
        jammer_type=JammerType.BARRAGE,
        jammer_bw_hz=5_000_000,
        signal_bw_hz=25_000,
        sidelobe_angle_deg=90.0,
        sidelobe_model="itu_s465",
        waveform_aj=WAVEFORM_AJ["acnr_fh_voice"],
    )
    return result


def print_report(result: JamBudgetResult, label: str):
    """Print a provenance-coloured report of the J/S budget."""
    print(f"\n{'='*70}")
    print(f"  {label}")
    print(f"{'='*70}")

    for section in result.breakdown:
        print(f"\n  {section['section']}")
        print(f"  {'-'*50}")
        for item in section["items"]:
            src = item.get("source", {})
            tag = src.get("source", "?")
            note = src.get("note", "")
            val = item["value"]
            unit = item["unit"]
            colour = {"DOC": "🟢", "MEAS": "🟢", "LIVE": "🟢",
                      "DERV": "🟡", "CALC": "🟡", "ASSM": "🔴", "USER": "🔵"}.get(tag, "⚪")
            print(f"    {item['label']:25s} {val:>10.2f} {unit:4s}  {colour}[{tag}] {note}")

    print(f"\n  {'VERDICT':25s} {result.denial_verdict.value}")
    print(f"  {'Denial Margin':25s} {result.denial_margin_db.value:>10.2f} dB")
    v_colour = {
        DenialVerdict.DENIED: "🔴", DenialVerdict.JAMMER_POWER_LIMITED: "🟠",
        DenialVerdict.JAMMER_HORIZON_LIMITED: "🟣",
        DenialVerdict.JAMMER_TERRAIN_MASKED: "🟤",
        DenialVerdict.LINK_TOO_STRONG: "🔵",
    }.get(result.denial_verdict, "⚪")
    print(f"  {v_colour} {'':25s} {'(positive = denied, negative = safe)'}")


if __name__ == "__main__":
    print("EWPT — Electronic Warfare Planning Tool")
    print("Reference Cases (regression anchors)")
    print("="*70)

    # Case A: Barrage jammer
    a = run_reference_a()
    print_report(a, "Case A: Barrage Jammer vs Fixed Voice (8 km link, 5 km jammer)")

    # Assertions (regression anchor)
    # With sidelobe model, even J/S raw is negative (sidelobe costs ~19 dB)
    assert a.js_raw_db.value < 0, f"J/S raw should be negative (sidelobe), got {a.js_raw_db.value}"
    assert a.bw_correction_db.value < -20, f"BW correction should be < -20 dB, got {a.bw_correction_db.value}"
    assert a.js_effective_db.value < -25, f"J/S effective should be < -25 dB, got {a.js_effective_db.value}"
    assert a.denial_verdict in (DenialVerdict.LINK_TOO_STRONG, DenialVerdict.JAMMER_POWER_LIMITED), \
        f"Case A should NOT be denied, got {a.denial_verdict.value}"
    print("\n  ✅ Case A assertions passed")

    # Case B: Spot jammer
    b = run_reference_b()
    print_report(b, "Case B: Spot Jammer vs Fixed Voice (8 km link, 5 km jammer)")

    assert b.bw_correction_db.value == 0.0, f"Spot BW correction should be 0, got {b.bw_correction_db.value}"
    assert b.js_effective_db.value > 0, f"J/S effective should be positive (denied), got {b.js_effective_db.value}"
    assert b.js_effective_db.value < 10, f"Spot J/S should be modest (sidelobe penalty), got {b.js_effective_db.value}"
    assert b.denial_verdict == DenialVerdict.DENIED, \
        f"Case B should be DENIED, got {b.denial_verdict.value}"
    print("\n  ✅ Case B assertions passed")

    # Case C: Barrage vs FH
    c = run_reference_c()
    print_report(c, "Case C: Barrage Jammer vs FH Voice (8 km link, 5 km jammer)")

    assert c.js_effective_db.value < a.js_effective_db.value, \
        "FH processing gain should reduce J/S effective"
    assert c.denial_verdict in (DenialVerdict.JAMMER_POWER_LIMITED, DenialVerdict.LINK_TOO_STRONG), \
        f"Case C should NOT be denied (FH resists), got {c.denial_verdict.value}"
    print("\n  ✅ Case C assertions passed")

    print(f"\n{'='*70}")
    print("All reference cases pass. Honesty preserved.")
    print("Key insights:")
    print("  1. Sidelobe model costs ~19 dB — victim antenna is NOT pointed at jammer.")
    print("  2. Barrage jammers waste -23 dB on a 25 kHz voice channel.")
    print("  3. Spot jammers concentrate power → far more effective per watt.")
    print("  4. FH adds +15 dB processing gain → even harder to deny.")
    print("  5. Even a 100W spot jammer only achieves +5 dB margin — tight!")
