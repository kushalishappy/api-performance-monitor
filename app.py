"""Local, explicit-target API monitoring. Run python app.py --help."""
import argparse
import csv
from contextlib import contextmanager
import hmac
import io
import json
import math
from pathlib import Path
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import requests
from flask import Flask, Response, jsonify, render_template, request

ROOT = Path(__file__).resolve().parent


def bounded_number(value, name, low, high, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'{name} must be a number')
    if not math.isfinite(value) or not low <= value <= high or (integer and not isinstance(value, int)):
        raise ValueError(f'{name} must be between {low} and {high}')
    return value


def load_config(path):
    with open(path, encoding='utf-8') as handle:
        cfg = json.load(handle)
    if not isinstance(cfg, dict):
        raise ValueError('config must be an object')
    bounded_number(cfg.get('timeout_seconds'), 'timeout_seconds', 0.2, 15)
    bounded_number(cfg.get('slow_threshold_ms'), 'slow_threshold_ms', 1, 60000)
    bounded_number(cfg.get('retention_rows'), 'retention_rows', 100, 100000, True)
    targets = cfg.get('targets')
    if not isinstance(targets, list) or not 1 <= len(targets) <= 20:
        raise ValueError('configure 1 to 20 trusted targets')
    seen = set()
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError('each target must be an object')
        target_id = target.get('id')
        if not isinstance(target_id, str) or not 1 <= len(target_id) <= 60 or not all(c.isalnum() or c in '-_' for c in target_id):
            raise ValueError('target id must be 1-60 letters, digits, - or _')
        if target_id in seen:
            raise ValueError('target ids must be unique')
        seen.add(target_id)
        if not isinstance(target.get('name'), str) or not 1 <= len(target['name']) <= 100:
            raise ValueError('target name must have 1-100 characters')
        url = target.get('url')
        if not isinstance(url, str) or len(url) > 2048 or any(c.isspace() or ord(c) < 32 for c in url):
            raise ValueError('target URL must be a short HTTP(S) URL without whitespace')
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError('use HTTP(S), a hostname, and no credentials or fragments')
        _ = parsed.port  # validates malformed ports
        bounded_number(target.get('expected_status'), 'expected_status', 100, 599, True)
    return cfg


class Monitor:
    def __init__(self, config, db_path):
        self.config = config
        self.db_path = str(db_path)
        self.lock = threading.Lock()
        self.targets = {target['id']: target for target in config['targets']}
        with self.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT, checked_at TEXT NOT NULL,
                target_id TEXT NOT NULL, status_code INTEGER, response_ms REAL NOT NULL,
                ok INTEGER NOT NULL, error TEXT NOT NULL)''')
            db.execute('CREATE INDEX IF NOT EXISTS idx_checks_target ON checks(target_id, id)')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def check(self, target_id):
        target = self.targets[target_id]  # never accepts an arbitrary URL
        status, ok, error = None, False, ''
        start = time.perf_counter()
        try:
            with requests.Session() as session:
                session.trust_env = False  # avoid ambient proxy and netrc credentials
                with session.get(target['url'], timeout=(self.config['timeout_seconds'], self.config['timeout_seconds']),
                                 allow_redirects=False, stream=True, headers={'User-Agent': 'LocalApiMonitor/1.0'}) as response:
                    status = response.status_code
                    ok = status == target['expected_status']
                    if not ok:
                        error = f'Expected HTTP {target["expected_status"]}, received {status}'
        except requests.Timeout:
            error = 'Timeout waiting for connection or response headers'
        except requests.RequestException:
            error = 'Connection, TLS, or HTTP request failed'
        elapsed = round((time.perf_counter() - start) * 1000, 2)
        row = (datetime.now(timezone.utc).isoformat(timespec='seconds'), target_id, status, elapsed, int(ok), error)
        with self.connect() as db:
            db.execute('INSERT INTO checks(checked_at,target_id,status_code,response_ms,ok,error) VALUES(?,?,?,?,?,?)', row)
            db.execute('DELETE FROM checks WHERE id NOT IN (SELECT id FROM checks ORDER BY id DESC LIMIT ?)',
                       (self.config['retention_rows'],))
        return dict(zip(('checked_at', 'target_id', 'status_code', 'response_ms', 'ok', 'error'), row))

    def run_checks(self, target_id=None):
        if target_id is not None and target_id not in self.targets:
            raise KeyError(target_id)
        if not self.lock.acquire(blocking=False):
            raise RuntimeError('A check is already running in this process')
        try:
            return [self.check(key) for key in ([target_id] if target_id else self.targets)]
        finally:
            self.lock.release()

    def history(self, limit=200):
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute('SELECT * FROM checks ORDER BY id DESC LIMIT ?', (limit,))]

    def snapshot(self):
        history = self.history()
        targets = []
        with self.connect() as db:
            for target in self.targets.values():
                count, errors, average, maximum = db.execute(
                    'SELECT COUNT(*),COALESCE(SUM(1-ok),0),AVG(response_ms),MAX(response_ms) FROM checks WHERE target_id=?',
                    (target['id'],)).fetchone()
                latest = db.execute('SELECT ok,response_ms FROM checks WHERE target_id=? ORDER BY id DESC LIMIT 1',
                                    (target['id'],)).fetchone()
                rate = round(errors / count * 100, 1) if count else 0
                insight = 'No checks yet. Run a check to collect a baseline.'
                if latest:
                    if not latest[0]:
                        insight = 'Latest check failed. Inspect its status or connection error below.'
                    elif latest[1] >= self.config['slow_threshold_ms']:
                        insight = 'Latest check was slow. Compare the chart with earlier checks.'
                    elif rate > 0:
                        insight = 'Latest check passed, but this target has failed in retained history.'
                    else:
                        insight = 'All retained checks passed; keep collecting samples.'
                targets.append({**target, 'count': count, 'error_rate': rate,
                                'avg_ms': round(average, 2) if average is not None else None,
                                'max_ms': maximum, 'insight': insight})
        return {'targets': targets, 'history': history, 'slow_threshold_ms': self.config['slow_threshold_ms']}

    def export_csv(self):
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        fields = ('id', 'checked_at', 'target_id', 'status_code', 'response_ms', 'ok', 'error')
        writer.writerow(fields)
        for row in reversed(self.history(self.config['retention_rows'])):
            # Prevent spreadsheet formula interpretation of editable config values.
            writer.writerow([("'" + str(row[f])) if isinstance(row[f], str) and row[f].startswith(('=', '+', '-', '@', '\t', '\r')) else row[f] for f in fields])
        return output.getvalue()


def create_app(config_path=ROOT / 'config.json', db_path=ROOT / 'monitor.sqlite3'):
    app = Flask(__name__)
    app.config['MAX_CONTENT_LENGTH'] = 2048
    monitor = Monitor(load_config(config_path), db_path)
    app.extensions['monitor'] = monitor
    token = secrets.token_urlsafe(32)

    @app.before_request
    def local_only():
        if request.host.split(':')[0] not in ('127.0.0.1', 'localhost'):
            return jsonify(error='Only localhost Host headers are allowed'), 403
        if request.method == 'POST' and not hmac.compare_digest(request.headers.get('X-Monitor-Token', ''), token):
            return jsonify(error='Reload the dashboard before running checks'), 403

    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/')
    def index():
        return render_template('index.html', token=token)

    @app.get('/api/metrics')
    def metrics():
        return jsonify(monitor.snapshot())

    @app.post('/api/check')
    def check():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {'target_id'}:
            return jsonify(error='Send JSON with only optional target_id, not a URL'), 400
        target_id = body.get('target_id')
        if target_id is not None and (not isinstance(target_id, str) or target_id not in monitor.targets):
            return jsonify(error='Unknown configured target'), 400
        try:
            return jsonify(results=monitor.run_checks(target_id))
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 409

    @app.get('/export.csv')
    def export():
        return Response(monitor.export_csv(), mimetype='text/csv', headers={'Content-Disposition': 'attachment; filename=api-checks.csv'})

    @app.get('/demo/fast')
    def demo_fast():
        return jsonify(message='Fast demo response')

    @app.get('/demo/failure')
    def demo_failure():
        return jsonify(message='Intentional failure for testing'), 503

    @app.get('/demo/slow')
    def demo_slow():
        time.sleep(0.7)
        return jsonify(message='Intentional 700 ms delay')

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=ROOT / 'config.json')
    parser.add_argument('--db', type=Path, default=ROOT / 'monitor.sqlite3')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('serve', help='Start localhost dashboard on port 5000')
    sub.add_parser('check', help='Run one check of each configured target')
    schedule = sub.add_parser('schedule', help='Explicit, finite check loop; Ctrl+C stops it')
    schedule.add_argument('--interval', type=int, default=30, help='Seconds after each completed cycle, 5-3600')
    schedule.add_argument('--cycles', type=int, default=10, help='Number of cycles, 1-1000')
    args = parser.parse_args()
    try:
        if args.command == 'schedule':
            bounded_number(args.interval, 'interval', 5, 3600, True)
            bounded_number(args.cycles, 'cycles', 1, 1000, True)
        app = create_app(args.config, args.db)
        if args.command == 'serve':
            app.run(host='127.0.0.1', port=5000, debug=False, threaded=True, use_reloader=False)
        else:
            cycles = args.cycles if args.command == 'schedule' else 1
            for cycle in range(cycles):
                print(json.dumps(app.extensions['monitor'].run_checks(), indent=2))
                if cycle + 1 < cycles:
                    time.sleep(args.interval)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f'Error: {exc}\n')
    except KeyboardInterrupt:
        print('\nStopped. No background scheduler remains.')


if __name__ == '__main__':
    main()
