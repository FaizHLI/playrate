/* playrate dashboard.
 *
 * No framework, no build step, no CDN — the published build is one HTML file,
 * so everything here has to be self-contained. Charts are hand-drawn SVG
 * against the validated palette; each one ships a hover tooltip and a table
 * twin so no value is reachable only by pointing at it.
 */
'use strict';

/* ---------------------------------------------------------------- helpers */
const $ = (sel, root = document) => root.querySelector(sel);

function el(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'html') node.innerHTML = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return node;
}

const svgEl = (tag, attrs = {}) => {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== null && v !== undefined) node.setAttribute(k, v);
  }
  return node;
};

const css = (name) =>
  getComputedStyle(document.documentElement).getPropertyValue(name).trim();

const num = (v, digits = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? '—' : (+v).toFixed(digits).replace(/\.0$/, '');

const pct = (v) => (v === null || v === undefined ? '—' : Math.round(v * 100) + '%');

const hours = (v) => (v === null || v === undefined ? '—' : num(v, 1) + 'h');

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'} ago`;

function relativeDate(iso) {
  if (!iso) return 'never';
  const days = Math.round((Date.now() - new Date(iso + 'T00:00:00').getTime()) / 86400000);
  if (days <= 0) return 'today';
  if (days === 1) return 'yesterday';
  if (days < 30) return plural(days, 'day');
  if (days < 365) return plural(Math.round(days / 30), 'month');
  const years = days / 365;
  return years < 1.95 ? 'over a year ago' : `${years.toFixed(1)} years ago`;
}

function longDate(iso) {
  if (!iso) return '—';
  return new Date(iso + 'T00:00:00').toLocaleDateString(undefined, {
    day: 'numeric', month: 'short', year: 'numeric',
  });
}

/* Confidence is the page's structural device — every claim shows its support. */
const CONF_PIPS = { high: 3, medium: 2, low: 1, none: 0 };

/* Mirrors metrics/confidence.py. Stats assembled here rather than in Python
   arrive without a level, and defaulting those to "none" would label a
   68-observation figure as unsupported. */
function levelFor(n) {
  if (n >= 30) return 'high';
  if (n >= 10) return 'medium';
  if (n >= 3) return 'low';
  return 'none';
}

function confidence(stat) {
  if (!stat) return null;
  const level = stat.confidence || levelFor(stat.n || 0);
  const pips = el('span', { class: 'pips' });
  for (let i = 0; i < 3; i++) {
    pips.append(el('i', { class: i < (CONF_PIPS[level] ?? 0) ? 'on' : '' }));
  }
  const label = level === 'none' ? 'not enough data' : level + ' confidence';
  return el('span', {
    class: 'conf', 'data-level': level,
    title: `${label}${stat.n ? ` · ${stat.n} observation${stat.n === 1 ? '' : 's'}` : ''}`,
  }, pips, label);
}

function tile(stat, { value, note, unit } = {}) {
  return el('div', { class: 'card tile' },
    el('span', { class: 'eyebrow' }, stat.label || ''),
    el('span', { class: 'value' }, value ?? '—', unit ? el('small', {}, ' ' + unit) : null),
    note ? el('span', { class: 'note' }, note) : null,
    stat.caveat ? el('span', { class: 'note' }, stat.caveat) : null,
    confidence(stat));
}

function sectionHead(eyebrow, title, blurb) {
  return el('div', { class: 'section-head' },
    el('div', { class: 'eyebrow' }, eyebrow),
    el('h2', {}, title),
    blurb ? el('p', { class: 'prose small' }, blurb) : null);
}

/* ----------------------------------------------------------------- charts */
/* Shared chrome. Charts re-render on resize so text stays at a real pixel
   size instead of being scaled up and down with a viewBox. */
function chartCard({ eyebrow, title, note, draw, table }) {
  const wrap = el('div', { class: 'chart-wrap' });
  const tip = el('div', { class: 'tip' });
  wrap.append(tip);

  const twin = el('div', { class: 'table-twin', hidden: true });
  const toggle = el('button', { class: 'ghost-btn', type: 'button' }, 'Table');
  toggle.addEventListener('click', () => {
    const showing = !twin.hidden;
    twin.hidden = showing;
    wrap.hidden = !showing;
    toggle.textContent = showing ? 'Table' : 'Chart';
  });
  if (table) twin.append(table());

  const card = el('div', { class: 'card chart-card' },
    el('div', { class: 'chart-head' },
      el('div', {},
        el('div', { class: 'eyebrow' }, eyebrow),
        el('h3', {}, title)),
      el('div', { class: 'spacer' }),
      table ? toggle : null),
    note ? el('p', { class: 'small dim' }, note) : null,
    wrap, twin);

  const render = () => {
    const width = wrap.clientWidth || 640;
    wrap.querySelectorAll('svg').forEach((n) => n.remove());
    wrap.append(draw(width, tip, wrap));
  };
  requestAnimationFrame(render);
  new ResizeObserver(render).observe(wrap);
  return card;
}

function showTip(tip, wrap, x, y, html) {
  tip.innerHTML = html;
  tip.classList.add('on');
  const w = tip.offsetWidth, h = tip.offsetHeight;
  const maxX = wrap.clientWidth - w - 4;
  tip.style.left = Math.max(4, Math.min(x - w / 2, maxX)) + 'px';
  tip.style.top = Math.max(0, y - h - 12) + 'px';
}

const hideTip = (tip) => tip.classList.remove('on');

function axes(svg, { x0, x1, y0, y1 }, ticks) {
  // Hairline, solid, one step off the surface. Never dashed.
  for (const t of ticks) {
    svg.append(svgEl('line', {
      x1: x0, x2: x1, y1: t.y, y2: t.y,
      stroke: css('--rule'), 'stroke-width': 1,
    }));
    svg.append(Object.assign(svgEl('text', {
      x: x0 - 8, y: t.y + 4, 'text-anchor': 'end',
      fill: css('--ink-muted'), 'font-size': 11,
      'font-family': css('--mono'),
    }), { textContent: t.label }));
  }
  svg.append(svgEl('line', {
    x1: x0, x2: x1, y1: y1, y2: y1, stroke: css('--axis'), 'stroke-width': 1,
  }));
}

function niceTicks(max, count = 4) {
  if (max <= 0) return [0, 1];
  const raw = max / count;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || mag * 10;
  const out = [];
  for (let v = 0; v <= max + step * 0.001; v += step) out.push(+v.toFixed(6));
  return out;
}

/* A line chart with an area wash — used for weekly hours. Single series, so
   no legend: the card title already names what is plotted. */
function lineChart(rows, { xKey, yKey, xLabel, yUnit }) {
  return (width, tip, wrap) => {
    const H = 210, padL = 44, padR = 18, padT = 14, padB = 30;
    const svg = svgEl('svg', {
      class: 'chart', width, height: H, viewBox: `0 0 ${width} ${H}`,
      role: 'img',
    });
    if (!rows.length) return svg;

    const x0 = padL, x1 = width - padR, y0 = padT, y1 = H - padB;
    const maxY = Math.max(...rows.map((r) => r[yKey]), 0.5);
    const ticks = niceTicks(maxY);
    const top = ticks[ticks.length - 1];
    const sx = (i) => (rows.length === 1 ? (x0 + x1) / 2
      : x0 + (i / (rows.length - 1)) * (x1 - x0));
    const sy = (v) => y1 - (v / top) * (y1 - y0);

    axes(svg, { x0, x1, y0, y1 },
      ticks.map((t) => ({ y: sy(t), label: String(t) })));

    const pts = rows.map((r, i) => [sx(i), sy(r[yKey])]);
    const line = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0]},${p[1]}`).join(' ');

    svg.append(svgEl('path', {
      d: `${line} L${pts[pts.length - 1][0]},${y1} L${pts[0][0]},${y1} Z`,
      fill: css('--series-1'), opacity: 0.10,
    }));
    svg.append(svgEl('path', {
      d: line, fill: 'none', stroke: css('--series-1'),
      'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round',
    }));

    // End marker with a 2px surface ring, plus one direct label — the endpoint
    // is the value that matters; the axis carries the rest.
    const last = pts[pts.length - 1];
    svg.append(svgEl('circle', {
      cx: last[0], cy: last[1], r: 4.5,
      fill: css('--series-1'), stroke: css('--surface'), 'stroke-width': 2,
    }));
    svg.append(Object.assign(svgEl('text', {
      x: last[0], y: last[1] - 12, 'text-anchor': 'end',
      fill: css('--ink-2'), 'font-size': 12, 'font-family': css('--mono'),
      stroke: css('--surface'), 'stroke-width': 3.5, 'paint-order': 'stroke fill',
    }), { textContent: num(rows[rows.length - 1][yKey], 1) + (yUnit || '') }));

    // First and last x labels only — a label under every week is noise.
    const xlab = (i, anchor) => Object.assign(svgEl('text', {
      x: sx(i), y: H - 9, 'text-anchor': anchor,
      fill: css('--ink-muted'), 'font-size': 11, 'font-family': css('--mono'),
    }), { textContent: xLabel(rows[i]) });
    svg.append(xlab(0, 'start'));
    if (rows.length > 1) svg.append(xlab(rows.length - 1, 'end'));

    // One transparent hit band per point, so the target is far bigger than the dot.
    const bandW = (x1 - x0) / Math.max(rows.length, 1);
    rows.forEach((r, i) => {
      const hit = svgEl('rect', {
        x: sx(i) - bandW / 2, y: y0, width: bandW, height: y1 - y0,
        fill: 'transparent',
      });
      hit.addEventListener('mouseenter', () =>
        showTip(tip, wrap, sx(i), sy(r[yKey]),
          `<b>${num(r[yKey], 1)}${yUnit || ''}</b><br>${xLabel(r, true)}`));
      hit.addEventListener('mouseleave', () => hideTip(tip));
      svg.append(hit);
    });
    return svg;
  };
}

/* Columns. `series` of length 1 draws plain columns; length 2 stacks them with
   a 2px surface gap between segments. */
function columnChart(rows, { series, xLabel, yUnit, colors }) {
  return (width, tip, wrap) => {
    const H = 210, padL = 44, padR = 14, padT = 14, padB = 34;
    const svg = svgEl('svg', {
      class: 'chart', width, height: H, viewBox: `0 0 ${width} ${H}`, role: 'img',
    });
    if (!rows.length) return svg;

    const x0 = padL, x1 = width - padR, y0 = padT, y1 = H - padB;
    const totals = rows.map((r) => series.reduce((a, k) => a + (r[k] || 0), 0));
    const ticks = niceTicks(Math.max(...totals, 1));
    const top = ticks[ticks.length - 1];
    const sy = (v) => y1 - (v / top) * (y1 - y0);

    axes(svg, { x0, x1, y0, y1 },
      ticks.map((t) => ({ y: sy(t), label: String(t) })));

    const band = (x1 - x0) / rows.length;
    const barW = Math.min(24, band * 0.62);
    const GAP = 2;

    rows.forEach((r, i) => {
      const cx = x0 + band * (i + 0.5);
      let cursor = y1;
      series.forEach((key, si) => {
        const v = r[key] || 0;
        if (v <= 0) return;
        const h = (v / top) * (y1 - y0);
        // Rounded at the data end, square at the baseline. The topmost visible
        // segment owns the rounding; interior segments stay square.
        const isTop = series.slice(si + 1).every((k) => !(r[k] > 0));
        const yTop = cursor - h;
        const rr = isTop ? Math.min(4, h / 2) : 0;
        svg.append(svgEl('path', {
          d: `M${cx - barW / 2},${cursor} L${cx - barW / 2},${yTop + rr}`
            + ` Q${cx - barW / 2},${yTop} ${cx - barW / 2 + rr},${yTop}`
            + ` L${cx + barW / 2 - rr},${yTop}`
            + ` Q${cx + barW / 2},${yTop} ${cx + barW / 2},${yTop + rr}`
            + ` L${cx + barW / 2},${cursor} Z`,
          fill: colors[si],
        }));
        cursor = yTop - GAP;
      });

      svg.append(Object.assign(svgEl('text', {
        x: cx, y: H - 12, 'text-anchor': 'middle',
        fill: css('--ink-muted'), 'font-size': 11, 'font-family': css('--mono'),
      }), { textContent: xLabel(r) }));

      const hit = svgEl('rect', {
        x: cx - band / 2, y: y0, width: band, height: y1 - y0, fill: 'transparent',
      });
      hit.addEventListener('mouseenter', () => showTip(tip, wrap, cx, sy(totals[i]),
        series.map((k) => `${k}: <b>${num(r[k] || 0, 1)}${yUnit || ''}</b>`).join('<br>')));
      hit.addEventListener('mouseleave', () => hideTip(tip));
      svg.append(hit);
    });
    return svg;
  };
}

function dataTable(headers, rows) {
  return () => el('table', { class: 'data' },
    el('thead', {}, el('tr', {}, headers.map((h) => el('th', {}, h)))),
    el('tbody', {}, rows.map((r) =>
      el('tr', {}, r.map((c, i) =>
        el('td', { class: i ? 'n' : '' }, c))))));
}

/* --------------------------------------------------------------- sections */
function renderSlot(data) {
  const coach = data.coach || {};
  const rec = coach.recommendation;
  const wrapper = el('section', { class: 'section' });

  if (!rec) {
    wrapper.append(sectionHead('Finish next', 'Nothing in flight'),
      el('div', { class: 'empty' },
        'No games are currently in progress. Start one from your backlog and '
        + 'run `playrate collect` again.'));
    return wrapper;
  }

  const progress = rec.progress ?? 0;
  const meter = el('div', { class: 'meter' },
    el('i', { style: `width:${Math.min(100, Math.max(3, progress * 100))}%` }));

  const stats = [
    ['Played', hours(rec.hours_played)],
    ['Left', rec.remaining_hours === null || rec.remaining_hours === undefined
      ? 'unknown' : hours(rec.remaining_hours)],
    ['Done', rec.progress === null || rec.progress === undefined ? '—' : pct(rec.progress)],
    ['Last played', relativeDate(rec.last_played)],
    ['At your pace', rec.eta_date ? longDate(rec.eta_date)
      : (rec.eta_weeks ? '> 2 years' : 'unknown')],
  ];

  const slot = el('div', { class: 'slot' },
    el('div', { class: 'slot-head' },
      el('div', { class: 'eyebrow' }, 'Continue · closest to done'),
      rec.backloggd_url ? el('a', { class: 'small', href: rec.backloggd_url,
        target: '_blank', rel: 'noopener' }, 'Open on Backloggd ↗') : null),
    el('div', { class: 'slot-title' }, rec.title),
    meter,
    el('div', { class: 'slot-stats' },
      stats.map(([k, v]) => el('div', { class: 'slot-stat' },
        el('span', { class: 'eyebrow' }, k),
        el('b', {}, v)))));

  if (coach.plan) {
    slot.append(el('div', { class: 'pledge' },
      el('span', { class: 'eyebrow' }, 'Your plan'),
      el('q', {}, coach.plan.text),
      el('p', { class: 'small dim', style: 'margin-top:6px' },
        coach.plan.rationale
        + (coach.plan.sessions_to_finish
          ? ` · about ${coach.plan.sessions_to_finish} session${coach.plan.sessions_to_finish === 1 ? '' : 's'} to the end`
          : '')
        + (coach.landmark && coach.landmark.days_away <= 10
          ? ` · a good moment to restart is ${coach.landmark.label}`
          : ''))));
  }

  wrapper.append(
    sectionHead('Finish next', 'Start here',
      'One recommendation, not a list. It is the game with the least left to '
      + 'play, because effort rises as a goal gets closer — not the newest or '
      + 'the best-reviewed.'),
    slot);

  if ((coach.runners_up || []).length) {
    wrapper.append(el('p', { class: 'small dim', style: 'margin-top:12px' },
      'After that: ' + coach.runners_up.map((r) => r.title).join(', ') + '.'));
  }
  return wrapper;
}

function renderVerdict(data) {
  const pr = data.playrate || {};
  const wip = data.wip || {};
  const cr = data.completion_rate || {};
  const backlog = data.backlog || {};

  const tiles = [];

  tiles.push(tile(
    { label: 'Games you finish', n: cr.n || 0,
      caveat: `Of ${cr.n || 0} settled games — ones you've stopped playing.` },
    { value: cr.value === null || cr.value === undefined ? '—' : pct(cr.value) }));

  tiles.push(tile(pr.velocity || {}, {
    value: num((pr.velocity || {}).value, 1), unit: 'h/week',
  }));

  tiles.push(tile(
    { label: 'In progress', n: wip.wip || 0,
      confidence: 'high',
      caveat: `Your target is ${wip.wip_target}. ${wip.over_limit
        ? 'Over by ' + wip.games_to_shed + '.' : 'Within target.'}` },
    { value: String(wip.wip ?? '—') }));

  tiles.push(tile(
    { label: 'Backlog', n: backlog.games || 0, confidence: 'high',
      caveat: `${backlog.priced || 0} of them have a known length; `
        + `${backlog.wishlist || 0} more are on the wishlist.` },
    { value: String(backlog.games ?? '—'),
      note: backlog.hours ? `about ${Math.round(backlog.hours)}h of play` : null }));

  return el('section', { class: 'section' },
    sectionHead('The state of things', 'Where you stand'),
    el('div', { class: 'grid grid-3' }, tiles));
}

function renderWip(data) {
  const wip = data.wip || {};
  const curve = data.wip_curve || [];
  const section = el('section', { class: 'section' });

  section.append(sectionHead('The lever', 'Why finishing is slow',
    'Little’s Law: how long something takes to get through a queue equals '
    + 'how many things are in the queue divided by how fast they leave. It is '
    + 'arithmetic, not opinion — and it means the number of games you keep '
    + 'on the go sets your time-to-finish more than how much you play.'));

  const body = el('div', { class: 'card' },
    el('p', { class: 'prose' },
      wip.cycle_time_months
        ? el('span', { html:
            `You have <b>${wip.wip}</b> game${wip.wip === 1 ? '' : 's'} in progress and `
            + `finish about <b>${num((wip.throughput || {}).value, 1)}</b> a year. `
            + `That puts the average game at roughly <b>${wip.cycle_time_months} months</b> `
            + `from start to finish. Holding just <b>${wip.wip_target}</b> at a time would `
            + `bring that to <b>${wip.target_cycle_time_months} months</b> — about `
            + `<b>${wip.months_saved_per_game} months sooner per game</b>, without playing `
            + 'a single extra hour.' })
        : 'Not enough finish history yet to estimate a cycle time.'),
    el('p', { class: 'small dim', style: 'margin-top:12px' }, wip.caveat || ''),
    confidence(wip.throughput || {}));

  section.append(body);

  if (curve.length) {
    section.append(el('div', { class: 'grid grid-2', style: 'margin-top:14px' },
      chartCard({
        eyebrow: 'Little’s Law',
        title: 'Months to finish a game, by how many you juggle',
        note: 'Your current position and your target are marked.',
        draw: (width, tip, wrap) => {
          const H = 210, padL = 44, padR = 18, padT = 14, padB = 34;
          const svg = svgEl('svg', { class: 'chart', width, height: H,
            viewBox: `0 0 ${width} ${H}`, role: 'img' });
          const x0 = padL, x1 = width - padR, y0 = padT, y1 = H - padB;
          const maxY = Math.max(...curve.map((c) => c.months));
          const ticks = niceTicks(maxY);
          const top = ticks[ticks.length - 1];
          const sx = (w) => x0 + ((w - curve[0].wip) / (curve[curve.length - 1].wip - curve[0].wip)) * (x1 - x0);
          const sy = (v) => y1 - (v / top) * (y1 - y0);
          axes(svg, { x0, x1, y0, y1 }, ticks.map((t) => ({ y: sy(t), label: String(t) })));

          const d = curve.map((c, i) => `${i ? 'L' : 'M'}${sx(c.wip)},${sy(c.months)}`).join(' ');
          svg.append(svgEl('path', { d, fill: 'none', stroke: css('--series-1'),
            'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));

          for (const c of curve) {
            svg.append(Object.assign(svgEl('text', {
              x: sx(c.wip), y: H - 12, 'text-anchor': 'middle',
              fill: css('--ink-muted'), 'font-size': 11, 'font-family': css('--mono'),
            }), { textContent: c.wip }));
          }

          const mark = (w, colour, label) => {
            const point = curve.find((c) => c.wip === w);
            if (!point) return;
            svg.append(svgEl('circle', { cx: sx(w), cy: sy(point.months), r: 5,
              fill: colour, stroke: css('--surface'), 'stroke-width': 2 }));
            // The line runs straight through where these labels sit, so each
            // one carries a surface-coloured halo — the same idea as the ring
            // on the marker, applied to text.
            svg.append(Object.assign(svgEl('text', {
              x: sx(w), y: sy(point.months) - 13, 'text-anchor': 'middle',
              fill: css('--ink-2'), 'font-size': 11.5, 'font-family': css('--mono'),
              stroke: css('--surface'), 'stroke-width': 3.5,
              'paint-order': 'stroke fill',
            }), { textContent: `${label} ${point.months}mo` }));
          };
          mark(wip.wip_target, css('--series-1'), 'target');
          mark(wip.wip, css('--series-2'), 'now');

          curve.forEach((c) => {
            const band = (x1 - x0) / curve.length;
            const hit = svgEl('rect', { x: sx(c.wip) - band / 2, y: y0,
              width: band, height: y1 - y0, fill: 'transparent' });
            hit.addEventListener('mouseenter', () => showTip(tip, wrap, sx(c.wip), sy(c.months),
              `<b>${c.months} months</b> per game<br>with ${c.wip} in progress`));
            hit.addEventListener('mouseleave', () => hideTip(tip));
            svg.append(hit);
          });
          return svg;
        },
        table: dataTable(['Games in progress', 'Months per game'],
          curve.map((c) => [String(c.wip), String(c.months)])),
      }),
      renderInFlight(data)));
  } else {
    section.append(el('div', { style: 'margin-top:14px' }, renderInFlight(data)));
  }
  return section;
}

function renderInFlight(data) {
  const games = (data.forecast || {}).games || [];
  const card = el('div', { class: 'card' },
    el('div', { class: 'eyebrow' }, 'In progress'),
    el('h3', { style: 'margin-bottom:10px' }, 'Nearest the end first'));

  if (!games.length) {
    card.append(el('div', { class: 'empty' }, 'Nothing in progress.'));
    return card;
  }

  const rows = el('div', { class: 'rows' });
  for (const g of games) {
    const p = g.progress;
    // A game with no ending has no hours "left". Reporting 0 there would read
    // as "almost done" when it means the opposite.
    const unfinishable = g.endless || g.past_reference;
    let figure;
    if (unfinishable) figure = 'no finish line';
    else if (g.remaining_hours === null || g.remaining_hours === undefined) figure = 'length unknown';
    else figure = hours(g.remaining_hours) + ' left';

    rows.append(el('div', { class: 'row' },
      el('div', {},
        el('div', { class: 'row-title' }, g.title, ' ',
          g.endless ? el('span', { class: 'tag', title:
            'No meaningful completion time for this game, so it is left out of '
            + 'every completion figure.' }, 'endless')
          : g.past_reference ? el('span', { class: 'tag', title:
            'You are past the point most players stop.' }, 'past the end') : null),
        el('div', { class: 'row-meta' },
          `${hours(g.hours_played)} played · last played ${relativeDate(g.last_played)}`
          + (g.reference_basis && !unfinishable
            ? ` · length from ${g.reference_basis}` : ''))),
      el('div', { class: 'row-figure' },
        unfinishable ? el('span', { class: 'dim' }, figure) : figure,
        el('div', { class: 'row-meta' },
          !unfinishable && g.eta_date ? longDate(g.eta_date) : '')),
      p === null || p === undefined || unfinishable ? null
        : el('div', { class: 'row-meter' },
            el('div', { class: 'meter' },
              el('i', { style: `width:${Math.min(100, Math.max(2, p * 100))}%` })))));
  }
  card.append(rows);

  const cal = (data.forecast || {}).calibration || {};
  if (cal.value) {
    card.append(el('p', { class: 'small dim', style: 'margin-top:12px' },
      `Hours left are the community median. Your finished games took ${cal.value}× `
      + 'that median, so the realistic figure is nearer the top of the range.'),
      confidence(cal));
  }
  return card;
}

function renderPace(data) {
  const pr = data.playrate || {};
  const weekly = pr.weekly_series || [];
  const byDay = (pr.by_day || []).filter((d) => d.sessions > 0 || d.hours > 0);
  const grid = el('div', { class: 'grid grid-2' });

  if (weekly.length) {
    grid.append(chartCard({
      eyebrow: 'Play rate',
      title: 'Hours per week',
      note: 'Weeks with no play are included — leaving them out would flatter the average.',
      draw: lineChart(weekly, {
        yKey: 'hours', yUnit: 'h',
        xLabel: (r, full) => full ? `week of ${longDate(r.week)}`
          : new Date(r.week + 'T00:00:00').toLocaleDateString(undefined,
              { day: 'numeric', month: 'short' }),
      }),
      table: dataTable(['Week beginning', 'Hours'],
        weekly.map((r) => [longDate(r.week), num(r.hours, 1)])),
    }));
  }

  if (byDay.length) {
    grid.append(chartCard({
      eyebrow: 'Play rate',
      title: 'Which days you actually play',
      note: 'Only dates are recorded, never times — so there is no hour-of-day view here.',
      draw: columnChart(pr.by_day || [], {
        series: ['hours'], yUnit: 'h', colors: [css('--series-1')],
        xLabel: (r) => r.day.slice(0, 3),
      }),
      table: dataTable(['Day', 'Hours', 'Sessions'],
        (pr.by_day || []).map((r) => [r.day, num(r.hours, 1), String(r.sessions)])),
    }));
  }

  const extras = el('div', { class: 'grid grid-3', style: 'margin-top:14px' });
  if (pr.median_session) extras.append(tile(pr.median_session, {
    value: num(pr.median_session.value, 1), unit: 'h',
    note: 'Half your sessions are longer than this.',
  }));
  if (pr.sessions_per_week) extras.append(tile(pr.sessions_per_week, {
    value: num(pr.sessions_per_week.value, 1), unit: 'a week',
  }));
  if (pr.discovery_ratio) extras.append(tile(pr.discovery_ratio, {
    value: pr.discovery_ratio.value === null || pr.discovery_ratio.value === undefined
      ? '—' : pct(pr.discovery_ratio.value),
    note: 'Share of recent hours spent on games you had never played.',
  }));

  return el('section', { class: 'section' },
    sectionHead('Your pace', 'How you actually play',
      'Everything here comes from dated play sessions, so it only reaches back '
      + 'as far as your journal does.'),
    grid, extras);
}

function renderHistory(data) {
  const years = Object.entries(data.ended_by_year || {})
    .map(([year, v]) => ({ year, finished: v.finished, dropped: v.dropped }));
  const section = el('section', { class: 'section' });

  section.append(sectionHead('The long view', 'Finished versus abandoned',
    'Dated by when you last played each game, which Steam records for '
    + 'everything you have ever launched. "Finished" means the hours in it '
    + 'reached most of what the game takes — almost nobody marks completion, '
    + 'so it is inferred.'));

  const grid = el('div', { class: 'grid grid-2' });

  if (years.length) {
    grid.append(chartCard({
      eyebrow: 'Outcomes',
      title: 'Games settled each year',
      draw: (width, tip, wrap) => {
        const svg = columnChart(years, {
          series: ['finished', 'dropped'], colors: [css('--series-1'), css('--series-2')],
          xLabel: (r) => r.year.slice(2),
        })(width, tip, wrap);
        return svg;
      },
      table: dataTable(['Year', 'Finished', 'Abandoned'],
        years.map((r) => [r.year, String(r.finished), String(r.dropped)])),
    }));
    // Two series, so a legend is always present — identity is never colour alone.
    grid.lastChild.insertBefore(
      el('div', { class: 'legend' },
        el('span', {}, el('i', { style: `background:${css('--series-1')}` }), 'Finished'),
        el('span', {}, el('i', { style: `background:${css('--series-2')}` }), 'Abandoned')),
      grid.lastChild.lastChild);
  }

  const drop = (data.coach || {}).drop_profile || {};
  const dropCard = el('div', { class: 'card' },
    el('div', { class: 'eyebrow' }, 'Where you stop'),
    el('h3', { style: 'margin-bottom:8px' },
      drop.n ? `You typically stop at ${pct(drop.median_progress)}` : 'Not enough data yet'));

  if (drop.n) {
    dropCard.append(
      el('p', { class: 'prose small' },
        `Across ${drop.n} abandoned games the median was ${pct(drop.median_progress)} `
        + `done after ${hours(drop.median_hours)}. That is ${Math.round(drop.total_hours)}h `
        + 'invested in games you did not finish.'),
      confidence({ n: drop.n, confidence: drop.n >= 30 ? 'high' : drop.n >= 10 ? 'medium' : 'low' }));

    if ((drop.near_misses || []).length) {
      dropCard.append(
        el('h3', { style: 'margin:18px 0 4px' }, 'Abandoned within reach of the end'),
        el('p', { class: 'small dim' },
          'The cheapest finishes available to you — already past halfway.'),
        el('div', { class: 'rows' }, drop.near_misses.slice(0, 6).map((g) =>
          el('div', { class: 'row' },
            el('div', {},
              el('div', { class: 'row-title' }, g.title),
              el('div', { class: 'row-meta' },
                `${pct(g.progress)} done · last played ${relativeDate(g.last_played)}`)),
            el('div', { class: 'row-figure' }, hours(g.remaining_hours) + ' left')))));
    }
  } else {
    dropCard.append(el('p', { class: 'prose small' },
      'Once a few more games settle, this will show where in a game you tend '
      + 'to stop and how much time goes in first.'));
  }
  grid.append(dropCard);
  section.append(grid);
  return section;
}

function renderNudges(data) {
  const nudges = (data.coach || {}).nudges || [];
  if (!nudges.length) return null;
  const card = el('div', { class: 'card' });
  for (const n of nudges) {
    const body = el('div', { class: 'nudge', 'data-severity': n.severity || 'info' },
      el('h3', {}, el('span', { class: 'nudge-flag' }), n.title),
      el('p', { class: 'prose small' }, n.body));
    if ((n.games || []).length) {
      body.append(el('div', { class: 'rows', style: 'margin-top:8px' },
        n.games.map((g) => el('div', { class: 'row' },
          el('div', {},
            el('div', { class: 'row-title' }, g.title),
            el('div', { class: 'row-meta' },
              `${hours(g.hours)} played${g.progress != null ? ` · ${pct(g.progress)} done` : ''}`)),
          el('div', { class: 'row-figure' },
            el('span', { class: 'tag is-warn' }, `${g.days_idle}d idle`))))));
    }
    card.append(body);
  }
  return el('section', { class: 'section' },
    sectionHead('What to change', 'Worth your attention',
      'Ordered by how much each would change, not by how bad it sounds.'),
    card);
}

function renderMethod(data) {
  const meta = data.meta || {};
  const sources = meta.sources || {};
  const errors = meta.errors || {};

  const entries = [
    ['Why the game closest to done, rather than the one you most want to play?',
     'Effort rises as a goal gets nearer — the classic goal-gradient effect, '
     + 'shown in a coffee-card field study where customers accelerated as they '
     + 'approached a free drink, and where a head start on a longer card '
     + 'produced faster completion than an empty shorter one. Ranking by what '
     + 'is left, rather than by what is newest, puts that gradient to work.',
     'Kivetz, Urminsky & Zheng (2006), Journal of Marketing Research 43(1), 39–58.'],

    ['Why an if–then plan instead of a goal?',
     'Spelling out when, where and how you will act reliably outperforms '
     + 'intending to act. A meta-analysis of 94 tests found a medium-to-large '
     + 'effect on goal attainment (d = 0.65); the effect has held across a much '
     + 'larger body of work since. Note the honest limit: those studies are '
     + 'mostly about health and academic behaviour, not finishing video games. '
     + 'The mechanism transfers plausibly; the number does not.',
     'Gollwitzer & Sheeran (2006), Advances in Experimental Social Psychology 38, 69–119.'],

    ['Why does the number of games I have on the go matter so much?',
     'Little’s Law: for any queue at steady state, average time in the '
     + 'system equals work in progress divided by throughput. It is an '
     + 'identity, so it holds regardless of how you feel about it — halve what '
     + 'is in flight and you halve the average time to finish each one. The '
     + 'assumption it needs is a stable system, which a growing backlog '
     + 'violates, so treat the figure as a comparison rather than a promise.',
     'Little (1961), Operations Research 9(3), 383–387.'],

    ['Why use someone else’s completion time instead of my own sense of it?',
     'Asked how much is left, people reason from the inside — picturing the '
     + 'part they are in — and systematically underestimate. The documented '
     + 'correction is to take the outside view: look at the distribution of '
     + 'outcomes for comparable cases. HowLongToBeat’s medians are that '
     + 'reference class, and your own finished games calibrate it to you.',
     'Kahneman & Tversky (1979); Lovallo & Kahneman (2003), Harvard Business Review.'],

    ['Why does the page mention Mondays and the first of the month?',
     'Motivation to pursue a goal jumps right after a temporal landmark — a '
     + 'new week, month or year — apparently because the landmark separates you '
     + 'from a previous, less impressive self. Gym visits, diet searches and '
     + 'goal commitments all rise at these moments, so they are a better moment '
     + 'to restart something than an arbitrary Tuesday.',
     'Dai, Milkman & Riis (2014), Management Science 60(10), 2563–2582.'],

    ['Why only one recommendation?',
     'This one is a design stance, not a proven effect, and it would be '
     + 'dishonest to dress it up. The famous result that more options reduce '
     + 'follow-through did not survive replication: a meta-analysis of 63 '
     + 'conditions found a mean effect near zero. The reason there is one game '
     + 'here is simpler — a dashboard that recommends four games recommends '
     + 'nothing.',
     'Iyengar & Lepper (2000); refuted in aggregate by Scheibehenne, Greifeneder & Todd (2010), Journal of Consumer Research 37(3), 409–425.'],

    ['How is "finished" decided, given I never mark it?',
     'By progress, not by a label. A game counts as finished when the hours in '
     + 'it reach 80% of what the game takes according to HowLongToBeat, or 60% '
     + 'of its achievements when no completion time exists. Games with no '
     + 'ending — multiplayer, roguelikes, anything with hundreds of hours and '
     + 'no story — are marked endless and excluded from every completion '
     + 'figure, so they cannot drag the rate down.',
     'Thresholds are in playrate/metrics/outcome.py and are yours to change.'],

    ['Where do the dates come from if my journal is only a few weeks old?',
     'Steam records the last time you launched every app you own, which is what '
     + 'makes a decade of history available. That is enough to date when each '
     + 'game stopped, which is what the finish-rate estimate needs. It is not '
     + 'enough to date when each game *started*, so time-to-finish for past '
     + 'games is not shown — only the rate at which they settle.',
     'Steam Web API, IPlayerService/GetOwnedGames.'],
  ];

  const method = el('div', { class: 'card method' },
    entries.map(([q, a, cite]) =>
      el('details', {},
        el('summary', {}, q),
        el('p', { class: 'prose small' }, a),
        el('cite', {}, cite))));

  const provenance = [];
  for (const [name, stats] of Object.entries(sources)) {
    provenance.push(`${name}: ${Object.entries(stats)
      .map(([k, v]) => `${k}=${v}`).join(', ')}`);
  }
  for (const [name, message] of Object.entries(errors)) {
    provenance.push(`${name} failed: ${message}`);
  }

  return el('section', { class: 'section' },
    sectionHead('Method', 'What this is based on, and where it is thin',
      'Every claim above rests on something. Here is what, including the places '
      + 'the evidence is weaker than the confident tone might suggest.'),
    method,
    provenance.length
      ? el('p', { class: 'small dim', style: 'margin-top:14px' },
          'Collected ' + (meta.captured || data.generated) + ' · ' + provenance.join(' · '))
      : null);
}

/* ------------------------------------------------------------------- boot */
function render(data) {
  const app = $('#app');
  app.textContent = '';
  $('#generated').textContent = 'as of ' + longDate(data.generated);

  app.append(renderSlot(data));
  app.append(renderVerdict(data));
  app.append(renderWip(data));
  const nudges = renderNudges(data);
  if (nudges) app.append(nudges);
  app.append(renderPace(data));
  app.append(renderHistory(data));
  app.append(renderMethod(data));
}

function initTheme() {
  const stored = localStorage.getItem('playrate-theme');
  if (stored) document.documentElement.setAttribute('data-theme', stored);
  $('#theme-toggle').addEventListener('click', () => {
    const dark = document.documentElement.getAttribute('data-theme') === 'dark'
      || (!document.documentElement.getAttribute('data-theme')
          && matchMedia('(prefers-color-scheme: dark)').matches);
    const next = dark ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('playrate-theme', next);
    // Charts read colours from CSS custom properties, so they must redraw.
    window.dispatchEvent(new Event('resize'));
  });
}

async function boot() {
  initTheme();
  let data = null;
  try {
    data = JSON.parse($('#playrate-data').textContent);
  } catch (_) { /* falls through to the fetch */ }

  if (!data) {
    try {
      const resp = await fetch('data/insights.json', { cache: 'no-store' });
      if (!resp.ok) throw new Error(String(resp.status));
      data = await resp.json();
    } catch (err) {
      $('#app').replaceChildren(el('div', { class: 'empty' },
        'No data yet. Run ', el('code', {}, 'playrate collect'),
        ' to gather it, then reload.'));
      return;
    }
  }
  render(data);
}

boot();
