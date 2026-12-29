// Lead search run dashboard, part 3 of 3: the run's health, the runs it joins, the agent tables and the page
// controls. Parts 1 (app-1.js) and 2 (app-2.js) hand their names over on window: each script runs in its own scope.
const {P, parseF, toggleF, anyOf, sum, share, toolCols, METHOD, VIA, bestFirst, decisionTags, META, NS, fieldsOf, fieldLabel, valueLabel, runLabel, runNow, picked, fmt, C, KIND_COLOR, el$, empty, load, profileColors, seriesColors, tip, tipAt, frame, vline, hover, bars, td, link, linkCell} = window.leadDashPart1;
const {SORT_PARAM, sortKeys, setSort, sortRows, markHead, sortNote, isBiz, agentColumns, groupColumns, head, groupByLabel} = window.leadDashPart2;

// ---------- drawings: run health ----------

dash.draw('tokenSplit', (el) => {
  const got = load(el, ['headline', 'byProfile', 'agentsx', 'prices']);
  if (!got) return;
  const [[h], profiles, agents, prices] = got;
  const price = prices[0] || {};
  const kinds = [['input', 'input_tokens', 'input_per_agent', C(3)], ['cache write', 'cache_write_tokens', 'cache_write_per_agent', C(4)],
    ['cache read', 'cache_read_tokens', 'cache_read_per_agent', C(2)], ['output', 'output_tokens', 'output_per_agent', C(6)]];
  const priceOf = {input: price.input, 'cache write': price.cache_write, 'cache read': price.cache_read, output: price.output};
  const browserAgents = agents.filter((a) => a.kind !== 'web search');
  const nb = browserAgents.length || 1;
  const rows = [
    ...profiles.map((p) => ({label: p.profile + ' (per agent)', vals: kinds.map((k) => p[k[2]])})),
    {label: 'browser (per agent)', vals: kinds.map((k) => sum(browserAgents, k[1]) / nb)},
  ];
  const max = d3.max(rows, (r) => d3.sum(r.vals)) || 1;
  const t = tip(el);
  const totalLine = el$('p', null, 'lf-muted');
  totalLine.textContent = 'Whole run: ' + kinds.map((k) => `${fmt.short(h[k[1]])} ${k[0]} (${fmt.pct(share(h[k[1]], h.total_tokens))})`).join(' · ');
  const box = el$('div', null, 'lf-bars');
  rows.forEach((r) => {
    const line = el$('div', null, 'lf-bar');
    const track = el$('span', null, 'lf-track');
    r.vals.forEach((v, i) => {
      const s = el$('span'); s.style.width = (100 * v / max) + '%'; s.style.background = kinds[i][3];
      s.addEventListener('pointermove', (ev) => tipAt(t, el, ev, [r.label, `${kinds[i][0]}: ${fmt.int(v)} tokens`,
        empty(priceOf[kinds[i][0]]) ? '' : `about ${fmt.usd3(v * priceOf[kinds[i][0]] / 1e6)}`]));
      s.addEventListener('pointerleave', () => { t.hidden = true; });
      track.append(s);
    });
    line.append(el$('span', r.label), track, el$('span', fmt.short(d3.sum(r.vals))));
    box.append(line);
  });
  el.prepend(totalLine, box);
});

dash.draw('conc', (el) => {
  const got = load(el, ['concView', 'dips', 'run', 'byProfile']);
  if (!got) return;
  const [rows, dips, runs] = got, run = runNow(runs);
  if (!rows.length) { el.replaceChildren(el$('p', 'No agents yet.', 'lf-muted')); return; }
  const view = rows[0].view;
  const colors = profileColors();
  const keys = Object.keys(rows[0]).filter((k) => !['t_s', 'minute', 'view', 'limit'].includes(k));
  const H = 240, m = {t: 22, r: 16, b: 26, l: 34};
  const end = rows[rows.length - 1].minute;
  const top = Math.max(d3.max(rows, (r) => r.limit), d3.max(rows, (r) => d3.sum(keys, (k) => r[k])));
  const what = {all: 'all agents against the slot limit', web: 'web-search agents against the slots left after browser agents', browser: 'browser agents against the browser slot limit'}[view];
  const {x, y, svg} = frame(el, H, m, end, top + 1, `Agents running at once over ${fmt.one(end)} minutes: ${what}`);
  if (view !== 'browser') {
    dips.forEach((d) => svg.append('rect').attr('x', x(d.from_min)).attr('width', x(d.to_min) - x(d.from_min)).attr('y', m.t).attr('height', H - m.t - m.b)
      .style('fill', 'var(--color-warn)').style('opacity', 0.15));
  }
  svg.append('g').selectAll('path').data(d3.stack().keys(keys)(rows)).join('path')
    .attr('d', d3.area().curve(d3.curveStepAfter).x((p) => x(p.data.minute)).y0((p) => y(p[0])).y1((p) => y(p[1])))
    .style('fill', (s) => colors.get(s.key) || C(6));
  svg.append('path').datum(rows).attr('class', 'lf-limit')
    .attr('d', d3.line().curve(d3.curveStepAfter).x((r) => x(r.minute)).y((r) => y(r.limit)));
  svg.append('text').attr('x', m.l + 4).attr('y', 12).text(`${what}; shaded: below half the slots`.replace(view === 'browser' ? '; shaded: below half the slots' : '', ''));
  // Label the limit where it changes; when it changes often (web search: slots left after browser agents), only at the end.
  const changes = rows.filter((r, i) => i === 0 || r.limit !== rows[i - 1].limit);
  const labelled = changes.length <= 6 ? changes : [rows[rows.length - 1]];
  labelled.forEach((r, i) => {
    const atEnd = labelled.length === 1 || i === labelled.length - 1 && x(end) - x(r.minute) < 60;
    svg.append('text').attr('class', 'lf-limit-t').attr('x', atEnd ? x(end) : x(r.minute) + 3).attr('y', y(r.limit) - 5)
      .attr('text-anchor', atEnd ? 'end' : 'start').text(`limit ${r.limit}`);
  });
  if (!empty(run.rate_limit_at_s)) vline(svg, x, m, H, +run.rate_limit_at_s / 60, 'rate limited');
  hover(svg, el, x, m, H, rows, (r) => r.minute, (r) => [`Minute ${fmt.one(r.minute)}`,
    ...keys.map((k) => `${k === 'browser' ? 'browser agents' : k}: ${r[k]}`), `running: ${d3.sum(keys, (k) => r[k])} of a limit of ${r.limit}`]);
  el.prepend(svg.node());
});

dash.draw('activity', (el) => {
  const got = load(el, ['activity', 'run', 'byProfile']);
  if (!got) return;
  const [all, runs] = got, rows = picked(all, runs), run = runNow(runs);
  const keys = ['searches', 'reads_ok', 'reads_refused', 'browser_reads'];
  const names = {searches: 'web searches', reads_ok: 'pages read', reads_refused: 'pages refused', browser_reads: 'browser reads'};
  const color = {searches: C(3), reads_ok: C(4), reads_refused: 'var(--color-bad)', browser_reads: C(5)};
  const data = rows.map((r) => ({...Object.fromEntries(keys.map((k) => [k, +r[k] || 0])), minute: +r.minute}));
  const H = 220, m = {t: 16, r: 16, b: 26, l: 34};
  const end = d3.max(data, (r) => r.minute) + 0.5;
  const {x, y, svg} = frame(el, H, m, end, d3.max(data, (r) => d3.sum(keys, (k) => r[k])) || 1, 'Web searches, page reads, refused pages and browser reads in each 30-second step');
  const bw = Math.max(1, x(0.5) - x(0) - 1);
  svg.append('g').selectAll('g').data(d3.stack().keys(keys)(data)).join('g').style('fill', (s) => color[s.key])
    .selectAll('rect').data((s) => s).join('rect')
    .attr('x', (p) => x(p.data.minute)).attr('width', bw).attr('y', (p) => y(p[1])).attr('height', (p) => Math.max(0, y(p[0]) - y(p[1])));
  if (!empty(run.rate_limit_at_s)) vline(svg, x, m, H, +run.rate_limit_at_s / 60, 'rate limited');
  hover(svg, el, x, m, H, data, (r) => r.minute, (r) => [`Minute ${fmt.one(r.minute)} to ${fmt.one(r.minute + 0.5)}`, ...keys.map((k) => `${names[k]}: ${r[k]}`)]);
  el.prepend(svg.node());
});

dash.draw('decisions', (el) => {
  const got = load(el, ['decView', 'byProfile']);
  if (!got) return;
  const [rows] = got;
  if (!rows.length) { el.replaceChildren(el$('p', 'No decisions yet.', 'lf-muted')); return; }
  const {dec_by: by, dec_measure: measure} = P();
  const keys = Object.keys(rows[0]).filter((k) => k !== 'minute' && !k.startsWith('all|'));
  const vsAll = measure === 'yes' && by !== 'decision';
  const colors = seriesColors(by, keys);
  const isShare = measure === 'share';
  const H = 240, m = {t: 16, r: vsAll ? 150 : 120, b: 26, l: 38};
  const end = d3.max(rows, (r) => r.minute) || 1;
  const cols = vsAll ? [...keys, ...keys.map((k) => 'all|' + k)] : keys;
  const top = isShare ? 100 : d3.max(rows, (r) => d3.max(cols, (k) => r[k])) || 1;
  const {x, y, svg} = frame(el, H, m, end, top, `Running ${isShare ? 'yes share' : vsAll ? 'yes decisions (solid) against all decisions (dotted)' : 'decisions'} split by ${by.replace('_', ' ')}`,
    isShare ? (d) => d + '%' : null);
  const lastOf = (k) => { for (let i = rows.length - 1; i >= 0; i--) if (!empty(rows[i][k])) return rows[i]; return null; };
  const ends = [];
  cols.forEach((c) => {
    const dotted = c.startsWith('all|'), k = dotted ? c.slice(4) : c;
    svg.append('path').datum(rows.filter((r) => !empty(r[c]))).attr('d', d3.line().x((r) => x(r.minute)).y((r) => y(r[c])))
      .style('fill', 'none').style('stroke', colors.get(k)).style('stroke-width', dotted ? 1.5 : 2).style('stroke-dasharray', dotted ? '4 3' : null);
    const l = lastOf(c);
    if (l) ends.push({k, y: y(l[c]), text: isShare ? `${fmt.pct(l[c])} ${k}` : dotted ? `${fmt.int(l[c])} decided` : vsAll ? `${fmt.int(l[c])} yes · ${k}` : `${fmt.int(l[c])} ${k}`});
  });
  ends.sort((a, b) => a.y - b.y).forEach((e, i, arr) => { if (i && e.y - arr[i - 1].y < 12) e.y = arr[i - 1].y + 12; });
  ends.forEach((e) => svg.append('text').attr('x', x(end) + 4).attr('y', e.y + 4).style('fill', colors.get(e.k)).text(e.text));
  hover(svg, el, x, m, H, rows, (r) => r.minute, (r) => [`Minute ${fmt.one(r.minute)}`, ...keys.map((k) => (empty(r[k]) ? `${k}: —`
    : isShare ? `${k}: ${fmt.pct(r[k])}` : vsAll ? `${k}: ${r[k]} yes of ${r['all|' + k]} decided (${fmt.pct(share(r[k], r['all|' + k]) || 0)})` : `${k}: ${r[k]}`))]);
  el.prepend(svg.node());
});

dash.draw('toolBars', (el) => {
  const got = load(el, ['toolTotals']);
  if (!got) return;
  const per = P().tool_per === 'agent';
  const v = (r) => (per ? r.per_agent : r.calls);
  const each = (x) => (x > 0 && x < 0.1 ? '<0.1' : fmt.one(x));
  bars(el, got[0], (r) => `${r.tool} · ${fmt.pct(r.share)}`, (r) => [[v(r), KIND_COLOR[r.kind]()]], v, per ? each : fmt.int,
    (r) => `${r.tool}: ${fmt.int(r.calls)} calls, ${each(r.per_agent)} per agent; ${r.agents} of ${r.agents_in_view} agents used it`);
});

dash.draw('browserQ', (el) => {
  const got = load(el, ['browser_queue', 'activity', 'run', 'byProfile']);
  if (!got) return;
  const [q, a, runs] = got, queue = picked(q, runs), act = picked(a, runs);
  const readAt = new Map(act.map((r) => [+r.minute, +r.browser_reads || 0]));
  let sent = 0, read = 0;
  const data = queue.map((r) => ({minute: +r.minute, sent: (sent += +r.queued || 0), read: (read += readAt.get(+r.minute) || 0)}));
  const H = 200, m = {t: 16, r: 16, b: 26, l: 34};
  const end = d3.max(data, (r) => r.minute) || 1;
  const {x, y, svg} = frame(el, H, m, end, sent || 1, `Pages sent to the browser, ${sent} in all, against browser reads, ${read} in all`);
  const bc = profileColors().get('browser');
  svg.append('path').datum(data).attr('d', d3.area().x((r) => x(r.minute)).y0((r) => y(r.read)).y1((r) => y(r.sent))).style('fill', bc).style('opacity', 0.15);
  svg.append('path').datum(data).attr('class', 'lf-ref').attr('d', d3.line().x((r) => x(r.minute)).y((r) => y(r.sent))).style('fill', 'none').style('stroke-width', 2);
  svg.append('path').datum(data).attr('d', d3.line().x((r) => x(r.minute)).y((r) => y(r.read))).style('fill', 'none').style('stroke', bc).style('stroke-width', 2);
  hover(svg, el, x, m, H, data, (r) => r.minute, (r) => [`Minute ${fmt.one(r.minute)}`, `sent so far: ${r.sent}`, `browser reads so far: ${r.read}`, `gap: ${r.sent - r.read}`]);
  el.prepend(svg.node());
});

dash.draw('browserOut', (el) => {
  const got = load(el, ['browser_pages', 'run']);
  if (!got) return;
  got[0] = picked(got[0], got[1]);
  const color = {read: 'var(--color-ok)', 'empty page': 'var(--cds-chart-muted)', failed: 'var(--color-bad)', 'blocked again': 'var(--color-warn)', 'being read': C(2), waiting: 'var(--cds-chart-reference)'};
  bars(el, got[0], (r) => r.outcome, (r) => [[+r.pages, color[r.outcome] || 'var(--cds-chart-muted)']], (r) => +r.pages);
});

dash.draw('budget', (el) => {
  const got = load(el, ['budgetUse']);
  if (!got) return;
  const order = ['hit search limit', 'hit read limit', 'stopped early', 'working'];
  const color = {'hit search limit': 'var(--color-warn)', 'hit read limit': 'var(--color-bad)', 'stopped early': 'var(--cds-chart-muted)', working: 'var(--cds-chart-reference)'};
  el.replaceChildren(...d3.groups(got[0], (r) => r.profile).map(([profile, rs]) => {
    const total = d3.sum(rs, (r) => r.agents);
    const sorted = rs.slice().sort((a, b) => order.indexOf(a.stopped) - order.indexOf(b.stopped));
    const box = el$('div', null, 'lf-block');
    const track = el$('div', null, 'lf-track');
    sorted.forEach((r) => { const s = el$('span'); s.style.width = (100 * r.agents / total) + '%'; s.style.background = color[r.stopped] || 'var(--cds-chart-muted)'; track.append(s); });
    box.append(el$('span', profile), track, el$('span', sorted.map((r) => `${r.agents} ${r.stopped}`).join(' · '), 'lf-muted'));
    return box;
  }));
});

dash.draw('mixRows', (tb) => {
  const d = dash.data('byProfile');
  tb.replaceChildren();
  if (d.status !== 'ok') return;
  const best = (f, pick) => pick(d.data.map((r) => r[f]).filter((v) => v != null));
  const hi = {yes_rate: best('yes_rate', d3.max), yes_per_agent: best('yes_per_agent', d3.max), tokens_per_yes: best('tokens_per_yes', d3.min), cost_per_yes: best('cost_per_yes', d3.min)};
  markHead(tb);
  sortRows(d.data, 'mix-table').forEach((r) => {
    const tr = el$('tr'); tr.dataset.key = r.profile;
    const cells = [['profile', null, 'lf-l'], ['agents', 'int'], ['checked', 'int'], ['yes', 'int'], ['yes_rate', 'pct'], ['tokens_per_yes', 'short'],
      ['cost_per_yes', 'usd3'], ['yes_per_agent', 'one'], ['minutes_avg', 'one'], ['calls_per_agent', 'one'], ['tokens_per_agent', 'short'],
      ['output_per_agent', 'short'], ['budget_used_avg', 'pct'], ['hit_limit', 'int']];
    tr.append(...cells.map(([f, k, cls]) => td(r[f], k, [cls, d.data.length > 1 && f in hi && r[f] === hi[f] ? 'lf-best' : ''].filter(Boolean).join(' '))));
    tb.append(tr);
  });
});

// The runs this dashboard joins: a picker every chart on the run tab follows, and a table comparing them. Hidden with one run.
dash.draw('runPick', (el) => {
  const d = dash.data('runCompare');
  el.replaceChildren();
  el.hidden = d.status !== 'ok' || d.data.length < 2;
  if (el.hidden) return;
  const pick = (id) => dash.setParams({run_pick: id});
  const ctl = el$('div', null, 'lf-controls'), lab = el$('label', 'Show the run', 'lf-muted'), sel = el$('select', null, 'dash-select');
  lab.htmlFor = sel.id = 'run-pick';
  d.data.forEach((r) => { const o = el$('option', `${r.label} · ${r.search}`); o.value = r.run_id; o.selected = r.picked === 'yes'; sel.append(o); });
  sel.addEventListener('change', () => pick(sel.value));
  ctl.append(lab, sel, el$('span', 'Every chart and table on this tab shows the run picked; the Leads tab shows every run. Click a row to pick it.', 'lf-muted'));
  const cols = [['label', 'Run started', null, 'lf-l'], ['search', 'Search', null, 'lf-l'], ['role', 'Joined as', null, 'lf-l'], ['minutes', 'Minutes', 'one'], ['agents', 'Agents', 'int'],
    ['businesses_checked', 'Businesses checked', 'int'], ['found', 'Locations found', 'int'], ['first_found', 'Found first', 'int'], ['yes', 'Yes under its search', 'int'],
    ['tokens', 'Tokens', 'short'], ['cost_usd', 'Cost', 'usd']];
  const t = el$('table'), hr = el$('tr'), body = el$('tbody');
  hr.append(...cols.map(([, l, , c]) => el$('th', l, c)));
  t.append(el$('thead'), body); t.tHead.append(hr);
  d.data.forEach((r) => {
    const tr = el$('tr', null, 'lf-click' + (r.picked === 'yes' ? ' lf-on' : ''));
    tr.append(...cols.map(([f, , k, c]) => td(f === 'role' ? (r.role === 'home' ? 'first run' : 'joined') : r[f], k, c)));
    tr.addEventListener('click', () => pick(r.run_id));
    body.append(tr);
  });
  const wrap = el$('div', null, 'lf-wrap'); wrap.append(t);
  el.append(el$('h2', 'Runs joined here'), ctl, wrap);
});

// ---------- drawings: agent explorer ----------


dash.draw('agentHead', (th) => {
  const d = dash.data('agentsx');
  th.replaceChildren();
  if (d.status !== 'ok') return;
  const tr = el$('tr'); head(tr, agentColumns(d.data[0])); th.append(tr);
  markHead(th);
});

dash.draw('agentRows', (tb) => {
  const d = dash.data('agentView'), a = dash.data('agentsx');
  tb.replaceChildren();
  if (d.status !== 'ok' || a.status !== 'ok') return;
  const cols = agentColumns(a.data[0]);
  markHead(tb);
  sortRows(d.data, 'agent-table').forEach((r) => {
    const tr = el$('tr'); tr.dataset.key = r.agent;
    tr.append(...cols.map((c) => td(r[c.f], c.k, c.c)));
    tb.append(tr);
  });
});

dash.draw('agentGroupHead', (th) => {
  const d = dash.data('agentGroups'), a = dash.data('agentsx');
  th.replaceChildren();
  if (d.status !== 'ok' || a.status !== 'ok') return;
  const by = d.data.length ? d.data[0].by : 'profile';
  const tr = el$('tr'); head(tr, groupColumns(a.data[0], groupByLabel(by))); th.append(tr);
  markHead(th);
});

dash.draw('agentGroupRows', (tb) => {
  const d = dash.data('agentGroups'), a = dash.data('agentsx');
  tb.replaceChildren();
  if (d.status !== 'ok' || a.status !== 'ok') return;
  const on = new Set(parseF(P().agent_f).map(([f, v]) => f + '=' + v));
  const cols = groupColumns(a.data[0], '');
  markHead(tb);
  sortRows(d.data, 'agent-group-table', (r, f) => (f === 'group' && r.group === '(blank)' ? '' : r[f])).forEach((r) => {
    const tr = el$('tr', null, 'lf-click' + (on.has(r.by + '=' + r.group) ? ' lf-on' : ''));
    tr.dataset.key = r.group;
    tr.append(...cols.map((c) => td(r[c.f], c.k, c.c)));
    tr.addEventListener('click', () => toggleF('agent', r.by, r.group));
    tb.append(tr);
  });
});

dash.draw('agentCaption', (el) => {
  const d = dash.data('agentView'), a = dash.data('agentsx');
  el.textContent = d.status === 'ok' && a.status === 'ok' ? `Showing ${d.data.length} of ${a.data.length} agents, ${sortNote('agent-table', 'most yes first', agentColumns(a.data[0]))}.` : '—';
});

// ---------- page controls: they listen, set values and attributes, and change parameters ----------

document.querySelectorAll('.lf-sw[data-c]').forEach((s) => { s.style.background = C(+s.dataset.c); });

function debounce(fn, ms) { let h; return (...a) => { clearTimeout(h); h = setTimeout(() => fn(...a), ms); }; }
[['lead-q', 'lead_q'], ['agent-q', 'agent_q']].forEach(([id, key]) => {
  const inp = document.getElementById(id);
  if (!inp) return;
  inp.value = P()[key];
  const set = debounce(() => dash.setParams({[key]: inp.value}), 300);
  inp.addEventListener('input', set);
});
[['lead-group', 'lead_group'], ['agent-group', 'agent_group'], ['dec-by', 'dec_by']].forEach(([id, key]) => {
  const s = document.getElementById(id);
  if (!s) return;
  s.value = P()[key];
  s.addEventListener('change', () => dash.setParams({[key]: s.value}));
});
// An open value list also closes on Escape, or on a click anywhere on the page outside the filters.
function closePicks() {
  const p = P(), off = {};
  Object.keys(NS).forEach((ns) => { if (p[ns + '_pick']) off[ns + '_pick'] = ''; });
  if (Object.keys(off).length) dash.setParams(off);
}
const lfRoot = document.querySelector('.lf');
document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') closePicks(); });
if (lfRoot) lfRoot.addEventListener('click', (ev) => {
  if (!ev.composedPath().some((n) => n.classList && n.classList.contains('lf-filters'))) closePicks();
});
function segment(id, onPick, initial) {
  const g = document.getElementById(id);
  if (!g) return;
  const buttons = [...g.querySelectorAll('button')];
  const mark = (v) => buttons.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === v)));
  mark(initial);
  buttons.forEach((b) => b.addEventListener('click', () => { mark(b.dataset.v); onPick(b.dataset.v); }));
}
segment('map-metric', (v) => dash.setParams({map_metric: v}), P().map_metric);
segment('lead-rows', (v) => dash.setParams({lead_rows: v}), isBiz() ? 'biz' : 'loc');
segment('conc-view', (v) => dash.setParams({conc_view: v}), P().conc_view);
segment('dec-measure', (v) => dash.setParams({dec_measure: v}), P().dec_measure);
segment('tool-view', (v) => dash.setParams({tool_view: v}), P().tool_view);
segment('tool-per', (v) => dash.setParams({tool_per: v}), P().tool_per);
// Click or Enter on a heading: sort by it alone (text A to Z, numbers highest first), again to reverse, a third time for the usual order.
// Shift-click or Shift+Enter adds it as the next key, or reverses it, then drops it, if it is already one.
document.querySelectorAll('table').forEach((t) => {
  if (!SORT_PARAM[t.id]) return;
  const heading = (ev) => { const th = ev.target.closest && ev.target.closest('th'); return th && th.dataset.field && th.closest('thead') ? th : null; };
  const pick = (th, add) => {
    const f = th.dataset.field, keys = sortKeys(t.id), first = th.classList.contains('lf-l') ? 'asc' : 'desc', other = first === 'asc' ? 'desc' : 'asc';
    const i = keys.findIndex((k) => k.field === f);
    if (!add) return setSort(t.id, keys.length === 1 && i === 0 ? (keys[0].dir === first ? [{field: f, dir: other}] : []) : [{field: f, dir: first}]);
    if (i < 0) return setSort(t.id, [...keys, {field: f, dir: first}]);
    return setSort(t.id, keys[i].dir === first ? keys.map((k, j) => (j === i ? {field: f, dir: other} : k)) : keys.filter((k, j) => j !== i));
  };
  t.addEventListener('click', (ev) => { const th = heading(ev); if (th) pick(th, ev.shiftKey); });
  t.addEventListener('keydown', (ev) => { const th = heading(ev); if (th && (ev.key === 'Enter' || ev.key === ' ')) { ev.preventDefault(); pick(th, ev.shiftKey); } });
});
segment('agent-cols', (v) => {
  document.querySelectorAll('.lf-cs').forEach((t) => {
    ['ov', 'tok', 'tool', 'all'].forEach((k) => t.classList.toggle('show-' + k, k === v));
  });
}, 'ov');

let current = 'leads';
function show(id) {
  current = id;
  document.querySelectorAll('.lf-sec').forEach((s) => { s.hidden = s.id !== id; });
  document.querySelectorAll('.lf-tab').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.tab === id)));
}
document.querySelectorAll('.lf-tab').forEach((b) => b.addEventListener('click', () => { show(b.dataset.tab); dash.setLink(b.dataset.tab); }));
const startAt = (location.hash || '').slice(1);
if (startAt && document.querySelector(`.lf-sec#${CSS.escape(startAt)}`)) show(startAt);
window.addEventListener('beforeprint', () => document.querySelectorAll('.lf-sec').forEach((s) => { s.hidden = false; }));
window.addEventListener('afterprint', () => show(current));
