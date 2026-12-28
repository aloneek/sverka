"""Просрочено: акции с прошедшей датой, прошлый год в заголовке и утверждения, которые отменил закон или сам сервис."""
from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from datetime import date
from functools import lru_cache
from pathlib import Path

from .claims import SIDE_PAGES, sentence
from .leftovers import LAW
from .model import Finding, Kind, Side, Site

G = 'Просрочено'
OFFER = Kind('srok', 'Срок акции прошёл, а она на сайте', G, 2,
             'Клиент просит обещанную скидку или решает, что сайт забросили.', 'Убрать предложение или поставить новую дату.')
TITLE = Kind('god-zagolovok', 'В заголовке для поиска прошлый год', G, 2,
             'Заголовок виден в выдаче: страница выглядит старой ещё до клика.', 'Обновить год или убрать его из title.')
FOOTER = Kind('god-podval', 'Старый год в подвале', G, 1, 'Первый признак, что сайтом не занимаются.', 'Поставить текущий год.')
COUNTER = Kind('schetchik', 'Счётчик Google давно не считает', G, 1,
               'Universal Analytics не принимает данные с 1 июля 2023 года, код остался мёртвым грузом.', 'Удалить код UA. Нужна статистика Google: это уже другой счётчик, GA4.')
FACT = Kind('fakt', 'Утверждение устарело', G, 2, '', '')

MONTHS = 'январ феврал март апрел ма июн июл август сентябр октябр ноябр декабр'.split()
UNTIL = re.compile(r'\b(?:до|по)\s+(\d{1,2})(?:[./](\d{1,2})[./]|\s+(январ|феврал|март|апрел|ма|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-я]*\s+)(20\d\d)', re.I)
PROMO = re.compile(r'акци|скидк|предложени|действ|успе|бонус|подар|распродаж|промокод|спец\w*цен|бесплатно', re.I)
STORY = re.compile(r'проходил|прошл[аои]|был[аои]?\b|стартовал|состоял|в формате pdf|не актуально|оферт|редакци|договор|идентификаци', re.I)
SELLS = re.compile(r'цен|стоим|прайс|тариф|услуг|заказ|купить|под ключ|продвиж|разработ|создан|ремонт|акци|каталог|аренд|доставк', re.I)
YEAR_TITLE = re.compile(r'(?<!с )(?<!с)(?<![\d.\-–])\b(20[12]\d)\b(?!\s*(?:₽|руб|шт|мм|х|x|\*|м\b|кг))')


def past_offers(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        if SIDE_PAGES.search(page.url):
            continue
        for line in page.lines:
            for m in UNTIL.finditer(line):
                month = int(m[2]) if m[2] else next(i for i, x in enumerate(MONTHS, 1) if m[3].lower().startswith(x) and (x != 'ма' or m[3].lower() in ('ма', 'мая', 'май')))
                try:
                    end = date(int(m[4]), month, int(m[1]))
                except ValueError:
                    continue
                quote = sentence(line, *m.span())
                if end < site.today and PROMO.search(quote) and not STORY.search(quote):
                    yield Finding(OFFER, page.url, Side('На странице', quote, quote), Side('Прошло', f'{(site.today - end).days} дн.'), text=m[0])


def old_title(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        if SIDE_PAGES.search(page.url) or not SELLS.search(page.title) or re.search(r'архив|итог|отч[её]т|рейтинг|истори|конференц|форум|премия|основан|\bс 20', page.title, re.I):
            continue
        years = [int(m[1]) for m in YEAR_TITLE.finditer(page.title)]
        if years and max(years) < site.today.year and max(years) >= site.today.year - 8:
            yield Finding(TITLE, page.url, Side('Заголовок', page.title, page.title), Side('Сейчас', str(site.today.year)), text=page.title)


def old_footer(site: Site) -> Iterator[Finding]:
    """Подвал один на весь сайт, поэтому берётся строка, которая стоит на большинстве страниц."""
    lines = Counter()
    for page in site.pages:
        for line in page.lines[-60:]:
            m = re.search(r'(?:©|\(c\)|copyright|все права защищены)', line, re.I)
            years = [int(y) for y in re.findall(r'(?<!\d)((?:19|20)\d\d)(?!\d)', line)] if m and len(line) < 220 else []
            if years:
                fresh = max(years) > site.today.year - 2 or re.search(r'∞|н\.?\s?в\.?|настоящ|по сей|\bс (?:19|20)\d\d|(?:19|20)\d\d\s*(?:г\.?)?\s*[-–\u2014]\s*(?!\d)', line)
                lines[page.url, line, not fresh] += 1
                break
    old = [(url, line) for url, line, stale in lines if stale]
    if len(old) * 2 > len(lines):
        yield Finding(FOOTER, old[0][0], Side('В подвале', old[0][1][:120], old[0][1]), Side('Сейчас', str(site.today.year)), text=old[0][1], pages=len(old), urls={url for url, _ in old})


def dead_counter(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        m = re.search(r'["\'](UA-\d{4,10}-\d{1,4})["\']', page.html)
        if m:
            yield Finding(COUNTER, page.url, Side('В коде', m[1], m[1]), Side('Не считает', 'с 01.07.2023'))


@lru_cache
def facts() -> list[dict]:
    return json.loads((Path(__file__).parent / 'facts.json').read_text('utf-8'))


def stale_facts(site: Site) -> Iterator[Finding]:
    """Кандидаты по базе фактов: одна находка на факт, сколько бы раз он ни встретился.
    Правило видит слова, но не смысл, поэтому находка всегда с вопросом."""
    for fact in facts():
        if 'rule' in fact or date.fromisoformat(fact['since']) > site.today:
            continue                       # rule: источник правила, которое проверяет другая функция
        places: list[tuple] = []
        for page in site.pages:
            law = LAW.search(page.title) or re.search(r'polit|privac|soglas|personal|oferta|dogovor', page.url, re.I)
            if (law or SIDE_PAGES.search(page.url)) and not fact.get('everywhere'):
                continue
            for line in page.lines:
                m = re.search(fact['pattern'], line, re.I)
                if not m:
                    continue
                quote = sentence(line, *m.span())
                if not re.search(fact['except'], quote, re.I) and re.search(fact.get('near', ''), quote, re.I):
                    direct = bool(re.search(r'настро|запус|вед[её]|веден|услуг|заказ|реклам|продвиж|свяж|напишите|стоимост', quote, re.I))
                    places.append((not direct, len(quote) < 12, len(quote), quote, page, m[0]))
                    break
        if places:
            *_, quote, page, words = min(places, key=lambda p: p[:3])
            yield Finding(FACT, page.url, Side('На сайте', quote, quote), Side('На самом деле', fact['now'], url=fact['source']), sure=False,
                          note=fact['advice'], text=words, title=fact['title'], urls={p[4].url for p in places})


CHECKS = (past_offers, old_title, old_footer, dead_counter, stale_facts)
