# python:3.12-slim, pinned by digest (Dependabot keeps it current)
FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/tmp \
    HF_HOME=/data/models \
    LECTERN_DATA_DIR=/data

RUN groupadd --gid 1000 lectern && useradd --uid 1000 --gid 1000 --no-create-home --shell /usr/sbin/nologin lectern

WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
ARG DEV=0
# Every package is pinned with a hash in the lockfiles.
RUN if [ "$DEV" = "1" ]; then req=requirements-dev.txt; else req=requirements.txt; fi \
 && pip install --no-cache-dir --require-hashes -r "$req"

COPY lectern ./lectern
COPY tests ./tests
COPY pytest.ini ./

USER 1000:1000
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)" || exit 1
CMD ["uvicorn", "--factory", "lectern.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
