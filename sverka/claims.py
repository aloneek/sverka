"""Противоречия: сайт говорит о себе разное. Здесь важно не что верно, а что две страницы не могут быть верны вместе."""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from .model import Finding, Kind, Side, Site
from .page import PRICE, Page, clean, digits, host_of, prices

G = 'Противоречия'
SNIPPET = Kind('cena-poisk', 'В описании для поиска другая цена', G, 3,
               'Описание видно в выдаче: человек приходит за одной ценой, а на странице другая.', 'Обновить title и description вместе с ценой на странице.')
CARD = Kind('cena-kartochka', 'Цена в карточке и на странице услуги разная', G, 2,
            'Клиент замечает разницу и начинает торговаться или уходит.', 'Привести цену к одной или пояснить, чем условия отличаются.')
AGE = Kind('stazh', 'Стаж не сходится с годом основания', G, 2,
           'Число поставили однажды и забыли: год идёт, а стаж нет.', 'Считать стаж от года основания или писать только год.')
COUNT = Kind('chisla', 'Числа о компании расходятся', G, 2,
             'На разных страницах разный размер команды или число проектов.', 'Выбрать одно число и поставить его везде.')

SIDE_PAGES = re.compile(r'/(?:blogs?|mediacent\w+|dostizh\w*|nagrad\w*|awards?|sertifikat\w*|primer[yi]\w*|news|novosti|articles?|stat[iy]|stati|media|press|journal|zhurnal|cases?|kejs\w*|keys\w*|portfolio|works?|projects?|proekt\w*'
                        r'|vacanc\w*|vakans\w*|career|jobs?|events?|meropriyat\w*|otzyv\w*|reviews?|team|komanda|author|tag|tpost|wiki|glossar\w*)(?:/|\.|$|-)', re.I)
FOUNDED = re.compile(r'(?:основан\w*|создан\w*|образован\w*|работа\w+|на рынке|занима\w+|дела\w+|разрабатыва\w+|помога\w+|существу\w+|открыл\w+|начал\w+|продвига\w+|строи\w+|производ\w+)'
                     r'[^.!?\n\d]{0,60}?\b(?:с|в|от)\s+((?:19[6-9]|20[0-2])\d)\b(?!\s*(?:₽|руб|проект|клиент))'
                     r'|\bс\s+((?:19[6-9]|20[0-2])\d)\s*(?:года|г\.)?[^.!?\n\d]{0,30}?(?:работа|дела|созда|помога|занима|разрабат|на рынке|строи|производ)', re.I)
TENURE = re.compile(r'(?P<more>более(?: чем)?(?: за)?|свыше|больше|почти|около|порядка|>)?\s*(?<![\d.,])(?P<n>\d{1,2})\s*(?P<plus>\+)?\s*(?:-?ти\s*)?(?:лет|года?)\s+'
                    r'(?:на\s+\w*\s?рынке|в\s+(?:digital|диджитал|интернет\w*|веб\w*|маркетинге|IT|ИТ|SEO|отрасли|профессии|деле|строительстве)|(?:успешной\s+)?работы|работаем|создаём|создаем|делаем|помогаем|вместе с вами)'
                    r'|(?:нам|нашей компании|компании|агентству|студии)\s+(?:уже\s+)?(?P<n2>\d{1,2})\s+(?:лет|год)', re.I)
PERSON = re.compile(r'преподавател|спикер|конкурент|из них|опытом от|название компании|директор|руководител|основател|эксперт|специалист|менеджер|врач|мастер|тренер|автор|он |она |его |её |стаж|требован|опыт работы от|партн[её]р|клиент\w* (?:уже|более)', re.I)
NOUN = {'сотрудников': 'люди', 'специалистов': 'люди', 'экспертов': 'люди', 'человек': 'люди', 'профессионалов': 'люди',
        'проектов': 'проекты', 'проекта': 'проекты', 'клиентов': 'клиенты', 'компаний': 'клиенты', 'сайтов': 'сайты', 'сайта': 'сайты'}
COUNTS = re.compile(r'(?P<more>более чем|более|свыше|больше|порядка|около|>)?\s*(?P<n>\d{1,3}(?:[ .]\d{3})+|\d{2,6})\s*(?P<plus>\+)?\s*'
                    r'(?P<adj>(?:успешн\w+|реализованн\w+|завершенн\w+|завершённ\w+|выполненн\w+|довольн\w+|постоянн\w+|активн\w+|штатн\w+|опытн\w+|созданн\w+|разработанн\w+|digital)\s+)?'
                    r'(?P<noun>сотрудников|специалистов|экспертов|профессионалов|проектов|проекта|клиентов|сайтов|сайта|человек(?=\s+(?:в (?:команде|штате|компании)|работа)))\b', re.I)
SELF = re.compile(r'\b(?:мы|нас|нам|наш\w*|команд\w*|штат\w*|реализовал\w*|сделал\w*|создал\w*|выполнил\w*|разработал\w*|агентств\w*|студи\w*|компани\w*)\b', re.I)


@dataclass
class Claim:
    topic: str
    n: int
    rough: bool        # «более 300», «300+»: такое число допускает и большее
    quote: str
    page: Page


EDGE = re.compile(r'[.!?](?=\s|$)|\n')


def sentence(text: str, start: int, end: int, reach: int = 110) -> str:
    """Фраза вокруг найденного: до границы предложения или строки, но не длиннее reach в каждую сторону."""
    low = max(0, start - reach)
    before = [m.end() for m in EDGE.finditer(text[low:start])]
    after = EDGE.search(text[end:end + reach])
    left, right = low + before[-1] if before else low, end + after.start() if after else min(len(text), end + reach)
    while not before and 0 < left < start and not text[left - 1].isspace():
        left += 1                          # не начинать цитату с середины слова
    while not after and end < right < len(text) and not text[right].isspace():
        right -= 1
    return clean(text[left:right])


UNIT = re.compile(r'^\s*(?:за\s+|в\s+|/)\s*(час|день|сутки|мес|год|метр|м²|м2|штуку|проект)', re.I)
# Слова, которые стоят рядом с любой ценой и об услуге ничего не говорят.
COMMON = {w[:5] for w in ('цена цены ценой стоимость стоит заказать заказ заказа услуга услуги услуг тариф пакет итого всего срок сроки оплата '
                          'месяц для под при или как что это ключ наш наши ваш без уже руб рублей рубля').split()}
THINGS = re.compile(r'\s*\+?\s*(?:клиент|проект|заказ|отзыв|лет\b|год|человек|компани|сайт|сотрудник|раз\b|кейс|объект|город|час|дн|мину|%)', re.I)


@dataclass
class Price:
    prefix: str
    value: int
    phrase: str
    topic: set[str]
    unit: str


def topic(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r'[а-яёa-z]{3,}', PRICE.sub(' ', text.lower()))} - COMMON


def priced_phrases(text: str) -> Iterator[Price]:
    """Цена и подпись к ней в той же строке: от прошлой цены или конца предложения до этой."""
    for line in text.splitlines():
        start = known = 0
        for match in PRICE.finditer(line):
            values = prices(line[:match.end()])
            phrase = re.split(r'[.!?]\s+', line[start:match.end()])[-1].strip()
            start = match.end()
            skip = len(values) == known        # рекламный бюджет, штраф: это не цена услуги
            known = len(values)
            if skip or line[:match.start()].rstrip().endswith('+'):      # «+600 000 ₽ в месяц» это результат из кейса
                continue
            unit = UNIT.match(line[start:])
            yield Price(*values[-1], phrase + (unit[0] if unit else ''), topic(phrase), unit[1].lower() if unit else '')


def bare_numbers(text: str) -> set[int]:
    """Цена бывает в таблице без знака рубля. «2500 клиентов» ценой не считается."""
    rest = PRICE.sub(' | ', clean(text))
    return {int(digits(m[0])) for m in re.finditer(r'\d{1,3}(?:[ .]\d{3})+|\d{3,}', rest) if not THINGS.match(rest[m.end():])}


def price_in_snippet(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        everything = list(priced_phrases(page.text))
        subject = topic(' '.join([page.description, page.title, *page.root.xpath('//h1//text()')]))
        # Подпись целиком о другом («Уборка кухни» на странице про окна): эта цена ничего не подтверждает и не опровергает.
        body = [q for q in everything if not q.topic or q.topic & subject]
        if not body:
            continue
        numbers = bare_numbers(page.text) | {q.value for q in body}
        for label, meta in (('В описании', page.description), ('В заголовке', page.title)):
            promised = [p for p in priced_phrases(meta) if p.prefix != 'до' and p.value >= 100]
            if not promised or any(p.value in numbers for p in promised):
                continue
            p = promised[0]
            starts = [q for q in body if q.prefix == 'от']
            near = [q for q in starts or body if 0.2 < q.value / p.value < 5 and not (p.unit and q.unit and p.unit != q.unit)]
            if not near:
                continue
            # Если у какой-то цены подпись ближе к обещанию, остальные строки прайса не показываем.
            closest = max(len(q.topic & p.topic) for q in near)
            near = [q for q in near if len(q.topic & p.topic) == closest]
            shown = sorted({q.value for q in near})[:3]
            # Уверенно только тогда, когда подпись у цены не называет ничего сверх темы страницы.
            sure = any(q.value == shown[0] and q.topic <= subject for q in near) and bool(starts)
            quote = next(q.phrase for q in near if q.value == shown[0])
            yield Finding(SNIPPET, page.url, Side(label, rub(p.value), meta), Side('На странице', ', '.join(rub(v) for v in shown), quote),
                          sure=sure, note=f'Текст для поиска: «{meta[:200]}». На странице: «{quote[:200]}»', text=meta)
            break


def rub(value: int) -> str:
    return f'{value:,}'.replace(',', ' ') + ' ₽'


def stems(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r'[а-яёa-z]{5,}', text.lower())} - {'услуг', 'подро', 'заказ', 'компа', 'стоим', 'сайта', 'сайто'}


def own_prices(site: Site, page: Page) -> list[int]:
    """Цены «от» самой услуги. Внизу страницы часто висят карточки соседних услуг: их цены не в счёт."""
    guests = {v for a in page.links if host_of(a.url) == site.host and site.page(a.url) is not page and '#' not in a.raw for _, v in prices(a.card)}
    return sorted({v for kind, v in prices(page.text) if kind == 'от'} - guests)


def price_in_card(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        if SIDE_PAGES.search(page.url):
            continue
        for a in page.links:
            target = site.page(a.url) if a.scheme in ('', 'http', 'https') else None
            if target is None or target is page or SIDE_PAGES.search(target.url):
                continue
            card = {v for kind, v in prices(a.card) if kind == 'от'}
            if len(card) != 1:
                continue
            value = card.pop()
            there = own_prices(site, target)
            anywhere = {v for _, v in prices(target.text)}
            heading = clean(' '.join(target.root.xpath('//h1//text()'))) or target.title
            if there and value not in anywhere and 0.2 < there[0] / value < 5 and abs(there[0] - value) > value * 0.02 and stems(a.card) & stems(heading):
                yield Finding(CARD, page.url, Side('В карточке', 'от ' + rub(value), a.card), Side('На странице услуги', 'от ' + rub(there[0]), url=target.url),
                              sure=False, note=f'Карточка: «{a.card[:120]}»', href=a.raw, text=a.text)


GUEST = re.compile(r'сотруднич|\bработаю\b|\b[сc] (?:агентств|команд|компани|студи)|(?:наш )?сайт был|наша компания, основанная', re.I)      # слова клиента или сотрудника


def own_words(quote: str) -> bool:
    """Компания говорит о себе: «мы», «наша компания» или короткая плашка вроде «20 лет на рынке»."""
    return not PERSON.search(quote) and not GUEST.search(quote) and (len(quote) <= 45 or bool(SELF.search(quote)))


def tenure(site: Site) -> Iterator[Finding]:
    years: dict[int, tuple[str, Page]] = {}
    claims: list[Claim] = []
    for page in site.pages:
        if SIDE_PAGES.search(page.url):
            continue
        for line in page.lines:
            if len(line) > 1500:
                continue
            for m in FOUNDED.finditer(line):
                quote = sentence(line, *m.span())
                if own_words(quote):
                    years.setdefault(int(m[1] or m[2]), (quote, page))
            for m in TENURE.finditer(line):
                quote = sentence(line, *m.span())
                if own_words(quote) and not (len(line) < 300 and PERSON.search(line)):      # «17+ лет в SEO. Автор курсов» это директор, а не компания
                    claims.append(Claim('стаж', int(m['n'] or m['n2']), bool(m['more'] or m['plus']), quote, page))
    if not years:
        return
    start, (quote, page) = min(years.items())
    expected = site.today.year - start
    for c in claims:
        if any(abs(site.today.year - y - c.n) <= 1 for y in years):
            continue
        late, early = expected - c.n >= 2 and not c.rough, c.n - expected >= 2
        if (late or early) and c.n > 1:
            yield Finding(AGE, c.page.url, Side('Написано', c.quote, c.quote), Side('Год основания', f'{start}, то есть {expected} {plural(expected)}', quote, page.url),
                          sure=False, note='' if len(years) == 1 else 'На сайте названы разные годы: ' + ', '.join(map(str, sorted(years))), text=c.quote)


def plural(n: int, forms: tuple[str, str, str] = ('год', 'года', 'лет')) -> str:
    return forms[0] if n % 10 == 1 and n % 100 != 11 else forms[1] if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else forms[2]


def company_counts(site: Site) -> list[Claim]:
    """Сколько людей, проектов и клиентов компания называет своими."""
    out = []
    for page in site.pages:
        if SIDE_PAGES.search(page.url):
            continue
        text = re.sub(r'(?m)^((?:более|свыше|>)?\s*[\d ]{2,9}\s*\+?)\n(?=\D)', r'\1 ', page.text)
        for m in COUNTS.finditer(text):
            quote = sentence(text, *m.span())
            if len(quote) > 45 and not SELF.search(quote) or re.search(r'завод|предприяти|банк|холдинг|для (?:компании|клиента)|у клиента|участник|подписчик|конкурент|требован', quote, re.I):
                continue
            out.append(Claim(NOUN[m['noun'].lower()], int(digits(m['n'])), bool(m['more'] or m['plus']), quote, page))
    return out


def counts(site: Site) -> Iterator[Finding]:
    topics = defaultdict(list)
    for c in company_counts(site):
        topics[c.topic].append(c)
    for claims in topics.values():
        low, high = min(claims, key=lambda c: c.n), max(claims, key=lambda c: c.n)
        if low.page is not high.page and high.n >= low.n * 1.3 and high.n < low.n * 20:
            yield Finding(COUNT, low.page.url, Side('Здесь', low.quote, low.quote), Side('А здесь', high.quote, high.quote, high.page.url), sure=False, text=low.quote)


CHECKS = (price_in_snippet, price_in_card, tenure, counts)
