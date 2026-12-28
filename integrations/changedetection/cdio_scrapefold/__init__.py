"""Optional HTML fetcher for changedetection.io."""

from changedetectionio.plugin_api import hookimpl


@hookimpl
def register_content_fetcher():
    from .fetcher import ScrapefoldFetcher

    return "html_scrapefold", ScrapefoldFetcher
