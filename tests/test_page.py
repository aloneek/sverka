import pytest
from sverka.page import Page, dialed, host_of, phones, prices


@pytest.mark.parametrize('text, expected', [
    ('8 (495) 111-22-33', ['74951112233']), ('(495) 111-22-33', ['74951112233']), ('+7 495 111 22 33 доб. 12', ['74951112233']),
    ('ИНН 7707083893', []), ('01.02.2024 10 12 2025', []), ('р/с 40702810900000000001', []), ('+420 775 619 435', ['420775619435']),
    ('+7 495 125-20-11 8 800 707-74-25', ['74951252011'])])
def test_phones(text, expected):
    assert phones(text)[:1] == expected[:1] and bool(phones(text)) == bool(expected)


def test_plus_eight_is_not_russia():
    assert dialed('8 (495) 111-22-33') == '74951112233'
    assert dialed('+8 (495) 111-22-33') == '84951112233'


def test_prices():
    assert prices('от 42 тыс. ₽, 990 руб. и до 1 200 000 рублей') == [('от', 42000), ('', 990), ('до', 1200000)]
    assert prices('2024 год, 15 клиентов, 100 000 посетителей') == []


def test_lines_keep_blocks_apart():
    p = Page('https://a.ru/', '<body><div>раз<b>два</b> три<br>четыре<!-- нет --> пять</div><script>x</script>хвост<svg><text>скрыто</text></svg></body>')
    assert p.lines == ['раздва три', 'четыре пять', 'хвост']


def test_card_stops_at_neighbour():
    p = Page('https://a.ru/', '<div><div><h3>Окна</h3><p>от 1 800 ₽</p><a href="/okna">Подробнее</a></div><div><p>от 9 000 ₽</p><a href="/kovry">Подробнее</a></div></div>')
    assert [a.card for a in p.links] == ['Окна от 1 800 ₽ Подробнее', 'от 9 000 ₽ Подробнее']


def test_broken_html_does_not_crash():
    for html in ('', '<', '\x00', '<html>', '<a href="http://[bad">x</a>', '<?xml version="1.0" encoding="utf-8"?><html><body>ок</body></html>'):
        assert isinstance(Page('https://a.ru/', html).lines, list)
        Page('https://a.ru/', html).links


def test_cyrillic_host():
    assert host_of('https://www.окна.рф/x') == host_of('https://xn--80atjc.xn--p1ai/y')
