---
Task ID: 1
Agent: Main Agent
Task: Build EWPT — Electronic Warfare Planning Tool

Work Log:
- Designed architecture based on CNPT patterns (5-way denial verdict, J/S ratio, sidelobe model, bandwidth correction, processing gain)
- Built linkbudget.py: provenance system (P, Source), physics helpers (FSPL, horizon), 3-way link verdict
- Built srtm.py: SRTM .hgt terrain profile extractor with bilinear interpolation and tile caching
- Built p526.py: ITU-R P.526 knife-edge + Deygout diffraction loss model
- Built jambudget.py: J/S budget engine with 5-way denial verdict, sidelobe model (ITU-R S.465), bandwidth correction, waveform processing gain, multiple jammer support
- Built jamcoverage.py: Radial denial area sweep with boundary polygon generation
- Built library.py: Equipment library with per-field provenance validation and CRUD
- Created data/radios/nrtc_vuhf_sdr.json with 4 waveforms (FF voice, FH voice, NBNR, WBNR)
- Created data/jammers/: ew100_barrage.json, ew200_spot.json, ew300_sweep.json
- Built scenario_reference.py: 3 reference cases (barrage vs fixed, spot vs fixed, barrage vs FH) with regression assertions
- Built server.py: Full API server with library management, link analysis, J/S analysis, network analysis, denial coverage
- Built cop/ web UI: Dark theme Leaflet map with radio+jammer node placement, drag, analysis, denial zone polygons, provenanced budget panel
- Built test_ewpt.py: 11 tests covering provenance, FSPL, horizon, link budget, diffraction, sidelobe, BW correction, J/S budgets, library validation
- Built run.sh and scripts/fetch_srtm.sh
- Downloaded Leaflet vendor files locally (no CDN dependency)
- All 11 tests pass, all 3 reference cases pass

Stage Summary:
- Complete EWPT v1 tool built at /home/z/my-project/ewpt/
- Key physics insight discovered: ITU-R S.465 sidelobe model costs ~19 dB — the single biggest factor in EW budget calculations
- Barrage jammers waste -23 dB on 25 kHz voice channels — often can't deny even close links
- Spot jammers are far more effective per watt but only achieve +5 dB margin against a 10W link
- FH adds +15 dB resistance — makes barrage jamming essentially impossible
