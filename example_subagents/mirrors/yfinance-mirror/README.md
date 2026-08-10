# yfinance mirror template

Permanent configuration for the request-driven yfinance mirror. `scripts/yfinance-mirror.py` copies this template into a disposable `.runtime/` workspace, adds only the current run's promoted evidence, and deletes the copy after evaluation.

This template defines evaluation behavior, not a permanent output contract. Evidence and mirror execution are disposable; validated evaluations remain with the promoted run under `database/yfinance/<run-id>/evaluations/`. Mirror Pi is bounded to 300 seconds by default; set `YFINANCE_MIRROR_TIMEOUT_SECONDS` or pass `--timeout` to the mirror script to change it.
