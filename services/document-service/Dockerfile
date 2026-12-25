FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd tesseract-ocr-hin \
    && rm -rf /var/lib/apt/lists/* \
    && for lang in eng osd hin; do tesseract --list-langs | grep -qx "$lang" || exit 1; done
COPY --from=ghcr.io/astral-sh/uv:0.7.2 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src/ src/
RUN --mount=type=cache,target=/root/.cache/uv UV_HTTP_TIMEOUT=180 UV_LINK_MODE=copy uv sync --locked --no-dev --no-editable --python /usr/local/bin/python3.12
USER 10001:10001
ENV DOCUMENT_HOST=0.0.0.0
EXPOSE 8003
CMD ["/app/.venv/bin/python", "-m", "document_service"]
