# U.S. law MCP distribution

This repository packages the upstream `lexifina/global-law` server and selected legal material. It is not the source repository for the corpus. See [README.md](README.md) for scope, including Puerto Rico.

## Update behavior

- Trace startup and refresh scheduling through `entrypoint.sh` and checkout updates through `update.py`. Preserve `UPDATE_INTERVAL_HOURS=0` as the off switch for automatic refreshes.
- Keep a failed refresh distinct from a successful update with no changes. Check retry and restart behavior without depending on live upstream content.
- Use small fixtures for selection and patch tests. Do not commit downloaded corpora or treat a successful server startup as verification of legal currency.

## Verification

Run `python3 -m unittest discover -s tests -v`. For update failures, see `tests/test_update_retry.py`; for startup and upstream compatibility, see `tests/test_entrypoint.py` and `tests/test_server_patches.py`.

The publish workflow also runs `sh tests/smoke.sh glmcp:test` against its test image. PR checks do not publish, but merging to `main` triggers the publishing workflow. Do not dispatch it manually for a test.
