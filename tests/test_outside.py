import asyncio

import pytest
from conftest import one_page, play
from sverka import outside as o
from sverka.report import write


class Reply:
    def __init__(self, data='', status=200):
        self.data, self.status = data, status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def json(self, **_):
        return self.data

    async def text(self):
        return self.data


class Net:
    """Подставная сеть: отвечает по таблице и запоминает, сколько раз спросили."""
    def __init__(self, **answers):
        self.answers, self.asked = answers, []

    def get(self, url, params=None, **_):
        self.asked.append((url, params))
        answer = self.answers.get(params['type'] if params else 'tg')
        if isinstance(answer, Exception):
            raise answer
        return Reply(answer)


@pytest.mark.parametrize('mx, a, expected', [
    ({'Status': 3}, None, 'такого домена нет'),
    ({'Status': 0, 'Answer': [{'type': 15, 'data': '10 mx.yandex.net.'}]}, None, ''),
    ({'Status': 0, 'Answer': [{'type': 15, 'data': '0 .'}]}, None, 'домен отказался от почты'),
    ({'Status': 0}, {'Status': 0}, 'у домена нет ни почтового, ни обычного сервера'),
    ({'Status': 0}, {'Status': 0, 'Answer': [{'type': 1, 'data': '1.2.3.4'}]}, ''),
    ({'Status': 2}, None, None), (asyncio.TimeoutError(), None, None), ({'Status': 0}, asyncio.TimeoutError(), None)])
def test_mail_domain(mx, a, expected):
    assert play(o.mail_state(Net(MX=mx, A=a), 'firma.ru')) == expected


def test_telegram():
    assert play(o.telegram_exists(Net(tg='<div class="tgme_page_title">Фирма</div>'), 'firma')) is True
    assert play(o.telegram_exists(Net(tg='<meta property="og:title" content="Telegram: Contact @firma">'), 'firma')) is False
    assert play(o.telegram_exists(Net(tg='сбой'), 'firma')) is None


def test_one_question_per_domain_and_silence_is_not_guilt():
    site = one_page('<p>a@firma.ru, b@firma.ru</p><a href="https://t.me/firma">чат</a><a href="https://t.me/share/url?url=x">поделиться</a>')
    net = Net(MX={'Status': 3}, tg='сбой')
    found = play(o.outside(net, site))
    assert [f.left.value for f in found] == ['a@firma.ru', 'b@firma.ru']
    assert len(net.asked) == 2
    assert list(site.skipped) == ['telegram-net'] and site.skipped['telegram-net'].endswith(': 1')


def test_no_answer_is_not_reported_as_fine(tmp_path):
    site = one_page('<p>a@firma.ru</p><a href="https://t.me/firma">чат</a>')
    assert play(o.outside(Net(MX={'Status': 0, 'Answer': [{'type': 15, 'data': '10 mx.firma.ru.'}]}, tg='сбой'), site)) == []
    write(site, [], tmp_path)
    fine, limits = (tmp_path / 'index.html').read_text('utf-8').split('Границы проверки')
    assert 'Имена в Telegram' not in fine and 'Не проверено: имена в Telegram' in limits
    assert 'Домен почты принимает письма' in fine


def test_silent_dns_is_counted():
    site = one_page('<p>a@firma.ru</p>')
    assert play(o.outside(Net(MX={'Status': 2}), site)) == [] and list(site.skipped) == ['pochta-domen']


def test_example_address_is_not_a_contact():
    """Прайс студии: «корпоративные адреса вида info@vashmagazin.ru». Это образец, писать туда никто не будет."""
    site = one_page('<p>Корпоративные адреса вида info@vashmagazin.ru</p><p>Почта (например, zakaz@vashsait.ru)</p>')
    net = Net(MX={'Status': 3})
    assert play(o.outside(net, site)) == [] and net.asked == []
    live = one_page('<p>Адреса вида info@firma.ru</p><p>Пишите: info@firma.ru</p>')
    assert [f.left.value for f in play(o.outside(Net(MX={'Status': 3}), live))] == ['info@firma.ru']
