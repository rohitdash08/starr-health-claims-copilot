FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.7.2 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src/ src/
RUN --mount=type=cache,target=/root/.cache/uv UV_HTTP_TIMEOUT=180 UV_LINK_MODE=copy uv sync --locked --no-dev --no-editable --python /usr/local/bin/python3.12
USER 10001:10001
ENV ADJUDICATION_HOST=0.0.0.0
EXPOSE 8005
CMD ["/app/.venv/bin/python", "-m", "adjudication_service"]
