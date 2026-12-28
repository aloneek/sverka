"""Ошибки, на которых отчёт давал неверный ответ или терял работу исполнителя."""
import json
from datetime import date
from urllib.parse import urlsplit

import pytest
from openpyxl import load_workbook

from conftest import codes, one_page, play
from sverka import browser
from sverka.__main__ import main
from sverka.crawl import Crawler
from sverka.model import Broken
from sverka.report import write
from sverka.run import inspect

BAD = '<a href="tel:+74951112234">+7 (495) 111-22-33</a>'
BASE = 'https://firma.example/'


def fake_pages(monkeypatch, routes):
    calls = []

    async def fetch(self, url):
        path = urlsplit(url).path
        calls.append(path)
        reply = routes.get(path, 404)
        return (reply, url, '', '') if isinstance(reply, int) else (200, url, 'text/html', reply)

    monkeypatch.setattr(Crawler, 'fetch', fetch)
    return calls


def scan(folder, *flags, base=BASE):
    return play(main([base, '--out', str(folder), '--delay', '0', *flags]))


def report(folder):
    return json.loads((folder / 'sverka.json').read_text('utf-8'))


def test_reduced_scope_then_full_check(tmp_path, monkeypatch, quiet):
    routes = {'/': '<a href="/contacts">Контакты</a>', '/contacts': BAD}
    fake_pages(monkeypatch, routes)
    scan(tmp_path, '--no-browser')
    first = report(tmp_path)
    for _ in range(2):
        scan(tmp_path, '--no-browser', '--pages', '1')
        html = (tmp_path / 'index.html').read_text('utf-8')
        assert 'Не перепроверено' in html and 'Исправлено с прошлой проверки' not in html
        short = report(tmp_path)
        assert short['checked'] == [BASE] and not short['fixed']
        assert short['unchecked'][0]['state'] == 'не перепроверено'
    routes['/contacts'] = 'Готово'
    scan(tmp_path, '--no-browser')
    fixed = report(tmp_path)['fixed']
    assert fixed[0]['state'] == 'исправлено' and fixed[0]['id'] == first['found'][0]['id']


def test_different_site_has_no_history(tmp_path, monkeypatch, quiet):
    fake_pages(monkeypatch, {'/': BAD})
    scan(tmp_path, '--no-browser')
    scan(tmp_path, '--no-browser', base='https://other.example/')
    assert 'state' not in report(tmp_path)['found'][0]


@pytest.mark.parametrize('previous', ['', '<a href="/a">Нет</a>'])
def test_last_link_429_stops_everything(previous, tmp_path, monkeypatch, quiet, capsys):
    calls = fake_pages(monkeypatch, {'/': previous + '<a href="/busy">Позже</a>', '/busy': 429})
    code = scan(tmp_path, '--no-browser')
    assert calls[-1] == '/busy' and code != 0
    data = report(tmp_path)
    assert '429' in data['error'] and data['limited'] and not data['found']
    for text in (capsys.readouterr().out, (tmp_path / 'index.html').read_text('utf-8')):
        assert '429' in text and 'Расхождений не нашлось' not in text


def test_browser_can_clear_just_one_copy(tmp_path, monkeypatch, quiet):
    fake_pages(monkeypatch, {'/': BAD + '<a href="/two">Дальше</a>', '/two': BAD})

    async def look(items, folder):
        for f in items:
            f.seen = 'исправляется на лету' if f.url == BASE else 'видно'

    monkeypatch.setattr(browser, 'look', look)
    scan(tmp_path)
    assert [(f['url'], f['pages']) for f in report(tmp_path)['found']] == [(BASE + 'two', 1)]


def test_extension_is_separate():
    assert not codes(one_page('<a href="tel:+74951112233;ext=42">+7 (495) 111-22-33 доб. 42</a>'))
    wrong = codes(one_page('<a href="tel:+74951112234;ext=42">+7 (495) 111-22-33 доб. 42</a>'))
    assert wrong['tel-drugoy'].right.value == '+7 495 111-22-34'


def test_country_code_matters():
    assert 'tel-drugoy' in codes(one_page('<a href="tel:+14155550123">+7 415 555 01 23</a>'))


@pytest.mark.parametrize('body, expected', [('Уборка кухни от 3 200 ₽', None),
                                            ('Мойка окон от 3 200 ₽. У нас 2500 клиентов', True),
                                            ('Мойка машин от 3 200 ₽', False)])     # похоже, но решает владелец
def test_price_needs_the_same_service(body, expected):
    found = codes(one_page(body, head='<meta name="description" content="Мойка окон от 2 500 ₽">'))
    assert (found['cena-poisk'].sure if 'cena-poisk' in found else None) == expected


@pytest.mark.parametrize('meta, body, sure', [
    # Так цены написаны на настоящих сайтах: подпись у цены общая, услугу называет заголовок страницы.
    ('Техническая поддержка сайтов. Стоимость 2 500 ₽/час, оплата по факту.', 'Оплата по факту выполнения, стоимость от 2 300 ₽/час', False),
    ('Цена разработки сайта-визитки от 90.000 руб.', 'Цены на создание сайта-визитки от 130 000 ₽', True),
    ('Заказать контекстную рекламу. Стоимость от 26 000 руб.', 'Стоимость услуг от 40 000 руб', True),
    ('Разработка приложений от 400.000 руб.', '<div>Заказать</div><div>Стоимость: от 1 000 000 ₽</div>', True)])
def test_plain_price_label_is_still_compared(meta, body, sure):
    page = one_page(f'<h1>Создание и поддержка сайтов</h1><div>{body}</div>', head=f'<meta name="description" content="{meta}">')
    assert codes(page)['cena-poisk'].sure == sure


def test_price_without_ruble_sign_confirms():
    page = one_page('<table><tr><td>Мойка окон</td><td>2 500</td></tr></table><p>Мойка окон от 3 200 ₽</p>',
                    head='<meta name="description" content="Мойка окон от 2 500 ₽">')
    assert 'cena-poisk' not in codes(page)


def test_days_elapsed_are_not_part_of_identity(tmp_path):
    site = one_page('Скидка до 1 марта 2026')
    site.today = date(2026, 12, 27)
    first = write(site, inspect(site)[0], tmp_path)
    site.today = date(2026, 12, 28)
    second = write(site, inspect(site)[0], tmp_path, before=first['found'])
    assert second['found'][0]['state'] == 'осталось'
    assert first['found'][0]['id'] == second['found'][0]['id'] and not second['fixed']


def test_dead_offer_is_not_a_privacy_policy():
    site = one_page('<a href="/oferta">Публичная оферта</a>')
    site.broken = [Broken(site.base + 'oferta', 404, site.base, 'Публичная оферта', 'текст', '/oferta')]
    assert set(codes(site)) == {'bitaya'}


def test_status_follows_task_after_sort_and_missed_run(tmp_path, monkeypatch, quiet):
    routes = {'/': '<a href="/contacts">Контакты</a>', '/contacts': BAD}
    fake_pages(monkeypatch, routes)
    scan(tmp_path, '--no-browser')
    path = tmp_path / 'zadachi.xlsx'
    book = load_workbook(path)
    book.active['J2'] = 'в работе'
    book.save(path)
    routes['/'] += '<a href="tel:+749511122">Ошибка</a>'
    for limit in ('40', '1', '40'):
        scan(tmp_path, '--no-browser', '--pages', limit)
        statuses = {row[3]: row[9] for row in list(load_workbook(path).active.values)[1:]}
        assert statuses == {'Ошибка': 'новое', '+7 (495) 111-22-33': 'в работе'}


@pytest.mark.parametrize('reply', ['{"ошибка":false}', '{"ошибка":false,"о_чём_первое":" ","о_чём_второе":"срок"}'])
def test_incomplete_answer_cannot_remove_a_finding(reply):
    from unittest.mock import AsyncMock, MagicMock
    from sverka.judge import reread

    site = one_page('У нас 50 специалистов', extra={'/about': 'У нас 90 специалистов'})
    found = inspect(site)[0]
    assert len(found) == 1
    http = MagicMock()
    response = http.post.return_value.__aenter__.return_value
    response.json = AsyncMock(return_value={'choices': [{'message': {'content': reply}}]})
    assert play(reread(http, 'https://model.example', site, found)) == (found, [])


def test_rate_limit_on_robots_and_on_recheck(tmp_path, monkeypatch, quiet):
    calls = fake_pages(monkeypatch, {'/robots.txt': 429, '/': 'Главная'})
    assert scan(tmp_path, '--no-browser') != 0
    assert calls == ['/robots.txt'] and '429' in report(tmp_path)['error']

    calls.clear()

    async def fetch(self, url):
        path = urlsplit(url).path
        calls.append(path)
        if path == '/':
            return 200, url, 'text/html', '<a href="/a">А</a><a href="/b">Б</a>'
        return (429 if calls.count(path) == 2 else 404), url, '', ''

    monkeypatch.setattr(Crawler, 'fetch', fetch)
    assert scan(tmp_path, '--no-browser') != 0
    assert calls[-1] == '/a' and not report(tmp_path)['found']


def test_skipped_rule_and_missing_second_page_are_not_fixes(tmp_path):
    site = one_page('У нас 50 специалистов', extra={'/about': 'У нас 90 специалистов'})
    first = write(site, inspect(site)[0], tmp_path)
    for partial in (one_page('У нас 50 специалистов'), site):
        if partial is site:
            partial.skipped['chisla'] = 'нет модели'
        data = write(partial, [], tmp_path, before=first['found'])
        assert not data['fixed'] and data['unchecked'][0]['code'] == 'chisla'


def test_check_all_old_occurrences_before_marking_fixed(tmp_path):
    site = one_page(BAD, extra={'/more': BAD})
    first = write(site, inspect(site)[0], tmp_path)
    partial = one_page('Починили')
    data = write(partial, [], tmp_path, before=first['found'])
    assert not data['fixed'] and data['unchecked'][0]['pages'] == 2


def test_status_from_legacy_excel_without_id(tmp_path):
    site = one_page(BAD)
    first = write(site, inspect(site)[0], tmp_path)
    path = tmp_path / 'zadachi.xlsx'
    book = load_workbook(path)
    book.active.delete_cols(11, 2)
    book.active['J2'] = 'так и надо'
    book.save(path)
    for field in ('id', 'evidence', 'urls'):
        first['found'][0].pop(field, None)
    write(site, inspect(site)[0], tmp_path, before=first['found'])
    assert load_workbook(path).active['J2'].value == 'так и надо'


def test_unvisited_link_target_is_not_repaired(tmp_path, monkeypatch, quiet):
    fake_pages(monkeypatch, {'/': '<a href="/gone">Нет</a>'})
    scan(tmp_path, '--no-browser')
    scan(tmp_path, '--no-browser', '--pages', '1')
    assert report(tmp_path)['unchecked'][0]['code'] == 'bitaya'


def test_two_explicit_extensions_are_compared():
    site = one_page('<a href="tel:+74951112233;ext=42">+7 (495) 111-22-33 доб. 43</a>')
    f = codes(site)['tel-drugoy']
    assert f.right.value.endswith('доб. 42')
    assert not codes(one_page('<a href="tel:+74951112233;ext=42">+7 (495) 111-22-33</a>'))


def test_price_for_another_service_does_not_hide_the_difference():
    site = one_page('<p>Мойка окон от 3 200 ₽</p><p>Уборка кухни от 2 500 ₽</p>',
                    head='<meta name="description" content="Мойка окон от 2 500 ₽">')
    assert codes(site)['cena-poisk'].right.value == '3 200 ₽'


def test_price_per_hour_is_not_confirmed_against_price_per_day():
    site = one_page('<p>Аренда от 3 200 ₽ в день</p>',
                    head='<meta name="description" content="Аренда от 2 500 ₽ в час">')
    f = codes(site).get('cena-poisk')
    assert not f or not f.sure


def test_direct_write_reuses_status(tmp_path):
    site = one_page(BAD)
    write(site, inspect(site)[0], tmp_path)
    path = tmp_path / 'zadachi.xlsx'
    book = load_workbook(path)
    book.active['J2'] = 'так и надо'
    book.save(path)
    write(site, inspect(site)[0], tmp_path)
    assert load_workbook(path).active['J2'].value == 'так и надо'


def test_compare_also_handles_findings_before_serialization():
    from sverka.report import compare

    site = one_page('Скидка до 1 марта 2026')
    before = [f.as_dict() for f in inspect(site)[0]]
    site.today = date(2026, 12, 28)
    now = [f.as_dict() for f in inspect(site)[0]]
    assert compare(now, before) == [] and now[0]['state'] == 'осталось'


def test_report_text_uses_no_long_dash(tmp_path):
    from zipfile import ZipFile

    dash = chr(0x2014)
    site = one_page(f'<p>Скидка {dash} до 1 марта 2026</p>')
    write(site, inspect(site)[0], tmp_path)
    for name in ('index.html', 'sverka.json'):
        assert dash not in (tmp_path / name).read_text('utf-8')
    with ZipFile(tmp_path / 'zadachi.xlsx') as book:
        xml = book.read('xl/worksheets/sheet1.xml')
        assert dash.encode() not in xml and b'&#8212;' not in xml


def test_ad_budget_in_the_middle_of_a_line_is_skipped():
    from sverka.claims import priced_phrases
    line = 'Настройка от 5 000 ₽ при рекламном бюджете от 30 000 ₽'
    assert [p.value for p in priced_phrases(line)] == [5000]
    assert not list(priced_phrases('Кейсы: магазин +600 000 ₽ в месяц'))
