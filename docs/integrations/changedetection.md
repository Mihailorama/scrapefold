# Watch HTML pages with changedetection.io and Scrapefold

Use [the fetcher plugin](../../integrations/changedetection) on individual watches that
get a block page or need JavaScript. It returns HTML for changedetection.io's CSS and
XPath filters, the response headers, HTTP status and final URL. The plugin uses
[changedetection.io's fetcher hook](https://github.com/dgtlmoon/changedetection.io/blob/da4e6b238725d1dd35c1e617bc6e51084e958d4f/changedetectionio/pluggy_interface.py#L99-L107).
Neither application needs a patch.

## Install

From the Scrapefold checkout, use the Python environment that runs changedetection.io.
The optional extra installs Scrapefold and its HTTP impersonation dependency.

```sh
python -m pip install './integrations/changedetection[scrapefold]'
```

Restart changedetection.io. Check **Settings → Info** for `cdio_scrapefold`, then
select **Scrapefold** as the watch's fetch method. The API value is
`"fetch_backend": "html_scrapefold"`. Other watches keep their existing fetchers.

## Choose engines

`CDIO_SCRAPEFOLD_ENGINES` is a comma-separated list in the server environment.
The default is `requests,impersonate`. A failed request, block page or unrendered
HTML can trigger the next engine within the watch timeout. The plugin accepts only
those two local HTTP engines and `lightpanda`. Empty or unknown names fail before
any request. Paid engines cannot run, even with API keys present.

For JavaScript, install the [Lightpanda binary](https://github.com/lightpanda-io/browser)
on the server's PATH or set `LIGHTPANDA_BIN` to its absolute path. Set this before
starting changedetection.io to try HTTP first and then render locally.

```sh
export CDIO_SCRAPEFOLD_ENGINES=requests,lightpanda
```

Use public HTTP(S) GET pages without a request body. Lightpanda receives the URL
as a process argument. Keep secrets out of paths. Enabling Lightpanda rejects
watches with request headers, proxies, query strings or fragments. The HTTP engines
require same-host redirects. Lightpanda checks the destination after navigation, so
use network isolation if the browser must never reach internal addresses. A watch
proxy requires an engine that supports it, such as `impersonate`.

A non-200 response is a watch error unless **Ignore status codes** is enabled.
Missing status, missing HTML and suspected block pages with HTTP 200 fail the
check. The plugin has no screenshots, browser steps, PDF support or CAPTCHA solver.

## Check the stored text

Tested with changedetection.io 0.71.5 (plugin API 0.12.0) and Python 3.12.
With the JavaScript setting above, create these watches via `POST /api/v1/watch`,
one request per line.

```jsonl
{"url":"https://example.com","fetch_backend":"html_scrapefold","include_filters":["p"]}
{"url":"https://quotes.toscrape.com/js/","fetch_backend":"html_scrapefold","include_filters":[".quote .text"]}
```

After each check finishes, open its history or read
`GET /api/v1/watch/{uuid}/history/latest`. Expect the example domain's explanatory
paragraph and the rendered quotations respectively. For the offline regression
tests, install the repository's test dependencies in the same environment and run
`python -m pytest -q integrations/changedetection/tests`.

Tracked in SCRAPEFOLD-45.
