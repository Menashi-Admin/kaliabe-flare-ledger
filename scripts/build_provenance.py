"""Build the provenance page (data history) from the git history of this repo.

Every number on web/public/proof.html is computed here, at build time, from:
  * the git history of web/public/data/live/*.json (one commit per FIRMS pull),
  * the git history of web/public/data/news/feed.json (one commit per news pull),
  * data/provenance/runs.json (GitHub Actions run history, written by
    scripts/snapshot_runs.py; its fetch time is printed on the page),
  * docs/DATA-SOURCES-REGISTRY.md (the source checksum registry) and the seed.

Nothing is typed in by hand. If an input is missing the page says so.

Outputs:
  web/public/data/provenance.json   machine-readable copy of everything shown
  web/public/proof.html             the provenance page (static, no JS needed)

Usage: python3 scripts/build_provenance.py
"""
import datetime as dt
import html
import json
import os
import re
import statistics
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_URL = 'https://github.com/Menashi-Admin/kaliabe-flare-ledger'
LIVE = 'web/public/data/live/live_thermal.json'
HIST = 'web/public/data/live/firms_history.json'
NEWS = 'web/public/data/news/feed.json'
RUNS = os.path.join(ROOT, 'data/provenance/runs.json')
REGISTRY = os.path.join(ROOT, 'docs/DATA-SOURCES-REGISTRY.md')
SEED = os.path.join(ROOT, 'data/gfmr_nigeria_sites_seed.json')
OUT_JSON = os.path.join(ROOT, 'web/public/data/provenance.json')
OUT_HTML = os.path.join(ROOT, 'web/public/proof.html')
CRON = {'live-thermal.yml': '06:30', 'news-feed.yml': '07:15'}
BOT = 'kaliabe-live-bot'


def git(*args):
    return subprocess.run(['git', '-C', ROOT, *args], capture_output=True, check=True, timeout=120).stdout.decode('utf-8', 'replace')


def history(path):
    """Every commit that touched `path`, oldest first, with the file as it was."""
    out = []
    for line in git('log', '--reverse', '--format=%H\t%cI\t%an\t%s', '--', path).splitlines():
        sha, when, author, subject = line.split('\t', 3)
        try:
            body = json.loads(git('show', f'{sha}:{path}'))
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            body = None  # deleted or unreadable at this commit
        out.append({'sha': sha, 'at': when, 'author': author, 'subject': subject, 'body': body})
    return out


def utc(s):
    return dt.datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone(dt.timezone.utc)


def ts(x):
    return str(x or '-').replace('+00:00', '').replace('T', ' ').replace('Z', '')[:16] + ' UTC' if x else '-'


def esc(x):
    return html.escape(str(x), quote=True)


def fmt(n):
    return f'{n:,}'


def thermal_snapshots():
    snaps = []
    for c in history(LIVE):
        m = (c['body'] or {}).get('meta', {})
        snaps.append({
            'sha': c['sha'], 'committed': c['at'], 'author': c['author'], 'bot': c['author'] == BOT,
            'retrieved': m.get('retrieved'), 'latest_acquisition': m.get('latest_acquisition'),
            'rows_in_bbox': sum(f.get('rows_in_bbox') or 0 for f in m.get('files', [])),
            'satellites': [f.get('satellite') for f in m.get('files', [])],
            'points_24h': m.get('points_24h'), 'points_24h_at_sites': m.get('points_24h_at_sites'),
            'sites_detected_24h': m.get('sites_detected_24h'), 'sites_detected_window': m.get('sites_detected_window'),
            'window_nights': m.get('window_nights'), 'match_radius_km': m.get('match_radius_km'),
        })
    return snaps


def nights_record():
    """Union of the rolling 30-night history across every commit: the full nightly record."""
    nights = {}
    for c in history(HIST):
        for d, rec in ((c['body'] or {}).get('nights') or {}).items():
            tot = sum(v['n'] for v in rec['sites'].values())
            if d not in nights or tot >= nights[d]['_tot']:
                nights[d] = dict(rec, _tot=tot, _sha=c['sha'])
    return nights


def news_snapshots():
    snaps, seen, matched = [], set(), set()
    for c in history(NEWS):
        b = c['body'] or {}
        m = b.get('meta', {})
        for it in b.get('feed', []):
            seen.add(it.get('url'))
            if it.get('matched_sites'):
                matched.add(it.get('url'))
        snaps.append({'sha': c['sha'], 'committed': c['at'], 'author': c['author'], 'bot': c['author'] == BOT,
                      'retrieved': m.get('retrieved'), 'items': m.get('items'),
                      'matched_site_items': m.get('matched_site_items'), 'errors': m.get('errors') or [],
                      'window_days': m.get('window_days'), 'sources': m.get('sources') or []})
    return snaps, len(seen - {None}), len(matched - {None})


def day_range(a, b):
    d = a
    while d <= b:
        yield d
        d += dt.timedelta(days=1)


def timeline(runs, snaps, first, last):
    """One row per UTC day: what ran, what it concluded, what it committed."""
    rows = []
    by_day_runs, by_day_snaps = {}, {}
    for r in runs:
        by_day_runs.setdefault(r['created_at'][:10], []).append(r)
    for s in snaps:
        by_day_snaps.setdefault(utc(s['committed']).date().isoformat(), []).append(s)
    for d in day_range(first, last):
        k = d.isoformat()
        rs, ss = by_day_runs.get(k, []), by_day_snaps.get(k, [])
        recovered = [r for r in rs if r['conclusion'] == 'success' and any(a['conclusion'] != 'success' for a in r.get('earlier_attempts', []))]
        ok = [r for r in rs if r['conclusion'] == 'success']
        bad = [r for r in rs if r['conclusion'] not in ('success', None)]
        if recovered:
            status = 'recovered'
        elif ok:
            status = 'ok' if ss else 'nochange'
        elif bad:
            status = 'failed'
        elif ss:
            status = 'manual'
        else:
            status = 'none'
        rows.append({'date': k, 'status': status, 'runs': rs, 'snaps': ss})
    return rows


def parse_registry():
    if not os.path.exists(REGISTRY):
        return None
    t = open(REGISTRY, encoding='utf-8').read()
    gen = re.search(r'Generated by `scripts/validate_sources.py` on \*\*([^*]+)\*\*', t)
    res = re.search(r'Result: \*\*([^*]+)\*\*', t)
    rows = [l for l in t.splitlines() if l.startswith('| [')]
    return {'generated': gen.group(1) if gen else None, 'result': res.group(1) if res else None,
            'sources': len(rows), 'match': sum('| MATCH |' in l for l in rows),
            'changed': sum('CHANGED' in l for l in rows), 'pinned': sum(('| MATCH |' in l) or ('CHANGED' in l) for l in rows)}


def last_commit(path):
    line = git('log', '-1', '--format=%H\t%cI', '--', path).strip()
    if not line:
        return None
    sha, when = line.split('\t')
    return {'sha': sha, 'at': when}


def build():
    built_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    head = git('rev-parse', 'HEAD').strip()
    runs_doc = json.load(open(RUNS)) if os.path.exists(RUNS) else None
    wf = (runs_doc or {}).get('workflows', {})
    t_snaps = thermal_snapshots()
    n_snaps, news_urls, news_matched_urls = news_snapshots()
    nights = nights_record()
    seed = json.load(open(SEED))
    reg = parse_registry()

    first = min(utc(t_snaps[0]['committed']).date(), utc(n_snaps[0]['committed']).date())
    last = built_at.date()
    t_rows = timeline(wf.get('live-thermal.yml', []), t_snaps, first, last)
    n_first = utc(n_snaps[0]['committed']).date()
    n_rows = [r if dt.date.fromisoformat(r['date']) >= n_first else dict(r, status='before')
              for r in timeline(wf.get('news-feed.yml', []), n_snaps, first, last)]

    def max_gap(snaps):
        ts = sorted(utc(s['committed']) for s in snaps if s['bot'])
        g = max(((b - a).total_seconds() / 3600, a, b) for a, b in zip(ts, ts[1:]))
        return {'hours': round(g[0], 1), 'from': g[1].isoformat(), 'to': g[2].isoformat()}

    def gap_around(snaps, day):
        ts = sorted(utc(s['committed']) for s in snaps)
        d0 = dt.datetime.fromisoformat(day + 'T00:00:00+00:00')
        before = [t for t in ts if t < d0]
        after = [t for t in ts if t >= d0 + dt.timedelta(days=1)]
        if before and after:
            return round((after[0] - before[-1]).total_seconds() / 3600, 1)
        return None

    def counts(rows):
        c = {}
        for r in rows:
            c[r['status']] = c.get(r['status'], 0) + 1
        return c

    def delays(runs, wfname):
        hh, mm = map(int, CRON[wfname].split(':'))
        out = []
        for r in runs:
            if r['event'] != 'schedule':
                continue
            t = utc(r['run_started_at'] or r['created_at'])
            slot = t.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if slot > t:  # started before today's slot, so it is yesterday's run, late
                slot -= dt.timedelta(days=1)
            out.append((t - slot).total_seconds() / 3600)
        return out

    t_delay = delays(wf.get('live-thermal.yml', []), 'live-thermal.yml')
    n_delay = delays(wf.get('news-feed.yml', []), 'news-feed.yml')

    # Nightly record: sites seen on a night pass, by UTC night.
    night_rows = []
    ever = set()
    for d in sorted(nights):
        s = [sid for sid, v in nights[d]['sites'].items() if v['nd'] > 0]
        ever |= set(s)
        night_rows.append({'night': d, 'sites_night_detected': len(s), 'detections_at_sites': nights[d]['_tot'],
                           'satellites': nights[d].get('satellites', []), 'from_commit': nights[d]['_sha']})
    seed_ids = {s['site_id'] for s in seed}
    active_2025 = {s['site_id'] for s in seed if s.get('last_year') == 2025 and (s.get('latest_year_vol_m3') or 0) > 0}
    inactive = seed_ids - active_2025
    ever_seed = ever & seed_ids
    cross = {
        'seed_sites': len(seed_ids),
        'gfmr_active_2025': len(active_2025),
        'seen_live_any_night': len(ever_seed),
        'active_2025_seen_live': len(ever_seed & active_2025),
        'active_2025_not_seen_live': len(active_2025 - ever_seed),
        'not_active_2025_seen_live': len(ever_seed & inactive),
    }

    errs = {}
    for s in n_snaps:
        for e in s['errors']:
            errs[e] = errs.get(e, 0) + 1

    incidents = []
    for wfname, rows in (('live-thermal.yml', t_rows), ('news-feed.yml', n_rows)):
        for r in rows:
            if r['status'] in ('recovered', 'failed', 'none'):
                incidents.append({'workflow': wfname, 'date': r['date'], 'status': r['status'],
                                  'gap_hours': gap_around(t_snaps if wfname == 'live-thermal.yml' else n_snaps, r['date']) if r['status'] == 'none' else None,
                                  'runs': [{'url': x['html_url'], 'number': x['run_number'], 'attempt': x['run_attempt'], 'conclusion': x['conclusion'],
                                            'earlier_attempts': x.get('earlier_attempts', [])} for x in r['runs']],
                                  'commits': [x['sha'] for x in r['snaps']]})

    latest_t, latest_n = t_snaps[-1], n_snaps[-1]
    data = {
        'built_at': built_at.isoformat(), 'built_from_commit': head, 'repo': REPO_URL,
        'runs_fetched_at': (runs_doc or {}).get('fetched_at'),
        'span': {'first_day': first.isoformat(), 'last_day': last.isoformat(), 'days': (last - first).days + 1},
        'thermal': {
            'snapshot_commits': len(t_snaps), 'bot_commits': sum(s['bot'] for s in t_snaps),
            'runs': len(wf.get('live-thermal.yml', [])), 'day_status': counts(t_rows),
            'start_delay_h_median': round(statistics.median(t_delay), 1) if t_delay else None,
            'start_delay_h_max': round(max(t_delay), 1) if t_delay else None,
            'scheduled_runs': sum(r['event'] == 'schedule' for r in wf.get('live-thermal.yml', [])),
            'scheduled_slots': (last - first).days, 'max_gap': max_gap(t_snaps),
            'nights_recorded': len(night_rows), 'first_night': night_rows[0]['night'] if night_rows else None,
            'last_night': night_rows[-1]['night'] if night_rows else None,
            'latest': latest_t, 'match_radius_km': latest_t['match_radius_km'],
        },
        'news': {
            'snapshot_commits': len(n_snaps), 'runs': len(wf.get('news-feed.yml', [])), 'day_status': counts(n_rows),
            'start_delay_h_median': round(statistics.median(n_delay), 1) if n_delay else None,
            'first_day': n_first.isoformat(), 'days': (last - n_first).days + 1, 'max_gap': max_gap(n_snaps),
            'distinct_headlines': news_urls, 'distinct_matched_headlines': news_matched_urls,
            'source_errors': errs, 'latest': latest_n,
        },
        'ci': {'runs': wf.get('ci.yml', []), 'registry': reg},
        'cross_check': cross,
        'nights': night_rows,
        'timeline': {'thermal': [{'date': r['date'], 'status': r['status']} for r in t_rows],
                     'news': [{'date': r['date'], 'status': r['status']} for r in n_rows]},
        'incidents': incidents,
        'seed_last_commit': last_commit('data/gfmr_nigeria_sites_seed.json'),
    }
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    json.dump(data, open(OUT_JSON, 'w'), indent=1)
    open(OUT_HTML, 'w', encoding='utf-8').write(render(data, t_rows, n_rows))
    print(f"provenance: {data['span']['days']} days, {len(t_snaps)} thermal + {len(n_snaps)} news snapshots, "
          f"{len(night_rows)} nights, {len(incidents)} incidents; built from {head[:7]}")


# ---------------------------------------------------------------- rendering

LABEL = {'ok': 'Pulled and committed', 'nochange': 'Ran, no change to commit', 'recovered': 'Failed, recovered by re-run',
         'failed': 'Failed', 'manual': 'Committed by hand (no scheduled run)', 'none': 'No run started this UTC day',
         'before': 'Job not yet created'}


def commit_link(sha, text=None):
    return f'<a href="{REPO_URL}/commit/{sha}"><code>{esc(text or sha[:7])}</code></a>'


def hm(s):
    return utc(s).strftime('%H:%M') if s else '-'


def strip(rows, name):
    cells, prev = [], None
    for r in rows:
        if r['date'][:7] != prev:
            cells.append(f'<span class="strip__m" aria-hidden="true">{dt.date.fromisoformat(r["date"]).strftime("%b %Y")}</span>')
            prev = r['date'][:7]
        tip = f"{r['date']}: {LABEL[r['status']]}"
        href = None
        if r['snaps']:
            href = f"{REPO_URL}/commit/{r['snaps'][-1]['sha']}"
        elif r['runs']:
            href = r['runs'][-1]['html_url']
        inner = f'<span class="cell cell--{r["status"]}" title="{esc(tip)}"></span>'
        cells.append(f'<a href="{esc(href)}" aria-label="{esc(tip)}">{inner}</a>' if href else f'<span class="cellwrap" aria-label="{esc(tip)}">{inner}</span>')
    return f'<div class="strip" role="list" aria-label="{esc(name)}">{"".join(cells)}</div>'


def months_axis(rows):
    out, prev = [], None
    for r in rows:
        m = r['date'][:7]
        out.append(f'<span class="axis__m">{dt.date.fromisoformat(r["date"]).strftime("%b")}</span>' if m != prev else '<span></span>')
        prev = m
    return f'<div class="strip strip--axis" aria-hidden="true">{"".join(out)}</div>'


def spark(night_rows, w=640, h=90):
    if not night_rows:
        return ''
    vals = [n['sites_night_detected'] for n in night_rows]
    top = max(vals) or 1
    bw = w / len(vals)
    bars = []
    for i, n in enumerate(night_rows):
        bh = max(1, n['sites_night_detected'] / top * (h - 14))
        bars.append(f'<rect x="{i * bw:.1f}" y="{h - bh:.1f}" width="{max(bw - 1, 1):.1f}" height="{bh:.1f}">'
                    f'<title>{n["night"]}: {n["sites_night_detected"]} sites seen on a night pass</title></rect>')
    return (f'<svg class="spark" viewBox="0 0 {w} {h}" preserveAspectRatio="none" role="img" '
            f'aria-label="Sites seen per night, {night_rows[0]["night"]} to {night_rows[-1]["night"]}">'
            f'{"".join(bars)}</svg><p class="spark__lab">Tallest bar: {top} sites</p>')


def day_table(t_rows, n_rows):
    trs = []
    for t, n in reversed(list(zip(t_rows, n_rows))):
        def run_cell(r):
            if not r['runs']:
                return '<td class="muted">no run</td>'
            parts = []
            for x in r['runs']:
                ea = ''.join(f' <span class="tag tag--failed">attempt {a["attempt"]} {esc(a["conclusion"])}</span>' for a in x.get('earlier_attempts', []))
                parts.append(f'<a href="{esc(x["html_url"])}">{hm(x["run_started_at"] or x["created_at"])}</a> '
                             f'<span class="tag tag--{"ok" if x["conclusion"] == "success" else "failed"}">{esc(x["conclusion"])}</span>{ea}')
            return '<td>' + '<br>'.join(parts) + '</td>'
        ts = t['snaps'][-1] if t['snaps'] else None
        ns = n['snaps'][-1] if n['snaps'] else None
        trs.append(
            '<tr>'
            f'<td><code>{t["date"]}</code></td>'
            + run_cell(t)
            + (f'<td>{commit_link(ts["sha"])}</td><td class="num">{fmt(ts["rows_in_bbox"])}</td>'
               f'<td class="num">{fmt(ts["points_24h_at_sites"] or 0)} / {fmt(ts["points_24h"] or 0)}</td>'
               f'<td class="num">{ts["sites_detected_24h"]}</td>' if ts else '<td class="muted">-</td><td></td><td></td><td></td>')
            + run_cell(n)
            + (f'<td>{commit_link(ns["sha"])}</td><td class="num">{ns["items"]}</td><td class="num">{ns["matched_site_items"]}</td>'
               if ns else '<td class="muted">-</td><td></td><td></td>')
            + '</tr>')
    return ''.join(trs)


def render(d, t_rows, n_rows):
    th, nw, cc, ci = d['thermal'], d['news'], d['cross_check'], d['ci']
    tds, nds = th['day_status'], nw['day_status']
    lt, ln = th['latest'], nw['latest']
    reg = ci['registry'] or {}
    ci_runs = ci['runs']
    ci_last = ci_runs[-1] if ci_runs else None
    ci_ok = sum(r['conclusion'] == 'success' for r in ci_runs)
    built = d['built_at'].replace('+00:00', 'Z')

    incidents = []
    for i in d['incidents']:
        name = 'FIRMS thermal pull' if i['workflow'] == 'live-thermal.yml' else 'News cross-check'
        how = []
        for r in i['runs']:
            steps = [f'attempt {a["attempt"]} {esc(a["conclusion"])} at "{esc(a.get("failed_step") or "?")}"'
                     + (f' (<code>{esc(a["error"])}</code>)' if a.get('error') else '') for a in r['earlier_attempts']]
            steps.append(f'attempt {r["attempt"]} {esc(r["conclusion"])}')
            how.append(f'<a href="{esc(r["url"])}">run #{r["number"]}</a>: ' + ', then '.join(steps))
        if i['commits']:
            how.append('committed ' + ', '.join(commit_link(s) for s in i['commits']))
        if i['status'] == 'none' and i.get('gap_hours'):
            how.append(f'{i["gap_hours"]} h passed between the snapshots either side')
        incidents.append(f'<li><code>{i["date"]}</code> <strong>{name}</strong>: {LABEL[i["status"]]}.' + (f' {"; ".join(how)}.' if how else '') + '</li>')

    err_list = ''.join(f'<li>{esc(k)}: in {v} of {nw["snapshot_commits"]} snapshots</li>' for k, v in sorted(nw['source_errors'].items(), key=lambda x: -x[1]))

    def pct(a, b):
        return f'{100 * a / b:.0f}%' if b else '-'

    t_success = tds.get('ok', 0) + tds.get('nochange', 0) + tds.get('recovered', 0)
    n_success = nds.get('ok', 0) + nds.get('nochange', 0) + nds.get('recovered', 0)

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
<!-- Analytics by Traks -->
<script>window.traks=window.traks||function(){{(window.traks.q=window.traks.q||[]).push(arguments)}}</script>
<script defer data-site="pb_live_m6flokkgr4qejfk8ba9tp3gg" src="https://analytics-collect.menashi.dev/t.js"></script>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Kaliabe Flare Tracker: data history and validation record</title>
<meta name="description" content="Every daily NASA FIRMS pull and news cross-check behind the Kaliabe Flare Tracker, with the commit and the run that produced it." />
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 16 16%22%3E%3Ccircle cx=%228%22 cy=%228%22 r=%226%22 fill=%22%23b5761e%22/%3E%3C/svg%3E" />
<link rel="stylesheet" href="./css/base.css" />
<link rel="stylesheet" href="./css/provenance.css" />
<link rel="stylesheet" href="./css/nav.css" />
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="masthead">
  <div class="wrap masthead__inner">
    <a class="brand" href="./"><span class="brand__mark" aria-hidden="true"></span><span class="brand__name">Kaliabe Flare Tracker</span></a>
    <nav class="nav" aria-label="Primary">
      <a href="./" class="nav__link">Map &amp; data</a>
      <a href="proof.html" class="nav__link" aria-current="page">Proof</a>
      <a href="methodology.html" class="nav__link">Methodology</a>
      <a href="data.html" class="nav__link">Sources</a>
      <a href="siting.html" class="nav__link">Siting</a>
      <a href="invest.html" class="nav__link">Invest</a>
      <a href="blog/" class="nav__link">Writing</a>
    </nav>
  </div>
</header>

<main id="main">
<section class="hero hero--prov">
  <div class="wrap">
    <p class="hero__kicker">Data history</p>
    <h1 class="hero__title">{d["span"]["days"]} days of satellite checks on Nigeria's {fmt(cc["seed_sites"])} gas-flare sites, every pull on the public record.</h1>
    <p class="hero__lede">Once a day a scheduled job pulls NASA's VIIRS active-fire detections, matches them to the World Bank flare sites and commits the result to a public repository. A second job pulls energy news and matches headlines to the same sites. This page is rebuilt from that commit history. Each square below links to the commit or the run behind it.</p>
    <dl class="hero__stats">
      <div class="stat"><dt>Thermal pulls committed</dt><dd>{th["snapshot_commits"]}</dd><dd class="stat__sub">{th["bot_commits"]} by the bot, {th["snapshot_commits"] - th["bot_commits"]} by hand</dd></div>
      <div class="stat"><dt>Days with a good pull</dt><dd>{t_success} / {d["span"]["days"]}</dd><dd class="stat__sub">{tds.get("recovered", 0)} recovered by re-run, {tds.get("failed", 0)} failed, {tds.get("none", 0)} with no run</dd></div>
      <div class="stat"><dt>Nights on record</dt><dd>{th["nights_recorded"]}</dd><dd class="stat__sub"><span class="nw">{th["first_night"]}</span> to <span class="nw">{th["last_night"]}</span></dd></div>
      <div class="stat"><dt>Sites seen burning</dt><dd>{cc["seen_live_any_night"]}</dd><dd class="stat__sub">of {cc["seed_sites"]}, at least one night pass within {th["match_radius_km"]} km</dd></div>
    </dl>
    <p class="built">Built <span class="nw">{esc(ts(d["built_at"]))}</span> from commit {commit_link(d["built_from_commit"])}. Run history fetched from the GitHub API at <span class="nw">{esc(ts(d["runs_fetched_at"]))}</span>. Machine-readable: <a href="data/provenance.json">provenance.json</a>.</p>
  </div>
</section>

<section class="psec" id="timeline">
  <div class="wrap">
    <div class="sectionhead"><h2>Pull timeline</h2><p class="sectionhead__aside">One square per UTC day, {d["span"]["first_day"]} to {d["span"]["last_day"]}</p></div>
    <div class="tl">
      <div class="tl__row"><div class="tl__name">FIRMS thermal<br><span class="muted">{pct(t_success, d["span"]["days"])} of days</span></div>{strip(t_rows, "FIRMS thermal pulls by day")}</div>
      <div class="tl__row"><div class="tl__name">News cross-check<br><span class="muted">{pct(n_success, nw["days"])} of days</span></div>{strip(n_rows, "News cross-check pulls by day")}</div>
      <div class="tl__row"><div class="tl__name"></div>{months_axis(t_rows)}</div>
    </div>
    <ul class="key">
      <li><span class="cell cell--ok"></span>{LABEL["ok"]}</li>
      <li><span class="cell cell--recovered"></span>{LABEL["recovered"]}</li>
      <li><span class="cell cell--failed"></span>{LABEL["failed"]}</li>
      <li><span class="cell cell--manual"></span>{LABEL["manual"]}</li>
      <li><span class="cell cell--nochange"></span>{LABEL["nochange"]}</li>
      <li><span class="cell cell--none"></span>{LABEL["none"]}</li>
      <li><span class="cell cell--before"></span>{LABEL["before"]}</li>
    </ul>
    <p class="note">Both jobs are scheduled ({CRON["live-thermal.yml"]} and {CRON["news-feed.yml"]} UTC) but GitHub starts scheduled runs late under load. The median thermal start was {th["start_delay_h_median"]} h after its slot and the latest {th["start_delay_h_max"]} h, so on some UTC days no run starts at all. GitHub ran {th["scheduled_runs"]} scheduled thermal pulls for {th["scheduled_slots"]} daily slots. The longest stretch between two thermal snapshots was {th["max_gap"]["hours"]} h ({esc(th["max_gap"]["from"][:16].replace("T", " "))} to {esc(th["max_gap"]["to"][:16].replace("T", " "))} UTC). A failed or late day leaves the previous snapshot in place, and its retrieval time stays on the file.</p>

    <h3>Failures and how they were handled</h3>
    <ul class="incidents">{"".join(incidents) or "<li>None recorded.</li>"}</ul>
  </div>
</section>

<section class="psec" id="nights">
  <div class="wrap">
    <div class="sectionhead"><h2>What the pulls found</h2><p class="sectionhead__aside">Ledger sites seen on a VIIRS night pass, per UTC night</p></div>
    {spark(d["nights"])}
    <p class="axisnote"><span>{th["first_night"]}</span><span>{th["last_night"]}</span></p>
    <table class="conf-table ptable">
      <tbody>
        <tr><td>Flare sites in the World Bank GFMR seed (Nigeria)</td><td class="num">{cc["seed_sites"]}</td></tr>
        <tr><td>GFMR reports flaring in 2025</td><td class="num">{cc["gfmr_active_2025"]}</td></tr>
        <tr><td>Of those, seen by VIIRS on at least one night since {th["first_night"]}</td><td class="num">{cc["active_2025_seen_live"]}</td></tr>
        <tr><td>Of those, not seen on any night</td><td class="num">{cc["active_2025_not_seen_live"]}</td></tr>
        <tr><td>Not in GFMR's 2025 list, but seen by VIIRS</td><td class="num">{cc["not_active_2025_seen_live"]}</td></tr>
      </tbody>
    </table>
    <p class="note">A site that is not seen is not proven idle: FIRMS gives no per-site cloud mask, so a cloudy night counts as a miss. A site seen outside GFMR's 2025 list is a lead to check, not a finding. Site-level detail is in the <a href="ledger.html#sites">ledger</a>.</p>
  </div>
</section>

<section class="psec" id="checks">
  <div class="wrap">
    <div class="sectionhead"><h2>What is checked, and how</h2></div>
    <div class="checks">
      <div><h3>Thermal match</h3><p>Each VIIRS 375 m detection (Suomi NPP, NOAA-20, NOAA-21) inside the Nigeria box is assigned to the nearest ledger site within {th["match_radius_km"]} km. A night counts when a night-time pass hits the site. Detection rates are taken over a rolling {lt["window_nights"]}-night window and are a lower bound, because cloud is not masked. Code: <a href="{REPO_URL}/blob/main/scripts/live_thermal.py"><code>scripts/live_thermal.py</code></a>.</p></div>
      <div><h3>News cross-check</h3><p>Headlines from Google News RSS (en-NG) and outlet feeds over a {ln["window_days"]}-day window are matched to sites by whole-word operator and field-name aliases. A match corroborates; it does not attribute. Only titles and links are kept. {fmt(nw["distinct_headlines"])} distinct headlines collected across {nw["snapshot_commits"]} pulls, {fmt(nw["distinct_matched_headlines"])} matched to a site. Code: <a href="{REPO_URL}/blob/main/scripts/news_feed.py"><code>scripts/news_feed.py</code></a>.</p></div>
      <div><h3>Source registry</h3><p><a href="{REPO_URL}/blob/main/docs/DATA-SOURCES-REGISTRY.md">{reg.get("sources", "?")} upstream sources</a> are fetched and checksummed by <code>scripts/validate_sources.py</code>; {reg.get("match", "?")} of {reg.get("pinned", "?")} pinned copies matched. Last registry write: <span class="nw">{esc(ts(reg.get("generated")))}</span>, result {esc(reg.get("result") or "unknown")}. CI ran this check {len(ci_runs)} times ({ci_ok} passed), last on {esc(ci_last["created_at"][:10]) if ci_last else "never"}. It runs on pushes that touch scripts or data, not on a schedule, so it is older than the daily pulls.</p></div>
    </div>
  </div>
</section>

<section class="psec" id="freshness">
  <div class="wrap">
    <div class="sectionhead"><h2>Freshness by source</h2></div>
    <table class="conf-table ptable ptable--fresh">
      <thead><tr><th>Source</th><th>Latest</th><th>Evidence</th></tr></thead>
      <tbody>
        <tr><td>NASA FIRMS VIIRS 375 m NRT</td><td>acquired <span class="nw">{esc(ts(lt["latest_acquisition"]))}</span><br><span class="muted">retrieved <span class="nw">{esc(ts(lt["retrieved"]))}</span></span></td><td>{commit_link(lt["sha"])}, {fmt(lt["rows_in_bbox"])} detections in the box, {fmt(lt["points_24h_at_sites"])} of {fmt(lt["points_24h"])} last-24h points at {lt["sites_detected_24h"]} sites</td></tr>
        <tr><td>News feeds (Google News RSS, Punch, Vanguard, The Guardian NG)</td><td>retrieved <span class="nw">{esc(ts(ln["retrieved"]))}</span></td><td>{commit_link(ln["sha"])}, {ln["items"]} items, {ln["matched_site_items"]} matched{"; errors: " + esc(", ".join(ln["errors"])) if ln["errors"] else ""}</td></tr>
        <tr><td>World Bank GFMR flare sites 2012 to 2025 (June 2026 release)</td><td>seed built 2026-10-16</td><td>seed last changed {commit_link(d["seed_last_commit"]["sha"])} on {esc(d["seed_last_commit"]["at"][:10])}; workbook checksum pinned in the registry</td></tr>
        <tr><td>Other upstream sources (boundaries, population, access, security)</td><td>registry {esc((reg.get("generated") or "?")[:10])}</td><td><a href="{REPO_URL}/blob/main/docs/DATA-SOURCES-REGISTRY.md">registry</a>, {esc(reg.get("result") or "?")}</td></tr>
      </tbody>
    </table>
    <h3>Feed errors across the record</h3>
    <ul class="incidents">{err_list or "<li>None.</li>"}</ul>
  </div>
</section>

<section class="psec" id="log">
  <div class="wrap">
    <div class="sectionhead"><h2>Day-by-day log</h2><p class="sectionhead__aside">Newest first. Times UTC.</p></div>
    <details>
      <summary>Show all {d["span"]["days"]} days</summary>
      <div class="tablewrap">
      <table class="conf-table ptable ptable--log">
        <thead><tr><th>Day</th><th>Thermal run</th><th>Commit</th><th class="num">Detections in box</th><th class="num">24h points at sites</th><th class="num">Sites 24h</th><th>News run</th><th>Commit</th><th class="num">Items</th><th class="num">Matched</th></tr></thead>
        <tbody>{day_table(t_rows, n_rows)}</tbody>
      </table>
      </div>
    </details>
  </div>
</section>

<section class="psec" id="verify">
  <div class="wrap">
    <div class="sectionhead"><h2>Check it yourself</h2></div>
    <p>Everything above comes from the public repository. To reproduce the counts:</p>
<pre class="cmd">git clone {REPO_URL}
cd kaliabe-flare-ledger
git log --format='%h %cI %an %s' -- {LIVE}
git log --format='%h %cI %an %s' -- {NEWS}
gh run list -R Menashi-Admin/kaliabe-flare-ledger -w live-thermal.yml -L 200
python3 scripts/build_provenance.py   # rebuilds this page</pre>
  </div>
</section>
</main>

<footer class="footer">
  <div class="wrap">
    <p>Data: World Bank GFMR, NASA FIRMS / LANCE, NOAA VIIRS Nightfire (EOG). Full list and licences on <a href="data.html">Sources</a>. Code MIT. Built by Kaliabe.</p>
    <p class="muted">Back to the <a href="./">map and data</a> · <a href="methodology.html">Methodology</a> · <a href="invest.html">Investment screen</a> · <a href="siting.html">Siting</a> · <a href="blog/">Writing</a></p>
  </div>
</footer>
</body>
</html>
'''


if __name__ == '__main__':
    build()
