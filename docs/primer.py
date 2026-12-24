"""Собирает пример отчёта: поднимает выдуманный сайт на этом компьютере, сверяет его и сохраняет отчёт в docs/primer.

Запуск из корня: python docs/primer.py
"""
import asyncio
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from conftest import files, serve  # noqa: E402
from sverka.browser import look, settled  # noqa: E402
from sverka.crawl import Crawler, session  # noqa: E402
from sverka.report import write  # noqa: E402
from sverka.run import inspect  # noqa: E402

PUBLIC = 'https://belaya-vorona.example/'


async def main() -> None:
    server, base = await serve(files)
    out = ROOT / 'docs' / 'primer'
    try:
        async with session() as http:
            site = await Crawler(http, delay=0).run(base)
        site.today = date(2026, 12, 24)
        found, _ = inspect(site)          # «числа о компании» оставлены: в этом примере они заложены и верны
        await look(found, out / 'snimki')
    finally:
        await server.cleanup()
    found = settled(found)
    swap = lambda s: s.replace(base, PUBLIC).replace(base.rstrip('/'), PUBLIC.rstrip('/')).replace('127.0.0.1', 'belaya-vorona.example')
    for f in found:
        f.url = swap(f.url)
        for side in (f.left, f.right):
            side.url, side.value = swap(side.url), swap(side.value)
    for page in site.pages:
        page.url = swap(page.url)
    data = write(site, found, out, intro='Это пример. Компании «Белая ворона» нет: сайт выдуман, а ошибки в него заложены нарочно, чтобы показать, как выглядит отчёт.')
    for shot in (out / 'snimki').glob('*.png'):
        shot.unlink()
    (out / 'snimki').rmdir()
    print(len(data['found']), 'находок,', re.sub(r'\s+', ' ', str(out)))


asyncio.run(main())
