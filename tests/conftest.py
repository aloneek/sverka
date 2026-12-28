import asyncio
import sys
from datetime import date
from pathlib import Path

import pytest
from aiohttp import web

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from sverka.demo import PRIMER  # noqa: E402
TODAY = date(2026, 12, 24)


def one_page(body: str, *, head: str = '', url: str = 'https://firma.ru/', extra: dict | None = None):
    """Сайт из одной или нескольких страниц прямо в тесте."""
    from sverka.model import Site
    from sverka.page import Page
    pages = [Page(url, f'<html><head>{head}</head><body>{body}</body></html>')]
    pages += [Page('https://firma.ru' + path, f'<html><body>{html}</body></html>') for path, html in (extra or {}).items()]
    return Site(url, pages, today=TODAY)


def codes(site) -> dict:
    from sverka.run import inspect
    return {f.kind.code: f for f in inspect(site)[0]}


async def serve(handler):
    app = web.Application()
    app.router.add_route('*', '/{path:.*}', handler)
    runner = web.AppRunner(app)
    await runner.setup()
    place = web.TCPSite(runner, '127.0.0.1', 0)
    await place.start()
    return runner, f'http://127.0.0.1:{place._server.sockets[0].getsockname()[1]}/'


async def files(request):
    path = PRIMER / request.match_info['path']
    path = path / 'index.html' if path.is_dir() else path
    if not path.exists():
        return web.Response(status=404, text='нет такой страницы')
    return web.Response(text=path.read_text('utf-8'), content_type='text/plain' if path.suffix == '.txt' else 'text/html')


@pytest.fixture
def quiet(monkeypatch):
    """Внешние проверки без сети: почта в порядке, имена в Telegram есть."""
    from sverka import outside

    async def fine(*_):
        return ''

    async def there(*_):
        return True
    monkeypatch.setattr(outside, 'mail_state', fine)
    monkeypatch.setattr(outside, 'telegram_exists', there)


def play(coro):
    return asyncio.run(coro)
