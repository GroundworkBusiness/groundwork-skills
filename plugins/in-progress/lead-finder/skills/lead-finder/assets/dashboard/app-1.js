// Lead search run dashboard, part 1 of 2: the data calcs and the helpers (part 2, app-2.js, draws). Every number comes from the run's own files: agents, activity, the browser queue,
// leads (one row per location of a business, with the runs that found it, each search's decision and when it was found), places (map boundaries
// in lat/lon), prices and the slot history. A business is all its locations: the rows with the same business key. Runs joined to this
// one add their rows to every file, each marked with its run_id; files from before runs joined have none, and belong to the one run.

const DEF = {lead_f: '', lead_q: '', lead_pick: '', lead_group: 'county', map_metric: 'businesses', map_at: '', agent_f: '', agent_q: '',
  agent_pick: '', agent_group: 'profile', conc_view: 'all', dec_by: 'model_effort', dec_measure: 'all', tool_view: 'all', tool_per: 'total',
  lead_sort: '', lead_gsort: '', mix_sort: '', agent_sort: '', agent_gsort: '', loc_sort: '', lead_rows: 'loc', lead_any: '', agent_any: '', run_pick: ''};
const P = () => {
  const p = dash.params() || {};
  return Object.fromEntries(Object.keys(DEF).map((k) => [k, p[k] == null ? DEF[k] : String(p[k])]));
};
const parseF = (s) => (s || '').split('|').filter(Boolean).map((x) => {
  const i = x.indexOf('=');
  return [decodeURIComponent(x.slice(0, i)), decodeURIComponent(x.slice(i + 1))];
});
const encF = (list) => list.map(([f, v]) => encodeURIComponent(f) + '=' + encodeURIComponent(v)).join('|');
// The filters set to any (the rest are must), from the parameter that lists their fields.
const anyOf = (ns) => new Set(P()[ns + '_any'].split('|').filter(Boolean));
// A row's values for a field: one for most fields. A location lists every run that found it under run_id, and each search
// that decided it under search and decision; pin keeps the decisions of those searches only.
function vals(r, f, pin) {
  if (f === 'run_id' && r.runs) return r.runs;
  if (f === 'search' && r.decs) return r.decs.map((d) => d.search);
  if (f === 'decision' && r.decs) return (pin ? r.decs.filter((d) => pin.has(d.search)) : r.decs).map((d) => d.decision);
  return [String(r[f] == null ? '' : r[f])];
}
// A Search filter set to must pins the Decision filter to the searches picked.
const pinOf = (list, any) => (any.has('search') || !list.some(([f]) => f === 'search') ? null : new Set(list.filter(([f]) => f === 'search').map(([, v]) => v)));
// A row shows when it matches every must filter and, if any filter is set to any, at least one of those. Values picked in one filter match any of them.
function applyF(rows, list, q, qFields, any = new Set()) {
  const pin = pinOf(list, any), must = [], some = [];
  d3.group(list, ([f]) => f).forEach((vs, f) => {
    const want = new Set(vs.map(([, v]) => v)), p = f === 'decision' ? pin : null;
    (any.has(f) ? some : must).push((r) => vals(r, f, p).some((v) => want.has(v)));
  });
  const qq = (q || '').trim().toLowerCase();
  return rows.filter((r) => must.every((t) => t(r)) && (!some.length || some.some((t) => t(r)))
    && (!qq || qFields.some((f) => String(r[f] || '').toLowerCase().includes(qq))));
}
function toggleF(ns, field, value, keepOpen) {
  const key = ns + '_f';
  const list = parseF(P()[key]);
  const i = list.findIndex(([f, v]) => f === field && v === String(value));
  if (i >= 0) list.splice(i, 1); else list.push([field, String(value)]);
  // A filter left with no values drops its any. A pick in the open value list keeps it open for more picks; any other change to the filters closes it.
  const any = [...anyOf(ns)].filter((f) => list.some(([k]) => k === f)).join('|');
  dash.setParams({[key]: encF(list), [ns + '_any']: any, ...(keepOpen ? {} : {[ns + '_pick']: ''})});
}
const sum = (rows, f) => rows.reduce((s, r) => s + (+r[f] || 0), 0);
const share = (a, b) => (b ? 100 * a / b : null);
const TOOL_KIND = (t) => (/^leadbook/.test(t) ? 'bookkeeping' : /^web /.test(t) ? 'research' : /^browser/.test(t) ? 'browser' : 'session');
const toolCols = (row) => Object.keys(row || {}).filter((k) => k.startsWith('calls: '));
const LEVEL = {5: '5 Stated', 4: '4 Shown', 3: '3 Inferred', 2: '2 Unchecked', 1: '1 Unread'};
const METHOD = {web: 'web search', retry: 'browser re-read'};
const VIA = {search: 'search', expand: 'expand'};
const yn = (v) => (v == null || v === '' ? 'no' : 'yes');

// A business is all its locations: rows with the same business_key. Files made before the key existed get one the
// same way: site:<host> of its own website, or name:<name>|<town>|<state> when it has none. A page on a site that hosts
// many businesses (a social or ordering site) is not a website of its own.
const SHARED_HOST = /(^|\.)(facebook\.com|instagram\.com|toasttab\.com|sites\.google\.com|google\.com|nextdoor\.com|localharvest\.org|yelp\.com|linktr\.ee)$/;
const siteHost = (u) => String(u || '').trim().toLowerCase().replace(/^[a-z]+:\/\//, '').replace(/^www\./, '').split(/[/?#\s]/)[0];
function businessKey(r) {
  if (r.business_key) return r.business_key;
  const h = /\./.test(r.website || '') ? siteHost(r.website) : '';
  return h && !SHARED_HOST.test(h) ? 'site:' + h : `name:${String(r.name || '').trim().toLowerCase().replace(/\s+/g, ' ')}|${r.city || ''}|${r.state || ''}`;
}
const nBiz = (rows) => new Set(rows.map((r) => r.business_key)).size;
// Per business, from the rows given: whether any of its locations is yes, has an email, and so on.
const bizFlags = (rows) => d3.rollups(rows, (v) => ({
  yes: v.some((r) => r.decision === 'yes'), email: v.some((r) => r.has_email === 'yes'), phone: v.some((r) => r.has_phone === 'yes'),
  contact: v.some((r) => r.has_contact === 'yes'), page: v.some((r) => r.has_contact_page === 'yes'), form: v.some((r) => r.has_request_form === 'yes'),
  browser: v.some((r) => r.method === 'retry'), again: v.some((r) => +r.times_found > 1), level: d3.max(v, (r) => +r.level || 0)}), (r) => r.business_key).map(([, f]) => f);
// Locations, best first: yes, then highest confidence, then most often found. Business lines sort the same way.
const bestFirst = (a, b) => (a.decision === b.decision ? 0 : a.decision === 'yes' ? -1 : 1) || (+b.level || 0) - (+a.level || 0)
  || (+b.times_found || 0) - (+a.times_found || 0) || String(a.name || '').localeCompare(String(b.name || ''));
const cfgName = (c) => String(c || '').split(' #')[0] || '(no config)';
// Each search's decision on a location, from decisions ("search-a: yes 4; search-b: no 3"); files without it have the one from its config.
function parseDecs(r) {
  const ds = String(r.decisions || '').split(';').map((s) => /^\s*(.+?):\s*(\S+)(?:\s+(\S+))?\s*$/.exec(s)).filter(Boolean)
    .map(([, search, decision, level]) => ({search, decision, level: level || ''}));
  return ds.length ? ds : [{search: cfgName(r.config || r.config_id), decision: r.decision, level: r.level}];
}
// The runs and searches in the data, set as the locations are read: run rows by run_id, and search names in the order they joined.
const META = {runs: new Map(), searches: []};
// One decision per search that checked the business, in the order the searches joined: yes, no, or how many of its locations are yes.
function decisionTags(locs, named) {
  return d3.groups(locs.flatMap((r) => r.decs || parseDecs(r)), (d) => d.search).map(([search, ds]) => {
    const y = ds.filter((d) => d.decision === 'yes').length;
    const text = y === ds.length ? 'yes' : y === 0 ? 'no' : `${y} of ${ds.length} yes`;
    return {search, text: named ? `${search}: ${text}` : text, yes: y > 0};
  });
}

const LEAD_FIELDS = [['status', 'Status'], ['decision', 'Decision'], ['level', 'Confidence level'], ['method', 'How it was found'], ['found_via', 'Found via'], ['has_email', 'Has an email'],
  ['has_phone', 'Has a phone'], ['has_contact', 'Has a contact name'], ['has_contact_page', 'Has a contact page'], ['has_contact_form', 'Has a contact form'],
  ['has_request_form', 'Has a request form'], ['has_other_contacts', 'Has other contacts'], ['county', 'County'], ['city', 'Town'], ['state', 'State or province'], ['country', 'Country'],
  ['locations_total', 'Locations the business has'], ['store_type', 'Store type'], ['model_effort', 'Model · effort'], ['agent_kind', 'Agent kind'], ['found_by', 'Agent'],
  ['search_area', 'Search area'], ['search_store_type', 'Searched store type'], ['times_found', 'Times found'], ['location_from', 'Location from'], ['run_id', 'Run'], ['search', 'Search'], ['config', 'Config']];
const AGENT_FIELDS = [['profile', 'Model · effort'], ['kind', 'Kind'], ['status', 'Status'], ['place', 'Search area'],
  ['store_type', 'Searched store type'], ['stopped', 'How it stopped'], ['model', 'Model']];
const NS = {
  lead: {raw: 'leadsx', active: 'leadFilters', pick: 'leadPick', fields: LEAD_FIELDS,
    q: ['name', 'website', 'city', 'county', 'state', 'store_type', 'reason', 'contact', 'email', 'phone', 'other_contacts', 'locations', 'sources']},
  agent: {raw: 'agentsx', active: 'agentFilters', pick: 'agentPick', fields: AGENT_FIELDS, q: ['agent', 'place', 'store_type', 'note', 'profile']},
};
const fieldLabel = (ns, f) => (NS[ns].fields.find(([k]) => k === f) || [f, f])[1];
// The fields to filter by: Search only when more than one search decided the leads.
const fieldsOf = (ns) => NS[ns].fields.filter(([k]) => ns !== 'lead' || k !== 'search' || META.searches.length > 1);
// A run by its start, in your time zone.
const runLabel = (id) => { const r = META.runs.get(id); return r && r.started ? fmt.time(r.started) : id; };
const valueLabel = (f, v) => (v === '' ? '(blank)' : f === 'level' ? LEVEL[v] || v : f === 'method' ? METHOD[v] || v : f === 'found_via' ? VIA[v] || v : f === 'run_id' ? runLabel(v) : v);

// The run the run tab shows: the one picked, else the newest. Rows with no run_id are from before runs joined: the one run's.
const runNow = (runs) => runs.find((r) => r.run_id === P().run_pick) || d3.greatest(runs, (r) => r.started || '') || {};
const inRun = (rows, id) => rows.filter((r) => empty(r.run_id) || r.run_id === id);
const picked = (rows, runs) => inRun(rows, runNow(runs).run_id);

// ---------- run-level calcs ----------

dash.calc('runPicked', {
  title: 'The run picked',
  description: 'The run the run tab shows: the one picked, else the newest, with how many runs this dashboard joins.',
  inputs: ['run'],
  fn: (run) => [{...runNow(run), runs: run.length}],
});

dash.calc('agentsCost', {
  title: 'Agents with cost',
  description: 'Every agent of every run with its estimated cost: each token kind times its price per million for the agent\'s model.',
  inputs: ['agents', 'prices'],
  fn: (agents, prices) => {
    const price = new Map(prices.map((p) => [p.model, p]));
    return agents.map((a) => {
      const p = price.get(a.model);
      const kinds = ['input_tokens', 'cache_write_tokens', 'cache_read_tokens', 'output_tokens'];
      const counted = kinds.some((k) => a[k] !== '' && a[k] != null);  // no kinds recorded: no cost, not $0
      const cost = p && counted ? ((+a.input_tokens || 0) * p.input + (+a.cache_write_tokens || 0) * p.cache_write
        + (+a.cache_read_tokens || 0) * p.cache_read + (+a.output_tokens || 0) * p.output) / 1e6 : null;
      return {...a, cost_usd: cost};
    });
  },
});

// the cost of these agents: null when none has one, so an unpriced run never reads $0
const costOf = (rows) => {
  const priced = rows.filter((r) => r.cost_usd != null);
  return priced.length ? d3.sum(priced, (r) => r.cost_usd) : null;
};

dash.calc('agentsx', {
  title: 'Agents of the run picked',
  description: 'The agents of the run the run tab shows, with their estimated cost.',
  inputs: ['agentsCost', 'run'],
  fn: picked,
});

dash.calc('spendAll', {
  title: 'Spent over every run',
  description: 'Tokens and estimated cost over every agent of every run, and the cost per yes decision.',
  inputs: ['agentsCost'],
  fn: (agents) => {
    const yes = sum(agents, 'yes'), cost = costOf(agents);
    return [{total_tokens: sum(agents, 'total_tokens'), cost_usd: cost, cost_per_yes: yes && cost != null ? cost / yes : null}];
  },
});

dash.calc('headline', {
  title: 'Run totals',
  description: 'Totals over every agent of the run picked: checks and yes decisions, tokens by kind, estimated cost, tool calls by kind, agent-minutes and refused pages.',
  inputs: ['agentsx', 'activity', 'run'],
  fn: (agents, all, run) => {
    const activity = picked(all, run);
    const browser = agents.filter((r) => r.kind !== 'web search');
    const cols = toolCols(agents[0]);
    const kindSum = (k) => d3.sum(cols.filter((c) => TOOL_KIND(c.slice(7)) === k), (c) => sum(agents, c));
    const ok = sum(activity, 'reads_ok'), refused = sum(activity, 'reads_refused');
    const yes = sum(agents, 'yes'), cost = costOf(agents);
    return [{
      yes, checked: sum(agents, 'checked'), yes_rate: share(yes, sum(agents, 'checked')),
      agents: agents.length, web_agents: agents.length - browser.length, browser_agents: browser.length,
      working: agents.filter((r) => r.status === 'working').length, agent_minutes: sum(agents, 'minutes'),
      input_tokens: sum(agents, 'input_tokens'), cache_write_tokens: sum(agents, 'cache_write_tokens'),
      cache_read_tokens: sum(agents, 'cache_read_tokens'), output_tokens: sum(agents, 'output_tokens'),
      total_tokens: sum(agents, 'total_tokens'), tokens_per_yes: yes ? sum(agents, 'total_tokens') / yes : null,
      cost_usd: cost, cost_per_yes: yes && cost != null ? cost / yes : null,
      tool_calls: sum(agents, 'tool_calls'), research_calls: kindSum('research'), bookkeeping_calls: kindSum('bookkeeping'),
      browser_calls: kindSum('browser'), session_calls: kindSum('session'),
      failed_steps: sum(agents, 'failed_steps'), refused_share: share(refused, ok + refused),
      browser_quick_fail: browser.filter((r) => r.status === 'done' && +r.checked === 0 && +r.browser_reads <= 1).length,
    }];
  },
});

dash.calc('byProfile', {
  title: 'Results by model and effort',
  description: 'Web-search agents grouped by model and effort: yes rate, tokens and cost per yes, and per-agent averages.',
  inputs: ['agentsx'],
  fn: (agents) => d3.groups(agents.filter((r) => r.kind === 'web search'), (r) => r.profile).map(([profile, rows]) => {
    const fin = rows.filter((r) => r.status === 'done');
    const n = rows.length, yes = sum(rows, 'yes'), cost = costOf(rows);
    return {
      profile, agents: n, checked: sum(rows, 'checked'), yes, yes_rate: share(yes, sum(rows, 'checked')),
      tokens_per_yes: yes ? sum(rows, 'total_tokens') / yes : null, cost_usd: cost, cost_per_yes: yes && cost != null ? cost / yes : null,
      yes_per_agent: yes / n, minutes_avg: fin.length ? sum(fin, 'minutes') / fin.length : null,
      calls_per_agent: sum(rows, 'tool_calls') / n, tokens_per_agent: sum(rows, 'total_tokens') / n,
      input_per_agent: sum(rows, 'input_tokens') / n, cache_write_per_agent: sum(rows, 'cache_write_tokens') / n,
      cache_read_per_agent: sum(rows, 'cache_read_tokens') / n, output_per_agent: sum(rows, 'output_tokens') / n,
      budget_used_avg: fin.length ? sum(fin, 'budget_used_pct') / fin.length : null,
      hit_limit: rows.filter((r) => /^hit/.test(r.stopped)).length,
    };
  }).sort((a, b) => a.profile.localeCompare(b.profile)),
});

dash.calc('budgetUse', {
  title: 'How web-search agents stopped',
  description: 'Web-search agents by model and effort and by how they stopped: at the search limit, at the read limit, before either, or still working.',
  inputs: ['agentsx'],
  fn: (agents) => d3.flatRollup(agents.filter((r) => r.kind === 'web search'), (rs) => rs.length, (r) => r.profile, (r) => r.stopped)
    .map(([profile, stopped, count]) => ({profile, stopped, agents: count})),
});

dash.calc('concurrency', {
  title: 'Agents running at once',
  description: 'At each moment an agent started or stopped: how many agents of each model and effort, and browser agents, were running, and the slot limit then.',
  inputs: ['agentsx', 'run', 'slot_history'],
  fn: (agents, runs, history) => {
    const run = runNow(runs);
    const limits = picked(history, runs).map((h) => [+h.t_s, +h.slots]).sort((a, b) => a[0] - b[0]);
    const limitAt = (t) => (limits.filter(([s]) => s <= t).pop() || [0, +run.slots])[1];
    const end = (Date.parse(run.snapshot) - Date.parse(run.started)) / 1000;
    const spans = agents.map((r) => ({s: +r.launched_s, e: r.finished_s === '' || r.finished_s == null ? end : +r.finished_s, key: r.kind === 'web search' ? r.profile : 'browser'}));
    const keys = [...new Set(spans.map((a) => a.key))];
    const times = [...new Set([0, end, ...spans.flatMap((a) => [a.s, a.e])])].filter((t) => t <= end).sort((a, b) => a - b);
    return times.map((t) => {
      const on = spans.filter((a) => a.s <= t && t < a.e);
      const row = {t_s: t, minute: t / 60, slots: limitAt(t), all: on.length};
      keys.forEach((k) => { row[k] = on.filter((a) => a.key === k).length; });
      return row;
    });
  },
});

dash.calc('dips', {
  title: 'Dips below half the slots',
  description: 'Stretches of a minute or more when fewer than half the slots held an agent.',
  inputs: ['concurrency'],
  fn: (concurrency) => {
    const out = [];
    concurrency.forEach((r, i) => {
      const next = concurrency[i + 1];
      if (!next || r.all >= r.slots / 2) return;
      const last = out[out.length - 1];
      if (last && last.to_s === r.t_s) last.to_s = next.t_s; else out.push({from_s: r.t_s, to_s: next.t_s});
    });
    return out.filter((d) => d.to_s - d.from_s >= 60)
      .map((d) => ({...d, from_min: d.from_s / 60, to_min: d.to_s / 60, minutes: (d.to_s - d.from_s) / 60}));
  },
});

dash.calc('slots', {
  title: 'Slot use',
  description: 'Agents running, averaged over the run, as a share of the slot limit at each moment; the limit as it changed; minutes at the limit; minutes below half.',
  inputs: ['concurrency', 'dips'],
  fn: (concurrency, dips) => {
    let area = 0, span = 0, full = 0, cap = 0;
    concurrency.forEach((r, i) => {
      const next = concurrency[i + 1];
      if (!next) return;
      const dt = next.t_s - r.t_s;
      area += r.all * dt; span += dt; cap += r.slots * dt;
      if (r.all >= r.slots) full += dt;
    });
    // The slot limit as it changed over the run: "10 slots, then 6 from minute 14".
    const steps = concurrency.filter((r, i) => !i || r.slots !== concurrency[i - 1].slots);
    const note = steps.map((r, i) => (i ? `${r.slots} from minute ${Math.round(r.t_s / 60)}` : `${r.slots} slots`)).join(', then ');
    return [{avg_running: span ? area / span : null, slot_use: cap ? 100 * area / cap : null, slots_note: note,
      full_minutes: full / 60, dip_minutes: d3.sum(dips, (d) => d.minutes), dips: dips.length}];
  },
});

dash.calc('concView', {
  title: 'Agents at once, for the agents picked',
  description: 'Agents running at each moment for the picked view (all agents, web-search agents or browser agents) with the limit that applied to them then: the slot limit, the slots left after browser agents, or the browser slot limit.',
  inputs: ['concurrency', 'slot_history', 'run'],
  fn: (rows, hist, runs) => {
    const view = P().conc_view, run = runNow(runs);
    if (!rows.length) return [];
    const all = Object.keys(rows[0]).filter((k) => !['t_s', 'minute', 'slots', 'all'].includes(k));
    const keys = view === 'browser' ? all.filter((k) => k === 'browser') : view === 'web' ? all.filter((k) => k !== 'browser') : all;
    const hs = picked(hist, runs).map((h) => ({t: +h.t_s, slots: +h.slots, b: +h.browser_slots})).sort((a, b) => a.t - b.t);
    const end = rows[rows.length - 1].t_s;
    const times = [...new Set([...rows.map((r) => r.t_s), ...hs.map((h) => h.t).filter((t) => t <= end)])].sort((a, b) => a - b);
    const rt = rows.map((r) => r.t_s), ht = hs.map((h) => h.t);
    return times.map((t) => {
      const r = rows[Math.max(0, d3.bisectRight(rt, t) - 1)];
      const h = hs[Math.max(0, d3.bisectRight(ht, t) - 1)] || {slots: +run.slots, b: +run.browser_slots_now};
      const limit = view === 'browser' ? h.b : view === 'web' ? h.slots - (r.browser || 0) : h.slots;
      return {t_s: t, minute: t / 60, view, limit, ...Object.fromEntries(keys.map((k) => [k, r[k] || 0]))};
    });
  },
});

dash.calc('decView', {
  title: 'Decisions over time, split as picked',
  description: 'Running totals of businesses the run picked decided every half minute, split by the picked field: all decisions, yes against all (columns starting all| hold the totals), or the yes share. Each business counts once, at its first check.',
  inputs: ['leads', 'run'],
  fn: (leads, runs) => {
    const {dec_by: by, dec_measure: measure} = P();
    const m = by === 'decision' && measure === 'yes' ? 'all' : measure; // split by decision, yes against all is just the totals
    const rows = picked(leads, runs).filter((r) => r.minute !== '' && r.minute != null).sort((a, b) => a.minute - b.minute);
    const key = (r) => (by === 'method' ? METHOD[r.method] || r.method : by === 'level' ? LEVEL[r.level] || r.level : r[by]) || '(blank)';
    const keys = [...new Set(rows.map(key))].sort();
    const end = d3.max(rows, (r) => +r.minute) || 0;
    const tot = Object.fromEntries(keys.map((k) => [k, {all: 0, yes: 0}]));
    let i = 0;
    return d3.range(0, Math.ceil(end * 2) / 2 + 0.5, 0.5).map((s) => {
      while (i < rows.length && +rows[i].minute <= s) { const t = tot[key(rows[i])]; t.all++; if (rows[i].decision === 'yes') t.yes++; i++; }
      return {minute: s, ...Object.fromEntries(keys.map((k) => [k, m === 'yes' ? tot[k].yes : m === 'share' ? share(tot[k].yes, tot[k].all) : tot[k].all])),
        ...(m === 'yes' ? Object.fromEntries(keys.map((k) => ['all|' + k, tot[k].all])) : {})};
    });
  },
});

dash.calc('toolTotals', {
  title: 'Tool calls by tool, for the agents picked',
  description: 'Tool calls by tool for the picked agents (all, web-search or browser agents): calls, share of those agents\' calls, calls per agent, '
    + 'how many of them used it, and the kind (research, bookkeeping, browser or session). Tools those agents never called are left out.',
  inputs: ['agentsx'],
  fn: (all) => {
    const view = P().tool_view;
    const agents = view === 'browser' ? all.filter((a) => a.kind !== 'web search') : view === 'web' ? all.filter((a) => a.kind === 'web search') : all;
    const n = agents.length, total = sum(agents, 'tool_calls');
    return toolCols(all[0]).map((c) => ({tool: c.slice(7), kind: TOOL_KIND(c.slice(7)), view, agents_in_view: n, calls: sum(agents, c),
      agents: agents.filter((a) => +a[c] > 0).length})).filter((r) => r.calls > 0)
      .map((r) => ({...r, share: share(r.calls, total), per_agent: n ? r.calls / n : null})).sort((a, b) => b.calls - a.calls);
  },
});

// ---------- agent explorer calcs ----------

dash.calc('agentFilters', {
  title: 'Agent filters in use',
  description: 'The filters picked for the agent tables, one row per field and value.',
  inputs: ['agentsx'],
  fn: () => parseF(P().agent_f).map(([field, value]) => ({field, value})),
});

// The values of the field picked in "Add a filter", each counted under the filters on the other fields (an any
// filter's values under the must filters alone, since any filters widen each other), so the count says how many rows it holds.
function pickValues(ns, rows) {
  const p = P(), f = p[ns + '_pick'];
  if (!f) return [];
  const list = parseF(p[ns + '_f']), any = anyOf(ns), pin = f === 'decision' ? pinOf(list, any) : null;
  const on = new Set(list.filter(([k]) => k === f).map(([, v]) => v));
  const base = applyF(rows, list.filter(([k]) => k !== f && !(any.has(f) && any.has(k))), p[ns + '_q'], NS[ns].q, any);
  // Leads count businesses: a business counts once under each value any of its locations has.
  const count = ns === 'lead' ? nBiz : (v) => v.length;
  const by = new Map([...on].map((v) => [v, []]));
  base.forEach((r) => new Set(vals(r, f, pin)).forEach((v) => { if (!by.has(v)) by.set(v, []); by.get(v).push(r); }));
  const shown = count(applyF(rows, list, p[ns + '_q'], NS[ns].q, any));
  return [...by].map(([value, rs]) => ({field: f, value, label: valueLabel(f, value), rows: count(rs), picked: on.has(value) ? 'yes' : 'no', picked_rows: shown}))
    .sort((a, b) => b.rows - a.rows || a.label.localeCompare(b.label));
}

dash.calc('agentPick', {
  title: 'Values to filter the agents by',
  description: 'For the field picked in Add a filter: each value, how many agents have it under the other filters, and whether it is ticked.',
  inputs: ['agentsx'],
  fn: (agents) => pickValues('agent', agents),
});

dash.calc('agentView', {
  title: 'Agents shown',
  description: 'Agents that match the picked filters and search, most yes first.',
  inputs: ['agentsx'],
  fn: (agents) => {
    const p = P();
    return applyF(agents, parseF(p.agent_f), p.agent_q, NS.agent.q, anyOf('agent'))
      .sort((a, b) => (+b.yes || 0) - (+a.yes || 0) || a.agent.localeCompare(b.agent));
  },
});

dash.calc('agentGroups', {
  title: 'Agents shown, grouped',
  description: 'Agents shown, grouped by the picked field: totals, yes rate, minutes, tokens by kind, cost and every tool call.',
  inputs: ['agentView'],
  fn: (rows) => {
    const by = P().agent_group;
    const cols = toolCols(rows[0]);
    return d3.groups(rows, (r) => r[by] || '(blank)').map(([group, rs]) => {
      const fin = rs.filter((r) => r.status === 'done');
      const yes = sum(rs, 'yes'), cost = costOf(rs);
      return {
        by, group, agents: rs.length, checked: sum(rs, 'checked'), yes, yes_rate: share(yes, sum(rs, 'checked')),
        minutes_total: sum(rs, 'minutes'), minutes_avg: fin.length ? sum(fin, 'minutes') / fin.length : null,
        tool_calls: sum(rs, 'tool_calls'), calls_per_agent: sum(rs, 'tool_calls') / rs.length,
        input_tokens: sum(rs, 'input_tokens'), cache_write_tokens: sum(rs, 'cache_write_tokens'), cache_read_tokens: sum(rs, 'cache_read_tokens'),
        output_tokens: sum(rs, 'output_tokens'), total_tokens: sum(rs, 'total_tokens'), tokens_per_agent: sum(rs, 'total_tokens') / rs.length,
        tokens_per_yes: yes ? sum(rs, 'total_tokens') / yes : null, cost_usd: cost, cost_per_yes: yes && cost != null ? cost / yes : null,
        ...Object.fromEntries(cols.map((c) => [c, sum(rs, c)])),
      };
    }).sort((a, b) => b.agents - a.agents || String(a.group).localeCompare(String(b.group)));
  },
});

// ---------- lead calcs ----------

dash.calc('leadsx', {
  title: 'Locations, with their business',
  description: 'Every location checked, one row each, with the business it belongs to (its business key), the status and notes saved for that business, the runs that found it, each search\'s decision, and whether it has an email, phone, contact name, contact page, contact form, request form or other contacts.',
  inputs: ['leads', 'worked', 'run'],
  fn: (leads, worked, run) => {
    const saved = new Map(worked.map((w) => [w.key, w]));
    const rows = leads.map((r) => {
    const bk = businessKey(r), w = saved.get(bk) || {};
    return {...r, business_key: bk, status: w.status || '', notes: w.notes || '', location_key: r.location_key || `${bk}|${r.city || ''}|${r.state || ''}`, config: r.config || r.config_id || '',
      decs: parseDecs(r), runs: String(r.seen_in_runs || r.run_id || '').split(';').map((x) => x.trim()).filter(Boolean),
      has_email: r.has_email || yn(r.email), has_phone: r.has_phone || yn(r.phone), has_contact: r.has_contact || yn(r.contact),
      has_contact_page: yn(r.contact_page), has_contact_form: yn(r.contact_form), has_request_form: yn(r.request_form), has_other_contacts: yn(r.other_contacts)};
    });
    META.runs = new Map(run.map((r) => [r.run_id, r]));
    META.searches = [...new Set(rows.flatMap((r) => r.decs.map((d) => d.search)))];
    return rows;
  },
});

dash.calc('leadTotals', {
  title: 'Leads in all',
  description: 'Every business checked, counted once however many locations it has, how many are yes (any location yes), and the locations behind each, before any filter.',
  inputs: ['leadsx'],
  fn: (rows) => {
    const yes = rows.filter((r) => r.decision === 'yes');
    return [{businesses: nBiz(rows), locations: rows.length, yes: nBiz(yes), yes_locations: yes.length}];
  },
});

dash.calc('runCompare', {
  title: 'Runs joined',
  description: 'One row per run joined in this dashboard, oldest first: its search, role, start, minutes, agents, businesses checked, the locations it found and how many no earlier run had, '
    + 'those yes under its own search, tokens and estimated cost, and whether the run tab shows it.',
  inputs: ['run', 'agentsCost', 'leadsx'],
  fn: (run, agents, leads) => {
    const now = runNow(run).run_id;
    return run.map((r) => {
      const a = agents.filter((x) => x.run_id === r.run_id), found = leads.filter((l) => l.runs.includes(r.run_id)), s = r.config || r.search || '';
      return {run_id: r.run_id, label: runLabel(r.run_id), search: s, role: r.role || 'home', minutes: r.minutes, agents: a.length, businesses_checked: r.businesses_checked,
        found: found.length, first_found: leads.filter((l) => l.run_id === r.run_id).length,
        yes: found.filter((l) => l.decs.some((d) => d.search === s && d.decision === 'yes')).length, tokens: sum(a, 'total_tokens'), cost_usd: costOf(a), picked: r.run_id === now ? 'yes' : 'no'};
    });
  },
});

dash.calc('leadFilters', {
  title: 'Lead filters in use',
  description: 'The filters picked for the businesses, one row per field and value.',
  inputs: ['leadsx'],
  fn: () => parseF(P().lead_f).map(([field, value]) => ({field, value})),
});

dash.calc('leadPick', {
  title: 'Values to filter the businesses by',
  description: 'For the field picked in Add a filter: each value, how many businesses have a location with it under the other filters, and whether it is ticked.',
  inputs: ['leadsx'],
  fn: (rows) => pickValues('lead', rows),
});

// Filters and the search apply to locations. A business is shown when any of its locations matches.
dash.calc('leadView', {
  title: 'Locations shown',
  description: 'Locations that match the picked filters and search: yes first, then highest confidence, then most often found.',
  inputs: ['leadsx'],
  fn: (rows) => {
    const p = P();
    return applyF(rows, parseF(p.lead_f), p.lead_q, NS.lead.q, anyOf('lead')).sort(bestFirst);
  },
});

// One line per business with a location shown. Its figures cover all its locations, shown or not: the best
// contacts are from its best location that has each, and its town, agent and reason are its best location's.
dash.calc('leadBiz', {
  title: 'Businesses shown',
  description: 'One line per business with a location shown: its saved status and notes, locations found and the total it has (when known), its decision under each config, its best email, phone, contact page and request form, and its best location\'s details. Yes first, then highest confidence.',
  inputs: ['leadView', 'leadsx'],
  fn: (shown, all) => {
    const byKey = d3.group(all, (r) => r.business_key);
    const named = META.searches.length > 1;
    const nShown = d3.rollup(shown, (v) => v.length, (r) => r.business_key);
    return [...nShown.keys()].map((key) => {
      const locs = byKey.get(key).slice().sort(bestFirst);
      const p = locs[0], first = (f) => (locs.find((r) => !empty(r[f])) || {})[f] || '';
      const total = d3.max(locs, (r) => (empty(r.locations_total) || isNaN(+r.locations_total) ? undefined : +r.locations_total));
      return {key, name: p.name, website: first('website'), decision: locs.some((r) => r.decision === 'yes') ? 'yes' : 'no',
        decisions: decisionTags(locs, named).map((t) => t.text).join(' · '),
        locations_label: total == null ? String(locs.length) : `${locs.length} / ${total}`, locations_found: locs.length, locations_total: total == null ? '' : total,
        locations_shown: nShown.get(key), level: d3.max(locs, (r) => +r.level || 0) || '', store_type: p.store_type, city: p.city,
        towns: new Set(locs.map((r) => r.city || '')).size, county: p.county, state: p.state, method: p.method, found_by: p.found_by,
        found_at: d3.min(locs, (r) => r.found_at || undefined) || '', model_effort: p.model_effort, times_found: d3.sum(locs, (r) => +r.times_found || 0),
        email: first('email'), phone: first('phone'), contact: first('contact'), contact_page: first('contact_page'), request_form: first('request_form'), reason: p.reason,
        status: p.status, notes: p.notes};
    }).sort(bestFirst);
  },
});

dash.calc('leadSummary', {
  title: 'Businesses shown, in numbers',
  description: 'For the businesses shown: how many and their locations, yes (any location shown is yes) and its share, with an email, phone, contact name, contact page or request form at a location shown (all and yes only), found by the browser re-read, and found more than once.',
  inputs: ['leadView', 'leadsx'],
  fn: (rows, all) => {
    const B = bizFlags(rows), n = (f) => B.filter(f).length;
    const yes = n((b) => b.yes);
    return [{
      shown: B.length, shown_locations: rows.length, total: nBiz(all), total_locations: all.length, yes, yes_locations: rows.filter((r) => r.decision === 'yes').length,
      yes_share: share(yes, B.length), with_email: n((b) => b.email), with_phone: n((b) => b.phone), with_contact: n((b) => b.contact),
      with_contact_page: n((b) => b.page), with_request_form: n((b) => b.form), by_browser: n((b) => b.browser),
      yes_with_email: n((b) => b.yes && b.email), yes_with_contact: n((b) => b.yes && b.contact), found_again: n((b) => b.again),
    }];
  },
});

dash.calc('leadGroups', {
  title: 'Businesses shown, grouped',
  description: 'Businesses shown, grouped by the picked field (a business counts in each group one of its locations is in; a location in each run that found it, and under each search\'s decision), with their locations, yes, yes share and contact details found.',
  inputs: ['leadView'],
  fn: (rows) => {
    const by = P().lead_group;
    return d3.groups(rows.flatMap((r) => [...new Set(vals(r, by))].map((v) => [v, r])), ([v]) => v).map(([group, ps]) => {
      const rs = ps.map(([, r]) => r), B = bizFlags(rs), n = (f) => B.filter(f).length, yes = n((b) => b.yes);
      return {by, group, label: valueLabel(by, group), businesses: B.length, locations: rs.length, yes, yes_share: share(yes, B.length),
        with_email: n((b) => b.email), with_phone: n((b) => b.phone), with_contact: n((b) => b.contact),
        with_contact_page: n((b) => b.page), with_request_form: n((b) => b.form)};
    }).sort((a, b) => b.businesses - a.businesses || a.label.localeCompare(b.label));
  },
});

dash.calc('leadLevels', {
  title: 'Businesses shown by confidence',
  description: 'Businesses shown at each confidence level (the highest of their locations shown), yes and no: 5 Stated, 4 Shown, 3 Inferred, 2 Unchecked, 1 Unread.',
  inputs: ['leadView'],
  fn: (rows) => {
    const B = bizFlags(rows);
    return [5, 4, 3, 2, 1].map((level) => {
      const bs = B.filter((b) => b.level === level);
      return {level, name: LEVEL[level], yes: bs.filter((b) => b.yes).length, no: bs.filter((b) => !b.yes).length};
    });
  },
});

// The map's boundaries: countries, their states or provinces, and counties, in lat/lon. A row's id is its
// path (country, country/state, country/state/county); parent is the path above it.
dash.calc('placeTree', {
  title: 'Map boundaries',
  description: 'Boundaries the businesses fall in: each country holding one, all its states or provinces, and the counties of every state holding one.',
  inputs: ['places'],
  fn: (places) => places.map((p) => ({id: p.id, name: p.name, kind: p.kind, level: +p.level, parent: p.parent || '',
    geometry: typeof p.geometry === 'string' ? JSON.parse(p.geometry) : p.geometry})),
});

const placePath = (r, level) => [r.country, r.state, r.county].slice(0, level + 1).join('/');
const located = (rows) => rows.filter((r) => r.country);
// Where the map stands: the picked area, or else the deepest area holding 95% of the locations shown.
dash.calc('mapAt', {
  title: 'Area the map shows',
  description: 'The area the map shows, the locations shown inside it and elsewhere, and how many have no usable location.',
  inputs: ['leadView', 'placeTree'],
  fn: (rows, tree) => {
    const byId = new Map(tree.map((t) => [t.id, t]));
    const kids = d3.group(tree, (t) => t.parent);
    const on = located(rows);
    let autoAt = 'world';
    for (let level = 0; level < 2; level++) {
      const top = d3.greatest(d3.rollups(on, (v) => v.length, (r) => placePath(r, level)), (d) => d[1]);
      if (!top || top[1] < 0.95 * on.length || !kids.has(top[0])) break;
      autoAt = top[0];
    }
    let at = P().map_at;
    // An area picked that has no parts drawn shows the level above it, where it is one of the areas.
    while (byId.has(at) && !kids.has(at)) at = byId.get(at).parent || 'world';
    if (at !== 'world' && !byId.has(at)) at = autoAt;
    const auto = at === autoAt;
    const node = byId.get(at), level = node ? node.level : -1;
    const inside = node ? on.filter((r) => placePath(r, level) === at) : on;
    const out = node ? on.filter((r) => placePath(r, level) !== at) : [];
    const elsewhere = d3.rollups(out, (v) => v.length, (r) => (r.country !== node.id.split('/')[0] ? r.country : r[['country', 'state', 'county'][level]]) || '(unknown)')
      .sort((a, b) => b[1] - a[1]);
    const kidsOf = kids.get(node ? at : '') || [];
    return [{at, auto, name: node ? node.name : 'World', kind: node ? node.kind : 'world', child_kind: kidsOf.length ? kidsOf[0].kind : '',
      path: node ? at.split('/').map((_, i, a) => a.slice(0, i + 1).join('/')) : [], shown: rows.length, located: on.length,
      in_view: inside.length, outside: out.length, elsewhere: elsewhere.slice(0, 4).map(([n, c]) => `${n} ${c}`).join(', ') + (elsewhere.length > 4 ? `, and ${elsewhere.length - 4} more` : ''),
      unplaced: rows.length - on.length, from_area: inside.filter((r) => r.location_from === 'search area').length}];
  },
});

dash.calc('mapRegions', {
  title: 'Businesses shown by map area',
  description: 'For each area inside the one the map shows: businesses with a location shown in it, their locations there, yes (a yes location there), yes share, and the picked number that shades it.',
  inputs: ['leadView', 'placeTree', 'mapAt'],
  fn: (rows, tree, [at]) => {
    const kids = d3.group(tree, (t) => t.parent);
    const list = kids.get(at.at === 'world' ? '' : at.at) || [];
    const level = list.length ? list[0].level : 0;
    const by = d3.group(located(rows), (r) => placePath(r, level));
    const m = P().map_metric;
    return list.map((g) => {
      const rs = by.get(g.id) || [];
      const B = bizFlags(rs), yes = B.filter((b) => b.yes).length;
      const ys = share(yes, B.length);
      return {id: g.id, name: g.name, kind: g.kind, field: ['country', 'state', 'county'][level], has_parts: kids.has(g.id),
        businesses: B.length, locations: rs.length, yes, yes_share: ys, metric: m, value: m === 'yes' ? yes : m === 'yes_share' ? ys : B.length};
    }).sort((a, b) => b.businesses - a.businesses || a.name.localeCompare(b.name));
  },
});

dash.calc('mapTowns', {
  title: 'Businesses shown by town',
  description: 'Towns with locations shown, with their place on the map: how many businesses, their locations there, and how many businesses have a yes location there.',
  inputs: ['leadView'],
  fn: (rows) => d3.rollups(rows.filter((r) => r.lat !== '' && r.lat != null), (rs) => ({
    town: rs[0].city, county: rs[0].county, state: rs[0].state, country: rs[0].country, lat: d3.mean(rs, (r) => +r.lat), lon: d3.mean(rs, (r) => +r.lon),
    businesses: nBiz(rs), locations: rs.length, yes: nBiz(rs.filter((r) => r.decision === 'yes')),
  }), (r) => [r.city, r.state, r.country].join('|')).map(([, v]) => v).sort((a, b) => b.businesses - a.businesses),
});

// ---------- helpers for drawings ----------

const fmt = {
  int: (v) => d3.format(',')(Math.round(+v)),
  pct: (v) => d3.format('.1f')(+v) + '%',
  short: (v) => d3.format('.3~s')(+v).replace('G', 'B'),
  one: (v) => d3.format('.1f')(+v),
  usd: (v) => '$' + d3.format(',.2f')(+v),
  usd3: (v) => '$' + d3.format(',.3f')(+v),
  text: (v) => String(v),
  time: (v) => d3.timeFormat('%b %-d, %-I:%M %p')(new Date(v)),
};
const C = (i) => dash.colors[i % dash.colors.length];
const KIND_COLOR = {research: () => C(3), bookkeeping: () => C(7), browser: () => C(5), session: () => 'var(--cds-chart-muted)'};
const el$ = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const empty = (v) => v == null || v === '' || (typeof v === 'number' && Number.isNaN(v));

function load(el, ids) {
  const ds = ids.map((i) => dash.data(i));
  if (ds.some((d) => d.status === 'loading')) { el.classList.add('dash-skeleton'); el.replaceChildren(); return null; }
  el.classList.remove('dash-skeleton');
  el.replaceChildren();
  if (ds.some((d) => d.status !== 'ok')) {
    el.replaceChildren(el$('p', ds.some((d) => d.status === 'error') ? 'This part did not load.' : '—', 'lf-muted'));
    return null;
  }
  return ds.map((d) => d.data);
}

function profileColors() {
  const p = dash.data('byProfile');
  const names = p.status === 'ok' ? p.data.map((r) => r.profile) : [];
  const map = new Map(names.map((n, i) => [n, C(i)]));
  map.set('browser', C(5));
  return map;
}
function seriesColors(by, keys) {
  if (by === 'decision') return new Map([['yes', 'var(--color-ok)'], ['no', 'var(--cds-chart-muted)']]);
  if (by === 'model_effort') { const pc = profileColors(); return new Map(keys.map((k, i) => [k, pc.get(k) || C(i + 2)])); }
  if (by === 'agent_kind') return new Map(keys.map((k) => [k, k === 'web search' ? C(0) : C(5)]));
  return new Map(keys.map((k, i) => [k, C(i)]));
}

function tip(el) { const t = el$('div', null, 'lf-tip'); t.hidden = true; el.append(t); return t; }
function tipAt(t, el, ev, lines) {
  t.replaceChildren(...lines.map((s) => el$('div', s)));
  t.hidden = false;
  const b = el.getBoundingClientRect();
  let x = ev.clientX - b.left + 12;
  const y = ev.clientY - b.top + 12;
  if (x + t.offsetWidth > b.width) x = Math.max(0, ev.clientX - b.left - t.offsetWidth - 12);
  t.style.left = x + 'px'; t.style.top = y + 'px';
}

function frame(el, H, m, xmax, ymax, label, yfmt) {
  const W = el.clientWidth || 600;
  const x = d3.scaleLinear([0, xmax], [m.l, W - m.r]);
  const y = d3.scaleLinear([0, ymax], [H - m.b, m.t]).nice();
  const svg = d3.create('svg').attr('width', W).attr('height', H).attr('role', 'img').attr('aria-label', label);
  svg.append('g').attr('class', 'lf-grid').selectAll('line').data(y.ticks(4)).join('line')
    .attr('x1', m.l).attr('x2', W - m.r).attr('y1', (d) => y(d)).attr('y2', (d) => y(d));
  svg.append('g').attr('class', 'lf-axis').attr('transform', `translate(0,${H - m.b})`)
    .call(d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l - m.r) / 70))).tickFormat((d) => d + ' min').tickSizeOuter(0));
  svg.append('g').attr('class', 'lf-axis').attr('transform', `translate(${m.l},0)`)
    .call(d3.axisLeft(y).ticks(4).tickFormat(yfmt || d3.format('~s')).tickSizeOuter(0));
  return {W, x, y, svg};
}

function vline(svg, x, m, H, at, text) {
  svg.append('line').attr('x1', x(at)).attr('x2', x(at)).attr('y1', m.t).attr('y2', H - m.b)
    .style('stroke', 'var(--color-warn)').style('stroke-dasharray', '3 3');
  svg.append('text').attr('x', x(at) + 4).attr('y', m.t + 10).text(text);
}

function hover(svg, el, x, m, H, rows, key, lines) {
  const t = tip(el);
  const guide = svg.append('line').attr('class', 'lf-ref').attr('y1', m.t).attr('y2', H - m.b).style('display', 'none');
  const keys = rows.map(key);
  svg.append('rect').attr('x', m.l).attr('y', m.t).attr('width', Math.max(0, x.range()[1] - m.l)).attr('height', H - m.t - m.b)
    .style('fill', 'transparent')
    .on('pointermove', (ev) => {
      const r = rows[Math.max(0, d3.bisectRight(keys, x.invert(d3.pointer(ev)[0])) - 1)];
      if (!r) return;
      guide.attr('x1', x(key(r))).attr('x2', x(key(r))).style('display', null);
      tipAt(t, el, ev, lines(r));
    })
    .on('pointerleave', () => { t.hidden = true; guide.style('display', 'none'); });
}

function bars(el, rows, label, parts, total, endFmt = fmt.int, tip = null) {
  const max = d3.max(rows, total) || 1;
  el.replaceChildren(...rows.map((r) => {
    const line = el$('div', null, 'lf-bar');
    const track = el$('span', null, 'lf-track');
    parts(r).forEach(([v, color]) => { const s = el$('span'); s.style.width = (100 * v / max) + '%'; s.style.background = color; track.append(s); });
    line.append(el$('span', label(r)), track, el$('span', endFmt(total(r))));
    if (tip) line.title = tip(r);
    return line;
  }));
}

function td(v, f, cls) { return el$('td', empty(v) ? '—' : f ? fmt[f](v) : String(v), cls); }
// A link only to an https or http address; anything else shows as text.
const shortUrl = (u) => u.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '');
function link(url, text) {
  const u = String(url || '').trim();
  if (!/^https?:\/\//i.test(u)) return document.createTextNode(u);
  const a = el$('a', text || shortUrl(u)); a.href = u; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.title = u;
  return a;
}
function linkCell(url) { const c = el$('td', empty(url) ? '—' : null, 'lf-l lf-url'); if (!empty(url)) c.append(link(url)); return c; }

// Parts 2 and 3 (app-2.js, app-3.js) draw the page with these: each script runs in its own scope.
window.leadDashPart1 = {P, parseF, toggleF, anyOf, sum, share, toolCols, METHOD, VIA, bestFirst, decisionTags, META, NS, fieldsOf, fieldLabel, valueLabel, runLabel, runNow, picked, fmt, C, KIND_COLOR, el$, empty, load, profileColors, seriesColors, tip, tipAt, frame, vline, hover, bars, td, link, linkCell};
