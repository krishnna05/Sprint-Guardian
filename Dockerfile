FROM python:3.13-slim AS dependencies
WORKDIR /srv
RUN pip install --no-cache-dir uv==0.14.0
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-cache --no-python-downloads

FROM python:3.13-slim
WORKDIR /srv
COPY --from=dependencies /srv/.venv /srv/.venv
ENV PATH="/srv/.venv/bin:${PATH}"
COPY app ./app
USER 10001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers", "--no-server-header", "--limit-concurrency", "100"]
