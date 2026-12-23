import csv
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import requests
from app import Monitor, create_app, load_config, main


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = {'timeout_seconds': 1, 'slow_threshold_ms': 500, 'retention_rows': 100,
                       'targets': [{'id': 'test', 'name': 'Test API', 'url': 'https://example.com/health', 'expected_status': 200}]}
        self.cfg = self.root / 'config.json'
        self.cfg.write_text(json.dumps(self.config), encoding='utf-8')
        self.app = create_app(self.cfg, self.root / 'checks.sqlite3')
        self.client = self.app.test_client()
        self.monitor = self.app.extensions['monitor']

    def mock_response(self, status):
        session = MagicMock()
        session.get.return_value.__enter__.return_value.status_code = status
        patcher = patch('app.requests.Session')
        factory = patcher.start()
        self.addCleanup(patcher.stop)
        factory.return_value.__enter__.return_value = session
        return session

    def token(self):
        text = self.client.get('/').get_data(as_text=True)
        return re.search(r'name="monitor-token" content="([^"]+)"', text).group(1)

    def test_success_and_request_settings(self):
        session = self.mock_response(200)
        with patch('app.time.perf_counter', side_effect=[10.0, 10.125]):
            row = self.monitor.run_checks()[0]
        self.assertEqual(row['response_ms'], 125)
        self.assertEqual(row['ok'], 1)
        self.assertEqual(session.trust_env, False)
        kwargs = session.get.call_args.kwargs
        self.assertFalse(kwargs['allow_redirects'])
        self.assertTrue(kwargs['stream'])
        self.assertEqual(kwargs['timeout'], (1, 1))
        session.get.return_value.__exit__.assert_called_once()

    def test_http_failure_and_metrics(self):
        session = self.mock_response(503)
        self.monitor.run_checks()
        session.get.return_value.__enter__.return_value.status_code = 200
        self.monitor.run_checks()
        summary = self.monitor.snapshot()['targets'][0]
        self.assertEqual(summary['count'], 2)
        self.assertEqual(summary['error_rate'], 50)
        self.assertIn('failed in retained history', summary['insight'])
        self.assertEqual(self.monitor.history()[1]['status_code'], 503)

    def test_redirect_not_followed_and_marked_failure(self):
        session = self.mock_response(302)
        self.assertFalse(self.monitor.run_checks()[0]['ok'])
        self.assertFalse(session.get.call_args.kwargs['allow_redirects'])

    def test_timeout_and_connection_failures(self):
        session = self.mock_response(200)
        for exc, message in [(requests.Timeout(), 'Timeout'), (requests.ConnectionError(), 'Connection'), (requests.exceptions.SSLError(), 'TLS')]:
            with self.subTest(error=type(exc).__name__):
                session.get.side_effect = exc
                row = self.monitor.run_checks()[0]
                self.assertIsNone(row['status_code'])
                self.assertEqual(row['ok'], 0)
                self.assertIn(message, row['error'])
        self.assertEqual(self.monitor.snapshot()['targets'][0]['error_rate'], 100)

    def test_empty_metrics_and_csv(self):
        target = self.monitor.snapshot()['targets'][0]
        self.assertEqual(target['count'], 0)
        self.assertIsNone(target['avg_ms'])
        self.assertEqual(len(list(csv.reader(io.StringIO(self.monitor.export_csv())))), 1)

    def test_slow_insight(self):
        self.mock_response(200)
        with patch('app.time.perf_counter', side_effect=[1, 1.8]):
            self.monitor.run_checks()
        self.assertIn('slow', self.monitor.snapshot()['targets'][0]['insight'])

    def test_csv_has_order_and_failures(self):
        session = self.mock_response(200)
        self.monitor.run_checks()
        session.get.return_value.__enter__.return_value.status_code = 503
        self.monitor.run_checks()
        rows = list(csv.DictReader(io.StringIO(self.monitor.export_csv())))
        self.assertEqual([row['status_code'] for row in rows], ['200', '503'])
        self.assertEqual(rows[1]['ok'], '0')
        self.assertIn('received 503', rows[1]['error'])
        response = self.client.get('/export.csv')
        self.assertEqual(response.mimetype, 'text/csv')
        self.assertIn('attachment', response.headers['Content-Disposition'])

    def test_csv_formula_safety(self):
        with self.monitor.connect() as db:
            db.execute('INSERT INTO checks(checked_at,target_id,status_code,response_ms,ok,error) VALUES(?,?,?,?,?,?)',
                       ('now', '=SUM(1)', None, 1, 0, '@formula'))
        row = list(csv.DictReader(io.StringIO(self.monitor.export_csv())))[0]
        self.assertEqual(row['target_id'], "'=SUM(1)")
        self.assertEqual(row['error'], "'@formula")

    def test_retention_and_history_bounds(self):
        self.mock_response(200)
        for _ in range(105):
            self.monitor.run_checks()
        self.assertEqual(len(self.monitor.history(1000)), 100)
        self.assertEqual(self.monitor.history()[-1]['id'], 6)
        self.assertEqual(len(self.monitor.history(5)), 5)

    def test_config_rejects_invalid_values(self):
        for field, value in [('timeout_seconds', 0), ('timeout_seconds', True), ('slow_threshold_ms', float('nan')), ('retention_rows', 1.5), ('targets', [])]:
            with self.subTest(field=field, value=value):
                cfg = {**self.config, field: value}
                self.cfg.write_text(json.dumps(cfg), encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_config(self.cfg)

    def test_config_rejects_unsafe_urls_and_duplicates(self):
        for url in ['file:///etc/passwd', 'ftp://example.com', 'http://user:password@example.com', 'http://example.com/#fragment', 'http://example.com:invalid', 'http://example.com/white space']:
            with self.subTest(url=url):
                cfg = {**self.config, 'targets': [{**self.config['targets'][0], 'url': url}]}
                self.cfg.write_text(json.dumps(cfg), encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_config(self.cfg)
        self.config['targets'] *= 2
        self.cfg.write_text(json.dumps(self.config), encoding='utf-8')
        with self.assertRaises(ValueError):
            load_config(self.cfg)

    def test_browser_safeguards_and_manual_check(self):
        session = self.mock_response(200)
        self.assertEqual(self.client.post('/api/check', json={}).status_code, 403)
        headers = {'X-Monitor-Token': self.token()}
        self.assertEqual(self.client.post('/api/check', json={'url': 'http://evil.test'}, headers=headers).status_code, 400)
        self.assertEqual(self.client.post('/api/check', json={'target_id': 'unknown'}, headers=headers).status_code, 400)
        self.assertEqual(self.client.post('/api/check', json={'target_id': []}, headers=headers).status_code, 400)
        self.assertEqual(self.client.post('/api/check', json=[], headers=headers).status_code, 400)
        session.get.assert_not_called()
        self.assertEqual(self.client.post('/api/check', json={}, headers=headers).status_code, 200)
        self.assertEqual(self.client.get('/api/metrics').json['targets'][0]['count'], 1)
        self.assertEqual(self.client.get('/', headers={'Host': 'evil.test'}).status_code, 403)
        self.assertIn("frame-ancestors 'none'", self.client.get('/').headers['Content-Security-Policy'])

    def test_overlap_and_unknown_targets(self):
        with self.assertRaises(KeyError):
            self.monitor.run_checks('unknown')
        self.monitor.lock.acquire()
        try:
            with self.assertRaises(RuntimeError):
                self.monitor.run_checks()
            headers = {'X-Monitor-Token': self.token()}
            self.assertEqual(self.client.post('/api/check', json={}, headers=headers).status_code, 409)
        finally:
            self.monitor.lock.release()

    def test_local_demo_endpoints(self):
        self.assertEqual(self.client.get('/demo/fast').status_code, 200)
        self.assertEqual(self.client.get('/demo/failure').status_code, 503)
        with patch('app.time.sleep') as sleep:
            self.assertEqual(self.client.get('/demo/slow').status_code, 200)
            sleep.assert_called_once_with(0.7)

    def test_scheduler_bounds(self):
        for args in [['schedule', '--interval', '1'], ['schedule', '--cycles', '0'], ['schedule', '--cycles', '1001']]:
            with self.subTest(args=args), patch('sys.argv', ['app.py'] + args):
                with self.assertRaises(SystemExit) as exit_info:
                    main()
                self.assertEqual(exit_info.exception.code, 2)

    def test_scheduler_finite_cycles_and_waits(self):
        with patch('sys.argv', ['app.py', 'schedule', '--interval', '5', '--cycles', '3']), patch('app.create_app', return_value=self.app), patch.object(self.monitor, 'run_checks', return_value=[]) as run, patch('app.time.sleep') as sleep, patch('builtins.print'):
            main()
        self.assertEqual(run.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        sleep.assert_called_with(5)


if __name__ == '__main__':
    unittest.main()
