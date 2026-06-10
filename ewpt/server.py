"""
server.py — EWPT API server.

Local-only stdlib HTTP server for the EW COP. Provides:
  - Static file serving for the COP web UI
  - REST API for library management (radios + jammers)
  - Analysis API: link budgets, J/S budgets, denial coverage

Same philosophy as CNPT: localhost only, no auth, no CDN dependencies.
"""

from __future__ import annotations
import json, os, sys, math, traceback
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from typing import Optional

# Ensure we can import local modules
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from linkbudget import P, Source, free_space_path_loss, radio_horizon_km, run_link_budget
from jambudget import (
    run_jam_budget, JamBudgetResult, DenialVerdict, JammerType,
    WAVEFORM_AJ, sidelobe_gain_dbi, bandwidth_correction_db,
)
from jamcoverage import run_denial_sweep
from library import (
    list_radios, get_radio, save_radio, delete_radio,
    list_jammers, get_jammer, save_jammer, delete_jammer,
)
from srtm import terrain_profile, elevation_grid, clear_cache
from p526 import diffraction_loss


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
COP_DIR = os.path.join(BASE_DIR, "cop")
PORT = 8732  # One above CNPT's 8731


class EWPThandler(BaseHTTPRequestHandler):
    """HTTP handler for the EWPT server."""

    def log_message(self, format, *args):
        """Quieter logging."""
        pass

    def _send_json(self, data, status=200):
        body = json.dumps(data, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, message, status=400):
        self._send_json({"error": message}, status)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        if length:
            return json.loads(self.rfile.read(length))
        return {}

    # ── Routing ──────────────────────────────────────────────────────

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        params = parse_qs(parsed.query)

        # API routes
        if path == "/api/radios":
            return self._send_json(list_radios())
        if path.startswith("/api/radios/"):
            fname = path.split("/api/radios/")[1]
            radio = get_radio(fname)
            if radio:
                return self._send_json(radio)
            return self._send_error_json("Radio not found", 404)

        if path == "/api/jammers":
            return self._send_json(list_jammers())
        if path.startswith("/api/jammers/"):
            fname = path.split("/api/jammers/")[1]
            jammer = get_jammer(fname)
            if jammer:
                return self._send_json(jammer)
            return self._send_error_json("Jammer not found", 404)

        if path == "/api/terrain":
            lat = float(params.get("lat", [33.9741])[0])
            lon = float(params.get("lon", [72.9261])[0])
            radius = float(params.get("radius_km", [20])[0])
            grid, min_e, max_e, source = elevation_grid(lat, lon, radius)
            return self._send_json({
                "grid": grid, "min_elevation": min_e,
                "max_elevation": max_e, "source": source,
                "center_lat": lat, "center_lon": lon,
                "radius_km": radius,
            })

        if path == "/api/waveforms":
            wf_data = {}
            for k, v in WAVEFORM_AJ.items():
                wf_data[k] = {
                    "name": v.name,
                    "js_threshold_db": v.js_threshold_db,
                    "processing_gain_db": v.processing_gain_db,
                    "bandwidth_hz": v.bandwidth_hz,
                    "is_fh": v.is_fh,
                    "is_dsss": v.is_dsss,
                    "source": v.source.value,
                }
            return self._send_json(wf_data)

        # Static file serving (COP UI)
        if path == "" or path == "/":
            path = "/index.html"
        file_path = os.path.join(COP_DIR, path.lstrip("/"))
        if os.path.isfile(file_path):
            self._serve_static(file_path)
        else:
            self._send_error_json("Not found", 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        try:
            body = self._read_body()

            if path == "/api/radios":
                fname = save_radio(body)
                return self._send_json({"status": "ok", "filename": fname})

            if path == "/api/jammers":
                fname = save_jammer(body)
                return self._send_json({"status": "ok", "filename": fname})

            if path == "/api/analyze_link":
                return self._handle_analyze_link(body)

            if path == "/api/analyze_jam":
                return self._handle_analyze_jam(body)

            if path == "/api/analyze_network":
                return self._handle_analyze_network(body)

            if path == "/api/denial_coverage":
                return self._handle_denial_coverage(body)

            self._send_error_json("Unknown endpoint", 404)

        except Exception as e:
            traceback.print_exc()
            self._send_error_json(str(e), 500)

    def do_PUT(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        try:
            body = self._read_body()

            if path.startswith("/api/radios/"):
                fname = path.split("/api/radios/")[1]
                save_radio(body, fname)
                return self._send_json({"status": "ok"})

            if path.startswith("/api/jammers/"):
                fname = path.split("/api/jammers/")[1]
                save_jammer(body, fname)
                return self._send_json({"status": "ok"})

            self._send_error_json("Unknown endpoint", 404)
        except Exception as e:
            self._send_error_json(str(e), 500)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path.startswith("/api/radios/"):
            fname = path.split("/api/radios/")[1]
            if delete_radio(fname):
                return self._send_json({"status": "ok"})
            return self._send_error_json("Not found", 404)

        if path.startswith("/api/jammers/"):
            fname = path.split("/api/jammers/")[1]
            if delete_jammer(fname):
                return self._send_json({"status": "ok"})
            return self._send_error_json("Not found", 404)

        self._send_error_json("Unknown endpoint", 404)

    # ── Analysis handlers ────────────────────────────────────────────

    def _handle_analyze_link(self, body: dict):
        """Analyze a single radio link."""
        result = run_link_budget(
            tx_power_dbm=P(body["tx_power_dbm"]["value"], Source[body["tx_power_dbm"].get("source", "USER")]),
            tx_gain_dbi=P(body["tx_gain_dbi"]["value"], Source[body["tx_gain_dbi"].get("source", "ASSM")]),
            rx_gain_dbi=P(body["rx_gain_dbi"]["value"], Source[body["rx_gain_dbi"].get("source", "ASSM")]),
            rx_sensitivity_dbm=P(body["rx_sensitivity_dbm"]["value"], Source[body["rx_sensitivity_dbm"].get("source", "DOC")]),
            frequency_mhz=P(body["frequency_mhz"]["value"], Source[body["frequency_mhz"].get("source", "USER")]),
            distance_m=P(body["distance_m"]["value"], Source.CALC),
            tx_agl_m=P(body.get("tx_agl_m", {}).get("value", 2.0), Source.ASSM),
            rx_agl_m=P(body.get("rx_agl_m", {}).get("value", 2.0), Source.ASSM),
            required_margin_db=P(body.get("required_margin_db", 10.0), Source.ASSM),
        )
        self._send_json(result.to_dict())

    def _handle_analyze_jam(self, body: dict):
        """Analyze a single J/S budget (jammer vs target link)."""
        # Get terrain losses if positions provided
        sig_terrain = 0.0
        jam_terrain = 0.0
        use_terrain = body.get("use_terrain", True)

        if use_terrain and "tx_lat" in body:
            try:
                sig_prof, _ = terrain_profile(
                    body["tx_lat"], body["tx_lon"],
                    body["rx_lat"], body["rx_lon"], n=100)
                sig_terrain = diffraction_loss(
                    sig_prof, body.get("tx_agl_m", {}).get("value", 2.0),
                    body.get("rx_agl_m", {}).get("value", 2.0),
                    body["frequency_mhz"]["value"])

                jam_prof, _ = terrain_profile(
                    body["jammer_lat"], body["jammer_lon"],
                    body["rx_lat"], body["rx_lon"], n=100)
                jam_terrain = diffraction_loss(
                    jam_prof, body.get("jammer_agl_m", {}).get("value", 3.0),
                    body.get("rx_agl_m", {}).get("value", 2.0),
                    body["frequency_mhz"]["value"])
            except Exception:
                pass

        # Get waveform AJ
        wf_key = body.get("waveform_key", "acnr_ff_voice")
        waveform_aj = WAVEFORM_AJ.get(wf_key, WAVEFORM_AJ["fixed_voice"])

        result = run_jam_budget(
            tx_power_dbm=P(body["tx_power_dbm"]["value"], Source[body["tx_power_dbm"].get("source", "DOC")]),
            tx_gain_dbi=P(body["tx_gain_dbi"]["value"], Source[body["tx_gain_dbi"].get("source", "ASSM")]),
            rx_gain_dbi=P(body["rx_gain_dbi"]["value"], Source[body["rx_gain_dbi"].get("source", "ASSM")]),
            rx_sensitivity_dbm=P(body["rx_sensitivity_dbm"]["value"], Source[body["rx_sensitivity_dbm"].get("source", "DOC")]),
            signal_frequency_mhz=P(body["frequency_mhz"]["value"], Source[body["frequency_mhz"].get("source", "USER")]),
            signal_distance_m=P(body["signal_distance_m"], Source.CALC),
            tx_agl_m=P(body.get("tx_agl_m", {}).get("value", 2.0), Source.ASSM),
            rx_agl_m=P(body.get("rx_agl_m", {}).get("value", 2.0), Source.ASSM),
            signal_terrain_loss_db=sig_terrain,
            jammer_tx_power_dbm=P(body["jammer_tx_power_dbm"]["value"], Source[body["jammer_tx_power_dbm"].get("source", "DOC")]),
            jammer_gain_dbi=P(body["jammer_gain_dbi"]["value"], Source[body["jammer_gain_dbi"].get("source", "DOC")]),
            jammer_frequency_mhz=P(body.get("jammer_frequency_mhz", body["frequency_mhz"])["value"], Source.USER),
            jammer_distance_m=P(body["jammer_distance_m"], Source.CALC),
            jammer_agl_m=P(body.get("jammer_agl_m", {}).get("value", 3.0), Source.ASSM),
            jammer_terrain_loss_db=jam_terrain,
            jammer_type=JammerType(body.get("jammer_type", "BARRAGE")),
            jammer_bw_hz=body.get("jammer_bw_hz", 5000000),
            signal_bw_hz=body.get("signal_bw_hz", 25000),
            sidelobe_model="itu_s465",
            waveform_aj=waveform_aj,
            tx_lat=body.get("tx_lat", 0),
            tx_lon=body.get("tx_lon", 0),
            rx_lat=body.get("rx_lat", 0),
            rx_lon=body.get("rx_lon", 0),
            jammer_lat=body.get("jammer_lat", 0),
            jammer_lon=body.get("jammer_lon", 0),
        )
        self._send_json(result.to_dict())

    def _handle_analyze_network(self, body: dict):
        """Analyze a full network: all radio links + all jammer-vs-link pairs."""
        nodes = body.get("nodes", [])
        results = {"links": [], "jam_results": [], "summary": {}}

        # Classify nodes
        radio_nodes = [n for n in nodes if n.get("type") == "radio"]
        jammer_nodes = [n for n in nodes if n.get("type") == "jammer"]

        # Compute all pairwise radio links
        for i, tx in enumerate(radio_nodes):
            for j, rx in enumerate(radio_nodes):
                if i >= j:
                    continue  # avoid duplicates
                d = _haversine(tx["lat"], tx["lon"], rx["lat"], rx["lon"])

                wf = tx.get("waveform", {})
                result = run_link_budget(
                    tx_power_dbm=P(tx.get("tx_power_dbm", 40), Source.DOC),
                    tx_gain_dbi=P(tx.get("antenna_gain_dbi", 2), Source.ASSM),
                    rx_gain_dbi=P(rx.get("antenna_gain_dbi", 2), Source.ASSM),
                    rx_sensitivity_dbm=P(rx.get("sensitivity_dbm", -116), Source.DOC),
                    frequency_mhz=P(wf.get("frequency_mhz", 50), Source.USER),
                    distance_m=P(d, Source.CALC),
                    tx_agl_m=P(tx.get("agl_m", 2), Source.ASSM),
                    rx_agl_m=P(rx.get("agl_m", 2), Source.ASSM),
                    required_margin_db=P(10, Source.ASSM),
                )
                results["links"].append({
                    "tx_id": tx.get("id"), "rx_id": rx.get("id"),
                    "tx_label": tx.get("label", f"Radio {i}"),
                    "rx_label": rx.get("label", f"Radio {j}"),
                    "distance_m": d,
                    "verdict": result.verdict.value,
                    "margin_db": result.margin_db.value,
                    "received_dbm": result.received_power_dbm.value,
                })

        # Compute all jammer-vs-link pairs
        for jammer in jammer_nodes:
            for i, tx in enumerate(radio_nodes):
                for j, rx in enumerate(radio_nodes):
                    if i >= j:
                        continue

                    sig_d = _haversine(tx["lat"], tx["lon"], rx["lat"], rx["lon"])
                    jam_d = _haversine(jammer["lat"], jammer["lon"], rx["lat"], rx["lon"])

                    wf = tx.get("waveform", {})
                    wf_key = wf.get("aj_type", "acnr_ff_voice")
                    waveform_aj = WAVEFORM_AJ.get(wf_key, WAVEFORM_AJ["fixed_voice"])

                    jam_result = run_jam_budget(
                        tx_power_dbm=P(tx.get("tx_power_dbm", 40), Source.DOC),
                        tx_gain_dbi=P(tx.get("antenna_gain_dbi", 2), Source.ASSM),
                        rx_gain_dbi=P(rx.get("antenna_gain_dbi", 2), Source.ASSM),
                        rx_sensitivity_dbm=P(rx.get("sensitivity_dbm", -116), Source.DOC),
                        signal_frequency_mhz=P(wf.get("frequency_mhz", 50), Source.USER),
                        signal_distance_m=P(sig_d, Source.CALC),
                        tx_agl_m=P(tx.get("agl_m", 2), Source.ASSM),
                        rx_agl_m=P(rx.get("agl_m", 2), Source.ASSM),
                        jammer_tx_power_dbm=P(jammer.get("tx_power_dbm", 43), Source.DOC),
                        jammer_gain_dbi=P(jammer.get("antenna_gain_dbi", 6), Source.DOC),
                        jammer_distance_m=P(jam_d, Source.CALC),
                        jammer_agl_m=P(jammer.get("agl_m", 3), Source.ASSM),
                        jammer_type=JammerType(jammer.get("jammer_type", "BARRAGE")),
                        jammer_bw_hz=jammer.get("jammer_bw_hz", 5000000),
                        signal_bw_hz=wf.get("bandwidth_hz", 25000),
                        waveform_aj=waveform_aj,
                        tx_lat=tx["lat"], tx_lon=tx["lon"],
                        rx_lat=rx["lat"], rx_lon=rx["lon"],
                        jammer_lat=jammer["lat"], jammer_lon=jammer["lon"],
                    )
                    results["jam_results"].append({
                        "jammer_id": jammer.get("id"),
                        "jammer_label": jammer.get("label", "Jammer"),
                        "tx_id": tx.get("id"),
                        "rx_id": rx.get("id"),
                        "tx_label": tx.get("label", f"Radio {i}"),
                        "rx_label": rx.get("label", f"Radio {j}"),
                        "js_effective_db": jam_result.js_effective_db.value,
                        "denial_margin_db": jam_result.denial_margin_db.value,
                        "denial_verdict": jam_result.denial_verdict.value,
                        "breakdown": jam_result.breakdown,
                    })

        # Summary
        denied_count = sum(1 for r in results["jam_results"]
                          if r["denial_verdict"] == "DENIED")
        results["summary"] = {
            "total_radio_nodes": len(radio_nodes),
            "total_jammer_nodes": len(jammer_nodes),
            "total_links": len(results["links"]),
            "total_jam_attempts": len(results["jam_results"]),
            "links_denied": denied_count,
            "links_surviving": len(results["jam_results"]) - denied_count,
        }

        self._send_json(results)

    def _handle_denial_coverage(self, body: dict):
        """Compute denial coverage polygon for a jammer."""
        # Get waveform AJ
        wf_key = body.get("waveform_key", "acnr_ff_voice")
        waveform_aj = WAVEFORM_AJ.get(wf_key, WAVEFORM_AJ["fixed_voice"])

        result = run_denial_sweep(
            jammer_lat=body["jammer_lat"],
            jammer_lon=body["jammer_lon"],
            jammer_tx_power_dbm=P(body.get("jammer_tx_power_dbm", 43), Source.DOC),
            jammer_gain_dbi=P(body.get("jammer_gain_dbi", 6), Source.DOC),
            jammer_agl_m=P(body.get("jammer_agl_m", 3), Source.ASSM),
            jammer_type=JammerType(body.get("jammer_type", "BARRAGE")),
            jammer_bw_hz=body.get("jammer_bw_hz", 5000000),
            target_tx_lat=body.get("target_tx_lat", 0),
            target_tx_lon=body.get("target_tx_lon", 0),
            target_tx_power_dbm=P(body.get("target_tx_power_dbm", 40), Source.DOC),
            target_tx_gain_dbi=P(body.get("target_tx_gain_dbi", 2), Source.ASSM),
            target_tx_agl_m=P(body.get("target_tx_agl_m", 2), Source.ASSM),
            target_rx_gain_dbi=P(body.get("target_rx_gain_dbi", 2), Source.ASSM),
            target_rx_agl_m=P(body.get("target_rx_agl_m", 2), Source.ASSM),
            target_rx_sensitivity_dbm=P(body.get("target_rx_sensitivity_dbm", -116), Source.DOC),
            target_frequency_mhz=P(body.get("target_frequency_mhz", 50), Source.USER),
            signal_bw_hz=body.get("signal_bw_hz", 25000),
            waveform_aj=waveform_aj,
            num_radials=body.get("num_radials", 36),
            max_radius_km=body.get("max_radius_km", 50),
            step_m=body.get("step_m", 500),
            use_terrain=body.get("use_terrain", True),
        )
        self._send_json(result.to_dict())

    # ── Static file serving ──────────────────────────────────────────

    def _serve_static(self, file_path: str):
        ext = os.path.splitext(file_path)[1].lower()
        mime_types = {
            ".html": "text/html", ".css": "text/css", ".js": "application/javascript",
            ".json": "application/json", ".png": "image/png", ".svg": "image/svg+xml",
            ".ico": "image/x-icon",
        }
        mime = mime_types.get(ext, "application/octet-stream")

        with open(file_path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _haversine(lat1, lon1, lat2, lon2):
    """Haversine distance in metres."""
    R = 6_371_000
    lat1r, lat2r = math.radians(lat1), math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(lat1r) * math.cos(lat2r) * math.sin(dlon / 2) ** 2)
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def main():
    host = "127.0.0.1"
    # Parse port from --port=N or first positional arg
    port = PORT
    for arg in sys.argv[1:]:
        if arg.startswith("--port="):
            port = int(arg.split("=")[1])
        elif arg.isdigit():
            port = int(arg)

    print(f"EWPT — Electronic Warfare Planning Tool")
    print(f"Server starting on http://{host}:{port}")
    print(f"COP UI: http://{host}:{port}/")
    print(f"API:    http://{host}:{port}/api/radios | /api/jammers | /api/analyze_jam")
    print()

    server = HTTPServer((host, port), EWPThandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
