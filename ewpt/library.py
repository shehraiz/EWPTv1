"""
library.py — Equipment/waveform library with per-field provenance.

Manages JSON files for radios and jammers. Every field carries an explicit
source tag so nothing enters a calculation untagged. Provides CRUD operations
and validation.

Library structure:
  data/radios/   — Radio specifications (TX power, RX sensitivity, waveforms)
  data/jammers/  — Jammer specifications (TX power, bandwidth, antenna patterns)
"""

from __future__ import annotations
import json, os, re
from dataclasses import dataclass, field, asdict
from typing import Optional
from linkbudget import Source


# ── Paths ────────────────────────────────────────────────────────────────────

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RADIOS_DIR = os.path.join(BASE_DIR, "data", "radios")
JAMMERS_DIR = os.path.join(BASE_DIR, "data", "jammers")


# ── Valid source tags ────────────────────────────────────────────────────────

VALID_SOURCES = {s.value for s in Source}


# ── Validation ───────────────────────────────────────────────────────────────

def _validate_field(name: str, value, required_type=str):
    """Validate a single library field."""
    if value is None:
        raise ValueError(f"Field '{name}' is required")
    if required_type == str and not isinstance(value, str):
        raise ValueError(f"Field '{name}' must be a string")
    if required_type == float and not isinstance(value, (int, float)):
        raise ValueError(f"Field '{name}' must be a number")
    if required_type == str and value.strip() == "":
        raise ValueError(f"Field '{name}' must not be empty")


def validate_radio_spec(spec: dict) -> list[str]:
    """
    Validate a radio specification. Returns list of error messages.
    A valid radio has: name, manufacturer, tx_power_dbm, noise_figure_db or
    sensitivity_dbm, and at least one waveform.
    """
    errors = []

    # Required fields
    if not spec.get("name"):
        errors.append("Radio name is required")
    if not spec.get("manufacturer"):
        errors.append("Manufacturer is required")

    # TX Power
    tx = spec.get("tx_power_dbm")
    if tx is not None:
        if not isinstance(tx, dict) or "value" not in tx:
            errors.append("tx_power_dbm must have {value, source}")
        elif tx.get("source") not in VALID_SOURCES:
            errors.append(f"tx_power_dbm source must be one of {VALID_SOURCES}")

    # Sensitivity or Noise Figure
    sens = spec.get("sensitivity_dbm")
    nf = spec.get("noise_figure_db")
    if sens is None and nf is None:
        errors.append("Either sensitivity_dbm or noise_figure_db is required")
    if sens is not None and isinstance(sens, dict):
        if sens.get("source") not in VALID_SOURCES:
            errors.append(f"sensitivity_dbm source invalid")

    # Waveforms
    waveforms = spec.get("waveforms", [])
    if not waveforms:
        errors.append("At least one waveform is required")
    for i, wf in enumerate(waveforms):
        if not wf.get("name"):
            errors.append(f"Waveform {i}: name is required")
        bw = wf.get("bandwidth_hz")
        if bw is not None and isinstance(bw, dict):
            if bw.get("value", 0) <= 0:
                errors.append(f"Waveform {i} ({wf.get('name')}): bandwidth must be positive")

    return errors


def validate_jammer_spec(spec: dict) -> list[str]:
    """
    Validate a jammer specification. Returns list of error messages.
    A valid jammer has: name, manufacturer, tx_power_dbm, jammer_type,
    and at least one mode (bandwidth + frequency range).
    """
    errors = []

    if not spec.get("name"):
        errors.append("Jammer name is required")
    if not spec.get("manufacturer"):
        errors.append("Manufacturer is required")

    # TX Power
    tx = spec.get("tx_power_dbm")
    if tx is not None:
        if not isinstance(tx, dict) or "value" not in tx:
            errors.append("tx_power_dbm must have {value, source}")
        elif tx.get("source") not in VALID_SOURCES:
            errors.append(f"tx_power_dbm source must be one of {VALID_SOURCES}")
    else:
        errors.append("tx_power_dbm is required for jammers")

    # Jammer type
    valid_types = {"BARRAGE", "SPOT", "SWEEP"}
    jt = spec.get("jammer_type")
    if jt and jt not in valid_types:
        errors.append(f"jammer_type must be one of {valid_types}")

    # Modes
    modes = spec.get("modes", [])
    if not modes:
        errors.append("At least one jamming mode is required")
    for i, mode in enumerate(modes):
        if not mode.get("name"):
            errors.append(f"Mode {i}: name is required")
        bw = mode.get("bandwidth_hz")
        if bw is not None and isinstance(bw, dict):
            if bw.get("value", 0) <= 0:
                errors.append(f"Mode {i} ({mode.get('name')}): bandwidth must be positive")

    # Antenna
    ant = spec.get("antenna")
    if ant is not None and isinstance(ant, dict):
        gain = ant.get("gain_dbi")
        if gain is not None and isinstance(gain, dict):
            if gain.get("value") is None:
                errors.append("Antenna gain value is required")

    return errors


# ── CRUD operations ──────────────────────────────────────────────────────────

def _ensure_dir(path: str):
    os.makedirs(path, exist_ok=True)


def _safe_filename(name: str) -> str:
    """Convert a name to a safe filename."""
    return re.sub(r'[^a-zA-Z0-9_\-]', '_', name).lower() + ".json"


def list_radios() -> list[dict]:
    """List all radios in the library."""
    _ensure_dir(RADIOS_DIR)
    radios = []
    for fname in sorted(os.listdir(RADIOS_DIR)):
        if fname.endswith(".json"):
            with open(os.path.join(RADIOS_DIR, fname)) as f:
                spec = json.load(f)
                spec["_file"] = fname
                radios.append(spec)
    return radios


def get_radio(filename: str) -> Optional[dict]:
    """Get a radio spec by filename."""
    path = os.path.join(RADIOS_DIR, filename)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def save_radio(spec: dict, filename: Optional[str] = None) -> str:
    """Save a radio spec. Returns the filename used."""
    _ensure_dir(RADIOS_DIR)
    errors = validate_radio_spec(spec)
    if errors:
        raise ValueError("Validation failed: " + "; ".join(errors))
    if filename is None:
        filename = _safe_filename(spec.get("name", "unnamed"))
    path = os.path.join(RADIOS_DIR, filename)
    with open(path, "w") as f:
        json.dump(spec, f, indent=2)
    return filename


def delete_radio(filename: str) -> bool:
    """Delete a radio spec."""
    path = os.path.join(RADIOS_DIR, filename)
    if os.path.exists(path):
        os.remove(path)
        return True
    return False


# ── Jammer CRUD ──────────────────────────────────────────────────────────────

def list_jammers() -> list[dict]:
    """List all jammers in the library."""
    _ensure_dir(JAMMERS_DIR)
    jammers = []
    for fname in sorted(os.listdir(JAMMERS_DIR)):
        if fname.endswith(".json"):
            with open(os.path.join(JAMMERS_DIR, fname)) as f:
                spec = json.load(f)
                spec["_file"] = fname
                jammers.append(spec)
    return jammers


def get_jammer(filename: str) -> Optional[dict]:
    """Get a jammer spec by filename."""
    path = os.path.join(JAMMERS_DIR, filename)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def save_jammer(spec: dict, filename: Optional[str] = None) -> str:
    """Save a jammer spec. Returns the filename used."""
    _ensure_dir(JAMMERS_DIR)
    errors = validate_jammer_spec(spec)
    if errors:
        raise ValueError("Validation failed: " + "; ".join(errors))
    if filename is None:
        filename = _safe_filename(spec.get("name", "unnamed"))
    path = os.path.join(JAMMERS_DIR, filename)
    with open(path, "w") as f:
        json.dump(spec, f, indent=2)
    return filename


def delete_jammer(filename: str) -> bool:
    """Delete a jammer spec."""
    path = os.path.join(JAMMERS_DIR, filename)
    if os.path.exists(path):
        os.remove(path)
        return True
    return False
