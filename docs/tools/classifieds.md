# Russian classifieds (SCRAPEFOLD-69)

Install the local HTTP engine with `pip install 'scrapefold[impersonate]'`.
Set `SCRAPEFOLD_RU_PROXY` to an HTTP proxy URL if you have a Russian exit.

```sh
scrapefold classifieds 'https://www.avito.ru/moskva/kvartiry/prodam' --pages 2 --json
```

Use a listing URL on Avito, Cian, Auto.ru or Youla. The command returns an
`items` array with `title`, `price`, `location`, `seller`, `date` and `url`.
Values are strings as published. Missing optional fields are null.
It follows same-host next links up to the page limit (default one), stops
on a repeated URL and keeps the first card per item URL. Infinite scroll
without a next link stops after the rendered page.

Each page tries impersonate, Scrapling Stealth and Camoufox, then configured
Oxylabs and Bright Data accounts, followed by the remaining general engines.
Paid providers can bill each attempt.
To restrict the walk to local engines, use the Python API with a zero cost limit.

```python
from scrapefold import ScrapeOptions
from scrapefold.classifieds import classifieds

items = await classifieds(url, pages=2, opts=ScrapeOptions(extra={"max_cost_usd": 0}))
```

If no engine produces recognizable cards on a requested page, the command
exits with an error. This includes empty result pages and access challenges.
The selectors have offline coverage. Live Avito and Cian checks from a
datacenter IP returned an IP restriction and a JavaScript challenge respectively.
