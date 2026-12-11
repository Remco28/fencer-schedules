# Fencer Schedules

Phone start list and PDF for Elite Fencers Club at upcoming tournaments. All tournament data comes from fencing-api (`~/Projects/fencing-api`).

- Spec: `PRODUCT.md`
- Access notes: `FEASIBILITY.md`
- Run: `SETUP.md`
- Plan: `.hermes/plans/2026-08-19_184446-v1-start-list.md`
- Watcher: `.hermes/plans/2026-09-03_registrant-watcher.md`

Search, tournament opens, and start-list refreshes show an immediate loading panel while the normal server request runs. Tournament loads and refreshes add a longer-wait hint after eight seconds. The panel prevents duplicate submissions, resets on back/forward navigation, and respects reduced motion. Without JavaScript, forms still work normally; the slow-load fallback page also shows a spinner and opens the schedule automatically.

```bash
uv sync --extra dev --python 3.12
./run.sh
```

Service on this machine: http://0.0.0.0:8765. Phone via Tailscale: `http://100.64.238.100:8765`.

Tests: `uv run --extra dev pytest -q`. Optional desktop/mobile loading-panel browser checks (requires installed Google Chrome): `uv run --extra dev --with playwright pytest -q tests/test_loading_browser.py`. Browser tests use an isolated database and fixture API, never live tournament data or email.
