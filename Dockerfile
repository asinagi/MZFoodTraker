# APP-CONTAINER-1: one container = admin server + B8 app API + mobile frontend behind one public gateway (deploy/app).
# python-oracledb runs in Thin mode: no Oracle Client is installed. Only code is copied (see .dockerignore); data, logs and
# credentials come from the volume (/data) and the env file (/etc/mzfoodtraker/app.env) at run time.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    MZ_DATA_DIR=/data

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin app

COPY food_trends/ food_trends/
COPY static/ static/
COPY frontend/serve.py frontend/serve.py
COPY frontend/public/ frontend/public/
COPY apps/mz-news/public/ apps/mz-news/public/
COPY deploy/ deploy/

# Starts as root only to take ownership of a freshly mounted volume; every server runs as the unprivileged "app" account.
EXPOSE 8080
CMD ["python", "-B", "deploy/app/supervisor.py"]
