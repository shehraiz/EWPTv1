# EWPT — Electronic Warfare Planning Tool (v1)

Sovereign tactical EW planning. Predicts where a jammer *actually* denies
communications over real terrain, separates **why** jamming fails (power /
horizon / terrain / link strength), and exposes the **provenance** of every
number. Built on the same honest-terrain, provenance-tagged philosophy as CNPT.

> Datasheet jammer range claims are optimistic and opaque. EWPT moves the
> "this jammer won't work against that link in real terrain" discovery from
> the field to the planning table — honestly, with visible assumptions.
> Under-promising vs the datasheet is a feature, not a bug.

## What EWPT does differently from CNPT

| CNPT asks | EWPT asks |
|---|---|
| Can my radio reach that radio? | Can my jammer deny that radio link? |
| Signal vs noise floor | Jammer power vs signal power at victim RX |
| 3-way verdict (POWER/HORIZON/TERRAIN) | 5-way verdict (adds JAMMER-* + LINK-TOO-STRONG) |

## The five denial verdicts

| Verdict | Meaning | Colour |
|---|---|---|
| `DENIED` | J/S exceeds threshold — link is killed | 🔴 Red |
| `JAMMER-POWER-LIMITED` | Jammer too weak even with clear path | 🟠 Orange |
| `JAMMER-HORIZON-LIMITED` | Jammer beyond radio horizon from victim | 🟣 Purple |
| `JAMMER-TERRAIN-MASKED` | Terrain blocks jammer path | 🟤 Amber |
| `LINK-TOO-STRONG` | Target link too robust to deny | 🔵 Blue |

## Key EW physics modelled

1. **Sidelobe gain** (ITU-R S.465): The victim antenna is pointed at its TX, not
   the jammer. At 90° off-axis, gain drops to ~-17 dBi — a **19 dB penalty**
   most planning tools ignore.

2. **Bandwidth correction**: Barrage jammers spread power across a wide band.
   Only the fraction within the signal BW is effective:
   `BW_corr = 10·log10(B_signal / B_jammer)` = **-23 dB** for 5 MHz barrage
   vs 25 kHz voice. This alone can make a 20W jammer ineffective.

3. **Waveform processing gain**: FH and DSSS waveforms resist jamming.
   FH voice: +15 dB processing gain. DSSS: +20 dB. These subtract from J/S.

4. **J/S threshold**: Different waveforms need different J/S to deny.
   Fixed voice: 0 dB. FH voice: +3 dB. Some data: -3 dB.

5. **Terrain and horizon**: Same P.526 diffraction and 4/3-Earth horizon model
   as CNPT — applied to both signal path and jammer path independently.

## Reference cases (regression anchors)

### Case A: Barrage jammer vs fixed voice (8 km link, 5 km jammer)
- 20W barrage, 6 dBi antenna, 5 MHz BW
- **Result: NOT DENIED** (J/S_eff = -30.8 dB)
- Sidelobe penalty (-19 dB) + BW waste (-23 dB) = no chance

### Case B: Spot jammer vs fixed voice (same geometry)
- 100W spot, 12 dBi Yagi, 25 kHz BW (on-frequency)
- **Result: DENIED** (J/S_eff = +5.2 dB)
- No BW waste, but only +5 dB margin — tighter than datasheets suggest

### Case C: Barrage jammer vs FH voice
- Same as Case A but target uses frequency hopping
- **Result: NOT DENIED** (J/S_eff = -45.8 dB)
- FH adds another +15 dB of resistance

## Provenance tags (the spine — never bypassed)

`[DOC]`/`[MEAS]`/`[LIVE]` green · `[DERV]`/`[CALC]` amber · `[ASSM]` red · `[USER]` blue.
Every parameter is `value + source + uncertainty + note`. Computed values are
tagged `DERIVED`; guesses are tagged `ASSUMED` and say so.

## Run

```bash
# One command: checks deps, runs tests, starts server, opens browser
./run.sh                 # add --test to run the full suite first; --no-open to skip browser
```

Or run the pieces individually:

```bash
# Engine + reference scenarios (prints provenance report, asserts anchors)
python3 scenario_reference.py

# Tests (pure stdlib + numpy)
python3 test_ewpt.py

# Interactive COP (add radios + jammers, run analysis, see denial zones)
python3 server.py            # http://localhost:8732
```

### COP usage
1. Click **+ Radio** or **+ Jammer**, then click the map to place a node
2. Drag nodes to reposition, click to edit parameters
3. Set jammer type (Barrage/Spot/Sweep) and bandwidth
4. Set target waveform type
5. Click **Run Network Analysis** to compute all links + J/S budgets
6. Click any link or jam result to see the full provenanced budget breakdown
7. Check **Show denial coverage** on a jammer to see its denial zone polygon

### Library manager API (stdlib server, localhost only)

```
GET    /api/radios          list radios            POST /api/radios        create
GET    /api/radios/<file>   raw spec               PUT  /api/radios/<file> edit
DELETE /api/radios/<file>   remove                 POST /api/analyze       run analysis

GET    /api/jammers         list jammers           POST /api/jammers       create
GET    /api/jammers/<file>  raw spec               PUT  /api/jammers/<file> edit
DELETE /api/jammers/<file>  remove

POST   /api/analyze_link    analyze a radio link
POST   /api/analyze_jam     analyze J/S budget
POST   /api/analyze_network full network analysis
POST   /api/denial_coverage jammer denial zone sweep

GET    /api/terrain         elevation grid for map
GET    /api/waveforms       available waveform AJ parameters
```

## Real terrain

Fetch SRTM1 `.hgt` tiles into `data/srtm/` and the engine uses them
automatically (tagged `DOC`); otherwise synthetic flat terrain (tagged `ASSM`).

```bash
./scripts/fetch_srtm.sh --at 33.9741 72.9261   # tile + 8 neighbours
./scripts/fetch_srtm.sh N33E072                # specific tile by name
```

## Dependencies

Python 3.10+, `numpy`. No GPL, no export-controlled core deps.

## Architecture

```
ewpt/
├── linkbudget.py      # Provenance system (P, Source), physics helpers, 3-way verdict
├── srtm.py            # SRTM .hgt terrain-profile extractor
├── p526.py            # ITU-R P.526 knife-edge + Deygout diffraction
├── jambudget.py       # J/S budget engine, sidelobe model, 5-way denial verdict
├── jamcoverage.py     # Radial denial area sweep → boundary polygon
├── library.py         # Equipment library CRUD + validation
├── server.py          # Local API server + static COP serving
├── scenario_reference.py  # Regression anchor cases
├── test_ewpt.py       # Test suite
├── run.sh             # One-command launcher
├── data/
│   ├── radios/        # Radio specs (JSON with per-field provenance)
│   ├── jammers/       # Jammer specs (JSON with per-field provenance)
│   ├── srtm/          # SRTM .hgt tiles (fetch on demand)
│   └── measurements/  # Calibration data
├── cop/
│   ├── index.html     # Dark COP map UI
│   ├── css/ewpt.css   # Dark theme styles
│   ├── js/ewpt.js     # Interactive map with Leaflet
│   └── vendor/leaflet/ # Vendored Leaflet (BSD-2, no CDN)
└── scripts/
    └── fetch_srtm.sh  # SRTM tile fetcher
```

## Deferred (not in v1)

Multi-jammer power combining, sweep jammer dwell-time model, EW against
MANET relay paths, spectrum awareness (Tier 3), live SIGINT integration
(Tier 4), HF (P.533), air-ground (P.528), P.1546 time-percentage curves.
