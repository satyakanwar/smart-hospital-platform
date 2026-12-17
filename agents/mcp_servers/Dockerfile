# Build context: repository root.  docker build -f agents/mcp_servers/Dockerfile .
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN groupadd --system app && useradd --system --gid app --uid 10001 --home /srv app
WORKDIR /srv
COPY common/requirements.lock /srv/common/requirements.lock
RUN pip install -r /srv/common/requirements.lock
COPY agents/requirements.txt /srv/agents/requirements.txt
RUN pip install -r /srv/agents/requirements.txt
COPY common/ /srv/common/
RUN pip install --no-deps /srv/common
COPY events/ /srv/events/
COPY data/knowledge/ /srv/data/knowledge/
COPY agents/ /srv/agents/
RUN chown -R app:app /srv/data
WORKDIR /srv/agents/mcp_servers
ENV PYTHONPATH=/srv/agents/mcp_servers:/srv/agents TOPOLOGY_FILE=/srv/events/topology.yaml \
    KNOWLEDGE_DIR=/srv/data/knowledge SERVICE_NAME=mcp-tools
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
