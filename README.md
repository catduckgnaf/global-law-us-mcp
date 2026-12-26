# global-law-us-mcp

A self-hosted MCP server for United States and Puerto Rico law, built on [Lexifina's global-law](https://github.com/lexifina/global-law) corpus and server. It runs as one container, serves MCP over Streamable HTTP (and SSE), and keeps itself current from upstream.

Lexifina's corpus covers many countries. This image checks out and serves only the jurisdictions you name, U.S. federal and state law plus Puerto Rico by default, so the download stays small and searches never wander into other countries. Research queries stay on your network: the server reads the local checkout and does not call out. Only the updater talks to GitHub.

This project is not affiliated with Lexifina. The law text stays under each upstream corpus repository's own terms; the global-law tooling is CC0.

## Run

```bash
docker run -d --name global-law-us-mcp \
  -p 8096:8096 \
  -v /path/to/appdata/global-law-us-mcp:/data \
  -e ALLOWED_HOSTS="myserver:8096" \
  ghcr.io/catduckgnaf/global-law-us-mcp:latest
```

Then point an MCP client at `http://<host>:8096/mcp` (Streamable HTTP) or `http://<host>:8096/sse` (SSE).

The first start clones the upstream root and checks out the configured corpora into `/data/global-law`. U.S. statutes and regulations without case law are several GB; adding case law can add tens of GB. Later starts reuse the checkout. An existing checkout of `lexifina/global-law` can be mounted in place of a fresh clone (set `GLOBAL_LAW_DIR` to its path inside the container).

On Unraid, install **Global Law US MCP** from Community Applications after adding [catduck's template repository](https://github.com/catduckgnaf/catduck-unraid-templates).

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `JURISDICTIONS` | `united-states puerto-rico` | Names passed to `tools/countries.py add` and `only`: country folders, levels such as `united-states/federal`, or corpus paths. Only these are served. |
| `EXTRA_CORPORA` | empty | More corpora to check out, usually case law, for example `united-states/connecticut/caselaw united-states/supreme-court/caselaw`. Case law is only added when named. |
| `NO_FILES_CORPORA` | empty | Corpora to add as history only (`countries.py add --no-files`), which is much faster for very large case law sets. |
| `UPDATE_INTERVAL_HOURS` | `24` | How often the checkout follows upstream `main`; the first update runs about a minute after each start. The server restarts after an update that moved anything. `0` disables updates. |
| `ALLOWED_HOSTS` | empty | Space-separated `host:port` values clients use to reach the server, for example `myserver:8096 tower:8096`. Required for access from other machines. |
| `MCP_PROXY_AUTH_TOKEN` | empty | Optional shared bearer token. When set, every request needs `Authorization: Bearer <token>`. |
| `PORT` | `8096` | Port inside the container. |
| `GLOBAL_LAW_DIR` | `/data/global-law` | Checkout location inside the container. |
| `OVERLAY_CORPORA` | `united-states/federal/sentencing-guidelines=https://github.com/catduckgnaf/united-states-sentencing-guidelines-law.git` | Space-separated `path=url` pairs of extra corpora served on top of upstream. An empty value turns the overlay off. |
| `SERVER_PATCHES` | empty | Folder inside the container with `*.patch` files (`git diff` format) to apply to upstream's own files after each update. All of them apply and `tools/*.py` still compiles, or none is used and upstream's code is served; the log says which. |
| `GLOBAL_LAW_UPSTREAM` | `https://github.com/lexifina/global-law.git` | Upstream root repository. Change it only to follow a mirror or fork. |

There is no built-in TLS or user management. Keep it on a trusted network, set a token, or put it behind a reverse proxy.

## How updates work

`update.py update` fetches upstream `main` (shallow), resets the root to it and advances every corpus that is already checked out to its new pinned commit. Corpora you never checked out stay out. A failed update keeps serving the previous checkout and logs the reason. Every run also retries corpora that are behind or missing in the checkout even when upstream did not move, so a run that failed partway is finished by the next one (exit 10 when any corpus advanced, 1 when some remain out of step).

**Overlay corpus.** The image also serves the U.S. Sentencing Guidelines, which are not part of upstream `lexifina/global-law`. They live in their own repository, [united-states-sentencing-guidelines-law](https://github.com/catduckgnaf/united-states-sentencing-guidelines-law), built from the official source, ussc.gov. After each reset to upstream, the updater makes one local commit that records the corpus as a submodule at `united-states/federal/sentencing-guidelines`, pinned to the current `main` of that repository. The corpus follows that repository's `main` at every update, and the server restarts when it moves. Search it with `search_law`, or look up a provision with `find_provision`, for example `USSG §2D1.1`. If upstream ever lists the same path itself, upstream's entry is used and the overlay is skipped. If the corpus repository cannot be reached, the update keeps the previous pin. If the corpus cannot be checked out at first start, `init` fails and the container stops instead of serving without it; the next start retries the checkout. If the corpus cannot be checked out during an update, the update does not report success: the corpus counts as out of step, the run exits 1 (or 10 when something else moved), and the next update retries it. Set `OVERLAY_CORPORA` to an empty string to turn the overlay off. The overlay is a local commit only and is never pushed anywhere.

## Tools

The tools are Lexifina's, unchanged: `search_law`, `read_law`, `find_provision`, `list_provisions`, `provision_history`, `world_on_date`, `compare_dates`, `changes_between`, `search_changes`, `resolve_citations`, `case_check`, `law_details` and more. See upstream [MCP.md](https://github.com/lexifina/global-law/blob/main/MCP.md).

## License

The code in this repository (Dockerfile, `update.py`, `entrypoint.sh`, tests) is MIT licensed. See [LICENSE](LICENSE).
