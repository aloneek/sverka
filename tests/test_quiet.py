"""Где программа обязана молчать. В каждом тесте рядом стоит случай, где молчать нельзя: иначе проверка могла бы просто не работать."""
from datetime import date

from conftest import codes, one_page
from sverka.leftovers import inn_ok, ogrn_ok
from sverka.model import Broken

META = '<meta name="description" content="%s">'


def test_foreign_number_and_lost_digit():
    assert 'tel-oshibka' not in codes(one_page('<a href="tel:+84951234567">+84 95 123-45-67</a>')), 'это Вьетнам, а не Москва'
    assert 'tel-oshibka' in codes(one_page('<a href="tel:+84951234567">8 (495) 123-45-67</a>'))
    assert 'tel-oshibka' in codes(one_page('<a href="tel:+749511122">+7 495 111-22</a>')), 'цифры потеряны и на экране, и в ссылке'


def test_markup_phone_may_live_only_in_a_link():
    head = '<script type="application/ld+json">{"@type":"Organization","telephone":"+7 495 222-33-44"}</script>'
    text = '<p>+7 (495) 111-22-33</p>'
    assert 'razmetka-tel' in codes(one_page(text, head=head))
    assert 'razmetka-tel' not in codes(one_page(text + '<a href="tel:+74952223344">Склад</a>', head=head))


def test_one_of_the_promised_prices_is_enough():
    both = META % 'Ремонт от 42 000 ₽, под ключ от 90 000 ₽'
    assert 'cena-poisk' not in codes(one_page('<p>Под ключ от 90 000 ₽</p>', head=both))
    assert 'cena-poisk' in codes(one_page('<p>Под ключ от 70 000 ₽</p>', head=both))


def test_very_different_sums_are_about_different_things():
    assert 'cena-poisk' not in codes(one_page('<p>Аудит от 42 000 ₽</p>', head=META % 'Вернули клиентам 5 000 000 ₽'))


def test_two_founding_years():
    moved = '<p>Компания основана в 2010 году</p><p>Работаем в Москве с 2016 года</p>'
    assert 'stazh' not in codes(one_page(moved + '<p>10 лет на рынке</p>')), 'десять лет верны от 2016 года'
    assert 'stazh' in codes(one_page(moved + '<p>7 лет на рынке</p>'))


def test_more_than_ten_is_true_for_sixteen():
    since = '<p>Компания основана в 2010 году</p>'
    assert 'stazh' not in codes(one_page(since + '<p>Более 10 лет на рынке</p>'))
    assert 'stazh' in codes(one_page(since + '<p>Более 20 лет на рынке</p>')), 'а «более 20» для шестнадцати неправда'


def test_close_numbers_are_not_a_contradiction():
    page = '<p>У нас 100 специалистов</p>'
    assert 'chisla' not in codes(one_page(page, extra={'/o-nas': '<p>У нас 120 специалистов</p>'}))
    assert 'chisla' in codes(one_page(page, extra={'/o-nas': '<p>У нас 160 специалистов</p>'}))


def test_foreign_test_address_is_not_ours():
    assert 'test-ssylka' not in codes(one_page('<a href="https://test.drugoy.ru/">Сервис</a>'))
    assert 'test-ssylka' in codes(one_page('<a href="https://test.firma.ru/">Сервис</a>'))


def broken(url):
    site = one_page(f'<a href="{url}">Почта</a>')
    site.broken = [Broken(url, 404, site.pages[0].url, 'Почта', 'текст', url)]
    return codes(site)


def test_cloudflare_mail_protection_is_not_a_broken_link():
    assert 'bitaya' not in broken('https://firma.ru/cdn-cgi/l/email-protection')
    assert 'bitaya' in broken('https://firma.ru/staraya')


def test_policy_that_names_its_own_site():
    body = '<h1>Политика обработки персональных данных</h1><p>Сайт https://drugoy-sayt.ru собирает данные.</p>' + '<p>Мы бережно храним данные.</p>' * 90
    assert 'politika' in codes(one_page('Главная', extra={'/politika': body}))
    assert 'politika' not in codes(one_page('Главная', extra={'/politika': body + '<p>Оператор владеет firma.ru</p>'}))
    assert 'politika' not in codes(one_page(body + '<p>Оператор владеет k25.example</p>', url='https://k25.example/politika')), 'короткое имя сайта ищется только целиком'


def test_check_digits():
    assert inn_ok('7707083893') and inn_ok('123456789047') and not inn_ok('123456789048') and not inn_ok('123456789057')
    assert ogrn_ok('1027700132195') and ogrn_ok('315774600000124') and not ogrn_ok('315774600000125') and not ogrn_ok('1027700132196')


def test_offer_dates():
    assert 'srok' in codes(one_page('<p>Скидка 20 % действует до 23.12.2026</p>'))
    assert 'srok' not in codes(one_page('<p>Скидка 20 % действует до 24.12.2026</p>')), 'сегодня последний день, скидка ещё жива'
    assert 'srok' not in codes(one_page('<p>Акция проходила до 23.12.2025</p>')), 'рассказ о прошлом'


def test_one_old_footer_among_fresh_ones():
    fresh = {f'/p{i}': '<footer>© 2026 Фирма</footer>' for i in range(3)}
    assert 'god-podval' not in codes(one_page('<footer>© 2019 Фирма</footer>', extra=fresh))
    assert 'god-podval' in codes(one_page('<footer>© 2019 Фирма</footer>', extra={'/p': '<footer>© 2019 Фирма</footer>'}))


def test_fact_works_only_from_its_date():
    site = one_page('<p>Все цены указаны с учётом НДС 20 %</p>')
    assert 'fakt' in codes(site)
    site.today = date(2025, 12, 31)
    assert 'fakt' not in codes(site)


def test_company_called_lorem_ipsum_is_a_question():
    assert codes(one_page('<p>Lorem Ipsum</p>'))['zaglushka'].sure
    assert not codes(one_page('<p>Директор, Lorem Ipsum, Тбилиси</p>'))['zaglushka'].sure


def test_experience_of_a_person_is_not_the_age_of_the_company():
    since = '<p>На рынке с 2013 года</p>'
    assert 'stazh' in codes(one_page(since + '<p>17+ лет в SEO. Продвигаем магазины и заводы.</p>'))
    assert 'stazh' not in codes(one_page(since + '<p>17+ лет в SEO. Преподаватель курсов, автор статей.</p>'))


def test_sample_number_from_a_form_is_not_a_company_phone():
    head = '<script type="application/ld+json">{"@type":"Organization","telephone":"+7 495 222-33-44"}</script>'
    f = codes(one_page('<p>+7 (495) 111-22-33</p><p>Телефон в виде +7 (999) 999-99-99</p>', head=head))['razmetka-tel']
    assert f.right.value == '+7 495 111-22-33'
    assert 'razmetka-tel' not in codes(one_page('<p>Телефон в виде +7 (999) 999-99-99</p>', head=head)), 'настоящего номера на сайте нет, сравнивать не с чем'
