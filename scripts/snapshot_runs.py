"""Snapshot the GitHub Actions run history for the data workflows (provenance).

Writes data/provenance/runs.json: every run of live-thermal.yml, news-feed.yml
and ci.yml as GitHub reports it, plus, for any run that needed a re-run, the
outcome of each earlier attempt and the first error line of its log. Run logs
expire on GitHub (90-day retention), so the error line is copied here while it
can still be read; the run URL stays the source of truth.

Needs an authenticated `gh` CLI (read access is enough). Nothing is inferred:
fields GitHub does not return are left out.

Usage: python3 scripts/snapshot_runs.py
"""
import datetime as dt
import json
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data/provenance/runs.json')
REPO = 'Menashi-Admin/kaliabe-flare-ledger'
WORKFLOWS = ['live-thermal.yml', 'news-feed.yml', 'ci.yml']
FIELDS = ['id', 'run_number', 'run_attempt', 'event', 'status', 'conclusion',
          'created_at', 'run_started_at', 'updated_at', 'head_sha', 'html_url']


def gh(path, raw=False):
    out = subprocess.run(['gh', 'api', path], capture_output=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(f'gh api {path}: {out.stderr.decode()[:200]}')
    return out.stdout.decode('utf-8', 'replace') if raw else json.loads(out.stdout)


def runs(wf):
    got, page = [], 1
    while True:
        d = gh(f'repos/{REPO}/actions/workflows/{wf}/runs?per_page=100&page={page}')
        got += d['workflow_runs']
        if len(got) >= d['total_count'] or not d['workflow_runs']:
            return got
        page += 1


def first_error(log):
    for line in log.splitlines():
        m = re.search(r'(URLError: .*|HTTPError: .*|OSError: .*|##\[error\].*)$', line)
        if m:
            return m.group(1)[:200]
    return None


def attempts(run):
    out = []
    for a in range(1, run['run_attempt']):
        d = gh(f"repos/{REPO}/actions/runs/{run['id']}/attempts/{a}")
        rec = {'attempt': a, 'conclusion': d.get('conclusion'), 'run_started_at': d.get('run_started_at'),
               'updated_at': d.get('updated_at')}
        try:
            jobs = gh(f"repos/{REPO}/actions/runs/{run['id']}/attempts/{a}/jobs")['jobs']
            failed = [s['name'] for j in jobs for s in j.get('steps', []) if s.get('conclusion') == 'failure']
            rec['failed_step'] = failed[0] if failed else None
            if jobs:
                rec['error'] = first_error(gh(f"repos/{REPO}/actions/jobs/{jobs[0]['id']}/logs", raw=True))
        except Exception as e:  # logs expire; keep what GitHub still returns
            rec['log_note'] = f'log not readable: {type(e).__name__}'
        out.append(rec)
    return out


def main():
    old = json.load(open(OUT)) if os.path.exists(OUT) else {}
    prior = {str(r['id']): r for wf in old.get('workflows', {}).values() for r in wf}
    res = {}
    for wf in WORKFLOWS:
        rows = []
        for r in runs(wf):
            rec = {k: r.get(k) for k in FIELDS}
            if r['run_attempt'] > 1:
                keep = prior.get(str(r['id']), {}).get('earlier_attempts')
                rec['earlier_attempts'] = keep if keep and len(keep) == r['run_attempt'] - 1 else attempts(r)
            rows.append(rec)
        res[wf] = sorted(rows, key=lambda r: r['created_at'])
        print(f'{wf}: {len(rows)} runs')
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({'repo': REPO, 'fetched_at': dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
               'source': 'GitHub REST API, /actions/workflows/{wf}/runs (+ /attempts/{n} for re-runs)',
               'workflows': res}, open(OUT, 'w'), indent=1)


if __name__ == '__main__':
    main()
