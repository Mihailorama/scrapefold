FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers \
    PYTHONDONTWRITEBYTECODE=1 \
    SCRAPEFOLD_HTTP_HOST=0.0.0.0
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src/ src/
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 libseccomp2 \
    && pip install --no-cache-dir '.[http]' \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 gateway
USER gateway
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s CMD ["python", "-c", "import http.client; c=http.client.HTTPConnection('127.0.0.1',8000,timeout=3); c.request('GET','/health'); raise SystemExit(c.getresponse().status!=200)"]
CMD ["scrapefold-mcp", "--http"]
