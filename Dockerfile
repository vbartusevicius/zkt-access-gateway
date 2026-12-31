# Stage 1: Build Frontend
FROM node:18 AS frontend-builder
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Backend runtime base (shared by the final image and the test stage)
FROM tobix/pywine:3.8 AS backend-base

# Install native linux dependencies and python3 for the API
RUN apt-get update \
    && apt-get install -y python3 curl unzip \
    && rm -rf /var/lib/apt/lists/*

# Install UV for fast package management of the native backend
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="/usr/local/bin" sh

WORKDIR /app

# The pyzkaccess package requires the PULL SDK dlls to be installed in the Wine windows/system32 directory.
# This requires installing pyzkaccess in the WINE python environment.
# 1.1 is the last release for Python 3.8; keep it equal to the dev group in pyproject.toml.
RUN wine python -m pip install --no-cache-dir pyzkaccess==1.1

# We extract the pull sdk and place the pl*.dll files into wine system32
COPY resources/pull_sdk.zip .
RUN unzip -q pull_sdk.zip -d /sdk_temp \
    && cp /sdk_temp/SDK-Ver2.2.0.220/pl*.dll ${WINEPREFIX}/drive_c/windows/system32/ \
    && rm -rf /sdk_temp pull_sdk.zip

# Setup the native Linux backend
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

# Copy backend source
COPY backend/ ./backend/

ENV PATH="/app/.venv/bin:$PATH"

# Stage 3: Test runner — same venv as production plus the dev group.
# Usage: docker build --target test -t zkt-access-gateway:test . && docker run --rm zkt-access-gateway:test
FROM backend-base AS test
RUN uv sync --locked  # full sync including the dev group (pytest, httpx, pyzkaccess)
COPY tests/ ./tests/
CMD ["pytest"]

# Stage 4: Final Image
FROM backend-base

# Copy built frontend into the backend's static directory to serve it
COPY --from=frontend-builder /build/dist ./backend/static

EXPOSE 8000

ENV ZKT_CONNSTR=""
ENV MQTT_BROKER=""

CMD ["/bin/sh", "-c", "ulimit -c 0 && wineserver -p && (wine python -c 'import pyzkaccess' >/dev/null 2>&1 || true) && exec uvicorn backend.main:app --host 0.0.0.0 --port 8000"]
