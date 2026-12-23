# Development verification

Date: 2026-12-23. Environment: Windows, Python 3.12.7.

## Commands actually run

From D:/CodecInternship/02-api-monitor:

1. `python -m venv .venv`: completed.
2. `uv pip install --python .venv/Scripts/python.exe -r requirements.txt`: installed 12 packages, including Flask 3.1.3 and Requests 2.34.2. UV warned that hardlinks were unavailable across drives and used full copies successfully.
3. `.venv/Scripts/python.exe -m unittest discover -s tests -v`: final result **16 tests passed in 0.769 seconds**. The expected error messages for invalid CLI bounds are part of passing tests.
4. `.venv/Scripts/python.exe tests/smoke_local.py`: passed. This used real HTTP over 127.0.0.1 on an OS-selected ephemeral port, requested the dashboard and both static assets, submitted an authorized manual check, verified metrics and CSV, then stopped the server and removed its temporary database/configuration.
5. `node --check static/dashboard.js`: exited successfully with no syntax errors.
6. `.venv/Scripts/python.exe app.py --help`: printed serve/check/schedule usage successfully.

Real loopback measurements from that smoke run:

| Demo target | HTTP | Recorded result | Header response time |
|---|---:|---|---:|
| Fast | 200 | Pass | 13.53 ms |
| Intentional failure | 503 | Fail | 26.34 ms |
| Intentional 700 ms delay | 200 | Pass | 727.79 ms |

These are individual development observations, not benchmark guarantees.

## Issue found and corrected

The first unit run reported 11 cleanup errors because SQLite's connection context manager commits/rolls back but does not close the connection. Windows kept database files locked. The connection helper now closes every connection in a finally block; the full rerun passed, including retention and temporary-file cleanup. Leftover temporary folders from that failed run were removed.

## Scope and remaining limits

- Deterministic unit tests mock network failures, timings, finite scheduling cycles, and waits. The scheduler's real 30-second repeated wall-clock run was not performed; no background scheduler was installed or left running.
- Integration tested real loopback HTTP, not external services or public network DNS/TLS behavior.
- Dashboard assets were served and JavaScript syntax checked, but canvas appearance and browser interactions were not manually inspected in a real browser.
- The Windows batch launcher's commands are provided, but the interactive double-click launcher itself was not exercised end-to-end. Dependency setup was performed with UV rather than the launcher's pip command.
- Grafana is optional documentation only; it was not installed or tested.
- Only Python 3.12.7 was tested. Declared Python 3.10+ compatibility was not tested on every interpreter version.
- No persistent server remains from the integration test; normal database history starts empty when you launch the project.
