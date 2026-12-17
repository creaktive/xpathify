import json
import gzip
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.dont_write_bytecode = True  # a stale .pyc with the same mtime and size would shadow edits
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "xpathify", os.path.join(HERE, "..", "xpathify.py"))
xp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(xp)


def run(html, *args, gz=False):
    with tempfile.NamedTemporaryFile("wb", suffix=".html", delete=False) as f:
        raw = html if isinstance(html, bytes) else html.encode()
        f.write(gzip.compress(raw) if gz else raw)
    out = io.StringIO()
    try:
        with redirect_stdout(out):
            xp.main([f.name, *args])
    finally:
        os.unlink(f.name)
    return out.getvalue()


class T(unittest.TestCase):
    def test_gzip_input(self):
        self.assertIn("/html/body/p\thello", run("<html><body><p>hello</p></body></html>", gz=True))

    def test_binary_input_rejected(self):
        with self.assertRaises(SystemExit):
            run(b"\x00\x01binary")

    def test_non_numeric_record_ids_collapse(self):
        items = "".join('<li id="story_%s"><a href="/s/%s">T %s</a></li>' % (i, i, i)
                        for i in ("e4plbx", "jtfdpl", "r92lhn"))
        out = run("<ol>%s</ol>" % items)
        self.assertIn("//li[@id='story_*']/a\t[3×] T e4plbx | T jtfdpl | T r92lhn", out)
        # concrete paths stay concrete
        self.assertIn("//li[@id='story_jtfdpl']/a\tT jtfdpl", run("<ol>%s</ol>" % items, "--no-collapse"))

    def test_distinct_meta_names_not_merged(self):
        out = run('<head><meta name="description" content="d"><meta name="author" content="a">'
                  '<meta name="robots" content="r"></head>')
        self.assertIn("//meta[@name='author']/@content\ta", out)

    def test_generated_names_not_anchors(self):
        out = run('<div><p id="mwBQM">x</p><ul class="sc-a1b2c3 bMdVsj"><li>y</li></ul>'
                  '<b class="Button_root__a3f9k">z</b><i class="headline">w</i></div>')
        self.assertNotIn("mwBQM", out)
        self.assertNotIn("bMdVsj", out)
        self.assertNotIn("a3f9k", out)
        self.assertIn("//i[@class='headline']\tw", out)

    def test_asset_noise_dropped(self):
        html = ('<head><link rel="stylesheet" href="a.css"><link rel="canonical" href="/c">'
                '<script src="app.js"></script></head><body><img src="data:image/png;base64,xx" alt="pic"></body>')
        out = run(html)
        self.assertNotIn("a.css", out)
        self.assertNotIn("app.js", out)
        self.assertNotIn("data:", out)
        self.assertIn("/c", out)
        self.assertIn("pic", out)
        self.assertIn("a.css", run(html, "--head-assets"))

    def test_picture_sources_dropped(self):
        out = run('<picture><source srcset="a-2x.webp 2x" type="image/webp"><img src="a.jpg" alt="A"></picture>'
                  '<video><source src="v.mp4"></video>')
        self.assertNotIn("a-2x", out)
        self.assertIn("a.jpg", out)
        self.assertIn("v.mp4", out)

    def test_tracking_and_flag_attrs_dropped(self):
        out = run('<a href="/x" data-metrics-ga4=\'{"a":1}\' data-gps-track="t()" data-tracking-category="c"'
                  ' data-view-component="true" data-ad-slot="s" data-mw="{}" data-header="h" data-post-id="42">x</a>')
        for gone in ("ga4", "gps", "tracking", "view-component", "ad-slot", "data-mw"):
            self.assertNotIn(gone, out)
        self.assertIn("@data-header\th", out)
        self.assertIn("@data-post-id\t42", out)

    HN = "<table>" + "".join(
        '<tr><td><a href="/u/%s">%s</a> | <a href="/i/%d">%d comments</a></td></tr>' % (u, u, i, i)
        for i, u in enumerate(["ann", "bob", "cy"], 1)) + "</table>"

    def test_fields_not_merged_under_record_star(self):
        out = run(self.HN)
        self.assertIn("/table/tr[*]/td/a[1]\t[3×] ann | bob | cy", out)
        self.assertIn("td/a[2]\t[3×] 1 comments | 2 comments | 3 comments", out)

    def test_records_mode(self):
        out = run(self.HN, "--records")
        self.assertIn("/table/tr\t[3×]\n", out)
        self.assertIn("  ./td/a[1]\tann | bob | cy\n", out)
        self.assertIn("  ./td/a[2]/@href\t/i/1 | /i/2 | /i/3\n", out)
        items = "".join('<li id="story_%s"><a>%s</a></li>' % (i, i) for i in ("ab1", "cd2", "ef3"))
        self.assertIn("//li[starts-with(@id,'story_')]\t[3×]", run("<ol>%s</ol>" % items, "--records"))

    def test_records_fields_anchor_on_record_local_class(self):
        story = ('<tr id="%d"><td><span class="rank">%d.</span></td><td><div><div>'
                 '<a class="who" href="/u/%s">%s</a></div></div></td></tr>')
        html = "<table><tr id='box'><td>x</td></tr>" + "".join(
            story % (i, i, u, u) for i, u in [(11, "ann"), (12, "bob"), (13, "cy")]) + "</table>"
        out = run(html, "--records")
        self.assertIn("//tr[number(@id)=number(@id)]\t[3×]", out)
        self.assertIn("  .//a[@class='who']\tann | bob | cy\n", out)
        self.assertIn("  .//span[@class='rank']\t11. | 12. | 13.\n", out)

    def test_fragment_wrapped_like_browsers(self):
        out = run("<title>T</title><b>Warning</b>: oops<br><b>Fatal</b>")
        self.assertIn("/html/head/title\tT", out)
        self.assertIn("/html/body/b[*]\t[2×] Warning | Fatal", out)

    def test_end_tag_does_not_escape_table_cell(self):
        out = run('<div class="shade"><table><tr><td></div>inside</td></tr></table>after</div>')
        self.assertIn("//div[@class='shade']/text()\tafter", out)

    def test_center_closes_p(self):
        out = run('<div id="d"><p>a<center><img src="x.png"></center></div>')
        self.assertIn("//div[@id='d']/center/img/@src\tx.png", out)

    def test_big_minified_script_is_fast(self):
        import time
        js = "var " + ";".join("a%sState%d=1" % ("x" * 300, i) for i in range(400)) + ";window.__S__={\"k\":\"v\"};"
        t = time.time()
        out = run("<script>%s</script>" % js)
        self.assertLess(time.time() - t, 2)
        self.assertIn("::__S__$.k\tv", out)

    def test_unclosed_a_siblings(self):
        out = run('<a href="/1">one<a href="/2">two</a>')
        self.assertIn("/html/body/a[*]/@href\t[2×] /1 | /2", out)
        self.assertNotIn("a/a", out)

    def test_self_closing_div_stays_open(self):
        self.assertIn("div[@class='clear']/p\tafter", run('<div class="clear"/><p>after</p>'))

    def test_newline_class_not_anchor(self):
        for line in run('<div class="card\n big"><p>x</p></div>').splitlines():
            self.assertIn("\t", line)

    def test_records_with_grep(self):
        self.assertIn("./td/a[2]", run(self.HN, "--records", "--grep", "comments"))

    def test_records_no_collapse_rejected(self):
        with self.assertRaises(SystemExit):
            run("<p>x</p>", "--records", "--no-collapse")

    def test_missing_file_message(self):
        with self.assertRaises(SystemExit) as c:
            xp.main(["/nonexistent/x.html"])
        self.assertIn("xpathify:", str(c.exception.code))

    def test_diff_mode(self):
        paths = []
        for v in ("old", "new"):
            with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
                f.write("<ul><li>same</li><li>%s</li></ul>" % v)
            paths.append(f.name)
        out = io.StringIO()
        with redirect_stdout(out):
            xp.main(paths)
        for p in paths:
            os.unlink(p)
        lines = [l for l in out.getvalue().splitlines() if l.strip()]
        self.assertTrue(lines and all("li[2]" in l for l in lines), lines)

    def test_base_href(self):
        out = run('<html><head><base href="http://h/stas/"></head><body><a href="node/14">x</a></body></html>',
                  "--base", "http://h/stas/node/220")
        self.assertIn("http://h/stas/node/14", out)

    def test_fragment_with_head_body(self):
        out = run("<head><title>T</title></head><body><p>x</p></body>")
        self.assertIn("/html/head/title\tT", out)
        self.assertIn("/html/body/p\tx", out)

    def test_truncated_gzip_message(self):
        packed = gzip.compress(b"<p>hello</p>" * 100)
        damaged = packed[:20] + bytes(b ^ 0xff for b in packed[20:40]) + packed[40:]  # zlib.error
        for raw in (packed[:30], damaged):
            with self.assertRaises(SystemExit) as c:
                run(raw)
            self.assertIn("xpathify:", str(c.exception.code))

    def test_head_body_repair(self):
        for html, path in (("<html><head><title>T</title><body><p>x</p>", "/html/body/p"),
                           ("<html><head><title>T</title></head><p>x</p>", "/html/body/p"),
                           ("<html><head><title>T</title><div><p>x</p></div>", "/html/body/div/p"),
                           ("<html><body><div><html><body><p>x</p></div></body></html>", "/html/body/div/p"),
                           ("<html><body><div><div>a</body></html><p>x</p>", "/html/body/div/div/p"),
                           ("<html><body></body></html><p>x</p>", "/html/body/p"),
                           ("<b>W</b><html><head><title>T</title></head><body><p>x</p></body></html>", "/html/body/p"),
                           ("<b>x</b><html><body><p>y</p></body></html>", "/html/body/b")):
            self.assertIn(path + "\tx", run(html), html)

    def test_react_ids_not_anchors(self):
        self.assertTrue(xp.generated("_R_1nd_"))
        self.assertTrue(xp.generated(":r5:"))

    def test_charset_meta(self):
        self.assertIn("Cole\u00e7\u00e3o", run(b"<meta charset=iso-8859-1><p>Cole\xe7\xe3o</p>"))

    def test_bom_wins(self):
        out = run(b"\xef\xbb\xbf<meta charset=iso-8859-1><title>T</title><p>Caf\xc3\xa9</p>")
        self.assertIn("/html/head/title\tT", out)
        self.assertIn("Caf\u00e9", out)

    def test_valid_xpath_quotes_and_suffix(self):
        self.assertEqual(xp.valid_xpath("//form/input[@name='qty[*]']"),
                         "//form/input[starts-with(@name,'qty[') and substring(@name,string-length(@name)-0)=']']")
        self.assertEqual(xp.valid_xpath("/html/body/div[*]"), "/html/body/div")
        self.assertEqual(xp.valid_xpath("//div[@id='item-*-title']"),
                         "//div[starts-with(@id,'item-') and substring(@id,string-length(@id)-5)='-title']")

    def test_deep_nesting_message(self):
        with self.assertRaises(SystemExit) as c:
            run("<div>" * 5000)
        self.assertIn("too deeply nested", str(c.exception.code))

    def test_embedded_json(self):
        li = '<li><div>t%d</div><div><script type="application/ld+json">{"n": %d}</script></div></li>'
        html = "<ul>" + "".join(li % (i, i) for i in range(3)) + "</ul>"
        self.assertIn("::$.n", run(html))
        recs = [json.loads(l) for l in run(html, "--records", "--json").splitlines()]
        self.assertEqual([f["path"] for r in recs for f in r["fields"]], ["./div[1]"])

    def test_latin1_label_is_cp1252(self):
        out = run(b"<meta charset=iso-8859-1><p>\x93Queen\x94 \x96 \x1b]0;PWN\x07x</p>"
                  b'<script type="application/ld+json">{"n": "\\u001b]0;PWN\\u0007x"}</script>')
        self.assertIn("\u201cQueen\u201d \u2013", out)
        self.assertIn("::$.n\t]0;PWNx", out)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x07", out)

    def test_records_newline_class(self):
        li = '<li><span class="who\n big">%s</span><b>x</b></li>'
        out = run("<ul>" + "".join(li % n for n in ("ann", "bob", "cy")) + "</ul>", "--records")
        for line in out.splitlines():
            self.assertIn("\t", line)

    def test_quote_in_id_prefix(self):
        items = "".join('<li id="it\'s_%s"><a href="/%s">x</a></li>' % (i, i) for i in ("ab", "cd", "ef"))
        out = run("<ul>" + items + "</ul>", "--no-collapse")
        self.assertNotIn("*", out)
        self.assertNotIn("'s_ab's", out)

    def test_records_rejects_two_inputs(self):
        with self.assertRaises(SystemExit):
            xp.main(["a.html", "b.html", "--records"])

    def test_json_in_templated_record(self):
        li = '<li id="story_%s"><script type="application/ld+json">{"n": 1}</script></li>'
        out = run("<ul>" + "".join(li % i for i in ("ab", "cd", "ef")) + "</ul>")
        self.assertNotIn("\x00", out)
        self.assertIn("//li[@id='story_*']/script ::$.n", out)

    def test_late_nul_stripped(self):
        out = run(b"<p>" + b"x" * 5000 + b"</p><p id=\"a\x00b\">val\x00ue</p>")
        self.assertNotIn("\x00", out)
        self.assertIn("value", out)

    def test_li_closes_p(self):
        self.assertIn("/html/body/li\ty", run("<p>x<li>y"))

    def test_first_repeated_attr_wins(self):
        self.assertIn("/html/body/a/@href\t/1", run('<a href="/1" href="/2">x</a>'))

    def test_self_closing_svg(self):
        self.assertIn("/html/body/p\tafter", run('<svg class="icon"/><p>after</p>'))

    def test_absolute_base_href_without_base_flag(self):
        out = run('<html><head><base href="http://h/stas/"></head><body><a href="blog">x</a></body></html>')
        self.assertIn("http://h/stas/blog", out)


if __name__ == "__main__":
    unittest.main()
