"""Сквозной прогон по выдуманному сайту: найдено всё, что заложено, и ничего сверх того."""
import json

import pytest
from aiohttp import web
from conftest import TODAY, files, one_page, play, serve
from sverka.crawl import Crawler, Robots, decode, rank, session
from sverka.model import Finding, Side
from sverka.contacts import TEL
from sverka.run import check, inspect, merge

PLANTED = {'tel-drugoy', 'pochta-oshibka', 'whatsapp', 'soc-koren', 'razmetka-tel', 'cena-poisk', 'cena-kartochka', 'stazh', 'chisla', 'zaglushka', 'bitaya', 'politika', 'rekvizity', 'srok', 'god-podval', 'fakt'}


async def run_primer(**kw):
    server, base = await serve(files)
    try:
        async with session() as http:
            crawler = Crawler(http, limit=kw.get('limit', 40), delay=0, seconds=20)
            site = await crawler.run(base)
            site.today = TODAY
            return site, *inspect(site)
    finally:
        await server.cleanup()


def test_everything_planted_is_found_and_nothing_else(quiet):
    site, found, dropped = play(run_primer())
    assert {f.kind.code for f in found} == PLANTED
    assert not dropped
    assert len(found) == len(PLANTED), sorted((f.kind.code, f.left.value) for f in found)


def test_repeated_footer_is_one_finding():
    site, found, _ = play(run_primer())
    phone = next(f for f in found if f.kind is TEL)
    assert phone.pages == len(site.pages) > 8
    assert (phone.left.value, phone.right.value) == ('+7 (000) 210-44-18', '+7 000 210-44-81')


def test_robots_and_limit():
    site, *_ = play(run_primer())
    assert site.closed == 1 and not any('kovry' in p.url for p in site.pages)
    assert not site.limited
    short, *_ = play(run_primer(limit=3))
    assert len(short.pages) == 3 and short.limited


def test_quote_must_be_on_the_page():
    site = one_page('<p>Телефон +7 (495) 111-22-33</p>')
    real = Finding(TEL, site.pages[0].url, Side('На экране', 'x', '+7 (495) 111-22-33'), Side('Набирается', 'y'))
    invented = Finding(TEL, site.pages[0].url, Side('На экране', 'z', '+7 (495) 999-22-33'), Side('Набирается', 'y'))
    kept, dropped = merge(site, [real, invented])
    assert kept == [real] and dropped['tel-drugoy'] == 1


@pytest.mark.parametrize('status, error', [(429, '429'), (503, '503'), (403, '403')])
def test_refusal_is_reported_not_hidden(status, error):
    async def refuse(request):
        return web.Response(status=404 if request.path == '/robots.txt' else status)

    async def go():
        server, base = await serve(refuse)
        try:
            async with session() as http:
                return await Crawler(http, delay=0).run(base)
        finally:
            await server.cleanup()
    site = play(go())
    assert not site.pages and error in site.error


def test_stops_when_asked_to_slow_down():
    asked = []

    async def busy(request):
        asked.append(request.path)
        if request.path == '/robots.txt':
            return web.Response(status=404)
        if len(asked) > 4:
            return web.Response(status=429)
        return web.Response(text=''.join(f'<a href="/{request.path.strip("/")}{i}">x</a>' for i in range(9)), content_type='text/html')

    async def go():
        server, base = await serve(busy)
        try:
            async with session() as http:
                return await Crawler(http, delay=0).run(base)
        finally:
            await server.cleanup()
    site = play(go())
    assert '429' in site.error and len(asked) == 5 and len(site.pages) == 3


def test_flaky_404_is_not_an_error():
    hits = {}

    async def flaky(request):
        hits[request.path] = hits.get(request.path, 0) + 1
        if request.path == '/':
            return web.Response(text='<a href="/raz">раз</a><a href="/net">нет</a>', content_type='text/html')
        if request.path == '/raz' and hits['/raz'] > 1:
            return web.Response(text='ожил', content_type='text/html')
        return web.Response(status=404)

    async def go():
        server, base = await serve(flaky)
        try:
            async with session() as http:
                return await Crawler(http, delay=0).run(base)
        finally:
            await server.cleanup()
    assert [b.url.rsplit('/', 1)[1] for b in play(go()).broken] == ['net']


def test_old_encoding():
    page = '<html><head><meta charset="windows-1251"></head><body>Привет</body></html>'
    assert 'Привет' in decode(page.encode('cp1251'), None)
    assert 'Привет' in decode('Привет'.encode('cp1251'), None)
    assert 'Привет' in decode('Привет'.encode(), 'нет-такой')


ROBOTS = '''
User-agent: *
Disallow: /?          # так закрывают метки, а не сайт
Disallow: /*print$
Disallow: /admin
Allow: /admin/otkryto
Disallow: /закрыто/
Crawl-delay: 2
User-agent: Yandex
Disallow: /
'''


@pytest.mark.parametrize('path, allowed', [('/', True), ('/uslugi/', True), ('/?utm=1', False), ('/page/print', False), ('/page/print/2', True), ('/admin/x', False),
                                           ('/admin/otkryto/1', True), ('/%D0%B7%D0%B0%D0%BA%D1%80%D1%8B%D1%82%D0%BE/1', False)])
def test_robots_by_the_standard(path, allowed):
    assert Robots(ROBOTS).allows('https://firma.ru' + path) is allowed


def test_robots_groups():
    assert Robots(ROBOTS).delay == 2 and not Robots(closed=True).allows('https://firma.ru/')
    own = Robots('User-agent: Yandex\nUser-agent: sverka\nDisallow: /\n\nUser-agent: *\nDisallow:\n')
    assert not own.allows('https://firma.ru/') and Robots('User-agent: *\nDisallow:').allows('https://firma.ru/x')


def test_menu_goes_before_the_blog():
    menu, plain, blog = (rank(f'https://firma.ru/{p}', 1, z) for p, z in (('kontekstnaya-reklama', 'шапка'), ('raz', 'текст'), ('blog/x', 'шапка')))
    assert menu < plain < blog


def test_anchor_stays_on_its_page_whatever_the_base():
    async def moved(request):              # после переезда с конструктора в шапке остаётся чужой <base>
        if request.path != '/':
            return web.Response(status=404)
        return web.Response(text='<html><head><base href="/tilda/uslugi/"></head><body><a href="#form">Заявка</a> <a href="ceny.html">Цены</a></body></html>', content_type='text/html')

    async def go():
        server, base = await serve(moved)
        try:
            async with session() as http:
                return await Crawler(http, delay=0).run(base)
        finally:
            await server.cleanup()
    assert [b.raw for b in play(go()).broken] == ['ceny.html'], 'якорь ведёт по своей странице, а обычная ссылка и правда битая'
