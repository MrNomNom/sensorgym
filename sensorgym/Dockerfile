# The Supervisor no longer passes BUILD_FROM, so it has a default. Release images are built by
# .github/workflows/build.yml for amd64 and aarch64 and pulled by the Supervisor, not built on the device.
ARG BUILD_FROM=python:3.12-slim-bookworm
FROM ${BUILD_FROM}
ARG BUILD_ARCH=amd64
ARG BUILD_VERSION=dev
LABEL io.hass.type="app" io.hass.arch="${BUILD_ARCH}" io.hass.version="${BUILD_VERSION}" \
      org.opencontainers.image.source="https://github.com/MrNomNom/sensorgym" \
      org.opencontainers.image.description="SensorGym: smart sensors that learn from your Home Assistant entities" \
      org.opencontainers.image.licenses="MIT"
# LightGBM needs OpenMP
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY gym gym
ENV BUILD_VERSION=${BUILD_VERSION} PYTHONUNBUFFERED=1
HEALTHCHECK --interval=60s --timeout=10s --start-period=60s \
  CMD python3 -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/status' % os.environ.get('PORT', '8099'), timeout=5)"
CMD ["python3", "-m", "gym"]
