"""Запуск: python -m sverka https://сайт.рф"""
from __future__ import annotations

import argparse
import asyncio
import html
import re
import sys
from collections import Counter
from pathlib import Path

import aiohttp

from . import __version__
from .crawl import decode, session
from .expired import facts
from .judge import reread, unread
from .page import clean, host_of
from .report import GROUPS, unhost, write
from .run import check, group


def options(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog='sverka', description='Находит на сайте то, что расходится: телефоны, цены, числа, реквизиты, отменённые факты.')
    p.add_argument('sites', nargs='*', help='адрес сайта или несколько')
    p.add_argument('--list', type=Path, help='файл со списком сайтов, по одному в строке')
    p.add_argument('--out', type=Path, default=Path('otchet'), help='куда сложить отчёт')
    p.add_argument('--pages', type=int, default=40, help='сколько страниц смотреть на одном сайте')
    p.add_argument('--delay', type=float, default=0.5, help='пауза между запросами к одному сайту, секунды')
    p.add_argument('--no-browser', action='store_true', help='не открывать находки в браузере: быстрее, но без снимков')
    p.add_argument('--model', help='адрес модели с OpenAI-совместимым API: перечитает спорные находки')
    p.add_argument('--demo', action='store_true', help='выдуманный сайт из пакета, без сети и браузера')
    p.add_argument('--facts', action='store_true', help='перепроверить саму базу фактов: источники открываются, цитаты на месте')
    p.add_argument('--version', action='version', version=__version__)
    o = p.parse_args(argv)
    if o.demo:
        if o.sites or o.list or o.model or o.facts:
            p.error('--demo нельзя совмещать с адресом, --list, --model или --facts')
        return o
    if o.list:
        o.sites += [s.strip() for s in o.list.read_text('utf-8').splitlines() if s.strip() and not s.startswith('#')]
    o.sites = list(dict.fromkeys(s if '://' in s else 'https://' + s for s in o.sites))
    if not o.sites and not o.facts:
        p.error('нужен адрес сайта, --list, --demo или --facts')
    return o


async def one(http, base: str, o: argparse.Namespace, folder: Path, cache: dict, gate: asyncio.Semaphore) -> dict:
    async with gate:
        site, found, _ = await check(http, base, limit=o.pages, delay=o.delay, seconds=max(60, o.pages * (o.delay + 2)), cache=cache)
        if not site.pages and not site.limited:
            print(f'{unhost(host_of(base))}: {site.error}')
            return {'site': host_of(base), 'error': site.error, 'found': []}
        if o.model and not site.error:
            found, removed = await reread(http, o.model, site, found)
            print(f'  модель сняла {len(removed)}')
        else:
            found = unread(site, found)
        if not o.no_browser and not site.error:
            from .browser import look, settled
            await look(found, folder / 'snimki')
            found = settled(found)
        found = group(found)
        data = write(site, found, folder)
        print(f'{unhost(site.host)}: страниц {len(site.pages)}. {data["summary"]} {folder / "index.html"}')
        return data


async def verify_facts() -> int:
    """У правил тоже есть срок годности: источник мог измениться, и тогда правило врёт."""
    async def one(http, f: dict) -> str:
        try:
            if f.get('browser'):           # справка WhatsApp собирается скриптом, без браузера она пустая
                from .browser import words
                text = await words(f['source'])
            else:
                async with http.get(f['source'], timeout=aiohttp.ClientTimeout(total=45)) as r:
                    text = html.unescape(re.sub(r'<[^>]+>', ' ', re.sub(r'(?is)<(script|style).*?</\1>', ' ', decode(await r.read(), r.charset))))
            return '' if clean(f['quote']) in clean(text) else 'цитаты на странице нет, правило перепроверить'
        except (OSError, asyncio.TimeoutError, ValueError) as e:
            return f'источник не открылся: {type(e).__name__}'

    async with session() as http:
        answers = await asyncio.gather(*(one(http, f) for f in facts()))
    for f, trouble in zip(facts(), answers):
        print(f'{f["id"]}: {trouble or "цитата на месте"}')
    failed = sum(map(bool, answers))
    return failed


def table(rows: list[dict], folder: Path) -> None:
    """Сводка по многим сайтам: с какого начать."""
    esc = html.escape
    rows = sorted(rows, key=lambda d: -sum(f['weight'] ** 2 * (1 if f['sure'] else 0.5) for f in d['found']))
    lines = []
    for d in rows:
        n = Counter(f['group'] for f in d['found'])
        cells = ''.join(f'<td>{n[g] or ""}</td>' for g in GROUPS)
        lines.append(f'<tr><th><a href="{esc(d["site"])}/index.html">{esc(unhost(d["site"]))}</a></th>{cells}</tr>' if not d.get('error')
                     else f'<tr><th>{esc(unhost(d["site"]))}</th><td colspan="{len(GROUPS)}">{esc(d["error"])}</td></tr>')
    head = ''.join(f'<th>{g}</th>' for g in GROUPS)
    (folder / 'index.html').write_text(f'''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>Сверка: {len(rows)} сайтов</title>
<style>body{{font:17px/1.5 "PT Sans","Segoe UI",Roboto,Arial,sans-serif;color:#17201d;max-width:920px;margin:0 auto;padding:40px 20px}}h1{{font-family:"PT Serif",Georgia,serif}}div{{overflow-x:auto}}table{{border-collapse:collapse;width:100%}}
th,td{{text-align:left;padding:10px 14px 10px 0;border-bottom:1px solid #cfd6d2;font-variant-numeric:tabular-nums}}thead th{{border-bottom:2px solid #17201d;font-weight:700}}tbody th{{font-weight:400}}a{{color:inherit}}</style>
<h1>С какого сайта начать</h1><div><table><thead><tr><th>Сайт</th>{head}</tr></thead><tbody>{"".join(lines)}</tbody></table></div></html>''', 'utf-8')


async def main(argv: list[str] | None = None) -> int:
    o = options(argv)
    if o.demo:
        from .demo import demo
        data = await demo(o.out, limit=o.pages)
        print(f'{data["site"]}: страниц {data["pages"]}. {data["summary"]} {o.out / "index.html"}')
        return 0
    if o.facts:
        return await verify_facts()
    many = len(o.sites) > 1
    cache: dict = {}
    gate = asyncio.Semaphore(6)
    async with session() as http:
        rows = await asyncio.gather(*(one(http, s, o, o.out / host_of(s) if many else o.out, cache, gate) for s in o.sites))
    if many:
        table(rows, o.out)
        print('Сводка:', o.out / 'index.html')
    if any(r.get('error') and r.get('limited') for r in rows):
        return 2
    return 0 if any(not r.get('error') for r in rows) else 1


def run() -> None:
    sys.exit(asyncio.run(main()))


if __name__ == '__main__':
    run()
