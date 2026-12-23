/* LandRecord AI frontend — single UI layer, connected to the real API.
 *
 * Every number and record shown here comes from the backend
 * (window.API_BASE, see js/config.js). There is no mock data: when the API
 * is unreachable or empty, pages say so instead of inventing figures.
 */
(() => {
  const API = () => window.API_BASE || 'http://127.0.0.1:8000';

  async function api(path, options = {}) {
    const key = localStorage.getItem('landRecordApiKey') || window.DEFAULT_API_KEY;
    options.headers = { ...(options.headers || {}), ...(key ? { 'X-API-Key': key } : {}) };
    // Free-tier backend can take ~60s to wake; without a timeout the page
    // looks blank/hung. Fail with a clear message instead.
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 75000);
    let response;
    try {
      response = await fetch(API() + path, { ...options, signal: controller.signal });
    } catch (e) {
      if (e.name === 'AbortError') {
        throw new Error('The server did not respond within 75 seconds. It may be waking up — please refresh and try again.');
      }
      throw new Error(`Could not connect to the server (${API()}). Please check your connection and try again.`);
    } finally {
      clearTimeout(timer);
    }
    let body = null;
    try { body = await response.json(); } catch (e) { /* non-JSON */ }
    return { status: response.status, body };
  }

  const esc = (value) => String(value ?? '')
    .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');

  const fmtDate = (value) => {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? esc(value) : date.toLocaleString();
  };

  function statusBadge(status) {
    const map = {
      complete: ['Verified', 'verified'],
      needs_review: ['Needs review', 'warning'],
      failed: ['Failed', 'error'],
      rejected: ['Rejected', 'error'],
    };
    const [label, cls] = map[status] || [status || 'Unknown', 'warning'];
    return `<span class="status ${cls}">● ${esc(label)}</span>`;
  }

  function title(heading, sub, button = '') {
    return `<div class="page-title"><div><p class="crumb">LANDRECORD AI / WORKSPACE</p>` +
      `<h1>${esc(heading)}</h1><p>${esc(sub)}</p></div>${button}</div>`;
  }

  function errorCard(message) {
    return `<article class="card"><h2>Unable to connect to the server</h2>` +
      `<p>${esc(message)}</p><p>Please try again in a moment. API endpoint: ` +
      `<code>${esc(API())}</code></p></article>`;
  }

  function emptyCard(heading, message) {
    return `<article class="card"><h2>${esc(heading)}</h2><p>${esc(message)}</p></article>`;
  }

  function confidenceCell(value) {
    if (value == null) return '<span class="muted-cell">—</span>';
    const pct = Math.max(0, Math.min(100, Number(value) || 0));
    const tone = pct >= 80 ? 'conf-high' : pct >= 60 ? 'conf-mid' : 'conf-low';
    return `<div class="conf"><span class="conf-bar"><i class="${tone}" style="width:${pct.toFixed(1)}%"></i></span>` +
      `<span class="conf-value">${pct.toFixed(1)}%</span></div>`;
  }

  function recordRows(records) {
    if (!records.length) {
      return '<tr><td colspan="8" class="empty-row">No records match. Try a different search or status filter.</td></tr>';
    }
    return records.map((r) => `<tr>
      <td class="rec-id">${esc((r.id || '').slice(0, 8))}</td>
      <td class="rec-owner">${esc(r.owner_name || '—')}</td>
      <td>${esc(r.village || '—')}</td>
      <td class="rec-mono">${esc(r.khasra_number || '—')}</td>
      <td class="num">${r.area != null ? esc(Number(r.area).toFixed(2)) + ' ' + esc(r.area_unit || '') : '—'}</td>
      <td>${statusBadge(r.status)}</td>
      <td>${confidenceCell(r.overall_confidence)}</td>
      <td class="num"><button class="row-action" onclick="go('ocr.html?id=${esc(r.id)}')">Review →</button></td>
    </tr>`).join('');
  }

  function recordsTable(records, paginate = false) {
    const rows = paginate ? records.slice(0, PAGE_SIZE) : records;
    return `<article class="card table"><table><thead><tr>
      <th>ID</th><th>OWNER</th><th>VILLAGE</th><th>KHASRA</th><th class="num">AREA</th>
      <th>STATUS</th><th>CONFIDENCE</th><th class="num">ACTION</th></tr></thead>
      <tbody id="rows">${recordRows(rows)}</tbody></table>` +
      (paginate ? `<div class="pager" id="pager">${pagerHtml(records.length, 1)}</div>` : '') +
      `</article>`;
  }

  const PAGE_SIZE = 25;

  function pagerHtml(total, page) {
    const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    const from = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
    const to = Math.min(total, page * PAGE_SIZE);
    return `<span class="pager-count">Showing ${from}–${to} of ${total} records</span>` +
      `<span class="pager-controls">` +
      `<button class="pager-btn" onclick="changePage(-1)" ${page <= 1 ? 'disabled' : ''}>← Prev</button>` +
      `<span class="pager-page">Page ${page} of ${pages}</span>` +
      `<button class="pager-btn" onclick="changePage(1)" ${page >= pages ? 'disabled' : ''}>Next →</button></span>`;
  }

  async function fetchRecords(limit = 500) {
    // API caps each page at 100; walk offsets so counts match the
    // dashboard total instead of silently truncating at 100.
    const all = [];
    while (all.length < limit) {
      const pageSize = Math.min(100, limit - all.length);
      const { status, body } = await api(
        `/api/v1/records?limit=${pageSize}&offset=${all.length}`);
      if (status !== 200) throw new Error(`Records API returned ${status}`);
      const batch = body.records || [];
      all.push(...batch);
      if (batch.length < pageSize) break;
    }
    return all;
  }

  /* ------------------------------ pages ------------------------------ */

  const pages = {
    async dashboard() {
      const [{ body: stats }, records] = await Promise.all([
        api('/api/v1/stats'), fetchRecords(5),
      ]);
      const by = stats?.by_status || {};
      const cards = [
        ['Total records', stats?.total_records ?? 0, ''],
        ['Verified', by.complete || 0, 'metric-good'],
        ['Needs review', by.needs_review || 0, (by.needs_review || 0) > 0 ? 'metric-warn' : ''],
        ['Failed', by.failed || 0, (by.failed || 0) > 0 ? 'metric-bad' : ''],
        ['Avg confidence', stats?.average_confidence != null ? Number(stats.average_confidence).toFixed(1) + '%' : '—', ''],
        ['Duplicates flagged', stats?.duplicates_flagged ?? 0, ''],
        ['Officer reviewed', stats?.reviewed_records ?? 0, ''],
      ];
      return title('Land Record Dashboard', 'Live figures from the digitization pipeline.',
          `<button class="primary" onclick="go('upload.html')">Upload record</button>`) +
        `<section class="cards">${cards.map(([label, value, cls]) =>
          `<article class="metric ${cls}"><b>${esc(value)}</b><p>${esc(label)}</p></article>`).join('')}</section>` +
        `<h2 class="section-heading">Recent records</h2>` + recordsTable(records);
    },

    upload() {
      return title('Upload Land Record', 'Upload a scanned land record — OCR extraction, validation and confidence scoring run automatically.') +
      `<section class="grid"><article class="card">
        <label>Document language
          <select id="language">
            <option value="auto">Auto-detect</option>
            <option value="eng">English</option>
            <option value="hin">Hindi</option>
            <option value="ben">Bengali</option>
          </select></label>
        <div id="dropzone" class="dropzone">
          <p><b>Drop your document here</b> or click to browse</p>
          <p>JPG / JPEG / PNG / PDF · max 20 MiB · PDF max 20 pages</p>
          <input id="file" type="file" accept=".jpg,.jpeg,.png,.pdf" hidden>
        </div>
        <p id="fileInfo"></p>
        <button class="primary wide" id="processBtn" disabled>Digitize document</button>
        <p id="uploadError" class="error-text"></p>
      </article>
      <article class="card" id="resultCard">
        <h2>Result</h2><p>Extracted fields, confidence scores and validation results will appear here after processing.</p>
      </article></section>`;
    },

    async records() {
      const records = await fetchRecords(500);
      window.__records = records;
      window.__filtered = records;
      window.__page = 1;
      return title('Land Records', 'All digitized records stored in the system.') +
        `<article class="card toolbar-card"><div class="record-tools">
          <input id="search" type="search" placeholder="Search by owner, khasra, village or record ID" oninput="filterRecords()">
          <select id="statusFilter" onchange="filterRecords()">
            <option value="">All statuses</option>
            <option value="complete">Verified</option>
            <option value="needs_review">Needs review</option>
            <option value="failed">Failed</option>
          </select>
          <span class="record-count" id="recordCount">${records.length} records</span>
          </div></article>` + recordsTable(records, true);
    },

    async ocr() {
      const id = new URLSearchParams(location.search).get('id');
      if (!id) return title('Record Detail', '') + emptyCard('No record selected', 'Open a record from the Records page to view its details.');
      const { status, body: r } = await api(`/api/v1/records/${encodeURIComponent(id)}`);
      if (status !== 200) return title('Record Detail', '') + errorCard(`Record not found (HTTP ${status}).`);
      const fields = [
        ['Owner', r.owner_name], ['Father', r.father_name], ['District', r.district],
        ['Tehsil', r.tehsil], ['Village', r.village], ['Khata No', r.khata_number],
        ['Khasra No', r.khasra_number],
        ['Area', r.area != null ? `${r.area} ${r.area_unit || ''}` : null],
        ['Land type', r.land_type], ['Survey No', r.normalized_data?.survey_number],
        ['Mutation No', r.normalized_data?.mutation_number],
        ['Registration No', r.normalized_data?.registration_number],
        ['Language', r.language],
        ['Overall confidence', r.overall_confidence != null ? r.overall_confidence + '%' : null],
        ['Uploaded', fmtDate(r.created_at)],
      ];
      const validationErrors = r.validation_result?.errors || [];
      const { body: audit } = await api(`/api/v1/records/${encodeURIComponent(id)}/audit`);
      window.__record = r;
      return title('Record Detail', `Status: ${r.status || 'unknown'}`,
          `<button class="primary" onclick="go('validation.html')">Review queue</button>`) +
        `<section class="grid">
          <article class="card"><h2>Original document</h2>
            ${r.document_url ? (r.document_url.endsWith('.pdf') ? `<p><a href="${esc(API() + r.document_url)}" target="_blank">Open original PDF</a></p>` : `<img class="doc-preview" src="${esc(API() + r.document_url)}" alt="Uploaded land record">`) : '<p>No stored document available.</p>'}
          </article>
          <article class="card"><h2>Extracted fields</h2>
            <div class="field-grid">${fields.map(([label, value]) =>
              `<label>${esc(label)}<input value="${esc(value ?? '—')}" readonly></label>`).join('')}</div>
            <p>${statusBadge(r.status)}${r.duplicate_of ? ' <span class="status warning">● Possible duplicate of ' + esc(r.duplicate_of.slice(0, 8)) + '</span>' : ''}</p>
            ${r.reviewed_by ? `<p>Reviewed by ${esc(r.reviewed_by)} · ${fmtDate(r.reviewed_at)}</p>` : ''}
            ${validationErrors.length ? `<h3>Validation issues</h3><ul>${validationErrors.map((e) => `<li>${esc(e)}</li>`).join('')}</ul>` : '<p>Validation issues: none</p>'}
          </article>
        </section>
        <article class="card"><h2>Officer review</h2>
          <p>Correct any fields and approve, or reject the record. Every action is recorded in the audit trail.</p>
          <div class="field-grid">${[['owner_name','Owner'],['father_name','Father'],['district','District'],['tehsil','Tehsil'],['village','Village'],['khata_number','Khata No'],['khasra_number','Khasra No'],['land_type','Land type'],['latitude','Latitude'],['longitude','Longitude']].map(([field, label]) =>
            `<label>${label}<input id="review-${field}" value="${esc(r[field] ?? '')}"></label>`).join('')}</div>
          <button class="primary" onclick="submitReview('approve')">Correct &amp; Approve</button>
          <button onclick="submitReview('reject')">Reject</button>
          <p id="reviewError" class="error-text"></p>
        </article>
        <article class="card"><h2>Audit trail</h2>
          ${(audit?.entries || []).map((e) => `<p><b>${esc(e.action)}</b> · ${esc(e.actor || 'system')} · ${fmtDate(e.created_at)}${e.new_value ? ' · ' + esc(JSON.stringify(e.new_value)) : ''}</p>`).join('') || '<p>No audit entries yet.</p>'}
        </article>
        <article class="card"><h2>Raw OCR text</h2><pre class="raw-text">${esc(r.raw_ocr_text || '(no text extracted)')}</pre></article>`;
    },

    async validation() {
      const records = (await fetchRecords(500)).filter((r) => r.status === 'needs_review');
      return title('Review Queue', 'Low-confidence or invalid records awaiting officer verification.') +
        (records.length ? recordsTable(records)
          : emptyCard('Queue is clear', 'No records are currently pending review.'));
    },

    async discrepancies() {
      const records = (await fetchRecords(500)).filter((r) => r.status !== 'complete');
      return title('Discrepancies', 'Records that could not be verified, with reasons.') +
        (records.length ? recordsTable(records)
          : emptyCard('No discrepancies', 'All records are verified.'));
    },

    async history() {
      const records = await fetchRecords(50);
      if (!records.length) return title('History', '') + emptyCard('No history yet', 'Upload your first document to see processing history.');
      return title('Processing History', 'Every upload attempt, most recent first.') +
        `<article class="card">${records.map((r) =>
          `<p>${statusBadge(r.status)} <b>${esc(r.owner_name || 'Unknown owner')}</b> · ` +
          `${esc(r.language || '')} · ${fmtDate(r.created_at)} · ` +
          `<a href="ocr.html?id=${esc(r.id)}">details</a></p>`).join('')}</article>`;
    },

    async notifications() {
      const { body: stats } = await api('/api/v1/stats');
      const by = stats?.by_status || {};
      const items = [];
      if (by.needs_review) items.push(`${by.needs_review} record(s) are pending officer review.`);
      if (by.failed) items.push(`${by.failed} upload(s) failed — see the Discrepancies page.`);
      if (!items.length) items.push('All clear — no pending actions.');
      return title('Notifications', 'Alerts generated from the current system state.') +
        `<article class="card">${items.map((item) => `<p>${esc(item)}</p>`).join('')}</article>`;
    },

    async analytics() {
      const { body: stats } = await api('/api/v1/stats');
      if (!stats) return title('Analytics', '') + errorCard('The statistics service did not respond.');
      const rows = (obj) => {
        const entries = Object.entries(obj || {});
        const max = Math.max(1, ...entries.map(([, v]) => v));
        return entries.map(([key, value]) =>
          `<div class="bar-row"><span>${esc(key)}</span><div class="bar"><i style="width:${Math.round(value / max * 100)}%"></i></div><b>${esc(value)}</b></div>`
        ).join('') || '<p>—</p>';
      };
      return title('Analytics', 'Aggregated directly from the live database.') +
        `<section class="grid">
          <article class="card"><h2>By status</h2>${rows(stats.by_status)}</article>
          <article class="card"><h2>By language</h2>${rows(stats.by_language)}</article>
          <article class="card"><h2>By district</h2>${rows(stats.by_district)}</article>
          <article class="card"><h2>Confidence distribution</h2>${rows(stats.confidence_buckets)}</article>
          <article class="card"><h2>Average confidence</h2><p><b>${stats.average_confidence != null ? esc(stats.average_confidence) + '%' : '—'}</b></p>
          <p>Total records: ${esc(stats.total_records)}</p></article>
        </section>`;
    },

    async reports() {
      const records = await fetchRecords(500);
      window.__records = records;
      return title('Reports', 'Export current records for reporting and downstream integration.') +
        `<article class="card"><p>${records.length} record(s) ready to export.</p>
          <button class="primary" onclick="exportRecords('json')">Download JSON</button>
          <button onclick="exportRecords('csv')">Download CSV</button>
          <p>Server-side export for LRMS/DILRMP integration: <code>GET /api/v1/export?format=csv</code> or <code>format=json</code></p></article>`;
    },

    async map() {
      const records = await fetchRecords(500);
      const located = records.filter((r) => r.latitude != null && r.longitude != null);
      window.__located = located;
      return title('Land Map', 'Records with coordinates, plotted on the map. Coordinates are set during officer review.') +
        `<article class="card"><p>${located.length} of ${records.length} record(s) have coordinates.</p>
          <div id="map" style="height:480px;border-radius:12px;z-index:0"></div>
          ${located.length ? '' : '<p>No records have coordinates yet — add latitude/longitude during officer review on a record.</p>'}
        </article>`;
    },

    users() {
      return title('Users & Roles', 'API-key based role access.') +
        `<article class="card"><h2>Roles</h2>
          <p><b>viewer</b> — can view records, statistics and audit trails</p>
          <p><b>officer</b> — upload + review (correct/approve/reject)</p>
          <p><b>admin</b> — full access, including deletion</p>
          <p>Keys are configured on the server via <code>LAND_RECORD_API_KEYS=key:role:actor</code>. Enter your key on the Settings page. Browsing uses a public read-only viewer key by default.</p></article>`;
    },

    settings() {
      return title('Settings', 'Backend connection.') +
        `<article class="card"><label>API base URL<input id="apiBase" value="${esc(API())}"></label>
          <label>API key (RBAC)<input id="apiKey" type="password" value="${esc(localStorage.getItem('landRecordApiKey') || '')}" placeholder="Officer key for upload/review (leave empty for public viewer)"></label>
          <button class="primary" onclick="saveApiBase()">Save</button>
          <p>Saving reloads the page. Leave the API key empty to browse with the public read-only viewer key; enter an officer key to upload and review records.</p></article>`;
    },

    processing() {
      return title('Processing', '') +
        emptyCard('Go to Upload', 'Processing runs immediately on upload — there is no separate queue.');
    },
  };

  /* ------------------------------ shell ------------------------------ */

  const NAV = [
    ['dashboard', 'Dashboard', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>'],
    ['upload', 'Upload', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4m0 0 4 4m-4-4L8 8"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></svg>'],
    ['records', 'Records', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6h16M4 12h16M4 18h10"/></svg>'],
    ['validation', 'Review', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m5 13 4 4L19 7"/></svg>'],
    ['discrepancies', 'Issues', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 2.5 20h19L12 3Z"/><path d="M12 10v4m0 3v.5"/></svg>'],
    ['analytics', 'Analytics', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20V10m6 10V4m6 16v-7m4 7H2"/></svg>'],
    ['map', 'Map', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2Zm0 0v14m6-12v14"/></svg>'],
    ['reports', 'Reports', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 2h9l5 5v15H6z"/><path d="M14 2v6h6M9 13h6m-6 4h6"/></svg>'],
    ['history', 'History', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5m4 4v5l3 2"/></svg>'],
    ['notifications', 'Alerts', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9a6 6 0 1 1 12 0c0 5 2 6 2 6H4s2-1 2-6Zm4 10a2 2 0 0 0 4 0"/></svg>'],
    ['users', 'Users', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.2 3.4-5 6.5-5s5.7 1.8 6.5 5M16 5a3.5 3.5 0 0 1 0 6.6M18.5 15.3c1.6.8 2.7 2.4 3 4.7"/></svg>'],
    ['settings', 'Settings', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M4.9 4.9l2.1 2.1m10 10 2.1 2.1m0-14.2L17 7M7 17l-2.1 2.1"/></svg>'],
  ];

  function shell(page, content) {
    document.body.innerHTML = `
      <header><div class="brand"><div class="mark">LR<span>AI</span></div>
        <div><b>LandRecord AI</b><small>Intelligent Land Record Digitization &amp; Validation</small></div></div>
        <div class="top-actions"><span class="live-pill"><i></i>Live demo · Read-only</span><button class="hamburger" onclick="document.querySelector('aside').classList.toggle('open')">Menu</button></div>
      </header>
      <aside class="rail"><a class="rail-logo" href="dashboard.html" title="LandRecord AI" aria-label="LandRecord AI home"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 15 L29 9 L39 19 L33 38 L15 39 L9 27 Z"/><path d="M17.5 25.5 l4.5 4.5 l8.5 -10.5"/></svg></a>${NAV.map(([key, label, icon]) =>
        `<a class="nav-link ${key === page ? 'active' : ''}" href="${key}.html" title="${label}" aria-label="${label}">${icon}<span>${label}</span></a>`).join('')}
      </aside>
      <main class="content">${content}</main>
      <div class="toast" hidden></div>`;
  }

  window.go = (target) => { location.href = target; };

  window.toast = (message) => {
    const el = document.querySelector('.toast');
    if (!el) return;
    el.textContent = message;
    el.hidden = false;
    setTimeout(() => { el.hidden = true; }, 2800);
  };

  function renderRecordPage() {
    const filtered = window.__filtered || [];
    const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
    window.__page = Math.min(Math.max(1, window.__page || 1), pages);
    const start = (window.__page - 1) * PAGE_SIZE;
    document.getElementById('rows').innerHTML =
      recordRows(filtered.slice(start, start + PAGE_SIZE));
    const pager = document.getElementById('pager');
    if (pager) pager.innerHTML = pagerHtml(filtered.length, window.__page);
    const count = document.getElementById('recordCount');
    if (count) {
      count.textContent = filtered.length === (window.__records || []).length
        ? `${filtered.length} records`
        : `${filtered.length} of ${(window.__records || []).length} records`;
    }
  }

  window.filterRecords = () => {
    const query = document.getElementById('search').value.toLowerCase();
    const status = document.getElementById('statusFilter').value;
    window.__filtered = (window.__records || []).filter((r) =>
      (!status || r.status === status) &&
      JSON.stringify(r).toLowerCase().includes(query));
    window.__page = 1;
    renderRecordPage();
  };

  window.changePage = (delta) => {
    window.__page = (window.__page || 1) + delta;
    renderRecordPage();
    const toolbar = document.querySelector('.toolbar-card');
    if (toolbar) window.scrollTo({ top: toolbar.offsetTop - 76, behavior: 'smooth' });
  };

  window.exportRecords = (format) => {
    const records = window.__records || [];
    let blob;
    if (format === 'csv') {
      const cols = ['id', 'owner_name', 'district', 'tehsil', 'village', 'khata_number',
        'khasra_number', 'area', 'area_unit', 'land_type', 'status', 'overall_confidence', 'created_at'];
      const lines = [cols.join(',')].concat(records.map((r) =>
        cols.map((c) => `"${String(r[c] ?? '').replaceAll('"', '""')}"`).join(',')));
      blob = new Blob([lines.join('\n')], { type: 'text/csv' });
    } else {
      blob = new Blob([JSON.stringify(records, null, 2)], { type: 'application/json' });
    }
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `land-records.${format}`;
    link.click();
    URL.revokeObjectURL(link.href);
  };

  window.submitReview = async (action) => {
    const record = window.__record;
    if (!record) return;
    const corrections = {};
    for (const field of ['owner_name','father_name','district','tehsil','village','khata_number','khasra_number','land_type','latitude','longitude']) {
      const value = document.getElementById('review-' + field).value.trim();
      if (value !== String(record[field] ?? '')) corrections[field] = ['latitude','longitude'].includes(field) ? Number(value) : value;
    }
    const { status, body } = await api(`/api/v1/records/${record.id}/review`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, corrections }),
    });
    if (status === 200) {
      toast(action === 'approve' ? 'Record approved.' : 'Record rejected.');
      setTimeout(() => location.reload(), 600);
    } else {
      document.getElementById('reviewError').textContent =
        `Review failed (HTTP ${status}): ${body?.detail || 'an officer API key may be required — see Settings'}`;
    }
  };

  window.saveApiBase = () => {
    localStorage.setItem('landRecordApiBase', document.getElementById('apiBase').value.trim());
    localStorage.setItem('landRecordApiKey', document.getElementById('apiKey').value.trim());
    location.reload();
  };

  function bindUpload() {
    const input = document.getElementById('file');
    const drop = document.getElementById('dropzone');
    const button = document.getElementById('processBtn');
    if (!input || !drop || !button) return;
    let selected = null;

    const pick = (file) => {
      const error = document.getElementById('uploadError');
      if (!file) return;
      if (!['image/jpeg', 'image/png', 'application/pdf'].includes(file.type)) {
        error.textContent = 'Sirf JPG/JPEG/PNG/PDF chalega.';
        return;
      }
      error.textContent = '';
      selected = file;
      document.getElementById('fileInfo').textContent =
        `Selected: ${file.name} · ${(file.size / 1024).toFixed(1)} KB`;
      button.disabled = false;
    };

    drop.addEventListener('click', () => input.click());
    input.addEventListener('change', () => pick(input.files[0]));
    ['dragover', 'drop'].forEach((event) => drop.addEventListener(event, (e) => {
      e.preventDefault();
      if (event === 'drop') pick(e.dataTransfer.files[0]);
    }));

    button.addEventListener('click', async () => {
      if (!selected) return;
      button.disabled = true;
      button.textContent = 'Processing… running OCR';
      const form = new FormData();
      form.append('document', selected);
      form.append('language', document.getElementById('language').value);
      try {
        const { status, body } = await api('/api/v1/records/process', { method: 'POST', body: form });
        renderUploadResult(status, body);
      } catch (e) {
        document.getElementById('resultCard').innerHTML =
          `<h2>Result</h2>` + errorCard('Upload failed — the server could not be reached.');
      } finally {
        button.disabled = false;
        button.textContent = 'Digitize document';
      }
    });
  }

  function renderUploadResult(status, body) {
    const card = document.getElementById('resultCard');
    if (!body || !body.pipeline) {
      card.innerHTML = `<h2>Result</h2><p>Server error (HTTP ${status}): ${esc(body?.detail || 'unknown')}</p>`;
      return;
    }
    const p = body.pipeline;
    const record = body.record;
    const fields = p.normalized_data || {};
    const rows = [
      ['Owner', fields.owner_name], ['Father', fields.father_name],
      ['District', fields.district], ['Tehsil', fields.tehsil],
      ['Village', fields.village], ['Khata No', fields.khata_number],
      ['Khasra No', fields.khasra_number],
      ['Area', fields.area ? `${fields.area.value ?? '—'} ${fields.area.unit ?? ''}` : null],
      ['Land type', fields.land_type],
      ['Confidence', p.confidence?.overall_confidence != null ? p.confidence.overall_confidence + '%' : 'unavailable'],
    ];
    card.innerHTML = `<h2>Result ${statusBadge(p.status)}</h2>
      ${p.review_reasons?.length ? `<p>Review reasons: ${esc(p.review_reasons.join(', '))}</p>` : ''}
      ${p.errors?.length ? `<p class="error-text">${esc(p.errors.map((e) => `${e.stage}: ${e.message}`).join(' · '))}</p>` : ''}
      <div class="field-grid">${rows.map(([label, value]) =>
        `<label>${esc(label)}<input value="${esc(value ?? '—')}" readonly></label>`).join('')}</div>
      ${body.persistence_error ? `<p class="error-text">${esc(body.persistence_error)}</p>` : ''}
      ${record ? `<p>Saved. <a href="ocr.html?id=${esc(record.id)}">Record detail dekho</a></p>` : ''}`;
    toast(p.status === 'complete' ? 'Document digitized and verified.' : 'Document processed — officer review required.');
  }

  function initMap() {
    const el = document.getElementById('map');
    if (!el) return;
    const located = window.__located || [];
    const load = () => {
      const center = located.length ? [located[0].latitude, located[0].longitude] : [21.15, 79.09];
      const map = L.map(el).setView(center, located.length ? 12 : 5);
      // Esri World Street Map tiles: OSM tile servers 403-block this app
      // and CARTO now requires an API key (both seen live).
      L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
        attribution: 'Tiles &copy; Esri — Source: Esri, DeLorme, NAVTEQ, USGS, Intermap, iPC, NRCAN, Esri Japan, METI, Esri China (Hong Kong), Esri (Thailand), TomTom, 2012',
        maxZoom: 18,
      }).addTo(map);
      // Container size settles after shell render; without this, grey
      // un-tiled margins remain around the tile layer.
      setTimeout(() => map.invalidateSize(), 200);
      for (const r of located) {
        L.marker([r.latitude, r.longitude]).addTo(map)
          .bindPopup(`<b>${esc(r.owner_name || 'Record')}</b><br>${esc(r.village || '')} · Khasra ${esc(r.khasra_number || '')}<br><a href="ocr.html?id=${esc(r.id)}">Review</a>`);
      }
    };
    if (window.L) { load(); return; }
    const css = document.createElement('link');
    css.rel = 'stylesheet';
    css.href = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.css';
    document.head.appendChild(css);
    const script = document.createElement('script');
    script.src = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.js';
    script.onload = load;
    script.onerror = () => { el.innerHTML = '<p>Map library could not be loaded. Record coordinates remain saved.</p>'; };
    document.head.appendChild(script);
  }

  // Vercel Web Analytics (visitor counts, pages, referrers; no cookies).
  // Requires Analytics enabled once in the Vercel project dashboard.
  window.va = window.va || function () { (window.vaq = window.vaq || []).push(arguments); };
  const vaScript = document.createElement('script');
  vaScript.defer = true;
  vaScript.src = '/_vercel/insights/script.js';
  document.head.appendChild(vaScript);

  const favicon = document.createElement('link');
  favicon.rel = 'icon';
  favicon.type = 'image/svg+xml';
  favicon.href = 'data:image/svg+xml,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">' +
    '<rect width="48" height="48" rx="11" fill="#14b8a6"/>' +
    '<g fill="none" stroke="#06231f" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M11 15 L29 9 L39 19 L33 38 L15 39 L9 27 Z"/>' +
    '<path d="M17.5 25.5 l4.5 4.5 l8.5 -10.5"/></g></svg>');
  document.head.appendChild(favicon);

  const style = document.createElement('style');
  style.textContent = `
    .field-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px;margin:18px 0}
    .field-grid label,.card>label{display:block;font-size:12px;font-weight:700;color:#4a627b}
    .field-grid input,.card>label input,.card>label select{display:block;width:100%;margin-top:5px;padding:10px;border:1px solid #d7e1ea;border-radius:8px;background:#fbfdff}
    .dropzone{border:2px dashed #b9cbdc;border-radius:12px;padding:28px;text-align:center;margin:16px 0;cursor:pointer;background:#fbfdff}
    .doc-preview{max-width:100%;border:1px solid #e3eaf0;border-radius:10px}
    .raw-text{white-space:pre-wrap;background:#f5f8fb;padding:14px;border-radius:10px;max-height:320px;overflow:auto}
    .error-text{color:#c34255;font-weight:600}
    .record-tools{display:flex;gap:12px}.record-tools input{flex:1;padding:10px;border:1px solid #d7e1ea;border-radius:8px}
    .bar-row{display:flex;align-items:center;gap:10px;margin:8px 0}.bar-row span{width:110px;font-size:12px;font-weight:700}.bar{flex:1;background:#e8eff5;border-radius:6px;height:14px}.bar i{display:block;height:100%;background:#1769aa;border-radius:6px}
    .toast{position:fixed;bottom:22px;left:50%;transform:translateX(-50%);background:#102a43;color:#fff;padding:12px 18px;border-radius:10px;z-index:50}
  `;
  document.head.appendChild(style);

  document.addEventListener('DOMContentLoaded', async () => {
    const page = document.body.dataset.page;
    if (!page || !pages[page]) return;
    shell(page, '<article class="card skeleton-card"><div class="skeleton skeleton-title"></div><div class="skeleton"></div><div class="skeleton short"></div><p class="loading-note">Loading… fetching live data.</p></article>');
    try {
      const content = await pages[page]();
      shell(page, content);
      if (page === 'upload') bindUpload();
      if (page === 'map') initMap();
    } catch (e) {
      shell(page, title('Something went wrong', '') + errorCard(e.message || 'Unknown error'));
    }
  });
})();
