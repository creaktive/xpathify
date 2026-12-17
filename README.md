# xpathify

Flatten an HTML page into `XPath<TAB>value` lines, to find selectors and data before writing a scraper.

It is a loose Python port of `xpathify` from Perl's [HTML::Untemplate](https://metacpan.org/dist/HTML-Untemplate).
Single file, standard library only.

```
$ xpathify https://news.ycombinator.com/ --records
//tr[number(@id)=number(@id)]	[30×]
  .//span[@class='rank']	1. | 2. | 3. | …
  .//span[@class='titleline']/a/@href	https://blog.google/… | https://www.apple.com/… | …
  .//span[@class='titleline']/a	Gemini Titanium | Micron and Apple expand partnership… | …
```

## Install

```
pipx install git+https://github.com/creaktive/xpathify
```

Or just grab `xpathify.py` and run it with Python 3.9 or newer.
Prefer 3.14+: older patch releases of the stdlib parser (macOS's `/usr/bin/python3` is 3.9.6) handle unclosed comments, `<title>`, `<textarea>` and `<noframes>` unlike browsers, so some paths differ.

## Usage

```
xpathify page.html                    # file
xpathify https://example.com/list     # URL
curl -sL URL | xpathify - --base URL  # stdin
xpathify page.html --records          # record selectors + field paths
xpathify page.html --grep '::\$'      # embedded JSON only
xpathify page.html --grep 'some text' # where a visible value lives
xpathify a.html b.html                # diff: only rows whose values differ
```

A summary goes to stderr (`1522 KB -> 495 rows, 251 repeated groups, 0 JSON blocks`; `-q` hides it).
Portal-sized pages still produce a few hundred KB of rows, so narrow down with `--grep` or `--records | head`.

## Reading the output

- **Paths are shrunk** to the nearest unique anchor (`id`, `data-testid`, `name`, `property`, `itemprop`, then `class`).
  Machine-made names (`mwBQM`, `sc-…`, `bMdVsj`, `Button_root__a3f9k`) are never used as anchors.
  `--full` gives full positional paths; `--strict` keeps `class` out of anchors.
- **Repeats are collapsed** into one row with a count and up to three samples.
  Only the repeating part (the record) becomes `[*]` or `'*'`; fields inside it stay apart, so the author link and the comments link get their own rows.
  Those patterns are not valid XPath: `--no-collapse --grep TEXT` gives the concrete paths, and `--records` gives real XPath.
- **`--records`** prints one valid XPath per record type, then field paths relative to it.
  Fields are anchored on a class unique inside every record when there is one, else they are positional.
  A selector can match a few rows without data, so skip records missing a required field.
- **Attributes get their own rows** (`@href`, `@src`, `@alt`, `@datetime`, `data-*`…), made absolute with `--base`, a URL input, or an absolute `<base href>` in the page.
  Noise is dropped: `srcset`, `data:` URIs, `true`/`false` flags, tracking and consent hooks (`data-tracking-*`, `data-metrics-ga4`, `data-optanon*`, Wikipedia's `data-mw`…), plus stylesheet/icon/preload `<link>`s and `<script>` attributes unless `--head-assets`.
- **Embedded JSON is flattened**: `ld+json`, `application/json`, `__NEXT_DATA__`, `window.__X__ = {...}`.
  Check these rows first; they are often cleaner than the markup.
- `--json` gives JSON Lines for `jq`.

## Pages that need a browser

If the output is nearly empty, or is a login or "Just a moment..." page, save the rendered DOM and run xpathify on the file.
With Playwright, something like this waits out loading and bot-check pages:

```js
async () => {
  for (let i = 0; i < 20 && /^(Loading|Just a moment)/.test(document.title); i++)
    await new Promise(r => setTimeout(r, 500));
  return '<!DOCTYPE html>' + document.documentElement.outerHTML;
}
```

Then `xpathify page.html --base URL`.

## Caveats

The parser is the stdlib's `html.parser` plus the browser rules that matter most for paths: implied end tags, end tags that do not escape table cells, and `html/head/body` repair (fragments get wrapped, stray head/body tags are merged, `<frameset>` pages are left alone).
It does not insert `tbody`, so a devtools path may have one extra.
Where lxml disagrees with browsers, paths follow browsers. lxml:
- puts `<img>` inside a preceding `<source>`;
- moves a `<table>` out of an enclosing `<a>`;
- closes `<div/>` at once, so every path after it differs;
- leaves content after `</body>` outside body, and `<link>`/`<meta>` after `</head>` in body.
Gzipped files (curl without `--compressed`) are unpacked; other binary input is refused.
Diff mode compares by path, so it gets noisy when positions shift between pages.

Tested on ~3,800 saved pages (news portals, shops, docs, 2004-era blog dumps); 99.25% of the paths match in lxml, and most misses are the disagreements above.

## Tests

```
python3 -m unittest discover tests
```

## License

MIT
