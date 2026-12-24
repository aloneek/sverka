"""Настоящий браузер: что видит посетитель, что скрыто и что скрипт исправляет на лету."""
import pytest
from aiohttp import web
from conftest import TODAY, play, serve

pytest.importorskip('playwright')
from PIL import Image  # noqa: E402
from sverka.browser import look, settled  # noqa: E402
from sverka.crawl import Crawler, session  # noqa: E402
from sverka.run import inspect  # noqa: E402

PAGE = '''<html><head><style>html{scroll-behavior:smooth} a{transition:outline .5s} .tall{height:3000px}</style></head><body>
<div style="display:none"><a href="tel:+74950000002">+7 (495) 000-00-01</a></div>
<a id="fix" href="tel:+74950000004">+7 (495) 000-00-03</a>
<a id="gone" href="tel:+74950000006">+7 (495) 000-00-05</a>
<div class="tall"></div><p>Звоните: <a href="tel:+74950000008">+7 (495) 000-00-07</a></p><div class="tall"></div>
<script>document.getElementById('fix').textContent = '+7 (495) 000-00-04'; document.getElementById('gone').remove();</script>
</body></html>'''


def visit(html, folder, broken=False, stumble=False):
    served = []

    async def handler(request):
        if request.path == '/robots.txt':
            return web.Response(status=404)
        served.append(request.headers.get('User-Agent', ''))
        if stumble and sum('Chrome' in agent for agent in served) == 1 and 'Chrome' in served[-1]:
            request.transport.close()      # первый заход браузера обрывается
        return web.Response(text=html, content_type='text/html')

    async def go():
        server, base = await serve(handler)
        try:
            async with session() as http:
                site = await Crawler(http, delay=0).run(base)
            site.today = TODAY
            found = inspect(site)[0]
            if broken:
                await server.cleanup()
            await look(found, folder)
            return found
        finally:
            await server.cleanup()
    return play(go())


def test_what_the_visitor_sees(tmp_path):
    found = visit(PAGE, tmp_path / 'snimki')
    seen = {f.left.value[-2:]: f.seen for f in found}
    assert seen == {'01': 'не видно', '03': 'исправляется на лету', '05': 'нет в браузере', '07': 'видно'}
    assert sorted(f.left.value[-2:] for f in settled(found)) == ['01', '07']


def test_shot_shows_the_marked_place(tmp_path):
    found = visit(PAGE, tmp_path / 'snimki')
    shots = [f for f in found if f.shot]
    assert [f.left.value[-2:] for f in shots] == ['07'], 'снимок бывает только у того, что видно'
    image = Image.open(tmp_path / shots[0].shot).convert('RGB')
    red = sum(n for n, color in image.getcolors(maxcolors=1 << 24) if color == (194, 50, 31))
    assert image.size == (760, 260) and red > 300, 'место прокручено в кадр и обведено'


def test_closed_page_proves_nothing(tmp_path):
    found = visit(PAGE, tmp_path / 'snimki', broken=True)
    assert {f.seen for f in found} == {'страница не открылась'} and len(settled(found)) == len(found)


def test_second_attempt_after_a_dropped_connection(tmp_path):
    found = visit(PAGE, tmp_path / 'snimki', stumble=True)
    assert {f.left.value[-2:]: f.seen for f in found}['07'] == 'видно'
