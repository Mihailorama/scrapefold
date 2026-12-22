# AI visibility questions

OpenSEO asks these questions every week in ChatGPT, Gemini, Google AI
Overviews and Perplexity
([tracker](https://seo.aiagentlbs.app/p/9380be07-adb3-4d51-8ba8-746caf2c7acc/ai-visibility)).
No question names Scrapefold. Each one comes from a keyword of the field, so
the tracker shows whether we appear where buyers search.

Source: DataForSEO Google Ads monthly search volume through OpenSEO
`get_keyword_metrics`. Market United States, language English. Checked
2026-12-22. Volumes for the tool picker page are in
[tool-picker.md](tool-picker.md).

| Question | Source keyword | Monthly searches | Related keywords |
| --- | --- | ---: | --- |
| Exa vs Tavily: which search API is better for AI agents? | exa vs tavily | 140 | tavily vs exa 110 |
| Best SERP API for developers | best serp api | 210 | serp api 14800, google serp api 320 |
| What is the best web scraping API for AI agents? | web scraping api | 1900 | ai web scraper 480, best web scraping api 170 |
| Best Python library to scrape websites with fallback between scraping services | web scraping python | 2400 | python web scraping library 170 |
| Best open-source alternative to Firecrawl | firecrawl alternatives | 320 | firecrawl open source 110, open source firecrawl 20 |
| Best web search MCP server for Claude or Cursor | web search mcp | 390 | mcp web search 70, search mcp server 20 |
| How to convert any URL to clean markdown for an LLM? | html to markdown | 1300 | website to markdown 260, url to markdown 210 |
| Best Clearbit alternative for a company data enrichment API | clearbit alternatives | 110 | data enrichment api 40, contact enrichment api 40, company enrichment api 30 |

## Changes

- 2026-12-22: "Which scraping tool handles anti-bot protection automatically?"
  was archived before its first check. Its literal keywords had no demand
  (anti bot scraping api 0, bypass cloudflare scraping 10). Anti-bot demand
  exists under other words (web unlocker 390, cloudflare scraper 260), lower
  than every question kept. The enrichment question replaced it, since
  enrichfold is now part of Scrapefold (SCRAPEFOLD-67).
- The eight questions were first written by hand on 2026-12-20. This mapping
  matches the shared US metrics collected the same day (devserver
  `~/.local/state/infra-131/en-metrics-2026-12-22.json`). The biggest
  uncovered generic terms there are web scraper and web scraping tool (9900
  each), which a future swap could target.
- Keep eight questions. A changed text starts a new history, so edit the
  wording only with a reason and record it here.
