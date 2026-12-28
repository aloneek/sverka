"""Сборка: обход, проверки, отсев повторов и цитат, которых нет на странице."""
from __future__ import annotations

from collections import Counter, defaultdict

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
    valid, dropped = verified(site, raw)
    return group(valid), dropped


def verified(site: Site, raw: list[Finding]) -> tuple[list[Finding], Counter]:
    valid, dropped = [], Counter()
    for f in raw:
        if proven(site, f):
            valid.append(f)
        else:
            dropped[f.kind.code] += 1
    return valid, dropped


def group(found: list[Finding]) -> list[Finding]:
    copies = defaultdict(list)
    for f in found:
        copies[f.key].append(f)
    kept = []
    for items in copies.values():
        best = next((f for f in items if f.seen == 'видно'), items[0])
        best.urls = {url for f in items for url in (f.urls or {f.url})}
        best.pages = max(best.pages, len(best.urls))
        kept.append(best)
    return sorted(kept, key=lambda f: (-f.kind.weight, not f.sure))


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
    # У одинаковых ссылок на разных страницах может быть разный результат после JavaScript.
    raw = [f for rule in CHECKS for f in rule(site)]
    if not site.error:
        raw.extend(await outside(session, site, cache))
    else:
        for code in ('pochta-domen', 'telegram-net'):
            site.skipped[code] = 'обход прерван'
    return site, *verified(site, raw)
