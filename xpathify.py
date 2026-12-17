#!/usr/bin/env python3
"""xpathify - flatten HTML into "XPath<TAB>value" lines, for scraping.

Python port (loose) of xpathify from Perl's HTML::Untemplate.
Standard library only: copy this one file anywhere and run it.

  xpathify page.html               # file
  xpathify https://example.com     # URL
  curl -s URL | xpathify -         # stdin
  xpathify page.html --records     # record XPath + field paths for a scraper
  xpathify a.html b.html           # diff mode: rows that differ between pages

Default output: shrunk XPaths, repeated siblings collapsed into [*] patterns,
useful attributes (@href, @src, ...) as their own rows, and JSON embedded in
<script> tags (ld+json, __NEXT_DATA__, window.__STATE__ = {...}) flattened.

Copyright (c) 2026 Stanislaw Pusep. MIT License.
"""
import argparse
import gzip
import json
import os
import re
import sys
import zlib
from collections import Counter, OrderedDict
from html.parser import HTMLParser
from urllib.parse import urljoin
from urllib.request import Request, urlopen

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "param", "source", "track", "wbr", "keygen"}
SKIP = {"style", "noscript", "svg", "template", "iframe", "math", "canvas"}
KEEP_ATTRS = ["href", "src", "alt", "title", "value", "content", "action",
              "datetime", "placeholder", "aria-label"]  # no srcset: size variants of @src
URL_ATTRS = {"href", "src", "action"}
# Analytics, ad and consent hooks and Parsoid blobs (data-metrics-ga4, data-gps-track, data-mw, ...)
TRACKING = re.compile(r"^data-(?:[\w-]*[-_])?(?:track(?:ing)?|metrics?|analytics|ga4?|gtm|gps|"
                      r"event|telemetry|beacon|impression|click|ad|optanon\w*|consent|mw)s?(?:[-_][\w-]*)?$")
ANCHOR_ATTRS = ["id", "data-testid", "name", "property", "itemprop", "class"]
KEEP_LINK_RELS = {"canonical", "alternate", "next", "prev", "amphtml"}

# Machine-made names: Parsoid ids (mwBQM), CSS-in-JS classes (sc-..., bMdVsj),
# CSS-module/build hashes (Button_root__a3f9k). Brittle, so never anchor on them.
GENERATED = re.compile(r"""^(?:
    mw[\w-]{1,6}
  | (?:sc|css|jsx|emotion|svelte|tw)-[\w-]+
  | .*-sc-[\w-]+
  | .*(?:_R_\w+_|:[rR]\w*:)  # React useId, changes with layout
  | (?=[a-zA-Z]{5,8}$)[a-z]*[A-Z][a-z]{0,2}[A-Z][a-zA-Z]*
  | .*[_-](?=[a-zA-Z0-9]{5,}$)(?=[a-zA-Z]*\d)(?=\d*[a-zA-Z])[a-zA-Z0-9]+
)$""", re.X)


def generated(v):
    return any(GENERATED.match(t) for t in v.split())

# Implied end tags: starting <key> closes an open element in the set,
# unless a boundary (container) element is reached first.
P_CLOSERS = {"address", "article", "aside", "blockquote", "details", "div",
             "dl", "fieldset", "figure", "footer", "form", "h1", "h2", "h3",
             "h4", "h5", "h6", "header", "hr", "main", "menu", "nav", "ol",
             "p", "pre", "section", "table", "ul", "center", "dialog", "dir",
             "figcaption", "hgroup", "search", "summary", "listing",
             "li", "dd", "dt", "xmp"}
P_RULE = ({"p"}, {"button", "td", "th", "li", "div", "body", "html",
                  "blockquote", "section", "article", "dd", "dt", "form",
                  "table", "main", "nav", "header", "footer", "aside"})
_TBL = {"thead", "tbody", "tfoot", "tr", "td", "th"}
HEAD_TAGS = {"title", "meta", "link", "base", "style", "script"}
SCOPE = {"table", "td", "th", "caption", "object", "applet", "marquee", "template", "html"}
TABLE_SCOPE = {"table", "template", "html"}
IMPLIED = {
    "li": ({"li"}, {"ul", "ol", "menu"}),
    "dt": ({"dt", "dd"}, {"dl"}),
    "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr", "td", "th"}, {"table", "thead", "tbody", "tfoot"}),
    "td": ({"td", "th"}, {"tr", "table"}),
    "th": ({"td", "th"}, {"tr", "table"}),
    "option": ({"option"}, {"select", "datalist", "optgroup"}),
    "optgroup": ({"optgroup", "option"}, {"select"}),
    "thead": (_TBL, {"table"}),
    "tbody": (_TBL, {"table"}),
    "tfoot": (_TBL, {"table"}),
}
# A new <a> closes an open one only across inline tags, as browsers do; IMPLIED stops at these bounds.
IMPLIED["a"] = ({"a"}, SCOPE | P_CLOSERS | {"li", "dd", "dt", "p"})


class El:
    __slots__ = ("tag", "attrs", "kids", "parent", "step", "_short", "tmpl")

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.kids, self.parent = tag, attrs, [], parent
        self.step = self._short = self.tmpl = None


class TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = El("#document", {}, None)
        self.stack = [self.root]

    def _close_implied(self, tag):
        rules = []
        if tag in P_CLOSERS:
            rules.append(P_RULE)
        if tag in IMPLIED:
            rules.append(IMPLIED[tag])
        for closes, bounds in rules:
            hit = None
            for i in range(len(self.stack) - 1, 0, -1):
                t = self.stack[i].tag
                if t in closes:
                    hit = i
                elif t in bounds:
                    break
            if hit is not None:
                del self.stack[hit:]

    def handle_starttag(self, tag, attrs):
        if tag in ("html", "head", "body") and any(e.tag == tag for e in iter_elements(self.root)):
            return  # browsers ignore a second html/head/body
        if self.stack[-1].tag == "head" and tag not in HEAD_TAGS | {"noscript", "template"}:
            self.stack.pop()  # browsers close <head> at the first body tag
        self._close_implied(tag)
        parent = self.stack[-1]
        d = {}
        for k, v in attrs:
            d.setdefault(k, v or "")  # browsers keep the first of repeated attributes
        el = El(tag, d, parent)
        parent.kids.append(el)
        if tag not in VOID:
            self.stack.append(el)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        # <div/> stays open in HTML; only SVG/MathML honour the self-closing slash.
        if tag not in VOID and self.stack[-1].tag == tag and any(e.tag in ("svg", "math") for e in self.stack):
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in ("html", "body"):
            return  # browsers keep body open: content after </body> still lands in it
        # As browsers do: a stray </div> inside a table cell must not close a div outside the table.
        bounds = TABLE_SCOPE if tag in _TBL or tag in ("table", "caption") else SCOPE
        for i in range(len(self.stack) - 1, 0, -1):
            t = self.stack[i].tag
            if t == tag:
                del self.stack[i:]
                return
            if t in bounds:
                return

    def handle_comment(self, data):
        self.stack[-1].kids.append(None)  # separates text nodes, as in XPath

    def handle_data(self, data):
        kids = self.stack[-1].kids
        if kids and isinstance(kids[-1], str):
            kids[-1] += data
        else:
            kids.append(data)


def parse(text):
    tb = TreeBuilder()
    tb.feed(text)
    tb.close()
    root = tb.root
    old = next((k for k in root.kids if isinstance(k, El) and k.tag == "html"), None)
    if old and any(isinstance(k, El) and k.tag == "frameset" for k in old.kids):
        return root  # frameset pages: lxml and browsers disagree, keep as parsed
    if old:  # also fix <html> without <body>, a <div> in head, content before <html> or after </html>
        i = root.kids.index(old)
        kids = root.kids[:i] + old.kids + root.kids[i + 1:]
    else:
        kids = root.kids
    html = El("html", old.attrs if old else {}, root)
    head, body = El("head", {}, html), El("body", {}, html)
    html.kids = [head, body]
    lead, seen_body = True, False
    for k in kids:
        if isinstance(k, El) and k.tag in ("head", "body"):  # explicit head/body: adopt their children
            dest = head if k.tag == "head" else body
            dest.attrs = dest.attrs or k.attrs
            lead = lead and k.tag == "head"
            seen_body = seen_body or k.tag == "body"
            for c in k.kids:
                dest.kids.append(c)
                if isinstance(c, El):
                    c.parent = dest
            continue
        if lead and isinstance(k, El) and k.tag in HEAD_TAGS:
            dest = head
        elif lead and not isinstance(k, El) and (k is None or not k.strip()):
            continue
        else:
            lead, dest = False, body
        dest.kids.append(k)
        if isinstance(k, El):
            k.parent = dest
    root.kids = [html]
    return root


def iter_elements(node):
    for k in node.kids:
        if isinstance(k, El):
            yield k
            yield from iter_elements(k)


def norm(s):
    return " ".join(s.split())


def xq(v):
    """Quote a value as an XPath string literal, or None if impossible."""
    if "'" not in v:
        return "'%s'" % v
    if '"' not in v:
        return '"%s"' % v
    return None


class Doc:
    def __init__(self, root, shrink=True, strict=False):
        self.root, self.shrink = root, shrink
        self.anchor_attrs = [a for a in ANCHOR_ATTRS
                             if not (strict and a == "class")]
        self.counts = Counter()
        for el in iter_elements(root):
            for a in self.anchor_attrs:
                v = el.attrs.get(a)
                if v:
                    self.counts[(el.tag, a, v)] += 1
        self._steps(root)
        self._templates(root)

    def _templates(self, node):
        """Siblings (same tag) whose anchor values differ only after a shared
        prefix, like story_e4plbx / story_jtfdpl, get the pattern 'story_*'."""
        groups = {}
        for k in node.kids:
            if isinstance(k, El):
                for a in self.anchor_attrs:
                    if k.attrs.get(a):
                        groups.setdefault((k.tag, a), []).append(k)
                        break
                self._templates(k)
        for (_, a), els in groups.items():
            vals = [e.attrs[a] for e in els]
            # ids only: sibling @name/@property/@class values name different things
            if a != "id" or len(els) < 3 or len(set(vals)) < len(els):
                continue
            pre = min(vals)
            for v in vals:
                while not v.startswith(pre):
                    pre = pre[:-1]
            pre = pre[:max(pre.rfind(c) for c in "-_:./") + 1]
            if not pre or "'" in pre or '"' in pre or generated(pre.rstrip("-_:./")):
                continue
            for e in els:
                e.tmpl = (a, pre + "*")

    def _steps(self, node):
        tags = Counter(k.tag for k in node.kids if isinstance(k, El))
        seen = Counter()
        for k in node.kids:
            if isinstance(k, El):
                seen[k.tag] += 1
                k.step = k.tag if tags[k.tag] == 1 else "%s[%d]" % (k.tag, seen[k.tag])
                self._steps(k)

    def full(self, el):
        steps = []
        while el is not None and el.step is not None:
            steps.append(el.step)
            el = el.parent
        return "/" + "/".join(reversed(steps))

    def anchor(self, el):
        for a in self.anchor_attrs:
            v = el.attrs.get(a)
            if v and len(v) <= 80 and not re.search(r"[\t\r\n]", v) and self.counts[(el.tag, a, v)] == 1 \
                    and (not generated(v) or (el.tmpl and el.tmpl[0] == a)):
                q = xq(v)
                if q:
                    if el.tmpl and el.tmpl[0] == a:  # mark the varying part for pattern()
                        q = q[0] + "\x00" + v + "\x01" + el.tmpl[1] + q[0]
                    return "//%s[@%s=%s]" % (el.tag, a, q)
        return None

    def path(self, el):
        if not self.shrink:
            return self.full(el)
        if el._short is None:
            a = self.anchor(el)
            if a:
                el._short = a
            elif el.parent is None or el.parent.step is None:
                el._short = "/" + el.step
            else:
                el._short = self.path(el.parent) + "/" + el.step
        return el._short


# (?<![\w$.]) starts matches only at an identifier start: without it, every
# position inside long minified names is retried and big scripts take seconds.
JS_STATE = re.compile(r"(?<![\w$.])(?:window\.)?(__[A-Za-z0-9_]+__|[A-Za-z_$][\w$]*State)\s*=\s*(?=[\[{])")


def script_json(el, text):
    """Return list of (label, data) parsed from a <script>, possibly empty."""
    typ = el.attrs.get("type", "").lower()
    text = text.strip()
    if not text:
        return []
    if typ in ("application/ld+json", "application/json") or el.attrs.get("id") == "__NEXT_DATA__":
        try:
            return [("", json.loads(text))]
        except ValueError:
            return []
    out = []
    dec = json.JSONDecoder()
    for m in JS_STATE.finditer(text):
        try:
            data, _ = dec.raw_decode(text, m.end())
            out.append((m.group(1), data))
        except ValueError:
            pass
    return out


def flatten(data, prefix="$"):
    if isinstance(data, dict):
        for k, v in data.items():
            key = k if re.match(r"^[A-Za-z_@$][\w@$-]*$", k) else json.dumps(k)
            yield from flatten(v, "%s.%s" % (prefix, key))
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from flatten(v, "%s[%d]" % (prefix, i))
    elif data is None or data == "":
        return
    else:
        yield prefix, data if isinstance(data, str) else json.dumps(data)


def rows(doc, base=None, attrs=True, scripts=True, head_assets=False, els=None):
    """Yield (path, value) in document order; append each row's element to els if given."""
    keep = set(KEEP_ATTRS)

    def walk(el):
        if el.tag in SKIP:
            return
        if el.tag == "link" and not head_assets and \
                not KEEP_LINK_RELS & set(el.attrs.get("rel", "").lower().split()):
            return  # stylesheets, icons, preloads
        if el.tag == "source" and el.parent.tag == "picture":
            return  # responsive variants of the <img> that follows
        p = doc.path(el)
        if attrs:
            for a, v in el.attrs.items():
                if el.tag == "script" and not head_assets:
                    break
                if v.startswith("data:"):
                    continue
                if (a in keep or a.startswith("data-") and not TRACKING.match(a)
                                            and v not in ("true", "false")) and norm(v):
                    if a in URL_ATTRS and base:
                        v = urljoin(base, v)
                    yield "%s/@%s" % (p, a), norm(v), el
        alltext = [k for k in el.kids if isinstance(k, str)]
        texts = [(i, k) for i, k in enumerate(alltext, 1) if WORDY.search(k)]
        if el.tag == "script":
            if scripts:
                for label, data in script_json(el, "".join(alltext)):
                    for jp, v in flatten(data):
                        # JSON \u001b escapes decode after fetch's cleanup; leave p alone, it may hold \x00/\x01 marks
                        yield p + CTRL.sub("", " ::" + label + jp), CTRL.sub("", norm(str(v))), el
            return
        mixed = any(isinstance(k, El) for k in el.kids)
        for i, t in texts:
            if len(alltext) > 1:
                yield "%s/text()[%d]" % (p, i), norm(t), el
            else:
                yield (p + "/text()" if mixed else p), norm(t), el
        for k in el.kids:
            if isinstance(k, El):
                yield from walk(k)

    for k in doc.root.kids:
        if isinstance(k, El):
            for p, v, el in walk(k):
                if els is not None:
                    els.append(el)
                yield p, v


WORDY = re.compile(r"\w")  # skip text that is only separators like "|" or "("
IDX = re.compile(r"\[\d+\]")
QUOTED = re.compile(r"(['\"])(.*?)\1")
MARK = re.compile("\x00(.*?)\x01(.*?)(?=['\"])")


def concrete(path):
    return MARK.sub(r"\1", path)


def pattern(path):
    path = IDX.sub("[*]", path)
    if "\x00" in path:
        path = MARK.sub(r"\2", path)
    return QUOTED.sub(lambda m: m.group(1) + re.sub(r"\d+", "*", m.group(2)) + m.group(1), path)


SITE = re.compile(r"\[\d+\]|(['\"]).*?\1")  # positions and quoted values: where paths vary


def tokens(path):
    """Split a path into literal text (even indexes) and SITE tokens (odd)."""
    parts, last = [], 0
    for m in SITE.finditer(path):
        parts += [path[last:m.start()], m.group(0)]
        last = m.end()
    return parts + [path[last:]]


STAR_ATTR = re.compile(r"\[@([\w:.-]+)=(['\"])([^'\"*]*)\*([^'\"]*)\2\]")


def valid_xpath(pat):
    """Turn a record pattern into real XPath: [*] selects all, 'pre*' becomes starts-with."""
    # drop [*] steps, but not inside quoted values like @name='qty[*]'
    pat = "".join(t if i % 2 else t.replace("[*]", "") for i, t in enumerate(tokens(pat)))
    def attr(m):
        a, pre, rest = m.group(1), m.group(3), m.group(4).split("*")
        suf = rest.pop()
        if not pre and not suf and not rest:
            return "[number(@{0})=number(@{0})]".format(a)  # all-digit ids, e.g. HN rows
        conds = ["starts-with(@%s,'%s')" % (a, pre)] if pre else []
        conds += ["contains(@%s,'%s')" % (a, mid) for mid in rest if mid]
        if suf:  # XPath 1.0 has no ends-with
            conds.append("substring(@%s,string-length(@%s)-%d)='%s'" % (a, a, len(suf) - 1, suf))
        return "[%s]" % (" and ".join(conds) or "@" + a)
    return STAR_ATTR.sub(attr, pat)


SUFFIX = re.compile(r"/(?:@[\w:.-]+|text\(\)(?:\[\d+\])?)$")


def local_field(rel, sub_els):
    """Re-anchor a record field on a class unique inside each record:
    ./div/div[2]/div/a[2] -> .//a[@class='u-author']. None if no class works."""
    m = SUFFIX.search(rel)
    suffix = m.group(0) if m else ""
    steps = [x for x in rel[:len(rel) - len(suffix)].split("/") if x not in (".", "")]
    chains = []
    for el in sub_els:
        chain = [el]
        for _ in steps:
            chain.append(chain[-1].parent)
        chains.append(chain[::-1])  # record, ..., el
    for d in range(len(steps), 0, -1):  # anchor nearest the field first
        cls = chains[0][d].attrs.get("class")
        tag = chains[0][d].tag
        if not cls or generated(cls) or not xq(cls) or re.search(r"[\t\r\n]", cls):
            continue
        ok = True
        for ch in chains:
            hits = [e for e in iter_elements(ch[0]) if e.tag == tag and e.attrs.get("class") == cls]
            if hits != [ch[d]] or [e.step for e in ch[d + 1:]] != [e.step for e in chains[0][d + 1:]]:
                ok = False
                break
        if ok:
            rest = "".join("/" + e.step for e in chains[0][d + 1:])
            return ".//%s[@class=%s]%s%s" % (tag, xq(cls), rest, suffix)
    return None


def collapse(rs, samples=3, els=None):
    """Yield (path, shown, count, record). Only the record axis becomes [*]: the
    site that varies most in a group. Sites to its right are fields (HN's author
    a[1] vs comments a[2]) and stay concrete, so each field is its own row.
    record is (record_xpath, relative_field_path, n_records) or None."""
    groups = OrderedDict()
    for i, (p, v) in enumerate(rs):
        groups.setdefault(pattern(p), []).append((p, v, i))
    for items in groups.values():
        if len(items) == 1:
            yield concrete(items[0][0]), items[0][1], 1, None
            continue
        toks = [tokens(p) for p, _, _ in items]
        nsites = len(toks[0]) // 2
        distinct = [len({concrete(t[2 * j + 1]) for t in toks}) for j in range(nsites)]
        varying = [j for j in range(nsites) if distinct[j] > 1]
        r = max(varying, key=lambda j: (distinct[j], -j), default=None)  # None: same path repeated
        subs = OrderedDict()
        for (p, v, idx), t in zip(items, toks):
            key = []
            for i, x in enumerate(t):
                j = i // 2
                if i % 2 and r is not None and j <= r and distinct[j] > 1:
                    x = pattern(x)
                elif i % 2:
                    x = concrete(x)
                key.append(x)
            subs.setdefault(tuple(key), []).append((p, v, t, idx))
        for key, sub in subs.items():
            if len(sub) == 1:
                yield concrete(sub[0][0]), sub[0][1], 1, None
                continue
            vals = list(OrderedDict.fromkeys(v for _, v, _, _ in sub))
            shown = " | ".join(vals[:samples]) + (" | …" if len(vals) > samples else "")
            rec = None
            tail = key[2 * r + 2] if r is not None else ""
            if r is not None and " ::" not in "".join(key) and \
                    not key[2 * r].endswith("text()"):
                cut = tail.find("/")
                cut = len(tail) if cut < 0 else cut
                n = len({concrete(t[2 * r + 1]) + "".join(t[:2 * r + 1]) for _, _, t, _ in sub})
                field = "." + tail[cut:] + "".join(key[2 * r + 3:])
                if els is not None:
                    field = local_field(field, [els[x[3]] for x in sub]) or field
                rec = (valid_xpath("".join(key[:2 * r + 2]) + tail[:cut]), field, n)
            yield "".join(key), shown, len(sub), rec


def fetch(src, encoding=None):
    """Return (text, base_url)."""
    base = None
    if src == "-":
        raw = sys.stdin.buffer.read()
    elif re.match(r"^https?://", src):
        req = Request(src, headers={"User-Agent": "Mozilla/5.0 (xpathify)"})
        with urlopen(req, timeout=30) as r:
            raw = r.read()
            base = r.geturl()
            encoding = encoding or r.headers.get_content_charset()
    else:
        with open(src, "rb") as f:
            raw = f.read()
    if raw[:2] == b"\x1f\x8b":  # saved by curl without --compressed
        raw = gzip.decompress(raw)
    if b"\x00" in raw[:4096] or (raw and b"<" not in raw[:65536]):
        sys.exit("xpathify: %s does not look like HTML (compressed or binary?)" % src)
    if raw[:3] == b"\xef\xbb\xbf":  # browsers trust a BOM over any label
        encoding = "utf-8-sig"
    if not encoding:
        m = re.search(rb"""charset=["']?([\w-]+)""", raw[:4096], re.I)
        encoding = m.group(1).decode() if m else "utf-8"
    if encoding.lower() in ("iso-8859-1", "latin1", "latin-1", "us-ascii", "ascii"):
        encoding = "cp1252"  # browsers decode these labels as windows-1252
    try:
        text = raw.decode(encoding, errors="replace")
    except LookupError:
        text = raw.decode("utf-8", errors="replace")
    return CTRL.sub("", text), base


CTRL = re.compile("[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]")  # no terminal escapes in output


def trunc(v, n):
    return v if n <= 0 or len(v) <= n else v[: n - 1] + "…"


def print_records(triples, a, out):
    recs = OrderedDict()
    for p, v, n, rec in triples:
        if rec:
            recs.setdefault(rec[0], []).append((rec[1], v, rec[2]))
    for xp, fields in recs.items():
        n = max(f[2] for f in fields)
        if a.json:
            out.write(json.dumps({"record": xp, "count": n, "fields": [
                {"path": f, "value": v} for f, v, _ in fields]}, ensure_ascii=False) + "\n")
            continue
        out.write("%s\t[%d×]\n" % (xp, n))
        for f, v, _ in fields:
            out.write("  %s\t%s\n" % (f, trunc(v, a.max_len)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("inputs", nargs="+", metavar="FILE|URL|-")
    ap.add_argument("--full", action="store_true", help="full positional XPaths (no shrinking)")
    ap.add_argument("--strict", action="store_true", help="don't anchor paths on @class")
    ap.add_argument("--no-collapse", action="store_true", help="one row per node, no [*] patterns")
    ap.add_argument("--no-attrs", action="store_true", help="skip @href/@src/... rows")
    ap.add_argument("--head-assets", action="store_true",
                    help="keep <link> stylesheets/icons/preloads and <script> attributes")
    ap.add_argument("--no-scripts", action="store_true", help="skip JSON embedded in <script>")
    ap.add_argument("--grep", metavar="REGEX", help="only rows whose path or value matches (case-insensitive)")
    ap.add_argument("--max-len", type=int, default=160, help="truncate values (0 = never; default 160)")
    ap.add_argument("--base", help="base URL for resolving relative links")
    ap.add_argument("--encoding", help="input encoding (default: sniffed, else utf-8)")
    ap.add_argument("--records", action="store_true",
                    help="only repeated records: a valid XPath per record type, then field paths relative to it")
    ap.add_argument("-q", "--quiet", action="store_true", help="no summary line on stderr")
    ap.add_argument("--json", action="store_true", help="JSON Lines output")
    a = ap.parse_args(argv)
    if a.records and a.no_collapse:
        ap.error("--records needs collapsing; drop --no-collapse")
    if a.records and len(a.inputs) > 1:
        ap.error("--records takes one input; two or more mean diff mode")

    grep = re.compile(a.grep, re.I) if a.grep else None

    keep_marks = not a.no_collapse and len(a.inputs) == 1

    sizes, els = [], []

    def doc_rows(src):
        try:
            text, base = fetch(src, a.encoding)
        except (OSError, EOFError, ValueError, zlib.error) as e:  # also damaged gzip, malformed URL
            sys.exit("xpathify: %s: %s" % (src, e))
        sizes.append(len(text.encode()))
        try:
            doc = Doc(parse(text), shrink=not a.full, strict=a.strict)
            return doc_rows_of(doc, base)
        except RecursionError:
            sys.exit("xpathify: %s: too deeply nested" % src)

    def doc_rows_of(doc, base):
        base = a.base or base
        tag = next((e for e in iter_elements(doc.root) if e.tag == "base" and e.attrs.get("href")), None)
        if tag and (base or "://" in tag.attrs["href"]):  # browsers resolve against <base href> first
            base = urljoin(base or "", tag.attrs["href"])
        rs = rows(doc, base, not a.no_attrs, not a.no_scripts, a.head_assets, els)
        return [(p if keep_marks else concrete(p), v) for p, v in rs]

    out = sys.stdout
    if len(a.inputs) > 1:  # diff mode
        maps = []
        for src in a.inputs:
            m = OrderedDict()
            for p, v in doc_rows(src):
                m[p] = m[p] + " ¶ " + v if p in m else v
            maps.append(m)
        keys = list(OrderedDict.fromkeys(k for m in maps for k in m))
        for k in keys:
            vals = [m.get(k) for m in maps]
            if len(set(vals)) == 1:
                continue
            if grep and not (grep.search(k) or any(v and grep.search(v) for v in vals)):
                continue
            if a.json:
                out.write(json.dumps({"path": k, "values": vals}, ensure_ascii=False) + "\n")
            else:
                out.write("\t".join([k] + [trunc(v, a.max_len) if v is not None else "∅" for v in vals]) + "\n")
        return 0

    rs = doc_rows(a.inputs[0])
    if grep:
        keep = [i for i, (p, v) in enumerate(rs) if grep.search(concrete(p)) or grep.search(v)]
        rs, els = [rs[i] for i in keep], [els[i] for i in keep]
    triples = ((p, v, 1, None) for p, v in rs) if a.no_collapse else collapse(rs, els=els if a.records else None)
    if a.records:
        return print_records(triples, a, out)
    nrows = groups = 0
    blocks = set()
    for p, v, n, _ in triples:
        nrows += 1
        groups += n > 1
        if " ::" in p:
            blocks.add(p.split(" ::")[0])
        if a.json:
            rec = {"path": p, "value": v}
            if n > 1:
                rec["count"] = n
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        else:
            out.write("%s\t%s%s\n" % (p, "[%d×] " % n if n > 1 else "", trunc(v, a.max_len)))
    out.flush()
    if not a.quiet:
        sys.stderr.write("xpathify: %s KB -> %d rows, %d repeated groups, %d JSON blocks\n"
                         % (round(sizes[0] / 1024), nrows, groups, len(blocks)))
    return 0


def cli():
    try:
        sys.exit(main())
    except BrokenPipeError:  # xpathify page.html | head
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # stop the flush at exit from failing
        sys.exit(0)


if __name__ == "__main__":
    cli()
