import json

from conftest import one_page
from openpyxl import load_workbook
from sverka.report import compare, stack, summary, write
from sverka.run import inspect

BAD = '<a href="tel:+74951112234">+7 (495) 111-22-33</a><p>ИНН 7707083894</p>'


def test_report_survives_hostile_page(tmp_path):
    evil = '<a href="mailto:x@firma.ru.">=HYPERLINK("http://zlo") &lt;script&gt;alert(1)&lt;/script&gt;</a>'
    site = one_page(evil + BAD)
    write(site, inspect(site)[0], tmp_path)
    page = (tmp_path / 'index.html').read_text('utf-8')
    assert '<script>' not in page and '&lt;script&gt;alert(1)' in page
    sheet = load_workbook(tmp_path / 'zadachi.xlsx').active
    cells = [c for row in sheet.iter_rows(min_row=2) for c in row]
    assert any(str(c.value).startswith('=HYPERLINK') for c in cells) and not any(c.data_type == 'f' for c in cells)


def test_second_run_shows_what_changed(tmp_path):
    site = one_page(BAD)
    first = write(site, inspect(site)[0], tmp_path)
    after = one_page('<a href="tel:+74951112234">+7 (495) 111-22-33</a><p>Lorem ipsum</p>')
    second = write(after, inspect(after)[0], tmp_path, before=json.loads((tmp_path / 'sverka.json').read_text('utf-8'))['found'])
    states = {f['code']: f['state'] for f in second['found']}
    assert states == {'tel-drugoy': 'осталось', 'zaglushka': 'новое'}
    page = (tmp_path / 'index.html').read_text('utf-8')
    assert 'Исправлено с прошлой проверки' in page and '7707083894' in page
    assert first['found'][0]['code'] == 'tel-drugoy'


def test_summary_speaks_russian():
    f = lambda w, sure: {'weight': w, 'sure': sure}
    assert summary([]) == 'Расхождений не нашлось.'
    assert summary([f(3, True)]) == '1 расхождение. Из-за них теряются обращения или грозит штраф.'.replace('них', 'него')
    assert summary([f(3, True), f(2, True)]) == '2 расхождения. 1 важное: из-за него теряются обращения или грозит штраф.'
    assert '5 расхождений' in summary([f(1, True)] * 5)
    assert summary([f(2, False)] * 2).endswith('По каждому нужен ответ владельца сайта.')


def test_nothing_before_means_no_marks():
    items = [{'code': 'x', 'left': {'value': '1'}, 'right': {'value': '2'}}]
    assert compare(items, None) == [] and 'state' not in items[0]


def test_many_alike_are_one_task():
    many = [{'code': 'bitaya', 'n': i} for i in range(5)]
    few = [{'code': 'fakt', 'n': i} for i in range(3)]
    assert stack(many + few) == [(many[0], many[1:]), *((f, []) for f in few)]


def test_fact_shows_its_source_and_what_to_do(tmp_path):
    site = one_page('<p>Связь: Skype firma</p>')
    write(site, inspect(site)[0], tmp_path)
    page = (tmp_path / 'index.html').read_text('utf-8')
    where, source = page.index('<dt>Где</dt>'), page.index('<dt>Источник</dt>')
    assert 'support.microsoft.com' not in page[where:source] and 'support.microsoft.com' in page[source:]
    assert 'Заменить на мессенджер' in page[page.index('<dt>Что сделать</dt>'):] and '<dt>Подробнее</dt>' not in page
