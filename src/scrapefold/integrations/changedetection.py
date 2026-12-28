"""HTML fetcher loaded by changedetection.io through its plugin entry point."""

import asyncio
import os
from urllib.parse import urlsplit

from changedetectionio import plugin_api

from scrapefold import EngineError, RedirectScopeViolation, ScrapeOptions, ScrapeResult
from scrapefold.detection import is_suspicious
from scrapefold.engines import get_engine

_LOCAL = {"requests", "impersonate", "lightpanda"}


async def _fetch(url: str, opts: ScrapeOptions) -> tuple[ScrapeResult, bool]:
    names = os.getenv("CDIO_SCRAPEFOLD_ENGINES", "requests,impersonate")
    engines = [name.strip() for name in names.split(",")]
    if set(engines) - _LOCAL:
        raise plugin_api.UrlFetchFailed(
            url, "CDIO_SCRAPEFOLD_ENGINES accepts requests, impersonate and lightpanda only"
        )

    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None:
        raise plugin_api.UrlFetchFailed(url, "Scrapefold needs an HTTP(S) URL without credentials")
    # Lightpanda receives the URL, headers and proxy on its command line.
    if "lightpanda" in engines and (
        opts.custom_headers or opts.proxy or parsed.query or parsed.fragment
    ):
        raise plugin_api.UrlFetchFailed(
            url, "Use Lightpanda only without headers, proxy, query or fragment"
        )

    # The router discards HTTP error pages, which a watch can explicitly request.
    result = None
    failures = []
    try:
        async with asyncio.timeout(opts.timeout_s):
            for name in engines:
                engine = get_engine(name)()
                if opts.proxy and "proxy" not in engine.SUPPORTED_OPTIONS:
                    raise plugin_api.UrlFetchFailed(
                        url, f"Installed {name} engine cannot use the watch proxy"
                    )
                if not engine.is_available():
                    raise plugin_api.UrlFetchFailed(
                        url, f"Scrapefold engine {name} is not installed"
                    )
                try:
                    result = await engine.scrape(url, opts)
                except RedirectScopeViolation:
                    raise plugin_api.UrlFetchFailed(
                        url, "Scrapefold refused a redirect to another host"
                    ) from None
                except EngineError as exc:
                    # Exception messages may contain request URLs or proxy credentials.
                    failures.append(f"{name} ({type(exc.__cause__ or exc).__name__})")
                    continue
                blocked = is_suspicious(result)
                if result.html and not blocked:
                    break
    except TimeoutError:
        raise plugin_api.UrlFetchFailed(url, "Scrapefold timed out") from None

    if result is None:
        raise plugin_api.UrlFetchFailed(url, "Scrapefold failed with " + ", ".join(failures))
    return result, blocked


@plugin_api.hookimpl
def register_content_fetcher():
    # Loading Fetcher during entry point discovery would re-enter the host's plugin loader.
    class ScrapefoldFetcher(plugin_api.Fetcher):
        fetcher_description = "Scrapefold"

        def __init__(self, proxy_override=None, **kwargs):
            super().__init__(**kwargs)
            self.proxy = proxy_override

        async def run(
            self,
            url,
            timeout=None,
            request_headers=None,
            request_method=None,
            request_body=None,
            ignore_status_codes=False,
            **kwargs,
        ):
            if (request_method or "GET").upper() != "GET" or request_body:
                raise plugin_api.UrlFetchFailed(
                    url, "Scrapefold supports GET watches without a body only"
                )

            opts = ScrapeOptions(
                output_format="html",
                include_links=False,
                timeout_s=timeout or 45,
                custom_headers=dict(request_headers or {}),
                proxy=self.proxy,
                extra={"same_host_redirect_scope": {"root": url}},
            )
            result, blocked = await _fetch(url, opts)
            self.status_code = result.status_code
            self.final_url = str(result.meta.get("final_url") or result.url)
            self.headers = result.meta.get("headers") or {}
            if not self.status_code or not 100 <= self.status_code <= 599:
                raise plugin_api.UrlFetchFailed(url, "Scrapefold returned no HTTP status")
            if self.status_code != 200 and not ignore_status_codes:
                raise plugin_api.Non200ErrorCodeReceived(
                    self.status_code, self.final_url, page_html=result.html
                )
            if not result.html or not result.html.strip():
                raise plugin_api.UrlFetchFailed(url, "Scrapefold returned no HTML")
            if self.status_code == 200 and blocked:
                raise plugin_api.UrlFetchFailed(
                    url, "Scrapefold found a blocked or unrendered page"
                )
            self.content = result.html
            self.raw_content = self.content.encode("utf-8")

        def is_ready(self):
            return True

        def get_error(self):
            return self.error

        def get_last_status_code(self):
            return self.status_code

        def screenshot_step(self, step_n):
            return None

        async def quit(self, watch=None):
            pass

    return "html_scrapefold", ScrapefoldFetcher
