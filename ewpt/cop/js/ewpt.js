/**
 * ewpt.js — EWPT Interactive COP Map
 *
 * Dark COP map for Electronic Warfare planning. Place radios AND jammers,
 * run analysis, see link budgets + denial zones with full provenance.
 */

(function() {
  'use strict';

  // ── State ──
  let map, nodes = [], selectedNodeId = null, nextId = 1;
  let mapMarkers = {}, mapLinks = [], mapDenialZones = [];
  let analysisResults = null;
  let radioLibrary = [], jammerLibrary = [];

  // ── Init map ──
  function initMap() {
    map = L.map('map', {
      center: [33.9741, 72.9261],
      zoom: 12,
      zoomControl: true,
      attributionControl: false
    });

    // Dark tile layer (CartoDB Dark Matter — requires internet for tiles)
    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
      maxZoom: 19,
      subdomains: 'abcd'
    }).addTo(map);

    // Satellite layer (optional)
    const satellite = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 18
    });

    // Streets layer
    const streets = L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png', {
      maxZoom: 19, subdomains: 'abcd'
    });

    L.control.layers({
      'Dark': L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {maxZoom: 19, subdomains: 'abcd'}),
      'Satellite': satellite,
      'Streets': streets
    }, null, {position: 'topright'}).addTo(map);

    // Click to add node (only when in add mode)
    let addMode = null;
    map.on('click', function(e) {
      if (addMode) {
        addNode(addMode, e.latlng.lat, e.latlng.lng);
        addMode = null;
        map.getContainer().style.cursor = '';
        document.querySelectorAll('.btn-green, .btn-red').forEach(b => b.style.outline = '');
      }
    });

    // Search
    const searchControl = L.control({position: 'topleft'});
    searchControl.onAdd = function() {
      const div = L.DomUtil.create('div', 'leaflet-bar');
      div.innerHTML = '<input id="map-search" type="text" placeholder="lat, lon" style="padding:4px 8px;font-size:12px;border:1px solid #2d3748;border-radius:4px;background:#1e293b;color:#e2e8f0;width:180px">';
      div.style.background = '#111827';
      div.style.padding = '4px';
      L.DomEvent.disableClickPropagation(div);
      return div;
    };
    searchControl.addTo(map);

    document.addEventListener('keydown', function(e) {
      if (e.target.id === 'map-search' && e.key === 'Enter') {
        const val = e.target.value.trim();
        const parts = val.split(',').map(s => parseFloat(s.trim()));
        if (parts.length === 2 && !isNaN(parts[0]) && !isNaN(parts[1])) {
          map.setView([parts[0], parts[1]], 14);
        }
      }
    });

    // Expose add mode setter
    window._setAddMode = function(type) {
      addMode = type;
      map.getContainer().style.cursor = 'crosshair';
    };
  }

  // ── Node management ──
  function addNode(type, lat, lon) {
    const id = 'node-' + nextId++;
    const node = {
      id, type, lat, lon,
      label: type === 'radio' ? `Radio ${nodes.filter(n=>n.type==='radio').length+1}` : `Jammer ${nodes.filter(n=>n.type==='jammer').length+1}`,
      // Default params
      tx_power_dbm: type === 'radio' ? 40 : 43,
      antenna_gain_dbi: type === 'radio' ? 2 : 6,
      agl_m: type === 'radio' ? 2 : 3,
      sensitivity_dbm: type === 'radio' ? -116 : null,
      jammer_type: 'BARRAGE',
      jammer_bw_hz: 5000000,
      show_coverage: type === 'jammer',
      waveform: {
        frequency_mhz: 50,
        bandwidth_hz: 25000,
        aj_type: 'acnr_ff_voice'
      }
    };
    nodes.push(node);
    addMarker(node);
    renderNodeList();
    selectNode(id);
    return node;
  }

  function removeNode(id) {
    nodes = nodes.filter(n => n.id !== id);
    if (mapMarkers[id]) {
      map.removeLayer(mapMarkers[id]);
      delete mapMarkers[id];
    }
    if (selectedNodeId === id) {
      selectedNodeId = null;
      document.getElementById('node-editor').style.display = 'none';
    }
    renderNodeList();
    clearAnalysis();
  }

  function selectNode(id) {
    selectedNodeId = id;
    renderNodeList();
    renderNodeEditor();
  }

  function getNode(id) {
    return nodes.find(n => n.id === id);
  }

  // ── Map markers ──
  function addMarker(node) {
    const isRadio = node.type === 'radio';
    const icon = L.divIcon({
      className: '',
      html: `<div class="ewpt-marker ${isRadio ? 'marker-radio' : 'marker-jammer'}">${isRadio ? '📻' : '⚡'}</div>`,
      iconSize: isRadio ? [32, 32] : [36, 36],
      iconAnchor: isRadio ? [16, 16] : [18, 18]
    });

    const marker = L.marker([node.lat, node.lon], {
      icon, draggable: true
    }).addTo(map);

    marker.on('dragend', function(e) {
      const pos = e.target.getLatLng();
      node.lat = pos.lat;
      node.lon = pos.lng;
      if (selectedNodeId === node.id) renderNodeEditor();
      clearAnalysis();
    });

    marker.on('click', function() {
      selectNode(node.id);
    });

    marker.bindTooltip(node.label, {
      direction: 'top', offset: [0, -20],
      className: 'ewpt-tooltip'
    });

    mapMarkers[node.id] = marker;
  }

  // ── Render node list ──
  function renderNodeList() {
    const list = document.getElementById('node-list');
    list.innerHTML = '';
    nodes.forEach(node => {
      const isRadio = node.type === 'radio';
      const item = document.createElement('div');
      item.className = 'node-item' + (node.id === selectedNodeId ? ' selected' : '');
      item.innerHTML = `
        <div class="node-icon ${isRadio ? 'radio' : 'jammer'}">${isRadio ? '📻' : '⚡'}</div>
        <span class="node-label">${node.label}</span>
        <span class="node-type-badge ${isRadio ? 'badge-radio' : 'badge-jammer'}">${node.type}</span>
      `;
      item.addEventListener('click', () => selectNode(node.id));
      list.appendChild(item);
    });
  }

  // ── Render node editor ──
  function renderNodeEditor() {
    const node = getNode(selectedNodeId);
    if (!node) return;
    const editor = document.getElementById('node-editor');
    editor.style.display = 'block';
    document.getElementById('editor-title').textContent = `Edit: ${node.label}`;

    const isRadio = node.type === 'radio';
    const content = document.getElementById('editor-content');

    content.innerHTML = `
      <div class="form-group">
        <label>Label</label>
        <input id="ed-label" type="text" value="${node.label}">
      </div>
      <div class="form-row">
        <div class="form-group">
          <label>Lat</label>
          <input id="ed-lat" type="number" step="0.0001" value="${node.lat.toFixed(4)}">
        </div>
        <div class="form-group">
          <label>Lon</label>
          <input id="ed-lon" type="number" step="0.0001" value="${node.lon.toFixed(4)}">
        </div>
      </div>
      <div class="form-row">
        <div class="form-group">
          <label>TX Power (dBm)</label>
          <input id="ed-txpower" type="number" value="${node.tx_power_dbm}">
        </div>
        <div class="form-group">
          <label>Ant Gain (dBi)</label>
          <input id="ed-gain" type="number" value="${node.antenna_gain_dbi}">
        </div>
      </div>
      <div class="form-row">
        <div class="form-group">
          <label>AGL Height (m)</label>
          <input id="ed-agl" type="number" value="${node.agl_m}">
        </div>
        ${isRadio ? `
        <div class="form-group">
          <label>Sensitivity (dBm)</label>
          <input id="ed-sens" type="number" value="${node.sensitivity_dbm}">
        </div>` : ''}
      </div>
      <div class="form-row">
        <div class="form-group">
          <label>Freq (MHz)</label>
          <input id="ed-freq" type="number" value="${node.waveform.frequency_mhz}">
        </div>
        <div class="form-group">
          <label>BW (Hz)</label>
          <input id="ed-bw" type="number" value="${node.waveform.bandwidth_hz}">
        </div>
      </div>
      ${isRadio ? `
      <div class="form-group">
        <label>Waveform Type</label>
        <select id="ed-waveform">
          <option value="acnr_ff_voice" ${node.waveform.aj_type==='acnr_ff_voice'?'selected':''}>ACNR FF Voice</option>
          <option value="acnr_fh_voice" ${node.waveform.aj_type==='acnr_fh_voice'?'selected':''}>ACNR FH Voice</option>
          <option value="fixed_voice" ${node.waveform.aj_type==='fixed_voice'?'selected':''}>Fixed-Freq Voice</option>
          <option value="fh_voice_slow" ${node.waveform.aj_type==='fh_voice_slow'?'selected':''}>FH Voice (slow)</option>
          <option value="fh_voice_fast" ${node.waveform.aj_type==='fh_voice_fast'?'selected':''}>FH Voice (fast)</option>
          <option value="dsss" ${node.waveform.aj_type==='dsss'?'selected':''}>DSSS</option>
          <option value="nbnr_data" ${node.waveform.aj_type==='nbnr_data'?'selected':''}>NBNR Data</option>
          <option value="wbnr_data" ${node.waveform.aj_type==='wbnr_data'?'selected':''}>WBNR Data</option>
        </select>
      </div>` : `
      <div class="form-row">
        <div class="form-group">
          <label>Jammer Type</label>
          <select id="ed-jtype">
            <option value="BARRAGE" ${node.jammer_type==='BARRAGE'?'selected':''}>Barrage</option>
            <option value="SPOT" ${node.jammer_type==='SPOT'?'selected':''}>Spot</option>
            <option value="SWEEP" ${node.jammer_type==='SWEEP'?'selected':''}>Sweep</option>
          </select>
        </div>
        <div class="form-group">
          <label>Jammer BW (Hz)</label>
          <input id="ed-jbw" type="number" value="${node.jammer_bw_hz}">
        </div>
      </div>
      <div class="form-group">
        <label><input id="ed-showcov" type="checkbox" ${node.show_coverage?'checked':''}> Show denial coverage</label>
      </div>`}
    `;

    // Bind change handlers
    const bindInput = (id, prop, transform) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.addEventListener('change', () => {
        const val = transform ? transform(el.value) : el.value;
        if (prop.includes('.')) {
          const parts = prop.split('.');
          let obj = node;
          for (let i = 0; i < parts.length - 1; i++) obj = obj[parts[i]];
          obj[parts[parts.length-1]] = val;
        } else {
          node[prop] = val;
        }
        if (prop === 'label' && mapMarkers[node.id]) {
          mapMarkers[node.id].setTooltipContent(node.label);
        }
        clearAnalysis();
      });
    };

    bindInput('ed-label', 'label');
    bindInput('ed-lat', 'lat', v => parseFloat(v));
    bindInput('ed-lon', 'lon', v => parseFloat(v));
    bindInput('ed-txpower', 'tx_power_dbm', v => parseFloat(v));
    bindInput('ed-gain', 'antenna_gain_dbi', v => parseFloat(v));
    bindInput('ed-agl', 'agl_m', v => parseFloat(v));
    bindInput('ed-sens', 'sensitivity_dbm', v => parseFloat(v));
    bindInput('ed-freq', 'waveform.frequency_mhz', v => parseFloat(v));
    bindInput('ed-bw', 'waveform.bandwidth_hz', v => parseInt(v));
    bindInput('ed-waveform', 'waveform.aj_type');
    bindInput('ed-jtype', 'jammer_type');
    bindInput('ed-jbw', 'jammer_bw_hz', v => parseInt(v));
    bindInput('ed-showcov', 'show_coverage', v => v === 'checked');

    // Re-center on lat/lon change
    ['ed-lat', 'ed-lon'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.addEventListener('change', () => {
        if (mapMarkers[node.id]) {
          mapMarkers[node.id].setLatLng([node.lat, node.lon]);
        }
      });
    });
  }

  // ── Analysis ──
  function clearAnalysis() {
    mapLinks.forEach(l => map.removeLayer(l));
    mapLinks = [];
    mapDenialZones.forEach(z => map.removeLayer(z));
    mapDenialZones = [];
    document.getElementById('results-panel').style.display = 'none';
    document.getElementById('budget-panel').style.display = 'none';
    analysisResults = null;
  }

  async function runAnalysis() {
    const statusEl = document.getElementById('run-status');
    statusEl.textContent = 'Running...';
    statusEl.className = 'status-msg';

    clearAnalysis();

    const envLoss = parseInt(document.getElementById('sel-environment').value);
    const wfKey = document.getElementById('sel-waveform').value;

    try {
      const resp = await fetch('/api/analyze_network', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          nodes: nodes.map(n => ({
            ...n,
            jammer_bw_hz: n.jammer_bw_hz || 5000000,
            waveform: {
              ...n.waveform,
              aj_type: n.type === 'radio' ? (n.waveform.aj_type || wfKey) : undefined
            }
          })),
          environment_loss_db: envLoss,
          waveform_key: wfKey,
        })
      });

      if (!resp.ok) {
        const err = await resp.json();
        throw new Error(err.error || 'Analysis failed');
      }

      analysisResults = await resp.json();
      renderAnalysis();
      statusEl.textContent = `Done: ${analysisResults.summary.total_jam_attempts} jam attempts, ${analysisResults.summary.links_denied} denied`;
      statusEl.className = 'status-msg success';

    } catch (e) {
      statusEl.textContent = 'Error: ' + e.message;
      statusEl.className = 'status-msg error';
    }
  }

  function renderAnalysis() {
    if (!analysisResults) return;

    // Draw radio links
    analysisResults.links.forEach(link => {
      const txNode = nodes.find(n => n.id === link.tx_id);
      const rxNode = nodes.find(n => n.id === link.rx_id);
      if (!txNode || !rxNode) return;

      const colour = link.verdict === 'CLOSES' ? '#22c55e' :
                     link.verdict === 'HORIZON-LIMITED' ? '#a855f7' :
                     link.verdict === 'TERRAIN-MASKED' ? '#ef4444' : '#f97316';

      const line = L.polyline([[txNode.lat, txNode.lon], [rxNode.lat, rxNode.lon]], {
        color: colour, weight: 2, opacity: 0.7, dashArray: link.verdict === 'CLOSES' ? null : '6 4'
      }).addTo(map);

      line.bindTooltip(`${txNode.label} → ${rxNode.label}: ${link.verdict} (${link.margin_db.toFixed(1)} dB)`);
      line.on('click', () => showLinkBudget(link));
      mapLinks.push(line);
    });

    // Draw jammer results
    analysisResults.jam_results.forEach(jr => {
      const jammerNode = nodes.find(n => n.id === jr.jammer_id);
      const rxNode = nodes.find(n => n.id === jr.rx_id);
      if (!jammerNode || !rxNode) return;

      const colour = jr.denial_verdict === 'DENIED' ? '#ef4444' : '#f9731688';

      const line = L.polyline([[jammerNode.lat, jammerNode.lon], [rxNode.lat, rxNode.lon]], {
        color: colour, weight: 1.5, opacity: 0.5, dashArray: '3 6'
      }).addTo(map);

      line.bindTooltip(`${jr.jammer_label} → ${jr.rx_label}: J/S=${jr.js_effective_db.toFixed(1)} dB [${jr.denial_verdict}]`);
      line.on('click', () => showJamBudget(jr));
      mapLinks.push(line);
    });

    // Draw denial coverage for jammers with show_coverage
    nodes.filter(n => n.type === 'jammer' && n.show_coverage).forEach(jammer => {
      runDenialCoverage(jammer);
    });

    // Show results panel
    renderResultsPanel();
  }

  async function runDenialCoverage(jammer) {
    const wfKey = document.getElementById('sel-waveform').value;
    const targetTx = nodes.find(n => n.type === 'radio');
    if (!targetTx) return;

    try {
      const resp = await fetch('/api/denial_coverage', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          jammer_lat: jammer.lat,
          jammer_lon: jammer.lon,
          jammer_tx_power_dbm: jammer.tx_power_dbm,
          jammer_gain_dbi: jammer.antenna_gain_dbi,
          jammer_agl_m: jammer.agl_m,
          jammer_type: jammer.jammer_type || 'BARRAGE',
          jammer_bw_hz: jammer.jammer_bw_hz || 5000000,
          target_tx_lat: targetTx.lat,
          target_tx_lon: targetTx.lon,
          target_tx_power_dbm: targetTx.tx_power_dbm,
          target_tx_gain_dbi: targetTx.antenna_gain_dbi,
          target_tx_agl_m: targetTx.agl_m,
          target_rx_gain_dbi: targetTx.antenna_gain_dbi,
          target_rx_agl_m: targetTx.agl_m,
          target_rx_sensitivity_dbm: targetTx.sensitivity_dbm,
          target_frequency_mhz: targetTx.waveform.frequency_mhz,
          signal_bw_hz: targetTx.waveform.bandwidth_hz,
          waveform_key: wfKey,
          num_radials: 36,
          max_radius_km: 30,
          step_m: 500
        })
      });

      if (!resp.ok) return;

      const result = await resp.json();

      if (result.boundary_polygon && result.boundary_polygon.length > 2) {
        const polygon = L.polygon(
          result.boundary_polygon.map(p => [p[0], p[1]]),
          {
            color: '#ef4444',
            fillColor: '#ef4444',
            fillOpacity: 0.15,
            weight: 2,
            dashArray: '8 4',
            opacity: 0.6
          }
        ).addTo(map);

        polygon.bindTooltip(`${jammer.label}: denial zone (${result.denial_area_km2.toFixed(1)} km²)`);
        mapDenialZones.push(polygon);
      }
    } catch (e) {
      console.error('Denial coverage error:', e);
    }
  }

  // ── Results panel ──
  function renderResultsPanel() {
    if (!analysisResults) return;
    const panel = document.getElementById('results-panel');
    panel.style.display = 'block';
    const content = document.getElementById('results-content');

    let html = '';

    // Radio links
    if (analysisResults.links.length) {
      html += '<div style="margin-bottom:12px"><div style="font-size:11px;color:#94a3b8;font-weight:600;margin-bottom:6px">RADIO LINKS</div>';
      analysisResults.links.forEach(link => {
        html += `<div class="result-link" data-type="link" data-idx="${analysisResults.links.indexOf(link)}">
          ${link.tx_label} → ${link.rx_label}
          <span class="verdict-badge verdict-${link.verdict}">${link.verdict}</span>
          <span style="float:right;color:#94a3b8">${link.margin_db.toFixed(1)} dB</span>
        </div>`;
      });
      html += '</div>';
    }

    // Jam results
    if (analysisResults.jam_results.length) {
      html += '<div><div style="font-size:11px;color:#94a3b8;font-weight:600;margin-bottom:6px">JAMMING RESULTS</div>';
      analysisResults.jam_results.forEach(jr => {
        html += `<div class="result-link" data-type="jam" data-idx="${analysisResults.jam_results.indexOf(jr)}">
          ${jr.jammer_label} → ${jr.rx_label}
          <span class="verdict-badge verdict-${jr.denial_verdict}">${jr.denial_verdict}</span>
          <span style="float:right;color:#94a3b8">J/S ${jr.js_effective_db.toFixed(1)} dB</span>
        </div>`;
      });
      html += '</div>';
    }

    // Summary
    html += `<div style="margin-top:12px;padding-top:8px;border-top:1px solid #2d3748;font-size:11px;color:#94a3b8">
      ${analysisResults.summary.total_radio_nodes} radios, ${analysisResults.summary.total_jammer_nodes} jammers |
      ${analysisResults.summary.links_denied} denied, ${analysisResults.summary.links_surviving} surviving
    </div>`;

    content.innerHTML = html;

    // Click handlers
    content.querySelectorAll('.result-link').forEach(el => {
      el.addEventListener('click', () => {
        const type = el.dataset.type;
        const idx = parseInt(el.dataset.idx);
        if (type === 'link') showLinkBudget(analysisResults.links[idx]);
        else showJamBudget(analysisResults.jam_results[idx]);
      });
    });
  }

  // ── Budget panel ──
  function showLinkBudget(link) {
    const panel = document.getElementById('budget-panel');
    panel.style.display = 'block';
    document.getElementById('budget-title').textContent = `${link.tx_label} → ${link.rx_label}`;

    let html = `<div class="verdict-banner verdict-${link.verdict}">${link.verdict}</div>`;
    html += `<div class="budget-row"><span class="budget-label">Distance</span><span class="budget-value">${(link.distance_m/1000).toFixed(2)} km</span></div>`;
    html += `<div class="budget-row"><span class="budget-label">RX Power</span><span class="budget-value">${link.received_dbm.toFixed(1)} dBm</span></div>`;
    html += `<div class="budget-row"><span class="budget-label">Margin</span><span class="budget-value">${link.margin_db.toFixed(1)} dB</span></div>`;

    document.getElementById('budget-content').innerHTML = html;
  }

  function showJamBudget(jr) {
    const panel = document.getElementById('budget-panel');
    panel.style.display = 'block';
    document.getElementById('budget-title').textContent = `J/S: ${jr.jammer_label} → ${jr.rx_label}`;

    let html = `<div class="verdict-banner verdict-${jr.denial_verdict}">${jr.denial_verdict}</div>`;

    if (jr.breakdown) {
      jr.breakdown.forEach(section => {
        html += `<div class="budget-section-title">${section.section}</div>`;
        section.items.forEach(item => {
          const src = item.source || {};
          const tag = src.source || '?';
          html += `<div class="budget-row">
            <span class="budget-label">${item.label}</span>
            <span class="budget-value source-${tag}">${item.value.toFixed(2)} ${item.unit} <small>[${tag}]</small></span>
          </div>`;
          if (src.note) {
            html += `<div class="budget-note">${src.note}</div>`;
          }
        });
      });
    } else {
      html += `<div class="budget-row"><span class="budget-label">J/S (effective)</span><span class="budget-value">${jr.js_effective_db.toFixed(1)} dB</span></div>`;
      html += `<div class="budget-row"><span class="budget-label">Denial Margin</span><span class="budget-value">${jr.denial_margin_db.toFixed(1)} dB</span></div>`;
    }

    document.getElementById('budget-content').innerHTML = html;
  }

  // ── Library ──
  async function loadLibrary() {
    try {
      const [rResp, jResp] = await Promise.all([
        fetch('/api/radios'), fetch('/api/jammers')
      ]);
      radioLibrary = await rResp.json();
      jammerLibrary = await jResp.json();
    } catch(e) {
      console.error('Library load error:', e);
    }
  }

  function showLibraryModal() {
    const modal = document.getElementById('library-modal');
    modal.style.display = 'flex';

    const radiosDiv = document.getElementById('library-radios');
    const jammersDiv = document.getElementById('library-jammers');

    radiosDiv.innerHTML = radioLibrary.map(r => `
      <div class="lib-item">
        <span>${r.name} <small style="color:#94a3b8">(${r.manufacturer})</small></span>
        <span><button class="btn btn-sm btn-green" onclick="window._useRadio('${r._file}')">Use</button></span>
      </div>
    `).join('') || '<div style="color:#94a3b8;font-size:12px;padding:8px">No radios in library</div>';

    jammersDiv.innerHTML = jammerLibrary.map(j => `
      <div class="lib-item">
        <span>${j.name} <small style="color:#94a3b8">(${j.manufacturer}, ${j.jammer_type})</small></span>
        <span><button class="btn btn-sm btn-red" onclick="window._useJammer('${j._file}')">Use</button></span>
      </div>
    `).join('') || '<div style="color:#94a3b8;font-size:12px;padding:8px">No jammers in library</div>';
  }

  window._useRadio = function(file) {
    const spec = radioLibrary.find(r => r._file === file);
    if (!spec) return;
    const node = addNode('radio', map.getCenter().lat, map.getCenter().lng);
    node.label = spec.name;
    node.tx_power_dbm = spec.tx_power_dbm?.value || 40;
    node.antenna_gain_dbi = spec.antenna_gain_dbi?.value || 2;
    node.sensitivity_dbm = spec.sensitivity_dbm?.value || -116;
    if (spec.waveforms?.length) {
      const wf = spec.waveforms[0];
      node.waveform.bandwidth_hz = wf.bandwidth_hz?.value || 25000;
      node.waveform.aj_type = wf.aj_type || 'acnr_ff_voice';
    }
    document.getElementById('library-modal').style.display = 'none';
    renderNodeList();
    selectNode(node.id);
  };

  window._useJammer = function(file) {
    const spec = jammerLibrary.find(j => j._file === file);
    if (!spec) return;
    const node = addNode('jammer', map.getCenter().lat, map.getCenter().lng);
    node.label = spec.name;
    node.tx_power_dbm = spec.tx_power_dbm?.value || 43;
    node.antenna_gain_dbi = spec.antenna?.gain_dbi?.value || 6;
    node.agl_m = spec.default_agl_m?.value || 3;
    node.jammer_type = spec.jammer_type || 'BARRAGE';
    if (spec.modes?.length) {
      node.jammer_bw_hz = spec.modes[0].bandwidth_hz?.value || 5000000;
    }
    document.getElementById('library-modal').style.display = 'none';
    renderNodeList();
    selectNode(node.id);
  };

  // ── Tab switching ──
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', function() {
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
      this.classList.add('active');
      document.getElementById('library-' + this.dataset.tab).classList.add('active');
    });
  });

  // ── Button bindings ──
  document.getElementById('btn-add-radio').addEventListener('click', () => {
    window._setAddMode('radio');
  });

  document.getElementById('btn-add-jammer').addEventListener('click', () => {
    window._setAddMode('jammer');
  });

  document.getElementById('btn-delete-node').addEventListener('click', () => {
    if (selectedNodeId) removeNode(selectedNodeId);
  });

  document.getElementById('btn-run-network').addEventListener('click', runAnalysis);

  document.getElementById('btn-close-budget').addEventListener('click', () => {
    document.getElementById('budget-panel').style.display = 'none';
  });

  document.getElementById('btn-manage-library').addEventListener('click', () => {
    loadLibrary().then(showLibraryModal);
  });

  document.getElementById('btn-close-library').addEventListener('click', () => {
    document.getElementById('library-modal').style.display = 'none';
  });

  // ── Boot ──
  initMap();
  loadLibrary();

})();
