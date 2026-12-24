"""Связь: всё, из-за чего клиент звонит или пишет не туда."""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator

from .model import Finding, Kind, Side, Site
from .page import EMAIL, dialed, digits, phones, pretty

G = 'Связь с клиентом'
TEL = Kind('tel-drugoy', 'При нажатии набирается другой номер', G, 3,
           'Человек видит один номер, а телефон звонит на другой.', 'Исправить номер в ссылке или на экране.')
TEL_BAD = Kind('tel-oshibka', 'Номер в ссылке записан с ошибкой', G, 3,
               'С телефона такой звонок не пройдёт или уйдёт в другую страну.', 'Записать номер как +7 и десять цифр.')
MAIL = Kind('pochta-drugaya', 'Письмо уйдёт на другой адрес', G, 3,
            'На экране одна почта, а письмо откроется на другую.', 'Исправить адрес в ссылке или на экране.')
MAIL_BAD = Kind('pochta-oshibka', 'Адрес почты в ссылке с ошибкой', G, 3,
                'Письмо по нажатию может не уйти: в адресе лишний или потерянный знак.', 'Исправить адрес в ссылке.')
WA = Kind('whatsapp', 'Ссылка WhatsApp не откроет чат', G, 3,
          'WhatsApp принимает только международный номер: для России он начинается с 7.', 'Заменить номер в ссылке на 7 и десять цифр.')
ROOT = Kind('soc-koren', 'Значок соцсети ведёт на её главную страницу', G, 2,
            'Ссылка осталась от шаблона: вместо страницы компании открывается общая лента.', 'Поставить адрес своей страницы или убрать значок.')
MARKUP = Kind('razmetka-tel', 'В разметке для поисковиков другой телефон', G, 3,
              'Разметку читают поисковики и ИИ-помощники: в ответе может появиться этот номер.', 'Записать в разметку номер, который стоит на сайте.')

ROOTS = re.compile(r'https?://(?:www\.|m\.)?(?:vk\.com|vk\.ru|t\.me|telegram\.me|youtube\.com|facebook\.com|instagram\.com|ok\.ru'
                   r'|dzen\.ru|twitter\.com|x\.com|wa\.me|rutube\.ru|linkedin\.com|tiktok\.com|max\.ru)/?(?:#.*)?$', re.I)
COMPANY = re.compile(r'organi[sz]ation|business|store|corporation|contactpoint|service|agency|dentist|clinic|restaurant|shop', re.I)


def same(a: str, b: str) -> bool:
    return a == b or len(a) > 9 and len(b) > 9 and a[-10:] == b[-10:]


def wrong_number(raw: str, shown: list[str]) -> str:
    """Почему по такой ссылке не дозвониться. Пустая строка: ошибок не видно."""
    number = re.split(r'[,;]|доб|ext', raw, maxsplit=1)[0].strip()
    d, plus = digits(number), number.startswith('+')
    if plus and len(d) == 11 and (re.match(r'8(?:800|9)', d) or re.match(r'8(?:495|499|812)', d) and d not in shown):      # +84 95… на экране это Вьетнам
        return 'после плюса стоит 8, а код России 7'
    if d.startswith('7') and (plus or len(d) > 11) and len(d) != 11:
        return f'цифр {len(d)}, а в российском номере их 11'
    return ''


def telephone_links(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        for a in page.links:
            if a.scheme != 'tel':
                continue
            raw = a.href[4:].strip()
            number, shown = dialed(raw), phones(a.text)
            problem = wrong_number(raw, shown)
            if problem:
                yield Finding(TEL_BAD, page.url, Side('На экране', a.text or 'значок без подписи', a.text), Side('В ссылке', raw, a.raw),
                              note=problem, href=a.raw, text=a.text)
            elif len(number) > 9 and shown and not any(same(number, s) for s in shown):
                yield Finding(TEL, page.url, Side('На экране', a.text, a.text), Side('Набирается', pretty(number), a.raw), href=a.raw, text=a.text)


def mail_links(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        for a in page.links:
            if a.scheme != 'mailto':
                continue
            target = a.href[7:].split('?')[0].strip().lower()
            shown = [e.lower() for e in EMAIL.findall(a.text)]
            parts = [x for x in re.split(r'[,;]\s*', target) if x]
            for one in parts if all('@' in x for x in parts) else [target]:
                if not EMAIL.fullmatch(one):
                    twice = one.startswith('mailto:')
                    yield Finding(MAIL_BAD, page.url, Side('На экране', a.text or 'значок без подписи', a.text), Side('В ссылке', 'mailto:' + one if twice else one, a.raw),
                                  note='Слово mailto: записано дважды и попадает в адрес получателя.' if twice else '', href=a.raw, text=a.text)
                elif shown and one not in shown:
                    yield Finding(MAIL, page.url, Side('На экране', a.text, a.text), Side('Письмо уйдёт', one, a.raw), href=a.raw, text=a.text)


def whatsapp_links(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        for a in page.links:
            m = re.search(r'(?:wa\.me/|(?:whatsapp\.com/send/?|whatsapp://send/?)\?(?:.*&)?phone=)\s*(\+?[\d\s()-]{5,})', a.href, re.I)
            if not m:
                continue
            d = digits(m[1])
            if len(d) == 11 and d[0] == '8' or len(d) < 11 and d[:1] in '789' or d[0] == '7' and len(d) != 11:
                yield Finding(WA, page.url, Side('В ссылке', d, a.raw), Side('Должно быть', '7' + d[-10:] if len(d) == 11 or len(d) == 10 and d[0] != '7' else f'7 и десять цифр, а здесь их {len(d)} вместе с кодом'),
                              href=a.raw, text=a.text)


def social_roots(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        for a in page.links:
            if ROOTS.match(a.href) and (not a.text or a.zone != 'текст') and len(a.text) < 25:
                yield Finding(ROOT, page.url, Side('Значок', a.text or 'без подписи', a.text), Side('Ведёт на', a.href, a.raw), href=a.raw, text=a.text)


def markup_phone(site: Site) -> Iterator[Finding]:
    """Телефон из JSON-LD ищем на всех страницах сразу: и в тексте, и в ссылках."""
    shown: Counter = Counter()
    for page in site.pages:
        shown.update({n[-10:] for n in phones(page.text) if len(set(n[-10:])) > 2 and n[-10:] != '1234567890'})      # без образцов из подсказок
    if not shown:
        return
    known = set(shown) | {dialed(a.href[4:])[-10:] for page in site.pages for a in page.links if a.scheme == 'tel'}
    for page in site.pages:
        for node in page.structured:
            if not COMPANY.search(str(node.get('@type', ''))):
                continue
            values = node.get('telephone') or []
            for value in values if isinstance(values, list) else [values]:
                for number in phones(str(value)):
                    if number[-10:] not in known:
                        yield Finding(MARKUP, page.url, Side('В разметке', str(value), str(value)),
                                      Side('На сайте', ', '.join(pretty('7' + n) for n, _ in shown.most_common(2))), sure=False,
                                      note=f'Этого номера нет ни в тексте, ни в ссылках. Проверено страниц: {len(site.pages)}.')


CHECKS = (telephone_links, mail_links, whatsapp_links, social_roots, markup_phone)
