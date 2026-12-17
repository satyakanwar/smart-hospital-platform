FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN groupadd --system app && useradd --system --gid app --uid 10001 --home /srv app
WORKDIR /srv
COPY common/requirements.lock /srv/common/requirements.lock
RUN pip install -r /srv/common/requirements.lock
COPY common/ /srv/common/
RUN pip install --no-deps /srv/common
COPY events/ /srv/events/
COPY gateway/ /srv/app/
WORKDIR /srv/app
ENV TOPOLOGY_FILE=/srv/events/topology.yaml SERVICE_NAME=api-gateway MESSAGING_BACKEND=none
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-access-log"]
