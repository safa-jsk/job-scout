"""robots.txt parsing per RFC 9309.

Python's urllib.robotparser differs from the RFC in ways that matter here:
  * it keeps only the FIRST `User-agent: *` group and ignores later ones (bdjobs.com puts
    its blanket `Disallow: /` in a second `*` group, so robotparser reads it as "allowed");
  * the first matching rule wins, instead of the longest match;
  * it matches groups on the UA's first word ("Mozilla"), not on the crawler's product token.

This parser merges every group that names our product token (or, if none does, every `*`
group), supports the `*` and `$` wildcards, and picks the longest matching rule; on a tie
`Allow` wins.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urlparse


def _norm_path(p: str) -> str:
    # Compare in one canonical percent-encoding, as robotparser does.
    return quote(unquote(p), safe="/?=&*$:@!,;+%~-._")


@dataclass
class _Rule:
    allow: bool
    pattern: str
    regex: re.Pattern = field(repr=False)

    @classmethod
    def make(cls, allow: bool, pattern: str) -> "_Rule":
        pat = _norm_path(pattern)
        anchored = pat.endswith("$")
        body = pat[:-1] if anchored else pat
        rx = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
        return cls(allow, pat, re.compile(rx + ("$" if anchored else ""), re.S))


class RobotsTxt:
    def __init__(self, text: str):
        # groups: list of (agents, rules); consecutive User-agent lines share one group.
        self.groups: list[tuple[list[str], list[_Rule]]] = []
        self._delays: dict[int, float] = {}   # group index -> Crawl-delay seconds
        agents: list[str] = []
        rules: list[_Rule] = []
        last_was_agent = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            key, val = key.strip().lower(), val.strip()
            if key == "user-agent":
                if not last_was_agent and (agents or rules):
                    self.groups.append((agents, rules))
                    agents, rules = [], []
                agents.append(val.lower())
                last_was_agent = True
            elif key in ("allow", "disallow"):
                last_was_agent = False
                if not agents:
                    continue  # rule before any User-agent line: ignored
                if key == "disallow" and val == "":
                    continue  # empty Disallow = allow everything; adds no rule
                rules.append(_Rule.make(key == "allow", val))
            elif key != "sitemap":
                # Crawl-delay, Host… belong to the current group; Sitemap belongs to none.
                last_was_agent = False
                if key == "crawl-delay" and agents:
                    try:
                        self._delays[len(self.groups)] = float(val)
                    except ValueError:
                        pass
        if agents or rules:
            self.groups.append((agents, rules))

    def rules_for(self, product_token: str) -> list[_Rule]:
        token = product_token.lower()
        named = [r for ags, rs in self.groups if token in ags for r in rs]
        if any(token in ags for ags, _ in self.groups):
            return named
        return [r for ags, rs in self.groups if "*" in ags for r in rs]

    def _groups_for(self, product_token: str) -> list[int]:
        token = product_token.lower()
        named = [i for i, (ags, _) in enumerate(self.groups) if token in ags]
        return named or [i for i, (ags, _) in enumerate(self.groups) if "*" in ags]

    def crawl_delay(self, product_token: str) -> float | None:
        """Crawl-delay (seconds) of the groups that apply to us, if any. Not in RFC 9309,
        but widely used (api.lever.co sets 1 s); the fetcher honours it, capped."""
        ds = [self._delays[i] for i in self._groups_for(product_token) if i in self._delays]
        return max(ds) if ds else None

    def can_fetch(self, product_token: str, url: str) -> bool:
        p = urlparse(url)
        path = _norm_path((p.path or "/") + (("?" + p.query) if p.query else ""))
        if path == "/robots.txt":
            return True
        best: _Rule | None = None
        for r in self.rules_for(product_token):
            if r.regex.match(path):
                if (best is None or len(r.pattern) > len(best.pattern)
                        or (len(r.pattern) == len(best.pattern) and r.allow and not best.allow)):
                    best = r
        return True if best is None else best.allow
