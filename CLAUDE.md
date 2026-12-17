# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

xpathify is a single-file, stdlib-only Python CLI (`xpathify.py`) that flattens HTML into `XPath<TAB>value` rows for scraper development.
Usage, flags and output format are in README.md; don't duplicate them here.
Keep it dependency-free: no lxml or other imports in `xpathify.py` (lxml is only for validating output, see below).
Minimum Python is 3.9 (`pyproject.toml`); CI (`.github/workflows/test.yml`) runs the tests on 3.9 and the latest 3.x, pinned to `ubuntu-24.04` because newer images have no 3.9.

## Commands

```
python3 -m unittest discover tests                              # all tests
python3 -m unittest tests.test_xpathify.T.test_records_mode     # one test
python3 xpathify.py page.html                                   # run without installing
pip install .                                                   # installs the `xpathify` command (entry point xpathify:cli)
```

Tests load `xpathify.py` by path and call `main([...])` on temp files; they use synthetic HTML only.

## Pipeline (all in xpathify.py)

1. `fetch` reads file/URL/stdin, unpacks gzip, refuses binary, sniffs charset.
2. `TreeBuilder` (on `html.parser`) builds an `El` tree with browser-like fixes: implied end tags (`P_CLOSERS`/`IMPLIED`), end tags that stop at `SCOPE`/`TABLE_SCOPE` boundaries, a second `html`/`head`/`body` and `</body>`/`</html>` ignored, `<head>` closed at the first body tag. `parse` then rebuilds `html/head/body` (fragments and full pages alike), except on `<frameset>` pages.
3. `Doc` assigns each element a positional `step`, counts anchor values (`ANCHOR_ATTRS`; `anchor()` later skips `generated()` names unless they are the templated id), and `_templates` marks sibling ids sharing a prefix (`story_*`).
4. `rows` walks the tree yielding `(path, value)`: attributes (filtered by `KEEP_ATTRS`, `TRACKING`, `data:`/flag rules), text nodes, and `script_json` + `flatten` for embedded JSON (`" ::"` separates the element path from the JSON path).
5. `collapse` groups rows by `pattern(path)`, then picks the record axis (the varying site with most distinct values) and keeps sites to its right concrete, so fields stay apart. It also builds `--records` data via `valid_xpath` and `local_field`.

Templated anchors carry both values inside the path string as `'\x00<concrete>\x01<pattern>'`; `concrete()` and `pattern()` pick one side.
Any code that prints or greps paths must go through `concrete()` or `pattern()`, or the control characters leak into output.
`rows(..., els=list)` fills a list parallel to the rows with the source `El`; `--records` needs it, and `--grep` filtering in `main` must filter both lists together.

## Validating changes

Judge parser/collapse changes on real saved pages, not only synthetic tests: compare row counts before and after, and check that concrete paths and `--records` selectors match in lxml (install lxml in a throwaway venv; it is not a project dependency).
Known lxml disagreements are not bugs: `picture/source/img` nesting and `<table>` moved out of `<a>`, and non-void tags closed with `/>` (`<div/>`), which libxml2 closes and browsers keep open; one `<div/>` shifts every later path on that page. Also content after `</body>` (browsers move it into body) and `<link>`/`<meta>` after `</head>` (browsers move them into head).
Browser devtools paths may have an extra `tbody`; lxml agrees with ours, so an lxml miss on a table path is a real bug.
