# Build context: repository root.  docker build -f services/notification/Dockerfile .
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN groupadd --system app && useradd --system --gid app --uid 10001 --home /srv app
WORKDIR /srv
COPY common/requirements.lock /srv/common/requirements.lock
RUN pip install -r /srv/common/requirements.lock
COPY services/notification/requirements.txt /srv/app/requirements.txt
RUN pip install -r /srv/app/requirements.txt
COPY common/ /srv/common/
RUN pip install --no-deps /srv/common
COPY events/ /srv/events/
COPY services/notification/ /srv/app/
WORKDIR /srv/app
ENV TOPOLOGY_FILE=/srv/events/topology.yaml SERVICE_NAME=notification-service
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"
ENTRYPOINT ["sh", "/srv/app/entrypoint.sh"]
