"""На каждую проверку пара: страница с ошибкой и похожая страница, где ошибки нет."""
import re

import pytest
from conftest import codes, one_page
from sverka.expired import facts
from sverka.report import KINDS

LD = '<script type="application/ld+json">{"@type":"Organization","telephone":"%s"}</script>'
PAIRS = {
    'tel-drugoy': ('<a href="tel:+74951112234">+7 (495) 111-22-33</a>', '<a href="tel:84951112233">+7 (495) 111-22-33</a> <a href="tel:+74951112233">Позвонить</a>'),
    'tel-oshibka': ('<a href="tel:+8 495 111-22-33">8 (495) 111-22-33</a>', '<a href="tel:8 495 111-22-33">8 (495) 111-22-33</a> <a href="tel:+84912345678">Вьетнам</a>'),
    'pochta-drugaya': ('<a href="mailto:vika@firma.ru">anna@firma.ru</a>', '<a href="mailto:Anna@firma.ru?subject=Привет">anna@firma.ru</a>'),
    'pochta-oshibka': ('<a href="mailto:info@firma.ru.">info@firma.ru</a>', '<a href="mailto: info@firma.ru ">info@firma.ru</a>'),
    'whatsapp': ('<a href="https://wa.me/89161112233">чат</a>', '<a href="https://wa.me/79161112233">чат</a> <a href="https://wa.me/message/ABC123">чат</a>'),
    'soc-koren': ('<footer><a href="https://vk.com/"></a></footer>', '<footer><a href="https://vk.com/firma"></a></footer><p>Читайте <a href="https://vk.com/">сеть ВКонтакте</a></p>'),
    'zaglushka': ('<p>Lorem ipsum dolor sit amet</p>', '<p>Введите телефон в формате +7 (999) 999-99-99</p>'),
    'test-ssylka': ('<a href="http://test.firma.ru/x">Каталог</a>', '<a href="https://testirovanie.ru/">Партнёр</a>'),
    'rekvizity': ('<p>ИНН 7707083894</p>', '<p>ИНН 7707083893, ОГРН 1027700132195</p>'),
    'srok': ('<p>Скидка 20 % до 1 марта 2026</p>', '<p>Скидка 20 % до 1 марта 2027</p><p>Работали до 1 марта 2020 года в другом офисе</p>'),
    'god-podval': ('<footer>© 2019–2023 Фирма</footer>', '<footer>© 2019–2026 Фирма</footer>'),
    'stazh': ('<p>Работаем с 2010 года.</p><p>10 лет на рынке</p>', '<p>Работаем с 2010 года.</p><p>Более 15 лет на рынке. 16 лет на рынке</p>'),
    'schetchik': ("<script>ga('create','UA-1234567-1')</script>", "<script>gtag('config','G-ABC123')</script>"),
    'fakt': ('<li>Настройка Google Ads</li>', '<li>Google Ads для рекламы за рубежом</li>'),
}


@pytest.mark.parametrize('code', PAIRS)
def test_pair(code):
    bad, good = PAIRS[code]
    assert code in codes(one_page(bad)), 'ошибка не найдена'
    assert code not in codes(one_page(good)), 'сработало на верной странице'


def test_markup_phone_is_looked_up_on_the_whole_site():
    contacts = '<p>+7 (495) 287-08-66</p>'
    assert 'razmetka-tel' in codes(one_page('Главная', head=LD % '+7 (495) 288-08-66', extra={'/kontakty': contacts}))
    assert 'razmetka-tel' not in codes(one_page('Главная', head=LD % '8 495 287 08 66', extra={'/kontakty': contacts}))


def test_snippet_price():
    meta = '<meta name="description" content="Ремонт от %s ₽">'
    assert 'cena-poisk' in codes(one_page('<p>Ремонт от 90 000 ₽</p>', head=meta % '42 000'))
    assert 'cena-poisk' not in codes(one_page('<p>Ремонт от 42 000 ₽ до 90 000 ₽</p>', head=meta % '42 000'))
    assert 'cena-poisk' not in codes(one_page('<p>Цену назовём после замера</p>', head=meta % '42 000'))


def test_card_price():
    card = '<div><h3>Ремонт кухни</h3><p>от 30 000 ₽</p><a href="/kuhnya">Подробнее</a></div>'
    assert 'cena-kartochka' in codes(one_page(card, extra={'/kuhnya': '<h1>Ремонт кухни</h1><p>от 45 000 ₽</p>'}))
    assert 'cena-kartochka' not in codes(one_page(card, extra={'/kuhnya': '<h1>Ремонт кухни</h1><p>от 30 000 ₽, с мебелью от 45 000 ₽</p>'}))
    assert 'cena-kartochka' not in codes(one_page(card, extra={'/kuhnya': '<h1>Доставка мебели</h1><p>от 45 000 ₽</p>'}))


def test_company_numbers():
    assert 'chisla' in codes(one_page('<p>30</p><p>специалистов</p>', extra={'/o-nas': '<p>У нас 50 специалистов</p>'}))
    assert 'chisla' not in codes(one_page('<p>У нас 50 специалистов</p>', extra={'/cases/zavod': '<p>На заводе 800 специалистов, наша команда приехала к ним</p>'}))


def test_foreign_policy():
    text = '<h1>Политика обработки персональных данных</h1><p>Политика действует для сайта https://%s</p>' + '<p>Мы бережно храним данные.</p>' * 90
    assert 'politika' in codes(one_page('Главная', extra={'/politika': text % 'drugoy-sayt.ru'}))
    assert 'politika' not in codes(one_page('Главная', extra={'/politika': text % 'firma.ru'}))
    assert 'politika' not in codes(one_page('Главная', extra={'/politika': text % 'firma.ru' + '<p>Партнёрский сайт drugoy-sayt.ru</p>'}))


def test_old_year_in_title():
    assert 'god-zagolovok' in codes(one_page('x', head='<title>Цены на ремонт 2024 | Фирма</title>'))
    for title in ('Цены на ремонт 2026', 'Фирма работает с 2014 года', 'Итоги 2024 года', 'Окна 2000 мм'):
        assert 'god-zagolovok' not in codes(one_page('x', head=f'<title>{title}</title>')), title


def test_blog_may_remember_the_past():
    site = one_page('<p>В 2015 запускали Google Ads, писали в Skype, скидка была до 1 мая 2015</p>', url='https://firma.ru/blog/istoriya')
    assert codes(site) == {}
    for path in ('/blogs/x', '/dostizheniya/', '/primery-reklamy', '/mediacenter'):
        assert 'fakt' not in codes(one_page('<p>Настройка Google Ads</p>', url='https://firma.ru' + path)), path


def test_live_template_is_not_a_stub():
    assert 'zaglushka' not in codes(one_page('<div v-if="x">{{ name }}</div>'))
    assert codes(one_page('<div>{{ name }}</div>'))['zaglushka'].sure is False


def test_neighbour_cards_do_not_set_the_price():
    card = '<div><h3>Ремонт кухни</h3><p>от 30 000 ₽</p><a href="/kuhnya">Подробнее</a></div>'
    kitchen = '<h1>Ремонт кухни</h1><p>Цена после замера</p><div><h3>Ремонт ванной</h3><p>от 50 000 ₽</p><a href="/vannaya">Подробнее</a></div>'
    bath = '<h1>Ремонт ванной</h1><p>от 50 000 ₽</p>'
    assert 'cena-kartochka' not in codes(one_page(card, extra={'/kuhnya': kitchen, '/vannaya': bath}))


def test_client_words_are_not_the_age_of_the_company():
    said = '<p>Мы начали сотрудничать с 2010 года.</p><p>Работаем с компанией с 2009 года</p><p>Работаю в компании с 2011 года</p><p>Мы с командой фирмы работаем с 2008 года</p>'
    assert 'stazh' not in codes(one_page('<p>5 лет на рынке</p>' + said))


def test_advertising_budget_is_not_a_price():
    meta = '<meta name="description" content="Продвижение сайтов, цена от 12 000 рублей">'
    assert 'cena-poisk' not in codes(one_page('<p>Работаем с рекламным бюджетом от 30 000 рублей в месяц</p>', head=meta))
    assert 'cena-poisk' in codes(one_page('<p>Продвижение от 30 000 рублей в месяц</p>', head=meta))
    card = '<div><h3>Аудит сайта</h3><p>от 25 000 ₽</p><a href="/audit">Подробнее</a></div>'
    assert 'cena-kartochka' not in codes(one_page(card, extra={'/audit': '<h1>Аудит сайта</h1><p>Штраф для юридических лиц по ст. 13.11 КоАП: от 30 000 р.</p>'}))
    assert 'cena-kartochka' in codes(one_page(card, extra={'/audit': '<h1>Аудит сайта</h1><p>Цена от 30 000 р.</p>'}))
    spend = '<meta name="description" content="Запуск рекламы с бюджетом от 50 000 ₽">'
    assert 'cena-poisk' not in codes(one_page('<p>Настройка от 90 000 ₽</p>', head=spend))


def test_every_fact_has_a_source_and_every_rule_exists():
    known = {k.code for k in KINDS}
    for f in facts():
        assert f['source'].startswith('https://') and len(f['quote']) > 20 and f['checked'] >= '2026-12-01', f['id']
        assert f.get('rule', 'fakt') in known, f['id']
        assert 'rule' in f or re.compile(f['pattern']) and f['advice'], f['id']


def test_doubled_mailto_is_shown_as_it_is():
    f = codes(one_page('<a href="mailto:mailto:info@firma.ru">info@firma.ru</a>'))['pochta-oshibka']
    assert f.right.value == 'mailto:mailto:info@firma.ru' and 'дважды' in f.note
