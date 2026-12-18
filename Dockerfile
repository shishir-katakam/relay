ARG BASE_IMAGE=python:3.12-slim-trixie
FROM ${BASE_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DB_PATH=/data/state.db HOME=/tmp
RUN set -eu; \
    if ! python -c "import ssl,ctypes,zoneinfo; [ctypes.CDLL(n) for n in ('libstdc++.so.6','libgomp.so.1','libseccomp.so.2')];zoneinfo.ZoneInfo('Asia/Kolkata');assert ssl.create_default_context().get_ca_certs()" 2>/dev/null; then \
      apt-get update && apt-get install -y --no-install-recommends libstdc++6 libgomp1 tzdata libseccomp2 ca-certificates; \
      rm -rf /var/lib/apt/lists/*; \
    fi; \
    mkdir -p /data && chown 10001:10001 /data
WORKDIR /srv
COPY requirements.lock .
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.lock && python -m pip check
COPY *.py name.txt ./
COPY static/ static/
COPY models/ models/
COPY licenses/ licenses/
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --start-period=30s --timeout=10s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)"
CMD ["python","-m","uvicorn","app:app","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers","--ws-max-size","64000"]
