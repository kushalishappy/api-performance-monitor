"""Real loopback requests, ephemeral port/database, always shuts down its server."""
import csv
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import requests
from werkzeug.serving import make_server
from app import ROOT, create_app


def main():
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as folder:
        folder = Path(folder)
        config = json.loads((ROOT / 'config.json').read_text(encoding='utf-8'))
        path = folder / 'config.json'
        path.write_text(json.dumps(config), encoding='utf-8')
        app = create_app(path, folder / 'smoke.sqlite3')
        server = make_server('127.0.0.1', 0, app, threaded=True)
        base = f'http://127.0.0.1:{server.server_port}'
        for target in app.extensions['monitor'].targets.values():
            target['url'] = base + '/demo/' + target['id'].removeprefix('demo-')
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with requests.Session() as client:
                client.trust_env = False
                page = client.get(base + '/', timeout=10)
                page.raise_for_status()
                token = re.search(r'name="monitor-token" content="([^"]+)"', page.text).group(1)
                for asset in ['/static/dashboard.js', '/static/style.css']:
                    client.get(base + asset, timeout=10).raise_for_status()
                check = client.post(base + '/api/check', json={}, headers={'X-Monitor-Token': token}, timeout=20)
                check.raise_for_status()
                result = check.json()['results']
                assert [row['status_code'] for row in result] == [200, 503, 200], result
                assert [row['ok'] for row in result] == [1, 0, 1], result
                assert result[2]['response_ms'] >= 600, result[2]
                metrics = client.get(base + '/api/metrics', timeout=10).json()
                assert len(metrics['history']) == 3
                assert metrics['targets'][1]['error_rate'] == 100
                export = client.get(base + '/export.csv', timeout=10)
                assert len(list(csv.DictReader(io.StringIO(export.text)))) == 3
                print('PASS: real loopback dashboard, assets, manual checks, metrics, CSV')
                print(json.dumps(result, indent=2))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            assert not thread.is_alive(), 'Server did not shut down'
    print('PASS: server stopped and temporary configuration/database removed')


if __name__ == '__main__':
    main()
