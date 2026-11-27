FROM python:3.13-slim

LABEL org.opencontainers.image.title="global-law-us-mcp" \
      org.opencontainers.image.description="Lexifina global-law MCP server limited to U.S. and Puerto Rico law, served over Streamable HTTP and kept current from upstream" \
      org.opencontainers.image.source="https://github.com/catduckgnaf/global-law-us-mcp" \
      org.opencontainers.image.licenses="MIT"

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates tini \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir "mcp-proxy==0.15.0"

COPY update.py entrypoint.sh /app/
RUN chmod 0755 /app/update.py /app/entrypoint.sh

ENV GLOBAL_LAW_DIR=/data/global-law \
    JURISDICTIONS="united-states puerto-rico" \
    EXTRA_CORPORA="" \
    NO_FILES_CORPORA="" \
    PORT=8096 \
    UPDATE_INTERVAL_HOURS=24 \
    ALLOWED_HOSTS="" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GIT_CONFIG_COUNT=1 \
    GIT_CONFIG_KEY_0=safe.directory \
    GIT_CONFIG_VALUE_0=*

VOLUME /data
EXPOSE 8096

# /healthz needs the bearer token when MCP_PROXY_AUTH_TOKEN is set.
HEALTHCHECK --interval=60s --timeout=10s --start-period=30m --retries=3 \
  CMD python3 -c "import os,urllib.request as u; t=os.environ.get('MCP_PROXY_AUTH_TOKEN'); r=u.Request('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8096'), headers={'Authorization':'Bearer '+t} if t else {}); u.urlopen(r, timeout=8)"

ENTRYPOINT ["/usr/bin/tini", "--", "/app/entrypoint.sh"]
