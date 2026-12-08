ARG BUILD_FROM=python:3.12-slim-bookworm
FROM ${BUILD_FROM}
# LightGBM needs OpenMP
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY gym gym
CMD ["python3", "-m", "gym"]
