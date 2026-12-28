"""Обход сайта. Вежливый: слушает robots.txt, держит паузу, останавливается на 429 и не выходит за свой домен."""
from __future__ import annotations

import asyncio
import re
import ssl
from collections import defaultdict
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

import aiohttp
import certifi

from .model import Broken, Site
from .page import Page, host_of

AGENT = 'Mozilla/5.0 (compatible; sverka/0.1)'
MAX_BYTES = 3_000_000
FILES = re.compile(r'\.(?:pdf|jpe?g|png|gif|webp|avif|svg|ico|zip|rar|7z|gz|docx?|xlsx?|pptx?|csv|mp4|mov|webm|mp3|wav|css|js|json|xml|txt|rss|apk|exe|dmg)$', re.I)
FIRST = re.compile(r'kontakt|contact|about|o-nas|o_nas|o-kompan|company|polit|privac|personal|soglas|oferta|oplat|dostav|price|prajs|ceny|tseny|stoimost|tarif|uslug|servic|rekviz|akci|sale|garant|faq', re.I)
LAST = re.compile(r'/(?:blog|news|novosti|articles?|stati|media|press|cases?|kejs\w*|keys\w*|portfolio|works?|projects?|proekt\w*|tag|author|product|tovar|catalog|katalog)(?:/|$)', re.I)


def tidy(url: str) -> str:
    """Адрес без якоря и меток, чтобы одна страница не обходилась дважды."""
    p = urlsplit(url)
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path or '/', '', ''))


def rank(url: str, depth: int, zone: str = '') -> tuple:
    """Сначала контакты, цены и всё, что вынесено в верхнее меню. Блог и портфолио в конце."""
    path = urlsplit(url).path
    return (2 if LAST.search(path) else 0 if FIRST.search(path) or zone == 'шапка' else 1), depth, len(path)


class Robots:
    """robots.txt по RFC 9309: действует самое длинное подходящее правило, * и $ работают.
    Стандартный urllib.robotparser читает частую строку «Disallow: /?» как запрет всего сайта."""
    def __init__(self, text: str = '', agent: str = 'sverka', closed: bool = False):
        groups, names, rules_began, self.closed = defaultdict(list), [], False, closed
        for line in text.splitlines():
            key, _, value = line.split('#')[0].partition(':')
            key, value = key.strip().lower(), value.strip()
            if key == 'user-agent':
                if rules_began:
                    names, rules_began = [], False
                names.append(value.lower())
                groups[value.lower()] += []
            elif key in ('allow', 'disallow', 'crawl-delay') and names:
                rules_began = True
                for name in names:
                    groups[name].append((key, value))
        mine = groups[agent] if agent in groups else groups['*']
        self.rules = [(len(v), k == 'allow', re.compile(re.escape(unquote(v)).replace(r'\*', '.*').removesuffix(r'\$') + ('$' if v.endswith('$') else '')))
                      for k, v in mine if k != 'crawl-delay' and v]
        self.delay = max([float(v) for k, v in mine if k == 'crawl-delay' and re.fullmatch(r'\d+(?:\.\d+)?', v)], default=0.0)

    def allows(self, url: str) -> bool:
        p = urlsplit(url)
        path = unquote((p.path or '/') + ('?' + p.query if p.query else ''))
        return not self.closed and max(((n, ok) for n, ok, rx in self.rules if rx.match(path)), default=(0, True))[1]


class RateLimited(Exception):
    """Сервер остановил обход, включая перепроверку ссылок."""


class Crawler:
    def __init__(self, session: aiohttp.ClientSession | None, *, limit: int = 40, delay: float = 0.5, seconds: float = 120):
        self.session, self.limit, self.delay, self.seconds = session, limit, delay, seconds

    async def fetch(self, url: str) -> tuple[int, str, str, str]:
        assert self.session is not None
        async with self.session.get(url, allow_redirects=True, max_redirects=6) as r:
            kind = r.headers.get('content-type', '').lower()
            body = bytearray()
            if 'html' in kind or 'text/plain' in kind or not kind:
                async for chunk in r.content.iter_chunked(65536):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
            return r.status, str(r.url), kind, decode(bytes(body), r.charset)

    async def request(self, url: str) -> tuple[int, str, str, str]:
        result = await self.fetch(url)
        if result[0] == 429:
            raise RateLimited(url)
        return result

    async def robots(self, base: str) -> Robots:
        try:
            status, _, _, text = await self.request(urljoin(base, '/robots.txt'))
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return Robots()
        return Robots(text if status == 200 else '', closed=status >= 500)

    async def run(self, base: str) -> Site:
        site = Site(base, [])
        try:
            await self.crawl(site)
        except RateLimited as e:
            site.error = f'Сайт ответил 429, обход остановлен на {e}.'
            site.limited = True
        return site

    async def crawl(self, site: Site) -> None:
        base = site.base
        pending = []
        loop = asyncio.get_running_loop()
        stop = loop.time() + self.seconds
        rules = await self.robots(base)
        pause = max(self.delay, min(rules.delay, 5))
        queue: list[tuple[tuple, int, str, tuple]] = [((0, 0, 0), 0, tidy(base), ('', '', '', ''))]
        seen, done, host = {tidy(base).rstrip('/')}, set(), host_of(base)
        while queue and len(site.pages) < self.limit and loop.time() < stop:
            queue.sort(key=lambda q: q[0])
            _, depth, url, origin = queue.pop(0)
            if not rules.allows(url):
                site.closed += 1
                continue
            try:
                status, real, kind, html = await self.request(url)
            except (aiohttp.ClientError, asyncio.TimeoutError, UnicodeError, ValueError) as e:
                if not site.pages:
                    site.error = f'сайт не открылся: {type(e).__name__}'
                    return
                continue
            if not site.pages and status == 200:
                host = host_of(real)
            if status in (404, 410) and origin[0]:
                pending.append(Broken(url, status, *origin))
            elif status == 200 and 'html' in kind and host_of(real) == host and tidy(real).rstrip('/') not in done:
                done.add(tidy(real).rstrip('/'))
                page = Page(real, html, origin[0] or None)
                site.pages.append(page)
                for a in page.links:
                    if a.scheme not in ('', 'http', 'https') or host_of(a.url) != host:
                        continue
                    parts = urlsplit(a.url)
                    link = tidy(a.url)
                    if a.raw.startswith('#') or parts.query or FILES.search(parts.path) or link.rstrip('/') in seen or '{' in a.href or len(link) > 300:
                        continue
                    seen.add(link.rstrip('/'))
                    queue.append((rank(link, depth + 1, a.zone), depth + 1, link, (page.url, a.text, a.zone, a.raw)))
            elif status >= 400 and not site.pages:
                site.error = f'сайт ответил {status}'
                return
            await asyncio.sleep(pause)
        site.limited = bool(queue)
        if not site.pages and not site.error:
            site.error = 'обход запрещён в robots.txt' if site.closed else 'на сайте нет страниц HTML'
        for broken in pending:
            if await self.still_dead(broken):
                site.broken.append(broken)

    async def still_dead(self, b: Broken) -> bool:
        """404 перепроверяется: разовый сбой сервера не ошибка сайта."""
        await asyncio.sleep(self.delay)
        try:
            return (await self.request(b.url))[0] in (404, 410)
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return False


def decode(body: bytes, charset: str | None) -> str:
    named = re.search(rb'<meta[^>]+charset=["\']?\s*([\w-]+)', body[:4000], re.I)
    for name in (charset, named and named[1].decode('ascii', 'ignore'), 'utf-8', 'cp1251'):
        try:
            if name:
                return body.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode('utf-8', 'replace')


def session(per_host: int = 2) -> aiohttp.ClientSession:
    context = ssl.create_default_context(cafile=certifi.where())
    return aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0, limit_per_host=per_host, ssl=context),
                                 timeout=aiohttp.ClientTimeout(total=15), headers={'User-Agent': AGENT, 'Accept-Language': 'ru,en;q=0.5'})
