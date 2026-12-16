---
name: xpathify
description: Use when scraping, extracting data from HTML, picking XPath or CSS selectors for BeautifulSoup, lxml, Scrapy or Playwright, when a page's HTML is too large to read, when finding where data lives on a page (markup or embedded JSON), or when comparing two pages from the same template. Flattens HTML into XPath-and-value lines.
license: MIT
---

# xpathify

`scripts/xpathify.py` (Python 3, stdlib only) prints a page as `path<TAB>value` rows: repeated records collapsed, embedded JSON flattened, noise dropped.

**First, the cheap check:** if the page's `class` or `data-testid` names are readable, `grep -o 'data-testid="[^"]*"' page.html | sort | uniq -c` and one card's HTML may be all you need. Use xpathify when names are generated, cards come in several layouts, data may sit in embedded JSON, or you are comparing two pages.

## Commands, narrowest first

```
python3 scripts/xpathify.py page.html --grep '::\$'          # embedded JSON only (ld+json, __NEXT_DATA__, window.__X__)
python3 scripts/xpathify.py page.html --records | head -60   # record selectors + field paths
python3 scripts/xpathify.py page.html --grep 'some text'     # where a visible value lives
python3 scripts/xpathify.py a.html b.html                    # diff: only rows whose values differ
```

Input can be a file, a URL or `-`; pass `--base URL` for files so links come out absolute. A stderr line gives the size (`1522 KB -> 495 rows, 251 repeated groups`); over a few hundred rows, keep narrowing with `--grep` rather than reading it all.

## Reading `--records`

```
//li[starts-with(@id,'story_')]	[25×]
  .//a[@class='u-url']	Even old CPUs are fast… | …
  .//div[@class='byline']/a[2]	nathell | eatonphil | …
```

Each header is valid XPath for one record; the indented paths are relative to it. Loop over records, evaluate each field, skip records missing a required field (a selector can match more rows than have data). A field ending in a list returns several values. In the default output, `[*]`/`'*'` mark the repeating part and are not valid XPath; `--no-collapse --grep TEXT` gives concrete paths.

## Pages that need a browser

If the output is near-empty, a login or "Just a moment..." page, or lacks what a browser shows: with Playwright MCP, `browser_navigate`, then `browser_evaluate` with `format: "string"` and `filename: ".playwright-mcp/page.html"`:

```js
async () => {
  for (let i = 0; i < 20 && /^(Loading|Just a moment)/.test(document.title); i++)
    await new Promise(r => setTimeout(r, 500));
  return '<!DOCTYPE html>' + document.documentElement.outerHTML;
}
```

Then run xpathify on that file with `--base URL`. Save one site at a time. A login wall or a 401/403 that does not clear cannot be scraped; say so.

## Limits

No `tbody` insertion (devtools paths may have one); pages with no `<html>` are wrapped in `html/head/body` like browsers do. Where lxml (libxml2) disagrees with browsers, paths follow browsers: lxml puts `<img>` inside a preceding `<source>` and moves a `<table>` out of an enclosing `<a>`. Diff mode is noisy when positions shift. `srcset`, tracking `data-*`, asset `<link>`s and `true`/`false` flags are dropped (`--head-assets` restores links and script attributes).
