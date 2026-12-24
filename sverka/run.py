"""Сборка: обход, проверки, отсев повторов и цитат, которых нет на странице."""
from __future__ import annotations

from collections import Counter

import aiohttp

from . import claims, contacts, expired, leftovers
from .crawl import Crawler
from .model import Finding, Site
from .outside import outside

CHECKS = contacts.CHECKS + claims.CHECKS + leftovers.CHECKS + expired.CHECKS


def inspect(site: Site) -> tuple[list[Finding], Counter]:
    """Все проверки, которым хватает самих страниц."""
    return merge(site, [f for check in CHECKS for f in check(site)])


def merge(site: Site, raw: list[Finding]) -> tuple[list[Finding], Counter]:
    """Один и тот же телефон в шапке каждой страницы это одна находка, а не сорок."""
    kept: dict[tuple, Finding] = {}
    places: dict[tuple, set] = {}
    dropped: Counter = Counter()
    for f in raw:
        if not proven(site, f):
            dropped[f.kind.code] += 1
            continue
        places.setdefault(f.key, set()).add(f.url)
        kept.setdefault(f.key, f)
    for key, f in kept.items():
        f.pages = max(f.pages, len(places[key]))
    return sorted(kept.values(), key=lambda f: (-f.kind.weight, not f.sure)), dropped


def proven(site: Site, f: Finding) -> bool:
    """Каждая цитата обязана найтись на своей странице дословно. Не нашлась: находки нет."""
    for side in (f.left, f.right):
        if side.quote:
            page = site.page(side.url or f.url)
            if page is None or not page.has(side.quote):
                return False
    return True


async def check(session: aiohttp.ClientSession, base: str, *, limit: int, delay: float, seconds: float, cache: dict | None = None) -> tuple[Site, list[Finding], Counter]:
    site = await Crawler(session, limit=limit, delay=delay, seconds=seconds).run(base)
    if not site.pages:
        return site, [], Counter()
    found, dropped = inspect(site)
    more, lost = merge(site, found + await outside(session, site, cache))
    return site, more, dropped + lost
