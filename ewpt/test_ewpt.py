"""
test_ewpt.py — Test suite for EWPT.

Runs all core modules: provenance, link budget, J/S budget, coverage, library.
"""

import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from linkbudget import P, Source, Verdict, free_space_path_loss, radio_horizon_km, run_link_budget
from jambudget import (
    run_jam_budget, JamBudgetResult, DenialVerdict, JammerType,
    WAVEFORM_AJ, sidelobe_gain_dbi, bandwidth_correction_db,
)
from p526 import diffraction_loss, _knife_edge_loss, _fresnel_param
from library import validate_radio_spec, validate_jammer_spec, save_radio, save_jammer


def test_provenance():
    """Test provenance system."""
    print("  Testing provenance system...")
    p = P(40.0, Source.DOC, 1.0, "TX power")
    assert p.value == 40.0
    assert p.tag == "DOC"
    assert p.colour == "#2ecc71"
    d = p.to_dict()
    assert d["value"] == 40.0
    assert d["source"] == "DOC"

    p_assm = P(2.0, Source.ASSM)
    assert "ASSUMED" in p_assm.note
    print("    ✅ Provenance passed")


def test_fspl():
    """Test free-space path loss."""
    print("  Testing FSPL...")
    # Reference: FSPL at 1 km, 50 MHz
    # = 20*log10(1) + 20*log10(50) + 32.44 = 0 + 33.98 + 32.44 = 66.42 dB
    loss = free_space_path_loss(1000, 50)
    assert abs(loss - 66.42) < 0.1, f"FSPL at 1km/50MHz: expected ~66.42, got {loss}"

    # 10 km, 50 MHz: +20 dB
    loss10 = free_space_path_loss(10000, 50)
    assert abs(loss10 - loss - 20) < 0.1, f"FSPL should increase 20 dB per decade"
    print("    ✅ FSPL passed")


def test_horizon():
    """Test radio horizon."""
    print("  Testing radio horizon...")
    # 2m antenna: 4.12 * sqrt(2) ≈ 5.83 km
    h = radio_horizon_km(2.0)
    assert abs(h - 5.83) < 0.1, f"Horizon at 2m: expected ~5.83 km, got {h}"

    # Reference case: 2m + 2m ≈ 11.66 km total
    total = radio_horizon_km(2.0) + radio_horizon_km(2.0)
    assert abs(total - 11.66) < 0.2, f"Total horizon: expected ~11.66, got {total}"
    print("    ✅ Horizon passed")


def test_link_budget():
    """Test link budget with 3-way verdict."""
    print("  Testing link budget...")
    result = run_link_budget(
        tx_power_dbm=P(40.0, Source.DOC),
        tx_gain_dbi=P(2.0, Source.ASSM),
        rx_gain_dbi=P(2.0, Source.ASSM),
        rx_sensitivity_dbm=P(-116.0, Source.DOC),
        frequency_mhz=P(50.0, Source.USER),
        distance_m=P(8000.0, Source.CALC),
        tx_agl_m=P(2.0, Source.ASSM),
        rx_agl_m=P(2.0, Source.ASSM),
        required_margin_db=P(10.0, Source.ASSM),
    )
    # At 8 km with 2m masts: horizon ≈ 11.66 km, so within horizon
    assert result.verdict in (Verdict.CLOSES, Verdict.POWER_LIMITED)
    assert result.received_power_dbm.value < 0
    print(f"    ✅ Link budget: {result.verdict.value}, margin={result.margin_db.value:.1f} dB")


def test_knife_edge():
    """Test P.526 knife-edge diffraction."""
    print("  Testing knife-edge diffraction...")
    # Negative ν: no obstruction
    loss = _knife_edge_loss(-2.0)
    assert loss == 0.0

    # ν = 0: ~6 dB loss
    loss0 = _knife_edge_loss(0.0)
    assert 5.0 < loss0 < 7.0, f"ν=0 loss: expected ~6 dB, got {loss0}"

    # ν = 1: ~13 dB
    loss1 = _knife_edge_loss(1.0)
    assert 12.0 < loss1 < 15.0, f"ν=1 loss: expected ~13 dB, got {loss1}"
    print("    ✅ Knife-edge passed")


def test_sidelobe():
    """Test sidelobe gain model."""
    print("  Testing sidelobe model...")
    # At 0°: should be main beam gain
    g0 = sidelobe_gain_dbi(10.0, 0.0, "itu_s465")
    # Clamped to 1° minimum: G(1°) = 32 - 25*log10(1) = 32 - 0 = 32, capped at 10
    assert g0 == 10.0, f"Main beam: expected 10, got {g0}"

    # At 90°: G(90) = 32 - 25*log10(90) ≈ 32 - 48.9 = -16.9
    g90 = sidelobe_gain_dbi(10.0, 90.0, "itu_s465")
    assert -20 < g90 < -10, f"Sidelobe at 90°: expected ~-17, got {g90}"

    # Omnidirectional: same as main
    g_omni = sidelobe_gain_dbi(2.0, 90.0, "omni")
    assert g_omni == 2.0
    print("    ✅ Sidelobe model passed")


def test_bw_correction():
    """Test bandwidth correction."""
    print("  Testing bandwidth correction...")
    # Barrage: 25 kHz signal in 5 MHz jammer
    corr = bandwidth_correction_db(25000, 5000000, JammerType.BARRAGE)
    expected = 10 * math.log10(25000 / 5000000)
    assert abs(corr - expected) < 0.1, f"BW corr: expected {expected:.2f}, got {corr:.2f}"

    # Spot: no correction
    corr_spot = bandwidth_correction_db(25000, 25000, JammerType.SPOT)
    assert corr_spot == 0.0

    # Sweep: -6 dB
    corr_sweep = bandwidth_correction_db(25000, 5000000, JammerType.SWEEP)
    assert corr_sweep == -6.0
    print("    ✅ Bandwidth correction passed")


def test_jam_budget_denied():
    """Test J/S budget with spot jammer (should be denied)."""
    print("  Testing J/S budget (spot, should deny)...")
    result = run_jam_budget(
        tx_power_dbm=P(40.0, Source.DOC),
        tx_gain_dbi=P(2.0, Source.ASSM),
        rx_gain_dbi=P(2.0, Source.ASSM),
        rx_sensitivity_dbm=P(-116.0, Source.DOC),
        signal_frequency_mhz=P(50.0, Source.USER),
        signal_distance_m=P(8000.0, Source.CALC),
        tx_agl_m=P(2.0, Source.ASSM),
        rx_agl_m=P(2.0, Source.ASSM),
        jammer_tx_power_dbm=P(50.0, Source.DOC),
        jammer_gain_dbi=P(12.0, Source.DOC),
        jammer_distance_m=P(5000.0, Source.CALC),
        jammer_agl_m=P(5.0, Source.ASSM),
        jammer_type=JammerType.SPOT,
        jammer_bw_hz=25000,
        signal_bw_hz=25000,
        waveform_aj=WAVEFORM_AJ["acnr_ff_voice"],
    )
    assert result.denial_verdict == DenialVerdict.DENIED, f"Expected DENIED, got {result.denial_verdict}"
    assert result.js_effective_db.value > 0, "J/S effective should be positive"
    print(f"    ✅ Spot jammer: DENIED, J/S={result.js_effective_db.value:.1f} dB")


def test_jam_budget_not_denied():
    """Test J/S budget with barrage jammer (should NOT deny)."""
    print("  Testing J/S budget (barrage, should NOT deny)...")
    result = run_jam_budget(
        tx_power_dbm=P(40.0, Source.DOC),
        tx_gain_dbi=P(2.0, Source.ASSM),
        rx_gain_dbi=P(2.0, Source.ASSM),
        rx_sensitivity_dbm=P(-116.0, Source.DOC),
        signal_frequency_mhz=P(50.0, Source.USER),
        signal_distance_m=P(8000.0, Source.CALC),
        tx_agl_m=P(2.0, Source.ASSM),
        rx_agl_m=P(2.0, Source.ASSM),
        jammer_tx_power_dbm=P(43.0, Source.DOC),
        jammer_gain_dbi=P(6.0, Source.DOC),
        jammer_distance_m=P(5000.0, Source.CALC),
        jammer_agl_m=P(3.0, Source.ASSM),
        jammer_type=JammerType.BARRAGE,
        jammer_bw_hz=5_000_000,
        signal_bw_hz=25_000,
        waveform_aj=WAVEFORM_AJ["acnr_ff_voice"],
    )
    assert result.denial_verdict != DenialVerdict.DENIED, f"Barrage should NOT deny, got {result.denial_verdict}"
    assert result.js_effective_db.value < 0, "J/S effective should be negative for barrage"
    print(f"    ✅ Barrage jammer: {result.denial_verdict.value}, J/S={result.js_effective_db.value:.1f} dB")


def test_fh_resists():
    """Test that FH waveforms resist jamming better."""
    print("  Testing FH resistance...")
    result_fh = run_jam_budget(
        tx_power_dbm=P(40.0, Source.DOC),
        tx_gain_dbi=P(2.0, Source.ASSM),
        rx_gain_dbi=P(2.0, Source.ASSM),
        rx_sensitivity_dbm=P(-114.0, Source.DOC),
        signal_frequency_mhz=P(50.0, Source.USER),
        signal_distance_m=P(8000.0, Source.CALC),
        tx_agl_m=P(2.0, Source.ASSM),
        rx_agl_m=P(2.0, Source.ASSM),
        jammer_tx_power_dbm=P(43.0, Source.DOC),
        jammer_gain_dbi=P(6.0, Source.DOC),
        jammer_distance_m=P(5000.0, Source.CALC),
        jammer_agl_m=P(3.0, Source.ASSM),
        jammer_type=JammerType.BARRAGE,
        jammer_bw_hz=5_000_000,
        signal_bw_hz=25_000,
        waveform_aj=WAVEFORM_AJ["acnr_fh_voice"],
    )
    # FH should have even lower J/S than fixed-freq
    assert result_fh.processing_gain_db.value == 15.0, "FH processing gain should be 15 dB"
    print(f"    ✅ FH: J/S_eff={result_fh.js_effective_db.value:.1f} dB (15 dB processing gain)")


def test_library():
    """Test library validation and CRUD."""
    print("  Testing library...")
    # Invalid radio
    errors = validate_radio_spec({})
    assert len(errors) > 0, "Should have validation errors"

    # Valid radio
    errors = validate_radio_spec({
        "name": "Test Radio",
        "manufacturer": "Test",
        "tx_power_dbm": {"value": 40, "source": "DOC"},
        "sensitivity_dbm": {"value": -116, "source": "DOC"},
        "waveforms": [{"name": "Voice", "bandwidth_hz": {"value": 25000, "source": "DOC"}}]
    })
    assert len(errors) == 0, f"Valid radio should pass: {errors}"

    # Invalid jammer
    errors = validate_jammer_spec({})
    assert len(errors) > 0

    # Valid jammer
    errors = validate_jammer_spec({
        "name": "Test Jammer",
        "manufacturer": "Test",
        "tx_power_dbm": {"value": 43, "source": "DOC"},
        "jammer_type": "BARRAGE",
        "modes": [{"name": "VHF", "bandwidth_hz": {"value": 5000000, "source": "DOC"}}]
    })
    assert len(errors) == 0, f"Valid jammer should pass: {errors}"
    print("    ✅ Library validation passed")


# ── Run all tests ──

if __name__ == "__main__":
    print("EWPT — Electronic Warfare Planning Tool")
    print("Test Suite")
    print("="*50)

    tests = [
        test_provenance,
        test_fspl,
        test_horizon,
        test_link_budget,
        test_knife_edge,
        test_sidelobe,
        test_bw_correction,
        test_jam_budget_denied,
        test_jam_budget_not_denied,
        test_fh_resists,
        test_library,
    ]

    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            passed += 1
        except Exception as e:
            print(f"    ❌ FAILED: {e}")
            failed += 1

    print(f"\n{'='*50}")
    print(f"Results: {passed} passed, {failed} failed")
    if failed == 0:
        print("All tests pass. Honest EW predictions.")
    sys.exit(1 if failed else 0)
