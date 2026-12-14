FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN mkdir /data && chown 10001:10001 /data && chmod 700 /data
COPY account_server.py serve.py ./
COPY public/ ./public/
USER 10001:10001
ENTRYPOINT ["python", "account_server.py"]
