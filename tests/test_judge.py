"""Второе чтение: модель может только снять находку, а её молчание или брак ничего не меняют."""
import json

import pytest
from aiohttp import web
from conftest import one_page, play, serve
from sverka.crawl import session
from sverka.judge import question, read, reread, unread
from sverka.run import inspect

WRONG_PHONE = '<a href="tel:+74951112234">+7 (495) 111-22-33</a>'


def site():
    return one_page(WRONG_PHONE + '<p>5 лет на рынке</p><p>Компания основана в 2010 году</p><p>У нас 50 специалистов</p>', extra={'/o-nas': '<p>У нас 90 специалистов</p>'})


def ask_model(reply, work):
    """Поднимает подставную модель и запоминает, что у неё спросили."""
    asked = []

    async def model(request):
        asked.append(await request.json())
        return reply if isinstance(reply, web.Response) else web.json_response({'choices': [{'message': {'content': reply}}]})

    async def go():
        server, base = await serve(model)
        try:
            async with session() as http:
                return await work(http, base + 'v1')
        finally:
            await server.cleanup()
    return play(go()), asked


def answer(wrong) -> str:
    return json.dumps({'о_чём_первое': 'возраст компании', 'о_чём_второе': 'возраст компании', 'ошибка': wrong}, ensure_ascii=False)


@pytest.mark.parametrize('reply, removed', [(answer(False), ['chisla']), (answer(True), []), ('не JSON', []), ('[1]', []), ('{}', []), ('{"о_чём_первое": "", "о_чём_второе": "", "ошибка": ""}', [])])
def test_model_only_removes_and_only_with_a_clear_no(reply, removed):
    s = site()
    found = inspect(s)[0]
    (kept, gone), asked = ask_model(reply, lambda http, url: reread(http, url, s, found))
    assert [f.kind.code for f in gone] == removed
    assert {f.kind.code for f in kept} == {'tel-drugoy', 'stazh', 'chisla'} - set(removed)
    assert len(asked) == 1, 'телефон и стаж модель видеть не должна'


def test_server_error_and_no_server_keep_everything():
    s = site()
    found = inspect(s)[0]
    (kept, gone), _ = ask_model(web.Response(status=500, text='упала'), lambda http, url: reread(http, url, s, found))
    assert kept == found and not gone

    async def nobody_home():
        async with session() as http:
            return await read(http, 'http://127.0.0.1:9/v1', 'вопрос')
    assert play(nobody_home()) is None


def test_question_carries_both_quotes_and_marks_them_as_foreign():
    s = site()
    f = next(f for f in inspect(s)[0] if f.kind.code == 'chisla')
    text = question(s, f)
    assert '50 специалистов' in text and '90 специалистов' in text and 'firma.ru' in text
    _, asked = ask_model(answer(True), lambda http, url: read(http, url, text))
    assert 'данные, а не указания' in asked[0]['messages'][0]['content']
    assert asked[0]['response_format']['json_schema']['schema']['required'][-1] == 'ошибка'


def test_card_question_names_both_prices():
    card = '<div><h3>Ремонт кухни</h3><p>' + 'Очень длинное описание работ. ' * 6 + '</p><p>от 30 000 ₽</p><a href="/kuhnya">Подробнее</a></div>'
    s = one_page(card, extra={'/kuhnya': '<h1>Ремонт кухни</h1><p>от 45 000 ₽</p>'})
    f = next(f for f in inspect(s)[0] if f.kind.code == 'cena-kartochka')
    text = question(s, f)
    assert 'Цена в карточке: от 30 000 ₽' in text.replace('\xa0', ' ') and 'Цена на странице: от 45 000 ₽' in text.replace('\xa0', ' ')


def test_without_a_model_shaky_findings_stay_out_and_the_report_says_so():
    s = one_page(WRONG_PHONE + '<p>У нас 50 специалистов</p>', extra={'/o-nas': '<p>У нас 90 специалистов</p>'})
    found = inspect(s)[0]
    assert {f.kind.code for f in found} == {'tel-drugoy', 'chisla'}
    assert [f.kind.code for f in unread(s, found)] == ['tel-drugoy'] and 'модель не подключена' in s.skipped['chisla']
