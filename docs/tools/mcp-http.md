# Stateless MCP over HTTP (SCRAPEFOLD-103)

On Linux with libseccomp2, install with `pip install '.[http]'`. Set
`PLAYWRIGHT_BROWSERS_PATH` to an absolute directory and run
`playwright install --with-deps --only-shell chromium` there. Inject a random
ASCII bearer key without spaces as `SCRAPEFOLD_API_KEY` through the service
manager. Start with `scrapefold-mcp --http`. Without the flag, stdio is unchanged.

The server binds to `SCRAPEFOLD_HTTP_HOST` (default `127.0.0.1`, Docker
`0.0.0.0`) on port 8000. Set `SCRAPEFOLD_HTTP_HOSTS` to a comma-separated
Host allowlist including ports, e.g. `gateway:8000,localhost:*`. The default
allows localhost and loopback literals with explicit ports. Put TLS and
rate limiting in front of it. Requests with an Origin header are rejected.

- `GET /health` returns an empty 200 without authentication.
- `POST /mcp` takes `Authorization: Bearer <key>`, JSON and
  `Accept: application/json, text/event-stream`. A stateless `tools/call`
  for `scrape_url` accepts `url`, `mode="free"`, optional `engines="telegram"`
  and `render_js` (default true). Check `result.isError` and
  `result.structuredContent.error` before using the page. No search, crawl,
  paid engines, proxy overrides, custom headers or cookies.
- HTML containing scripts uses sandboxed Chromium when rendering is enabled.
  Only GET documents, scripts, stylesheets, XHR and fetch are eligible.
  Redirected subresources, service workers and WebSockets are unavailable.
  YouTube uses yt-dlp for channel and video metadata and a public JSON3
  caption track when available. Login gates and challenges can prevent extraction.

## Limits and isolation

Run one process per container. One active MCP request, HTTP 429 on contention,
16 KiB input, 23 seconds for the worker and 27 seconds for the HTTP handler.
Up to 48 upstream requests, five redirects per fetch, 8 MB total each on
the wire and decoded (identity or gzip). The worker caps the JSON payload at
1 MB before MCP serialization. The final response must be below 5 MB.

The disposable worker and descendants inherit a seccomp filter blocking internet
sockets. Playwright and yt-dlp request bytes over pipes. The parent rejects
non-public literals and mixed DNS answers at each hop and connects to a
checked IP with the original Host and TLS name. Keep Chromium sandboxing and
unprivileged user namespaces available in the runtime. Missing isolation
support fails the affected fetch.

Docker's default seccomp profile blocks the namespaces Chromium needs. Run the
image with Playwright's profile, as `.github/workflows/gateway-image.yml` does:

```bash
docker build -t scrapefold-gateway .
curl -fsSLO https://raw.githubusercontent.com/microsoft/playwright/v1.66.1/utils/docker/seccomp_profile.json
docker run -d --init --memory 1500m --memory-swap 1500m --pids-limit 512 \
  --security-opt seccomp=seccomp_profile.json -e SCRAPEFOLD_API_KEY \
  -e SCRAPEFOLD_HTTP_HOSTS=gateway:8000 --name gateway scrapefold-gateway
```

Use a 1.5 GB memory limit, a PID limit and an init process to reap children.
The 950 MiB worker-tree RSS watchdog samples periodically. A hostile page
can allocate faster than it samples. Apply independent egress rules for
internal networks, host and platform endpoints, including services routed on
public IP space and custom translation prefixes. Address checks cannot identify
private routing behind a public IP or prevent abuse of a public forwarding
service. Keep secrets, host sockets and sensitive mounts out of the worker.
