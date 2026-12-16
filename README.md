# xpathify

An agent skill that flattens an HTML page into `XPath<TAB>value` lines, so the agent can find selectors and data before it writes a scraper. It is a loose Python port of `xpathify` from Perl's [HTML::Untemplate](https://metacpan.org/dist/HTML-Untemplate). It needs only Python 3 and its standard library.

```
$ python3 skills/xpathify/scripts/xpathify.py https://example.com/list
//tr[@id='*']/td[*]/span/a  [30×] First title | Second | Third | …
```

## Install

Claude Code, as a plugin:

```
/plugin marketplace add creaktive/xpathify
/plugin install xpathify@xpathify
```

Or copy the skill directory by hand (works for any agent that reads `SKILL.md` skills):

```
git clone https://github.com/creaktive/xpathify
cp -r xpathify/skills/xpathify ~/.claude/skills/
```

## Standalone use

The script works without any agent too:

```
python3 skills/xpathify/scripts/xpathify.py page.html
python3 skills/xpathify/scripts/xpathify.py page1.html page2.html   # diff mode
python3 skills/xpathify/scripts/xpathify.py --help
```

See [SKILL.md](skills/xpathify/SKILL.md) for the output format and workflow.

## Tests

```
python3 -m unittest discover tests
```

## License

MIT
