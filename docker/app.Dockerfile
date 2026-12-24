FROM node:24.24.0-bookworm-slim AS dashboard
WORKDIR /src
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY dashboard/ ./
RUN npm run build

FROM python:3.12.16-slim-bookworm AS app
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY build/requirements.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
RUN useradd --create-home app && mkdir -p /data /app/var && chown app /data /app/var
COPY medroute ./medroute
COPY splitrestore ./splitrestore
COPY config ./config
USER app

FROM app AS control
COPY --from=dashboard /src/dist ./dashboard/dist
COPY build/risk_model.joblib build/risk_model.json ./build/
COPY results ./results
