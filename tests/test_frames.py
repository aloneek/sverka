import pytest

from conftest import one_page
from sverka.run import inspect

TEL = '<a href="tel:+74951112233">8 (495) 111-22-33</a>'
OTHER = '<a href="tel:+74951112234">+7 (495) 111-22-34</a>'


def frames(common, odd, n=4, path='/odd', zone='header'):
    def box(content):
        return f'<{zone}>{content}</{zone}>'

    pages = {f'/p{i}': box(common) for i in range(n - 2)}
    pages[path] = box(odd)
    site = one_page(box(common), extra=pages)
    return [f for f in inspect(site)[0] if f.kind.code in ('tel-pages', 'mail-pages')]


@pytest.mark.parametrize('zone, common, odd, code', [
    ('header', TEL, OTHER, 'tel-pages'),
    ('footer', 'Почта: Info@firma.ru', 'Почта: sales@firma.ru', 'mail-pages'),
    ('footer', '+7 (495) 111-22-33', '+7 (495) 111-22-34', 'tel-pages'),
    ('header', '<a href="mailto:a@firma.ru">Написать</a>', '<a href="mailto:b@firma.ru">Написать</a>', 'mail-pages'),
])
def test_one_outlier(zone, common, odd, code):
    found = frames(common, odd, n=10, zone=zone)
    assert len(found) == 1
    f = found[0]
    assert f.kind.code == code and not f.sure and f.url.endswith('/odd')
    assert f.right.url != f.url and f.left.quote and f.right.quote


def test_four_is_enough_only_with_a_clear_majority():
    assert len(frames(TEL, OTHER)) == 1
    assert not frames(TEL, OTHER, n=3)
    site = one_page(f'<header>{TEL}</header>', extra={
        '/1': f'<header>{TEL}</header>', '/2': f'<header>{OTHER}</header>', '/3': f'<header>{OTHER}</header>'})
    assert not inspect(site)[0]


@pytest.mark.parametrize('common, odd', [
    ('Москва ' + TEL, 'Казань ' + OTHER),
    ('Продажи: ' + TEL, 'Поддержка: ' + OTHER),
    (TEL, OTHER + ' (склад)'),
    (TEL, '+7 (812) 111-22-34'),
    (TEL, TEL + OTHER),
    (TEL, '+7 (495) 111-22-33'),
    ('info@firma.ru', 'INFO@firma.ru'),
    (TEL, '<a href="tel:+74951112233">+7 (495) 111-22-34</a>'),
])
def test_no_guessing_about_branches_or_ambiguous_values(common, odd):
    assert not frames(common, odd, n=10)


@pytest.mark.parametrize('path', ['/contacts', '/kontakty.html', '/ru/контакты/', '/branches/kazan'])
def test_ignore_contacts_and_branch_pages(path):
    assert not frames(TEL, OTHER, n=10, path=path)


def test_zones_are_independent():
    block = f'<header>{TEL}</header><footer>{OTHER}</footer>'
    site = one_page(block, extra={f'/p{i}': block for i in range(5)})
    assert not inspect(site)[0]


def test_branch_in_title_and_city_page():
    site = one_page(f'<header>{TEL}</header>', extra={
        **{f'/p{i}': f'<header>{TEL}</header>' for i in range(8)},
        '/kazan': f'<header>{OTHER}</header><h1>Услуги в Казани</h1>'})
    assert not inspect(site)[0]


def test_mobile_prefix_alone_is_not_a_city():
    assert len(frames('+7 (916) 111-22-33', '+7 (999) 555-22-33')) == 1
