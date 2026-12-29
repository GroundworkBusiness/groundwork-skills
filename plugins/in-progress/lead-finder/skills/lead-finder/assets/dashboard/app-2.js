// Lead search run dashboard, part 2 of 3: sorting, the charts, the map and the Leads table. Part 1 (app-1.js) holds the data
// calcs and the helpers; the type runs each script in its own scope, so part 1 hands its names over on window.
const {P, parseF, toggleF, anyOf, sum, share, toolCols, METHOD, VIA, bestFirst, decisionTags, META, NS, fieldsOf, fieldLabel, valueLabel, runLabel, runNow, picked, fmt, C, KIND_COLOR, el$, empty, load, profileColors, seriesColors, tip, tipAt, frame, vline, hover, bars, td, link, linkCell} = window.leadDashPart1;

// ---------- sorting: each table's sort parameter lists its keys in order, "field:dir|field:dir" (dir is asc or desc) ----------
const SORT_PARAM = {'lead-group-table': 'lead_gsort', 'lead-table': 'lead_sort', 'loc-table': 'loc_sort', 'mix-table': 'mix_sort', 'agent-group-table': 'agent_gsort', 'agent-table': 'agent_sort'};
const SORT_USUAL = {'lead-group-table': 'most businesses first', 'lead-table': 'yes first, then highest confidence', 'loc-table': 'yes first, then highest confidence', 'mix-table': 'model and effort, A to Z',
  'agent-group-table': 'most agents first', 'agent-table': 'most yes first'};
function sortKeys(table) {
  return (P()[SORT_PARAM[table]] || '').split('|').map((k) => {
    const i = k.lastIndexOf(':');
    return i > 0 ? {field: k.slice(0, i), dir: k.slice(i + 1) === 'asc' ? 'asc' : 'desc'} : null;
  }).filter(Boolean);
}
const setSort = (table, keys) => dash.setParams({[SORT_PARAM[table]]: keys.map((k) => k.field + ':' + k.dir).join('|')});
const isText = (c) => /(^|\s)lf-(l|wide)(\s|$)/.test(c.c || '');
const firstDir = (c) => (isText(c) ? 'asc' : 'desc');
const colName = (c) => (c.f.startsWith('calls: ') ? c.l + ' calls' : c.l);
const dirWord = (c, dir) => (c.f === 'found_at' ? (dir === 'asc' ? 'earliest first' : 'latest first')
  : dir === 'asc' ? (isText(c) ? 'A to Z' : 'lowest first') : (isText(c) ? 'Z to A' : 'highest first'));
// Rows in the picked order, key by key; blanks always last; ties keep the usual order.
function sortRows(rows, table, get = (r, f) => r[f]) {
  const keys = sortKeys(table);
  if (!keys.length) return rows;
  const blank = (v) => v === '' || v == null;
  const cols = keys.map((k) => {
    const vals = rows.map((r) => get(r, k.field));
    return {vals, numeric: vals.every((v) => blank(v) || !isNaN(+v)), sign: k.dir === 'asc' ? 1 : -1};
  });
  return rows.map((r, i) => i).sort((a, b) => {
    for (const c of cols) {
      const x = c.vals[a], y = c.vals[b];
      if (blank(x) || blank(y)) { if (blank(x) !== blank(y)) return blank(x) ? 1 : -1; continue; }
      const d = c.numeric ? +x - +y : String(x).localeCompare(String(y), undefined, {numeric: true, sensitivity: 'base'});
      if (d) return d * c.sign;
    }
    return a - b;
  }).map((i) => rows[i]);
}
const headCells = (table) => [...document.querySelectorAll('table')].filter((t) => t.id === table).flatMap((t) => [...t.querySelectorAll('thead th')]);
// The table's sortable columns ({f, l, c}): from the column lists for the agent tables, whose headings are drawn, else from the headings.
function sortCols(table) {
  const a = dash.data('agentsx');
  if (table === 'agent-table') return a.status === 'ok' && a.data.length ? agentColumns(a.data[0]) : [];
  if (table === 'agent-group-table') return a.status === 'ok' && a.data.length ? groupColumns(a.data[0], groupByLabel(P().agent_group)) : [];
  return headCells(table).filter((th) => th.dataset.field && (META.runs.size > 1 || !th.classList.contains('lf-runcol'))).map((th) => ({f: th.dataset.field, l: th.textContent.trim(), c: th.className}));
}
// Marks sorted headings: the class draws the arrow, --sort-n its place when several keys sort; aria-sort names the first key.
function markHead(el) {
  const t = el.closest('table');
  if (!t) return;
  const keys = sortKeys(t.id);
  t.querySelectorAll('thead th').forEach((th) => {
    if (!th.dataset.field) return;
    th.tabIndex = 0;
    const i = keys.findIndex((k) => k.field === th.dataset.field), k = keys[i];
    th.classList.toggle('lf-s-asc', !!k && k.dir === 'asc');
    th.classList.toggle('lf-s-desc', !!k && k.dir === 'desc');
    if (k && keys.length > 1) th.style.setProperty('--sort-n', `"${i + 1}"`); else th.style.removeProperty('--sort-n');
    if (i === 0) th.setAttribute('aria-sort', k.dir === 'asc' ? 'ascending' : 'descending'); else th.removeAttribute('aria-sort');
    th.setAttribute('aria-description', 'Click to sort by this column, Shift-click to add it as another sort');
  });
}
// Names the sort in words. cols is given for a table whose headings are drawn, since they may not be drawn yet.
function sortNote(table, fallback, cols) {
  const keys = sortKeys(table), list = cols || sortCols(table);
  const words = keys.map((k) => { const c = list.find((x) => x.f === k.field); return c ? `${colName(c)} (${dirWord(c, k.dir)})` : null; }).filter(Boolean);
  return words.length ? 'sorted by ' + words.join(', then ') : fallback;
}
// The sort row above a table: one chip per key (click to reverse, × to drop), a picker to add a key, and a way back to the usual order.
dash.draw('sortBar', (el) => {
  const table = el.dataset.table, keys = sortKeys(table), cols = sortCols(table);
  el.replaceChildren();
  if (!cols.length) { el.textContent = '—'; return; }
  const row = el$('div', null, 'lf-chips');
  row.append(el$('span', 'Sort by', 'lf-muted'));
  if (!keys.length) row.append(el$('span', `usual order (${SORT_USUAL[table]})`, 'lf-muted'));
  keys.forEach((k, i) => {
    const c = cols.find((x) => x.f === k.field) || {f: k.field, l: k.field, c: ''};
    const chip = el$('span', null, 'lf-chip');
    const flip = el$('button', null); flip.type = 'button';
    flip.setAttribute('aria-label', `Reverse the sort by ${colName(c)}`);
    flip.append(el$('span', i ? 'then' : `${i + 1}.`), `${colName(c)} ${k.dir === 'asc' ? '↑' : '↓'}`, el$('span', dirWord(c, k.dir)));
    flip.addEventListener('click', () => setSort(table, keys.map((x, j) => (j === i ? {field: x.field, dir: x.dir === 'asc' ? 'desc' : 'asc'} : x))));
    const drop = el$('button', '×', 'lf-x'); drop.type = 'button';
    drop.setAttribute('aria-label', `Stop sorting by ${colName(c)}`);
    drop.addEventListener('click', () => setSort(table, keys.filter((x, j) => j !== i)));
    chip.append(flip, drop);
    row.append(chip);
  });
  const add = el$('select', null, 'dash-select');
  add.setAttribute('aria-label', keys.length ? 'Add another sort' : 'Sort by a column');
  const none = el$('option', keys.length ? '+ Then by…' : '+ Sort by…'); none.value = '';
  add.append(none, ...cols.filter((c) => !keys.some((k) => k.field === c.f)).map((c) => { const o = el$('option', colName(c)); o.value = c.f; return o; }));
  add.value = '';
  add.addEventListener('change', () => {
    const c = cols.find((x) => x.f === add.value);
    if (c) setSort(table, [...keys, {field: c.f, dir: firstDir(c)}]);
  });
  row.append(add);
  if (keys.length) {
    const reset = el$('button', 'Usual order', 'lf-link'); reset.type = 'button';
    reset.addEventListener('click', () => setSort(table, []));
    row.append(reset);
  }
  row.append(el$('span', 'or click a heading; Shift-click to add another', 'lf-muted'));
  el.append(row);
});

// ---------- drawings: numbers and lines of text ----------

dash.draw('num', (el) => {
  const d = dash.data(el.dataset.source);
  if (d.status === 'loading') { el.textContent = '—'; return; }
  el.classList.remove('dash-skeleton');
  const rows = Array.isArray(d.data) ? d.data : [];
  let row = rows[+(el.dataset.row || 0)];
  if (el.dataset.where) {
    const [k, v] = el.dataset.where.split('=').map(decodeURIComponent);
    row = rows.find((r) => String(r[k]) === v);
  }
  const v = row ? row[el.dataset.field] : null;
  el.textContent = d.status === 'ok' && !empty(v) ? fmt[el.dataset.fmt || 'int'](v) : '—';
});

dash.draw('dipWhen', (el) => {
  const d = dash.data('dips');
  el.replaceChildren();
  if (d.status !== 'ok' || !d.data.length) return;
  el.append(' (');
  d.data.forEach((r, i) => {
    if (i) el.append(', ');
    const a = el$('b', fmt.one(r.from_min)); a.dataset.source = 'dips'; a.dataset.field = 'from_min'; a.dataset.row = i;
    const b = el$('b', fmt.one(r.to_min)); b.dataset.source = 'dips'; b.dataset.field = 'to_min'; b.dataset.row = i;
    el.append('minute ', a, ' to ', b);
  });
  el.append(')');
});

dash.draw('mixLine', (el) => {
  const d = dash.data('byProfile');
  el.replaceChildren();
  if (d.status !== 'ok') return;
  const mark = (r, field, f) => {
    const b = el$('b', empty(r[field]) ? '—' : fmt[f](r[field]));
    b.dataset.source = 'byProfile'; b.dataset.field = field; b.dataset.where = 'profile=' + encodeURIComponent(r.profile);
    return b;
  };
  d.data.forEach((r, i) => {
    el.append(i ? ' ' : '', r.profile[0].toUpperCase() + r.profile.slice(1), ' agents said yes to ', mark(r, 'yes_rate', 'pct'),
      ' of their checks, at ', mark(r, 'cost_per_yes', 'usd3'), ' and ', mark(r, 'tokens_per_yes', 'short'), ' tokens per yes.');
  });
});

dash.draw('leadCaption', (el) => {
  const d = dash.data('leadSummary');
  const s = d.status === 'ok' ? d.data[0] : null;
  const b = `${fmt.int(s ? s.shown : 0)} of ${fmt.int(s ? s.total : 0)} businesses`, l = `${fmt.int(s ? s.shown_locations : 0)} of ${fmt.int(s ? s.total_locations : 0)} locations`;
  el.textContent = !s ? '—' : isBiz() ? `Showing ${b} (${l}): ${sortNote('lead-table', SORT_USUAL['lead-table'])}.` : `Showing ${l} (${b}): ${sortNote('loc-table', SORT_USUAL['loc-table'])}.`;
});
// This dashboard's runs, when it joins more than one: the Leads tab shows them all, the run tab the one picked.
dash.draw('runsLine', (el) => {
  const d = dash.data('runCompare'), rows = d.status === 'ok' ? d.data : [];
  el.hidden = rows.length < 2;
  el.textContent = el.hidden ? '' : `This dashboard joins ${rows.length} runs: ${rows.map((r) => `${r.label} (${r.search}${r.role === 'home' ? ', the first' : ''})`).join(', ')}. `
    + 'The Leads tab shows every run; the line above and How the run ran show the run picked there.';
});

dash.draw('toolCaption', (el) => {
  const d = dash.data('toolTotals');
  if (d.status !== 'ok' || !d.data.length) { el.textContent = '—'; return; }
  const rows = d.data, r0 = rows[0], total = d3.sum(rows, (r) => r.calls);
  const parts = [['bookkeeping', 'bookkeeping'], ['research', 'web research'], ['browser', 'the browser']]
    .map(([k, name]) => [d3.sum(rows.filter((r) => r.kind === k), (r) => r.calls), name]).filter(([n]) => n > 0)
    .map(([n, name]) => `${fmt.pct(share(n, total))} ${name}`);
  const who = r0.view === 'browser' ? `${r0.agents_in_view} browser agents` : r0.view === 'web' ? `${r0.agents_in_view} web-search agents` : `all ${r0.agents_in_view} agents`;
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts.join('');
  el.textContent = `${fmt.int(total)} calls by ${who}, ${fmt.one(total / r0.agents_in_view)} each.${list ? ` Of those, ${list}.` : ''}`;
});

dash.draw('profileLegend', (el) => {
  el.replaceChildren();
  profileColors().forEach((c, name) => {
    const s = el$('span'); const sw = el$('span', null, 'lf-sw'); sw.style.background = c;
    s.append(sw, name === 'browser' ? 'browser agents' : name); el.append(s);
  });
  const s = el$('span'); const sw = el$('span', null, 'lf-sw lf-line'); sw.style.background = 'var(--color-bad)';
  s.append(sw, 'limit'); el.append(s);
});

// ---------- drawings: filters ----------

dash.draw('filters', (el) => {
  const ns = el.dataset.ns, cfg = NS[ns];
  const got = load(el, [cfg.active, cfg.pick]);
  if (!got) return;
  const [active, values] = got;
  const picking = P()[ns + '_pick'], any = anyOf(ns);
  const row = el$('div', null, 'lf-chips');
  cfg.fields.forEach(([field]) => {
    const on = active.filter((a) => a.field === field);
    if (!on.length) return;
    // Each filter starts with its switch: must (rows must match it) or any (rows match it or another any filter).
    const grp = el$('span', null, 'lf-chips lf-fgrp'), mode = el$('span', null, 'lf-seg lf-mode');
    mode.setAttribute('role', 'group'); mode.setAttribute('aria-label', `${fieldLabel(ns, field)}: must match, or any`);
    ['must', 'any'].forEach((m) => {
      const b = el$('button', m); b.type = 'button';
      b.setAttribute('aria-pressed', String(any.has(field) === (m === 'any')));
      b.addEventListener('click', () => { const a = new Set(any); a[m === 'any' ? 'add' : 'delete'](field); dash.setParams({[ns + '_any']: [...a].join('|')}); });
      mode.append(b);
    });
    grp.append(mode);
    on.forEach(({value}, i) => {
      const chip = el$('button', null, 'lf-chip');
      chip.type = 'button';
      chip.setAttribute('aria-label', `Remove filter ${fieldLabel(ns, field)} is ${valueLabel(field, value)}`);
      chip.append(el$('span', i ? 'or' : fieldLabel(ns, field) + ':'), valueLabel(field, value), el$('span', '×'));
      chip.addEventListener('click', () => toggleF(ns, field, value));
      grp.append(chip);
    });
    row.append(grp);
  });
  const fieldSel = el$('select', null, 'dash-select');
  fieldSel.setAttribute('aria-label', 'Add a filter: pick a field');
  const none = el$('option', active.length ? '+ Add another filter' : '+ Add a filter'); none.value = '';
  fieldSel.append(none, ...fieldsOf(ns).map(([k, l]) => { const o = el$('option', l); o.value = k; return o; }));
  fieldSel.value = picking;
  fieldSel.addEventListener('change', () => dash.setParams({[ns + '_pick']: fieldSel.value}));
  row.append(fieldSel);
  if (active.length) {
    const clear = el$('button', 'Clear filters', 'lf-link'); clear.type = 'button';
    clear.addEventListener('click', () => dash.setParams({[ns + '_f']: '', [ns + '_pick']: '', [ns + '_any']: ''}));
    row.append(clear);
  }
  el.append(row);
  if (!picking) return;
  const panel = el$('div', null, 'lf-pick');
  const headline = el$('div', null, 'lf-pick-head');
  headline.append(el$('span', `Pick one or more ${fieldLabel(ns, picking).toLowerCase()} values. Counts follow your other filters.`, 'lf-muted'));
  const done = el$('button', 'Done', 'lf-btn'); done.type = 'button';
  done.addEventListener('click', () => dash.setParams({[ns + '_pick']: ''}));
  headline.append(done);
  const list = el$('div', null, 'lf-pick-list');
  values.forEach((v) => {
    const b = el$('button', null, 'lf-val'); b.type = 'button';
    b.setAttribute('aria-pressed', String(v.picked === 'yes'));
    b.append(v.label, el$('span', ' ' + fmt.int(v.rows)));
    b.addEventListener('click', () => toggleF(ns, v.field, v.value, true));
    list.append(b);
  });
  const picked = values.filter((v) => v.picked === 'yes');
  const status = el$('p', null, 'lf-muted');
  status.setAttribute('aria-live', 'polite');
  status.textContent = picked.length
    ? `Picked: ${picked.map((v) => v.label).join(' or ')} · ${fmt.int(picked[0].picked_rows)} ${ns === 'lead' ? 'businesses' : 'agents'} shown`
    : 'Nothing picked yet.';
  panel.append(headline, list, status);
  el.append(panel);
});

// ---------- drawings: leads ----------

dash.draw('levels', (el) => {
  const got = load(el, ['leadLevels']);
  if (!got) return;
  bars(el, got[0], (r) => r.name, (r) => [[r.yes, 'var(--color-ok)'], [r.no, 'var(--cds-chart-muted)']], (r) => r.yes + r.no);
});

// The map: areas inside the one it shows, shaded by the picked number, with the areas around it faint for
// context, the lines of every state and county below them, and towns as circles. Drag to move; pinch,
// Ctrl-scroll or the buttons to zoom. Clicking an area that has parts opens it; any other area or a town
// filters by it.
let mapZoom = {key: '', t: null};
dash.draw('leadMap', (el) => {
  const got = load(el, ['mapAt', 'mapRegions', 'mapTowns', 'placeTree']);
  if (!got) return;
  const [[at], regions, towns, tree] = got;
  const byId = new Map(tree.map((t) => [t.id, t]));
  const kids = d3.group(tree, (t) => t.parent);
  const node = byId.get(at.at);
  const feat = (r) => ({type: 'Feature', id: r.id, properties: r, geometry: byId.get(r.id).geometry});
  const areas = regions.filter((r) => byId.has(r.id)).map(feat);
  const context = node ? (kids.get(node.parent) || []).filter((t) => t.id !== node.id).map((t) => ({type: 'Feature', id: t.id, properties: t, geometry: t.geometry})) : [];
  const fitTo = {type: 'FeatureCollection', features: areas.filter((f) => f.properties.businesses > 0)};
  if (!fitTo.features.length) fitTo.features = areas;
  // A conic projection fitted to the areas holding businesses; equal-earth when they span much of the world.
  const [[x0, y0], [x1, y1]] = d3.geoBounds(fitTo);
  const lonSpan = x1 >= x0 ? x1 - x0 : x1 + 360 - x0, lat0 = Math.max(-80, y0), lat1 = Math.min(80, y1);
  const lon = x0 + lonSpan / 2;
  const proj = lonSpan > 100 ? d3.geoEqualEarth().rotate([-lon, 0])
    : d3.geoConicEqualArea().rotate([-lon, 0]).parallels([lat0 + (lat1 - lat0) / 6, lat1 - (lat1 - lat0) / 6 + 0.01]);
  const W = Math.max(280, el.clientWidth || 560), pad = 12;
  proj.fitWidth(W - 2 * pad, fitTo);
  const bh = d3.geoPath(proj).bounds(fitTo);
  const H = Math.round(Math.max(240, Math.min(W * 1.15, bh[1][1] - bh[0][1] + 2 * pad)));
  proj.fitExtent([[pad, pad], [W - pad, H - pad]], fitTo);
  const path = d3.geoPath(proj);
  const metric = regions.length ? regions[0].metric : 'businesses';
  const max = d3.max(regions, (r) => r.value) || 1;
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', W).attr('height', H).attr('role', 'img')
    .attr('aria-label', `Map of ${at.name}: ${regions.length} ${at.child_kind || 'area'} areas shaded by ${metric.replace('_', ' ')}, with ${towns.length} towns as circles sized by businesses shown`);
  const t = tip(el);
  const g = svg.append('g').style('transform-origin', '0 0');
  g.append('g').attr('class', 'lf-ctx').selectAll('path').data(context).join('path').attr('d', path)
    .on('click', (ev, f) => dash.setParams({map_at: f.id}))
    .on('pointermove', (ev, f) => tipAt(t, el, ev, [`${f.properties.name}`, 'Click to show it']))
    .on('pointerleave', () => { t.hidden = true; });
  g.append('g').attr('class', 'lf-areas').selectAll('path').data(areas).join('path').attr('d', path)
    .style('fill', (f) => (empty(f.properties.value) || !f.properties.value ? 'var(--cds-chart-grid)' : C(0)))
    .style('fill-opacity', (f) => (empty(f.properties.value) || !f.properties.value ? 0.5 : 0.12 + 0.78 * f.properties.value / max))
    .on('pointermove', (ev, f) => { const r = f.properties; tipAt(t, el, ev, [`${r.name}${r.kind === 'county' ? ' county' : ''}`, `${fmt.int(r.businesses)} businesses shown`
      + (r.locations !== r.businesses ? ` (${fmt.int(r.locations)} locations)` : ''),
      `${fmt.int(r.yes)} yes${r.businesses ? ` (${fmt.pct(r.yes_share)})` : ''}`, r.has_parts ? `Click to show its ${(kids.get(r.id) || [{kind: 'part'}])[0].kind === 'county' ? 'counties' : 'parts'}` : 'Click to filter by it']); })
    .on('pointerleave', () => { t.hidden = true; })
    .on('click', (ev, f) => (f.properties.has_parts ? dash.setParams({map_at: f.id}) : toggleF('lead', f.properties.field, f.properties.name)));
  // Every state and county line not already drawn as an area, so the map keeps that detail at any level:
  // on the world map, the lines of each country's states and counties. Lines only: clicks reach the areas.
  const drawn = new Set([...areas, ...context].map((f) => f.id));
  [[2, 'county'], [1, 'state']].forEach(([lv, cls]) => {
    const geometries = tree.filter((p) => p.level === lv && p.geometry && !drawn.has(p.id)).map((p) => p.geometry);
    if (geometries.length) g.append('path').attr('class', `lf-mesh lf-mesh-${cls}`).attr('d', path({type: 'GeometryCollection', geometries}));
  });
  // Towns stay the same size on screen at any zoom: each sits in its own group, scaled back by the zoom.
  const rmax = d3.max(towns, (d) => d.businesses) || 1;
  // Above county level towns crowd together: smaller circles and no names there.
  const fine = at.child_kind === 'county';
  const rad = d3.scaleSqrt([0, rmax], [0, fine ? 13 : 6]);
  const pts = towns.map((d) => { const p = proj([d.lon, d.lat]); return p ? {...d, px: p[0], py: p[1], r: Math.max(fine ? 2.5 : 1.5, rad(d.businesses))} : null; }).filter(Boolean);
  const pin = g.append('g').selectAll('g').data(pts.slice().sort((a, b) => b.businesses - a.businesses)).join('g').attr('class', 'lf-town');
  pin.append('circle').attr('r', (d) => d.r)
    .on('pointermove', (ev, d) => tipAt(t, el, ev, [`${d.town}, ${d.state || d.country}`, `${fmt.int(d.businesses)} businesses shown`
      + (d.locations !== d.businesses ? ` (${fmt.int(d.locations)} locations)` : ''), `${fmt.int(d.yes)} yes`, d.county ? `${d.county} county` : '']))
    .on('pointerleave', () => { t.hidden = true; })
    .on('click', (ev, d) => toggleF('lead', 'city', d.town));
  // Name the biggest towns, skipping any name that would overlap one already placed or run off the map.
  const placed = [];
  pts.slice(0, fine ? 14 : 0).forEach((d) => {
    const x = d.px + d.r + 3, w = d.town.length * 6.2, box = [x, d.py - 8, x + w, d.py + 5];
    if (box[2] > W || placed.some((b) => box[0] < b[2] && b[0] < box[2] && box[1] < b[3] && b[1] < box[3])) return;
    placed.push(box);
    pin.filter((p) => p === d).append('text').attr('x', d.r + 3).attr('y', 4).text(d.town);
  });
  const show = (tr) => {
    g.style('transform', `translate(${tr.x}px,${tr.y}px) scale(${tr.k})`);
    pin.style('transform', (d) => `translate(${d.px}px,${d.py}px) scale(${1 / tr.k})`);
  };
  const key = `${at.at}|${W}`;
  const zoom = d3.zoom().scaleExtent([1, 16]).translateExtent([[-W / 2, -H / 2], [W * 1.5, H * 1.5]]).clickDistance(4)
    .filter((ev) => (ev.type === 'wheel' ? ev.ctrlKey || ev.metaKey : !ev.button))
    .on('zoom', (ev) => { show(ev.transform); mapZoom = {key, t: ev.transform}; });
  svg.call(zoom).on('dblclick.zoom', null);
  show(d3.zoomIdentity);
  if (mapZoom.key === key && mapZoom.t) svg.call(zoom.transform, mapZoom.t);

  // Where the map stands, and the way back up.
  const crumbs = el$('nav', null, 'lf-crumbs');
  crumbs.setAttribute('aria-label', 'Map area');
  const steps = [['world', 'World'], ...at.path.map((p) => [p, byId.get(p).name])];
  steps.forEach(([id, name], i) => {
    if (i) crumbs.append(el$('span', '›', 'lf-muted'));
    if (id === at.at || (id === 'world' && !node)) { crumbs.append(el$('b', name)); return; }
    const b = el$('button', name, 'lf-link'); b.type = 'button';
    b.addEventListener('click', () => dash.setParams({map_at: id}));
    crumbs.append(b);
  });
  if (!at.auto) {
    const b = el$('button', 'Fit to the businesses', 'lf-link'); b.type = 'button';
    b.addEventListener('click', () => dash.setParams({map_at: ''}));
    crumbs.append(el$('span', '·', 'lf-muted'), b);
  }
  // Zoom buttons over the map's corner.
  const ctl = el$('div', null, 'lf-mapctl');
  [['+', 'Zoom in', () => svg.transition().duration(200).call(zoom.scaleBy, 1.6)],
    ['−', 'Zoom out', () => svg.transition().duration(200).call(zoom.scaleBy, 1 / 1.6)],
    ['⤢', 'Fit the map', () => svg.transition().duration(200).call(zoom.transform, d3.zoomIdentity)]].forEach(([s, label, fn]) => {
    const b = el$('button', s); b.type = 'button'; b.title = label; b.setAttribute('aria-label', label);
    b.addEventListener('click', fn);
    ctl.append(b);
  });
  // The shading key sits above the map, outside the drawing area, so it never covers a place.
  const isShare = metric === 'yes_share';
  const name = {businesses: 'businesses shown', yes: 'yes leads', yes_share: 'yes share'}[metric] || metric;
  const mkey = el$('div', null, 'lf-mapkey');
  const step = (op) => { const s = el$('span', null, 'lf-step'); s.style.background = C(0); s.style.opacity = op; return s; };
  const none = el$('span', null, 'lf-step'); none.style.background = 'var(--cds-chart-grid)';
  mkey.append(el$('span', `Shading: ${name} per ${at.child_kind || 'area'}`), none, el$('span', 'none'),
    el$('span', isShare ? fmt.pct(0) : '1'), ...d3.range(5).map((i) => step(0.12 + 0.78 * (i + 1) / 5)),
    el$('span', isShare ? fmt.pct(max) : fmt.int(max)), el$('span', `Circles: towns, up to ${fmt.int(rmax)} businesses`, 'lf-muted'));
  const stage = el$('div', null, 'lf-stage');
  stage.append(svg.node(), ctl);
  el.prepend(crumbs, mkey, stage);
});

dash.draw('mapCaption', (el) => {
  const d = dash.data('mapAt');
  if (d.status !== 'ok' || !d.data) { el.textContent = '—'; return; }
  const s = d.data[0];
  const where = s.at === 'world' ? 'on the map' : `in ${/^United /.test(s.name) ? 'the ' : ''}${s.name}`;
  el.textContent = `${fmt.int(s.in_view)} of ${fmt.int(s.shown)} locations shown are ${where}`
    + (s.from_area ? `, ${fmt.int(s.from_area)} of them placed by the town their agent searched (no address found)` : '') + '. '
    + (s.outside ? `Elsewhere: ${s.elsewhere}. ` : '') + (s.unplaced ? `${fmt.int(s.unplaced)} have no usable location.` : '');
});

dash.draw('leadGroupRows', (tb) => {
  const d = dash.data('leadGroups');
  tb.replaceChildren();
  if (d.status !== 'ok') return;
  markHead(tb);
  const on = new Set(parseF(P().lead_f).map(([f, v]) => f + '=' + v));
  sortRows(d.data, 'lead-group-table', (r, f) => (f === 'group' ? (r.group === '' ? '' : r.label) : r[f])).forEach((r) => {
    const tr = el$('tr', null, 'lf-click' + (on.has(r.by + '=' + r.group) ? ' lf-on' : ''));
    tr.dataset.key = r.group;
    tr.append(td(r.label, null, 'lf-l'), td(r.businesses, 'int'), td(r.locations, 'int'), td(r.yes, 'int'), td(r.yes_share, 'pct'), td(r.with_email, 'int'), td(r.with_phone, 'int'),
      td(r.with_contact, 'int'), td(r.with_contact_page, 'int'), td(r.with_request_form, 'int'));
    tr.addEventListener('click', () => toggleF('lead', r.by, r.group));
    tb.append(tr);
  });
});

// ---------- the Leads table: one row per location, or one line per business with its locations behind ▸ ----------

const isBiz = () => P().lead_rows === 'biz';
const locId = (r) => (r.id || '') + '|' + (r.location_key || '');
const fromWhere = (l) => {
  const of = String(l.location_of || '');
  return of.startsWith(l.business_key + '|') ? of.slice(l.business_key.length + 1).split('|').filter(Boolean).join(', ') : of;
};
// Long text sits in a block with a width cap inside its cell, since a width on a table cell does nothing: w is r (reason),
// m (notes, other contacts, pages read) or s (contact). With clamp it stops at four lines, in the main tables and the locations under a business.
function capCell(v, w, clamp) {
  const c = el$('td', null, 'lf-l'), b = el$('div', null, `lf-cap lf-${w}` + (clamp ? ' lf-clamp' : ''));
  if (Array.isArray(v)) b.append(...v); else if (!empty(v)) b.textContent = v;
  if (!b.textContent) { c.textContent = '—'; return c; }
  c.append(b);
  return c;
}
// "more" under each text the four-line stop cut short: measured once the rows are in the page, or judged by its length while the table is hidden.
function addMore(tb) {
  fitEmails(tb);
  const cut = [...tb.querySelectorAll('.lf-clamp')].filter((b) => !b.nextSibling
    && (b.clientHeight ? b.scrollHeight > b.clientHeight + 1
      : b.textContent.length > (b.closest('.lf-why') ? 520 : (b.classList.contains('lf-r') ? 190 : b.classList.contains('lf-s') ? 110 : 155) * (b.closest('.lf-sub') ? 0.6 : 1))));
  cut.forEach((b) => {
    const more = el$('button', 'more', 'lf-link'); more.type = 'button';
    more.addEventListener('click', () => { more.textContent = b.classList.toggle('lf-clamp') ? 'more' : 'less'; });
    b.after(more);
  });
}
// A locations table wider than its box first lets its emails break after the @; past that, the box scrolls sideways.
function fitEmails(root) {
  const wide = [...root.querySelectorAll('.lf-subbox')].filter((b) => b.clientWidth && b.scrollWidth > b.clientWidth + 1);
  wide.forEach((b) => b.querySelector('table').classList.add('lf-tight'));
}
// A long list draws ROW_STEP rows at a time; its last row offers the next ones. add(from) appends rows from there on.
const ROW_STEP = 500;
function addRows(tb, rows, rowOf) {
  const add = (from) => {
    rows.slice(from, from + ROW_STEP).forEach((r, i) => tb.append(...rowOf(r, from + i)));
    const next = from + ROW_STEP;
    if (next < rows.length) {
      const tr = el$('tr'), c = el$('td', null, 'lf-l'), b = el$('button', `Show ${fmt.int(Math.min(ROW_STEP, rows.length - next))} more`, 'lf-btn');
      c.colSpan = tb.parentElement.querySelectorAll(':scope > thead th').length || 1; b.type = 'button';
      b.addEventListener('click', () => { tr.remove(); add(next); });
      c.append(b, el$('span', ` ${fmt.int(next)} of ${fmt.int(rows.length)} rows drawn`, 'lf-muted'));
      tr.append(c); tb.append(tr);
    }
    addMore(tb);
  };
  add(0);
}
const reads = (l) => String(l.sources || '').split(/\s+/).filter(Boolean).flatMap((u, k) => (k ? [' ', link(u)] : [link(u)]));
const contactOf = (l) => [l.contact, l.contact_title].filter((x) => !empty(x)).join(', ');
const nameIn = (c, name, site) => c.append(/\./.test(site || '') && !/\s/.test(site) ? link('https://' + site.replace(/^https?:\/\//, ''), name) : name || '—');
// A location's decision; with more than one search, each search's, one a line.
function decCell(l, named, sub) {
  const c = el$('td', null, sub ? 'lf-l' : 'lf-l lf-nw');
  if (!named) { c.textContent = l.decision || '—'; c.classList.toggle('lf-yes', l.decision === 'yes'); return c; }
  l.decs.forEach((d) => {
    const t = el$('div', null, 'lf-tag' + (d.decision === 'yes' ? ' lf-yes' : ''));
    t.append(el$('span', d.search + ':'), ' ', el$('span', d.decision + (d.level ? ' ' + d.level : '')));
    c.append(t);
  });
  return c;
}
// An email stays on one line; in a locations table too wide for its box it may break after its @ (see fitEmails).
function emailCell(v) {
  const c = el$('td', null, 'lf-l lf-nw lf-em');
  if (empty(v)) { c.textContent = '—'; return c; }
  String(v).split(/\s+/).filter(Boolean).forEach((e, k) => {
    const at = e.indexOf('@') + 1;
    if (k) c.append(' ');
    c.append(...(at ? [el$('span', e.slice(0, at), 'lf-nw'), el$('wbr'), el$('span', e.slice(at), 'lf-nw')] : [el$('span', e, 'lf-nw')]));
  });
  return c;
}
function viaCell(l) {
  const c = el$('td', empty(l.found_via) ? '—' : VIA[l.found_via] || l.found_via, 'lf-l');
  if (!empty(l.location_of)) c.append(el$('span', ` from ${fromWhere(l)}`, 'lf-muted'));
  return c;
}
function workCell(key, status, notes, name) {
  const c = el$('td', null, 'lf-l lf-nw'), pen = el$('button', '✎', 'lf-disc lf-pen'); pen.type = 'button';
  pen.setAttribute('aria-label', `Status and notes for ${name}`);
  pen.addEventListener('click', () => openWork(key, status, notes));
  c.append(pen, empty(status) ? '—' : status);
  return c;
}
// Each draw shows its table's box only in its own view, and draws nothing in the other.
const inView = (tb, biz) => { const box = tb.closest('.lf-rows'); if (box) box.hidden = isBiz() !== biz; return isBiz() === biz; };

// Locations: one row each, with every column, in the order picked.
dash.draw('locRows', (tb) => {
  const view = dash.data('leadView'), all = dash.data('leadsx');
  tb.replaceChildren();
  if (!inView(tb, false) || view.status !== 'ok' || all.status !== 'ok') return;
  markHead(tb);
  tb.closest('table').classList.toggle('lf-multi', META.runs.size > 1);
  const named = META.searches.length > 1, found = d3.rollup(all.data, (v) => v.length, (r) => r.business_key);
  const get = (r, f) => (f === 'method' ? METHOD[r.method] || r.method : f === 'found_via' ? VIA[r.found_via] || r.found_via
    : f === 'runs' ? r.runs.length : f === 'locations_label' ? found.get(r.business_key) : r[f]);
  addRows(tb, sortRows(view.data, 'loc-table', get), (l) => {
    const tr = el$('tr'); tr.dataset.key = encodeURIComponent(locId(l));
    const name = el$('td', null, 'lf-l lf-biz'), n = found.get(l.business_key);
    nameIn(name, l.name, l.website);
    tr.append(name, decCell(l, named), workCell(l.business_key, l.status, l.notes, l.name), capCell(l.notes, 'm', true), td(l.city, null, 'lf-l'), td(l.county, null, 'lf-l'),
      td(l.state, null, 'lf-l'), td(l.email, null, 'lf-l'), td(l.phone, null, 'lf-l'), capCell(contactOf(l), 's', true), linkCell(l.contact_page), linkCell(l.contact_form),
      linkCell(l.request_form), capCell(l.other_contacts, 'm', true), td(l.level), td(l.store_type, null, 'lf-l'), td(empty(l.locations_total) ? n : `${n} / ${l.locations_total}`),
      td(METHOD[l.method] || l.method, null, 'lf-l'), viaCell(l), td(l.found_by, null, 'lf-l'), td(l.found_at ? fmt.time(l.found_at) : '', null, 'lf-l'), td(l.model_effort, null, 'lf-l'),
      td(l.times_found), td(l.runs.map(runLabel).join(' · '), null, 'lf-l lf-runcol'), capCell(reads(l), 'm', true), capCell(l.reason, 'r', true));
    return [tr];
  });
});

// Group by business: one line each, and under it, behind its button, every location found: shown ones first in the
// usual order, then those your filters leave out, greyed. Open businesses stay open as the table redraws.
const openBiz = new Set();
const bizGet = (r, f) => (f === 'method' ? METHOD[r.method] || r.method : f === 'locations_label' ? r.locations_found : r[f]);
function drawBiz(tb) {
  const d = dash.data('leadBiz'), all = dash.data('leadsx'), view = dash.data('leadView');
  tb.replaceChildren();
  if (!inView(tb, true) || d.status !== 'ok' || all.status !== 'ok' || view.status !== 'ok') return;
  markHead(tb);
  const table = tb.closest('table');
  const span = table ? [...table.querySelectorAll('thead th')].filter((th) => th.closest('table') === table).length : 1;
  const byKey = d3.group(all.data, (r) => r.business_key);
  const shownIds = new Set(view.data.map(locId));
  const named = META.searches.length > 1;
  // The locations sit in a box as wide as the table's visible part, which stays in view as the table scrolls sideways.
  const detail = (r, locs, id) => {
    const tr = el$('tr', null, 'lf-detail'); tr.id = id;
    const cell = el$('td', null, 'lf-l'); cell.colSpan = span;
    const box = el$('div', null, 'lf-subbox');
    const nShown = locs.filter((l) => shownIds.has(locId(l))).length;
    box.append(el$('p', [`${fmt.int(locs.length)} ${locs.length === 1 ? 'location' : 'locations'} found`,
      empty(r.locations_total) ? 'how many the business has is not known' : `the business has ${fmt.int(r.locations_total)}`,
      nShown < locs.length ? `${fmt.int(nShown)} match your filters; the others are greyed` : ''].filter(Boolean).join('; ') + '.', 'lf-muted'));
    const sub = el$('table', null, 'lf-sub');
    document.querySelectorAll('template#lf-loc-head').forEach((tpl) => { if (!sub.tHead) sub.append(tpl.content.cloneNode(true)); });
    const body = el$('tbody');
    const cols = sub.tHead ? sub.tHead.rows[0].cells.length : 1;
    locs.slice().sort((a, b) => shownIds.has(locId(b)) - shownIds.has(locId(a))).forEach((l) => {
      const out = shownIds.has(locId(l)) ? '' : ' lf-out', row = el$('tr', null, (empty(l.reason) ? '' : 'lf-fact') + out);
      row.append(td([l.city, l.state].filter((x) => !empty(x)).join(', '), null, 'lf-l'), decCell(l, named, true), td(l.level),
        td(l.phone, null, 'lf-l lf-nw'), emailCell(l.email), capCell(contactOf(l), 's', true), linkCell(l.contact_page), linkCell(l.contact_form), linkCell(l.request_form),
        capCell(l.other_contacts, 'm', true), viaCell(l), td([l.found_by, l.found_at ? fmt.time(l.found_at) : ''].filter((x) => !empty(x)).join(' · '), null, 'lf-l lf-nw'),
        capCell(reads(l), 'm', true));
      body.append(row);
      // The reason gets a line of its own across the whole table, so it reads at full width and stops at four lines.
      if (empty(l.reason)) return;
      const why = el$('tr', null, 'lf-why' + out), c = capCell([el$('span', 'Reason ', 'lf-muted'), l.reason], 'r', true);
      c.colSpan = cols;
      why.append(c);
      body.append(why);
    });
    sub.append(body);
    box.append(sub);
    cell.append(box);
    tr.append(cell);
    return tr;
  };
  addRows(tb, sortRows(d.data, 'lead-table', bizGet), (r, i) => {
    const locs = (byKey.get(r.key) || []).slice().sort(bestFirst);
    const tr = el$('tr'); tr.dataset.key = encodeURIComponent(r.key);
    const id = 'lf-locs-' + i, open = openBiz.has(r.key);
    const name = el$('td', null, 'lf-l lf-biz');
    const btn = el$('button', open ? '▾' : '▸', 'lf-disc'); btn.type = 'button';
    btn.setAttribute('aria-expanded', String(open)); btn.setAttribute('aria-controls', id);
    btn.setAttribute('aria-label', `${locs.length === 1 ? 'The location' : `All ${locs.length} locations`} of ${r.name}`);
    btn.addEventListener('click', () => {
      const now = btn.getAttribute('aria-expanded') !== 'true';
      if (now) { openBiz.add(r.key); const x = detail(r, locs, id); tr.after(x); addMore(x); } else { openBiz.delete(r.key); const x = document.getElementById(id); if (x) x.remove(); }
      btn.setAttribute('aria-expanded', String(now)); btn.textContent = now ? '▾' : '▸';
    });
    name.append(btn);
    nameIn(name, r.name, r.website);
    const tags = el$('td', null, 'lf-l lf-nw');
    decisionTags(locs, named).forEach((t, k) => {
      if (k) tags.append(' · ');
      tags.append(el$('span', t.text, 'lf-tag' + (t.yes ? ' lf-yes' : '')));
    });
    const town = el$('td', empty(r.city) ? '—' : r.city, 'lf-l');
    if (r.towns > 1) town.append(el$('span', ` +${r.towns - 1}`, 'lf-muted'));
    tr.append(name, tags, workCell(r.key, r.status, r.notes, r.name), capCell(r.notes, 'm', true), td(r.locations_label, null, 'lf-nw'), td(r.email, null, 'lf-l'), td(r.phone, null, 'lf-l lf-nw'), linkCell(r.contact_page), linkCell(r.request_form),
      td(r.contact, null, 'lf-l'), td(r.level), td(r.store_type, null, 'lf-l'), town, td(r.county, null, 'lf-l'), td(r.state, null, 'lf-l'),
      td(METHOD[r.method] || r.method, null, 'lf-l'), td(r.found_by, null, 'lf-l'), td(r.found_at ? fmt.time(r.found_at) : '', null, 'lf-l lf-nw'), td(r.model_effort, null, 'lf-l'),
      td(r.times_found), capCell(r.reason, 'r', true));
    return open ? [tr, detail(r, locs, id)] : [tr];
  });
}
dash.draw('leadRows', drawBiz);

// Open all opens the businesses shown, OPEN_MAX at a time so a long list stays quick, and says how many stay closed; Close all closes every one.
const OPEN_MAX = 100;
let openNote = '';
function openAll(on) {
  const d = dash.data('leadBiz');
  openNote = '';
  if (!on) openBiz.clear();
  else if (d.status === 'ok') {
    const keys = sortRows(d.data, 'lead-table', bizGet).map((r) => r.key), shut = keys.filter((k) => !openBiz.has(k));
    shut.slice(0, OPEN_MAX).forEach((k) => openBiz.add(k));
    const left = shut.length - OPEN_MAX;
    if (left > 0) openNote = `Opened ${fmt.int(keys.length - left)} of the ${fmt.int(keys.length)} businesses shown; ${fmt.int(left)} more stay closed. Press Open all again for the next ${fmt.int(Math.min(OPEN_MAX, left))}.`;
  }
  document.querySelectorAll('[data-draw="leadRows"]').forEach(drawBiz);
  document.querySelectorAll('[data-draw="openCtl"]').forEach((el) => drawOpenCtl(el, true));
}
function drawOpenCtl(el, keep) {
  if (!keep) openNote = '';
  el.replaceChildren();
  if (!isBiz()) return;
  [['Open all', true], ['Close all', false]].forEach(([t, on]) => { const b = el$('button', t, 'lf-btn'); b.type = 'button'; b.addEventListener('click', () => openAll(on)); el.append(b); });
  if (openNote) el.append(el$('span', openNote, 'lf-muted'));
}
dash.draw('openCtl', (el) => drawOpenCtl(el));

// Status and notes: ✎ on a business opens the form above the table, which stands outside every drawing, since a
// save redraws them. Saved for everyone who can open the dashboard; only its editors can save.
let workKey = '';
const workId = (key) => String(key).replace(/[^A-Za-z0-9_.:@+-]/gu, (c) => '~' + c.codePointAt(0).toString(16) + '~');
function openWork(key, status, notes) {
  workKey = key;
  document.querySelectorAll('#lead-work').forEach((f) => { f.hidden = false; f.scrollIntoView({block: 'nearest'}); });
  document.querySelectorAll('#lead-work-status').forEach((x) => { x.value = status || ''; });
  document.querySelectorAll('#lead-work-notes').forEach((x) => { x.value = notes || ''; x.focus(); });
  document.querySelectorAll('#lead-work-saved, #lead-work-unsaved').forEach((p) => { p.hidden = true; });
  dash.draw('workName');
}
dash.draw('workName', (el) => {
  const d = dash.data('leadBiz');
  const r = d.status === 'ok' ? d.data.find((x) => x.key === workKey) : null;
  el.textContent = r ? r.name : '—';
});
document.querySelectorAll('#lead-work').forEach((form) => {
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!workKey) return;
    const value = (sel) => ((form.querySelector(sel) || {}).value || '').trim();
    let saved = true;
    try {
      const db = await claude.use('db');
      await db.doc(`data/worked/${workId(workKey)}`).set({key: workKey, status: value('#lead-work-status'), notes: value('#lead-work-notes'),
        updated_at: new Date().toISOString().replace(/\.\d+Z$/, 'Z')});
    } catch { saved = false; }
    form.querySelectorAll('#lead-work-unsaved').forEach((p) => { p.hidden = saved; });
    form.querySelectorAll('#lead-work-saved').forEach((p) => { p.hidden = !saved; });
  });
  form.querySelectorAll('#lead-work-close').forEach((b) => b.addEventListener('click', () => { form.hidden = true; workKey = ''; }));
});

// ---------- the agent tables' columns (the sort row names them too) ----------

function agentColumns(sample) {
  return [
    {f: 'agent', l: 'Agent', k: null, c: 'lf-l'}, {f: 'profile', l: 'Model · effort', k: null, c: 'lf-l'}, {f: 'place', l: 'Search area', k: null, c: 'lf-l'},
    {f: 'status', l: 'Status', k: null, c: 'lf-l'}, {f: 'store_type', l: 'Store type', k: null, c: 'lf-l cs ov'},
    {f: 'minutes', l: 'Minutes', k: 'one', c: 'cs ov tok'}, {f: 'checked', l: 'Checked', k: 'int', c: 'cs ov'}, {f: 'yes', l: 'Yes', k: 'int', c: 'cs ov'},
    {f: 'tool_calls', l: 'Tool calls', k: 'int', c: 'cs ov tool'}, {f: 'turns', l: 'Turns', k: 'int', c: 'cs tok'},
    {f: 'input_tokens', l: 'Input', k: 'int', c: 'cs tok'}, {f: 'cache_write_tokens', l: 'Cache write', k: 'int', c: 'cs tok'},
    {f: 'cache_read_tokens', l: 'Cache read', k: 'int', c: 'cs tok'}, {f: 'output_tokens', l: 'Output', k: 'int', c: 'cs tok'},
    {f: 'total_tokens', l: 'Total tokens', k: 'int', c: 'cs ov tok'}, {f: 'context_at_end', l: 'Context at end', k: 'int', c: 'cs tok'},
    {f: 'cost_usd', l: 'Cost', k: 'usd3', c: 'cs ov tok'},
    ...toolCols(sample).map((col) => ({f: col, l: col.slice(7), k: 'int', c: 'cs tool'})),
    {f: 'budget_used_pct', l: 'Budget used', k: 'pct', c: 'cs ov'}, {f: 'stopped', l: 'How it stopped', k: null, c: 'lf-l cs ov'},
    {f: 'note', l: 'Note', k: null, c: 'lf-wide cs ov'},
  ];
}
function groupColumns(sample, byLabel) {
  return [
    {f: 'group', l: byLabel, k: null, c: 'lf-l'}, {f: 'agents', l: 'Agents', k: 'int', c: ''},
    {f: 'checked', l: 'Checked', k: 'int', c: 'cs ov'}, {f: 'yes', l: 'Yes', k: 'int', c: 'cs ov'}, {f: 'yes_rate', l: 'Yes rate', k: 'pct', c: 'cs ov'},
    {f: 'minutes_total', l: 'Agent-minutes', k: 'one', c: 'cs ov tok'}, {f: 'minutes_avg', l: 'Minutes each', k: 'one', c: 'cs ov'},
    {f: 'tool_calls', l: 'Tool calls', k: 'int', c: 'cs ov tool'}, {f: 'calls_per_agent', l: 'Calls each', k: 'one', c: 'cs ov tool'},
    {f: 'total_tokens', l: 'Total tokens', k: 'short', c: 'cs ov tok'}, {f: 'tokens_per_yes', l: 'Tokens per yes', k: 'short', c: 'cs ov tok'},
    {f: 'cost_usd', l: 'Cost', k: 'usd', c: 'cs ov tok'}, {f: 'cost_per_yes', l: 'Cost per yes', k: 'usd3', c: 'cs ov tok'},
    {f: 'input_tokens', l: 'Input', k: 'short', c: 'cs tok'}, {f: 'cache_write_tokens', l: 'Cache write', k: 'short', c: 'cs tok'},
    {f: 'cache_read_tokens', l: 'Cache read', k: 'short', c: 'cs tok'}, {f: 'output_tokens', l: 'Output', k: 'short', c: 'cs tok'},
    {f: 'tokens_per_agent', l: 'Tokens each', k: 'short', c: 'cs tok'},
    ...toolCols(sample).map((col) => ({f: col, l: col.slice(7), k: 'int', c: 'cs tool'})),
  ];
}
function head(tr, cols) {
  tr.append(...cols.map((c) => { const th = el$('th', c.l, c.c.replace('lf-wide', 'lf-l') || null); th.dataset.field = c.f; return th; }));
}
const groupByLabel = (by) => fieldLabel('agent', by);

// Part 3 (app-3.js) draws the rest with these: each script runs in its own scope.
window.leadDashPart2 = {SORT_PARAM, sortKeys, setSort, sortRows, markHead, sortNote, isBiz, agentColumns, groupColumns, head, groupByLabel};
