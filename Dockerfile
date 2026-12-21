FROM node:22-bookworm-slim AS frontend
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY index.html vite.config.ts tsconfig.json tailwind.config.cjs postcss.config.cjs ./
COPY public ./public
COPY src ./src
RUN npm run build

FROM python:3.13-slim-bookworm AS runtime
LABEL org.opencontainers.image.version="1.0.2"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SCRIPT_DATA_DIR=/app-data SCRIPT_BACKUP_DIR=/backups SCRIPT_FRONTEND_DIR=/app/dist SCRIPT_MANAGED_VAULT=1 SCRIPT_ALLOW_LOCAL_SETUP=1
WORKDIR /app
COPY requirements-backend.txt ./
RUN pip install --no-cache-dir -r requirements-backend.txt \
    && groupadd -g 1000 script && useradd -u 1000 -g script -M script \
    && mkdir -p /app-data /backups && chown script:script /app-data /backups && chmod 700 /app-data /backups
COPY script_backend ./script_backend
COPY script_engine ./script_engine
COPY --from=frontend /src/dist ./dist
USER script
EXPOSE 5151
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:5151/api/v1/ready',timeout=4).close()"]
CMD ["python","-m","script_backend","--host","0.0.0.0","--port","5151"]
