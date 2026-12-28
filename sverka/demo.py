"""Выдуманный сайт из пакета. Даже robots.txt и ответы 404 читаются без сети."""
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .crawl import Crawler
from .judge import unread
from .report import write
from .run import inspect

BASE = 'https://belaya-vorona.example/'
PRIMER = Path(__file__).parent / 'primer'
INTRO = 'Компания «Белая ворона» и её сайт выдуманы. Ошибки добавлены специально. Проверка прошла без сети, модели и браузера.'


class DemoCrawler(Crawler):
    async def fetch(self, url: str) -> tuple[int, str, str, str]:
        path = (PRIMER / urlsplit(url).path.lstrip('/')).resolve()
        if path.is_dir():
            path /= 'index.html'
        if not path.is_relative_to(PRIMER.resolve()) or not path.is_file():
            return 404, url, '', ''
        kind = 'text/plain' if path.suffix == '.txt' else 'text/html'
        return 200, url, kind, path.read_text('utf-8')


async def demo(folder: Path, *, limit: int = 40, compare: bool = True) -> dict:
    site = await DemoCrawler(None, limit=limit, delay=0).run(BASE)
    site.today = date(2026, 12, 24)
    site.skipped.update(dict.fromkeys(('pochta-domen', 'telegram-net'), 'демо работает без сети'))
    found, _ = inspect(site)
    return write(site, unread(site, found), folder, history=compare, intro=INTRO)
