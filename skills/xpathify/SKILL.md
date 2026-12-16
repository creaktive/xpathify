---
name: xpathify
description: Use when scraping, extracting data from HTML, picking XPath or CSS selectors for BeautifulSoup, lxml, Scrapy or Playwright, when a page's HTML is too large to read, when finding where data lives on a page (markup or embedded JSON), or when comparing two pages from the same template. Flattens HTML into XPath-and-value lines.
license: MIT
---

# xpathify

`scripts/xpathify.py` is a single Python 3 script that uses only the standard library. It is a loose port of `xpathify` from Perl's HTML::Untemplate. Run it on raw HTML before writing scraper code. Paths are checked against lxml.

```
python3 scripts/xpathify.py page.html
python3 scripts/xpathify.py https://example.com/list
curl -sL URL | python3 scripts/xpathify.py - --base URL
python3 scripts/xpathify.py page1.html page2.html     # diff mode
```

## Reading the output

Each line is a path, a tab, then a value. By default:

- **Paths are shrunk** to the nearest unique anchor (`id`, `data-testid`, `name`, `property`, `itemprop`, then `class`), for example `//input[@name='q']/@value`. Machine-made names (Wikipedia's `mwBQM` ids, CSS-in-JS classes like `sc-…` or `bMdVsj`, hashed CSS-module classes like `Button_root__a3f9k`) are never used as anchors. Use `--full` for full positional paths, and `--strict` to keep `class` out of anchors because class names are brittle.
- **Repeats are collapsed.** Rows that differ only by position or by digits inside quoted anchors become a pattern with a count and up to three samples. Sibling ids that share a prefix (`story_e4plbx`, `story_jtfdpl`) become `story_*`:
  `//tr[@id='*']/td[3]/span/a  [30×] First title | Second | Third | …`
  Only the record axis (the part that varies most) is starred; positions inside the record stay concrete, so different fields (`a[1]` author, `a[2]` comments) get their own rows. The `[*]` and `'*'` parts are not valid XPath; `--records` turns them into real XPath. To get the concrete paths, run again with `--no-collapse --grep '<sample text>'`.
- **Attributes get their own rows** (`.../@href`, `@src`, `@alt`, `@title`, `@value`, `@content`, `@action`, `@datetime`, `data-*`, and so on). URLs are made absolute when the input is a URL or `--base` is given. `srcset`, `<picture><source>` size variants (the `<img>` row keeps the URL), `data:` URIs, `data-*` flags set to `true`/`false`, and analytics, ad and consent hooks (`data-tracking-*`, `data-metrics-ga4`, `data-gps-track`, `data-ad-*`, `data-optanon*`, Wikipedia's `data-mw`) are dropped. Stylesheet/icon/preload `<link>`s and `<script>` attributes are dropped too unless `--head-assets` is given; canonical, alternate and next/prev links always stay.
- **Embedded JSON is flattened.** This covers `ld+json`, `application/json`, `__NEXT_DATA__` and `window.__X__ = {...}` / `fooState = {...}` assignments, for example `/html/head/script ::$.offers.price  9.99` or `//script[@id='__NEXT_DATA__'] ::$.props.pageProps.title  Hi`. Check these rows first: they are often cleaner than the markup.
- **Mixed content** uses `text()` / `text()[n]`, numbered the way XPath counts text nodes. Whitespace- and punctuation-only text, comments, `style`, `svg`, `noscript`, `template` and `iframe` are dropped.
- Values are cut to 160 characters (`--max-len 0` turns this off).

## Workflow

1. Get the HTML and run the script with its defaults. Try the URL directly first. If the output is nearly empty, is a login or "Just a moment..." page, or lacks the content you can see in a browser, get the rendered DOM instead (see below). A summary line on stderr gives the size (`xpathify: 1522 KB -> 495 rows, 251 repeated groups, 0 JSON blocks`; `-q` hides it). If a page has more than a few hundred rows, filter with `--grep REGEX` (it matches the path or the value, case-insensitive) instead of reading everything.
2. Find the records by their `[N×]` patterns, and look for embedded JSON before parsing markup.
3. To find which parts of a template change, run it on two pages: diff mode prints only rows whose values differ, as `path<TAB>v1<TAB>v2` (`∅` means missing). The changing rows are the data fields.
4. Run with `--records` to get scraper-ready XPath: one record selector per repeated group, then field paths relative to it.
   ```
   //li[starts-with(@id,'story_')]	[25×]
     .//a[@class='u-url']	Even old CPUs are fast… | …
     .//a[@class='u-url']/@href	https://xpil.eu/… | …
     .//div[@class='byline']/a[2]	nathell | eatonphil | …
   ```
   Loop over the record selector and evaluate each field path on every record. Fields are anchored on a class that is unique inside every record when there is one, else they are positional. A field ending in a list (`.//ul[@class='tags']/li/a`) returns several values per record. A record selector can also match rows that lack some fields (`[29×]` of 90 `tr`s), so skip records where a required field is empty.
5. `--json` gives JSON Lines (`path`, `value`, `count`; with `--records`: `record`, `count`, `fields`) for `jq` or scripts.

## Rendered pages

When the static fetch fails (JavaScript-built content, a bot check, a bare shell page), save the browser's DOM and run the script on the file. With Playwright MCP:

1. `browser_navigate` to the URL.
2. `browser_evaluate` with `format: "string"` and a `filename` such as `.playwright-mcp/page.html`, using this function, which waits out loading and bot-check pages:
   ```js
   async () => {
     for (let i = 0; i < 20 && /^(Loading|Just a moment)/.test(document.title); i++)
       await new Promise(r => setTimeout(r, 500));
     return '<!DOCTYPE html>' + document.documentElement.outerHTML;
   }
   ```
3. `python3 scripts/xpathify.py .playwright-mcp/page.html --base URL`. `--base` matters here because the file has no URL of its own.

Check the page title in the navigate result before saving. A login page (Reddit sends anonymous browsers to one) or an HTTP 401/403 that does not clear after waiting cannot be scraped this way; say so instead of scraping the wall. Content below the fold that loads on scroll is missing unless you scroll first. Each `browser_evaluate` reads whatever page is open now, so navigate and save one site at a time.

## Limits

- Gzipped files (curl without `--compressed`) are unpacked; other binary input is refused.
- Static HTML only. JavaScript-rendered content is absent unless you pass the rendered DOM in (for example, saved from a headless browser).
- The parser is the stdlib's `html.parser` plus implied-end-tag rules (`p`, `li`, `td`, `tr`, `option`, `dt`/`dd`, table sections). It does not insert `tbody`, `html` or `body` the way browsers do, so for tables a browser's devtools path may have an extra `tbody`. lxml (libxml2) nests the `<img>` after a `<source>` inside it, so in lxml a `picture/img` path is `picture/source/img`.
- Diff mode compares by path, so if positions shift between pages (one extra item near the top), there will be noise. Anchored paths are less affected.
