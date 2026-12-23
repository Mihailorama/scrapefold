# Reddit posts and comments

With `MONID_API_KEY` unset, set both `REDDIT_CLIENT_ID` and
`REDDIT_CLIENT_SECRET` for Reddit app-only OAuth and up to three top comments.
Without either credential setup, search fails before sending a request.
A configured Monid key takes precedence over OAuth.

Set `MONID_API_KEY` to use the paid [Monid Reddit catalog](https://monid.ai/tools/reddit.md).
Reddit is excluded from default searches. Explicitly selecting it, including
through a subreddit filter, can spend credit.

```sh
scrapefold search "asyncio" --engine reddit --subreddit Python --count 3 --json
```

Use `--reddit r/Python,r/learnpython` as shorthand. The MCP search tool takes
the same comma-separated names in `subreddit`. Omit the scope to search all
of Reddit. Filtering can return fewer than the requested number of posts.

With Monid, one Litescrape search and one post request per retained thread retrieve up
to three comments per thread. Each run checks the current fixed price against
a per-call ceiling of USD 0.00015. Python callers can change the ceiling with
`SearchOptions.extra["monid_max_cost_usd"]`. Receipts live in
`result.raw_by_engine["reddit"]` under `search` and `thread`. Count each
distinct run ID once because threads share the search receipt.

Offline tests follow the [search](https://litescrape.com/docs/reddit-search)
and [post](https://litescrape.com/docs/reddit-post) examples. Monid forwarding,
subreddit syntax and live billing remain unverified.
