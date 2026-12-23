# API Performance Monitor

A beginner Python internship project that checks explicitly configured APIs, stores measurements in SQLite, and displays response times and failures in a local browser dashboard. It includes working demo endpoints, so you don't need an API key or a public service.

## Technology choices and scope

The implementation uses Python, Flask, Requests for outbound HTTP checks, SQLite, HTML, CSS, and JavaScript. Charts are drawn with the browser's native Canvas API. Insights are rule-based observations, not AI predictions.

Grafana is not installed, bundled, or integrated. The embedded Flask dashboard and CSV export are a deliberate substitute so this learning project needs no separate dashboard server or Docker setup. This covers response times, errors, history, and basic insights, but it differs from the Grafana technology listed in the internship brief. Approval of that substitution has not been confirmed.

## Start on Windows

Install Python 3.10 or newer and make sure `python` is on PATH. Double-click `start.cmd` in this folder. It creates a local `.venv`, installs Flask and Requests, and starts the application. The first setup needs internet access for packages; later launches still ask pip to verify requirements. The chart itself has no CDN or external assets.

Open http://127.0.0.1:5000 and click **Check all targets**. The fast target should pass, the intentional failure should return HTTP 503, and the slow target should take about 700 ms or more. These are demonstrations, not live uptime claims. Stop with Ctrl+C in the terminal.

If port 5000 is already occupied, stop the other application before starting this one. No service is installed and no scheduler starts automatically.

Replace the example path below with your extracted or cloned repository folder.

Manual setup in PowerShell:

```powershell
cd "C:\path\to\api-performance-monitor"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py serve
```

No environment activation is needed. For Linux/macOS use `.venv/bin/python` instead.

## What the dashboard shows

- Summary cards: retained check count, error percentage, mean latency, and one rule-based observation per target.
- Chart: latest 200 stored checks across all targets, filtered by the selected target. Red dots mark failures. The dashed line marks the configured slow threshold.
- Status history: UTC timestamp, configured target ID, HTTP status (or no response), elapsed milliseconds, pass/fail, and a short error.
- CSV download: every retained row, oldest first. Formula-like string values are prefixed with an apostrophe for spreadsheet safety.

A check passes only when the response status equals its configured `expected_status`. Error rate is failed checks / total retained checks × 100, including timeouts. Average latency includes failed checks too. Timing ends after response headers arrive; bodies are not downloaded. This is not a full-page load, bandwidth, or body-correctness test. A low latency with HTTP 503 is still a failure. No samples is not proof of health.

## Configure your own trusted API

Stop the server, edit `config.json`, and restart. Only add APIs you own or have permission to monitor. Configuration is a trusted local allowlist; do not accept it from strangers. URLs may point at local services for this demo, so it is not a sandbox for hostile configuration. Don't put secrets, passwords, or tokens in URLs.

Each target has a unique `id` (1-60 letters/digits/hyphen/underscore), a `name`, an HTTP(S) `url`, and one integer `expected_status`. Configure 1-20 targets. The backend never accepts a URL from a browser request. Redirects are not followed, TLS verification stays enabled, and ambient proxies/netrc credentials are disabled.

Other settings: `timeout_seconds` (0.2-15, applied separately to connect/read), `slow_threshold_ms` (1-60000), and `retention_rows` (100-100000, global across targets). New checks prune old rows. Changing the retention value does not prune until the next check. Removed target rows remain in history until pruned; cards show current configured targets only. Use a new ID if a target's meaning changes, or old and new measurements will mix.

Requests timeouts are not a hard wall-clock deadline: DNS resolution and connection attempts can take longer, and each phase has its own timeout. Response bodies are closed without reading, limiting data transfer. The app doesn't claim protection from a malicious trusted target or OS-level network stalls.

## Optional CLI checks and finite scheduling

Leave `app.py serve` running in the first terminal for the built-in demo endpoints. In another terminal, from this folder:

```powershell
.\.venv\Scripts\python.exe app.py check
.\.venv\Scripts\python.exe app.py schedule --interval 30 --cycles 10
```

The scheduler runs ten sequential cycles, waiting 30 seconds after each completed cycle except the last, then exits. Allowed interval: 5-3600 seconds; cycles: 1-1000. Ctrl+C stops it. It doesn't run as a Windows task, in the background, or after the process closes. Use Refresh view to see measurements written by a CLI process; the browser doesn't poll. Running CLI checks without the demo server produces connection-failure rows, which is expected.

One process prevents overlapping manual checks. Separate CLI/server processes have separate locks, so do not start multiple schedulers or click checks during a scheduled cycle. SQLite handles their writes, but they can duplicate requests. This is a small learning tool, not a multi-worker production scheduler.

Custom paths, if needed: `python app.py --config other.json --db other.sqlite3 check`. Global options go before the command. The chosen database's parent folder must already exist.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tests use temporary SQLite files and mocked HTTP requests. They cover status handling, timeout/connection errors, redirect settings, summaries, retention, CSV, configuration validation, browser request safeguards, and scheduler bounds. No public API calls are made. To run a separate real loopback integration check, use `.\.venv\Scripts\python.exe tests/smoke_local.py`; it starts an ephemeral localhost server and removes it and its temporary database afterward. See TEST_RESULTS.md for actual checks performed during development.

## Files and how the code works

- `app.py`: config validation, Monitor class, SQLite queries, Flask routes, and CLI entry point.
- `config.json`: editable allowlist and limits.
- `templates/index.html`: dashboard structure, rendered by Flask/Jinja.
- `static/dashboard.js`: Fetch calls, DOM rendering, and a native canvas chart.
- `static/style.css`: responsive layout, no build tools.
- `tests/test_monitor.py`: deterministic unittest suite.
- `monitor.sqlite3`: created at runtime; delete only while the app is stopped to reset history.

The flow is: button → POST /api/check with a page token → configured target lookup → Requests GET → one SQLite row → GET /api/metrics → browser chart/table. The application binds to 127.0.0.1, rejects non-local Host headers, and requires a random per-process page token for POST requests to reduce cross-site request risks. Never expose this development server publicly. There is no login or multi-user access control. Browser extensions or other local users/processes can still access localhost.

## Possible future Grafana integration

Grafana support is not implemented or tested. A future version could add a supported data-source integration and a provisioned dashboard. The current project uses only its built-in dashboard; CSV export should not be described as a working Grafana integration.

## Beginner explanation and viva

**Why Flask?** It maps browser URLs to Python functions and returns HTML or JSON.

**Why Requests?** It sends the outbound HTTP check and reports errors through exceptions.

**Why SQLite?** It stores rows in one local file, without a separate database server. SQL placeholders keep values separate from query syntax.

**What is an API?** A defined way for programs to communicate, commonly using HTTP requests and JSON responses.

**What is latency?** Elapsed time for an operation. Here it is measured with `time.perf_counter()`, a monotonic timer suitable for durations, rather than the wall clock.

**Why UTC timestamps?** They avoid ambiguity across local time zones; the separate monotonic timer measures duration.

**What does HTTP 503 mean?** The service is unavailable. Our demo returns it deliberately to prove failures are recorded.

**What is mocking?** Replacing a network call in tests with a controlled response or exception so tests are fast and repeatable.

**What are the limits?** Single local user, sequential checks, no alerts, no authentication, no distributed scheduling, header timing only, and no production WSGI deployment. The insights are transparent rules, not AI predictions.

For an internship demo, show the three local checks, explain the failure percentage, download CSV, and run the tests. Describe it as a learning project and customize it before submitting it as your own work.

## Sharing this repository

Commit the source, templates, static assets, tests, requirements, and documentation. Do not commit virtual environments, runtime databases, local signing keys, credentials, or personal interaction logs. The included .gitignore excludes common generated and private files. There is no license file in this repository; choose a license deliberately before offering reuse rights.
