# Reddit topic search

```sh
scrapefold search "asyncio" --engine reddit --subreddit Python,learnpython --count 3 --json
```

Use `--reddit r/Python,r/learnpython` as shorthand, or omit `--subreddit` with
`--engine reddit` for all of Reddit. The MCP search tool accepts the same
comma-separated names in `subreddit`.

Each result links to a thread. Its snippet includes the post text and up to
three top-level comments sorted by Reddit's top ranking. Deleted and removed
comments are skipped. The engine requests one public search listing and one
comment listing per thread. It needs no key and runs only on request.

Reddit can block unauthenticated requests, including from datacenter IPs.
A blocked search returns an error and exit code 1. If only a thread's comments
return 403 or 404, the snippet marks them unavailable.
