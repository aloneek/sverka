"""Черновик на готовом сайте: заглушки, чужая политика, реквизиты с ошибкой, ссылки в никуда."""
from __future__ import annotations

import re
from collections.abc import Iterator
from urllib.parse import urlsplit

from .claims import SIDE_PAGES
from .model import Finding, Kind, Side, Site
from .page import host_of

G = 'Не дочищено'
STUB = Kind('zaglushka', 'На странице осталась заглушка', G, 2,
            'Видно, что страницу не доделали.', 'Вписать настоящий текст или убрать блок.')
TEST = Kind('test-ssylka', 'Ссылка ведёт на тестовый адрес', G, 2,
            'Посетитель попадёт на черновик или на пустую страницу.', 'Заменить на адрес рабочего сайта.')
DEAD = Kind('bitaya', 'Ссылка ведёт на страницу, которой нет', G, 1,
            'Посетитель упирается в ошибку 404.', 'Поправить адрес или убрать ссылку.')
DEAD_LAW = Kind('bitaya-politika', 'Документ о персональных данных не открывается', G, 3,
                '152-ФЗ (ст. 18.1) требует держать политику в открытом доступе, а ссылка ведёт на ошибку.', 'Вернуть документ по этому адресу или исправить ссылку.')
FOREIGN = Kind('politika', 'Политика данных написана для другого сайта', G, 3,
               'Документ скопировали: свой сайт в нём не назван, назван чужой.', 'Вписать свой адрес и свою компанию.')
CODE = Kind('rekvizity', 'В реквизитах ошибка', G, 2,
            'Контрольная цифра не сходится: такого номера не бывает.', 'Сверить номер со свидетельством.')

STUBS = re.compile(r'lorem ipsum|dolor sit amet|consectetur adipiscing|\[object Object\]|\bNaN\s*(?:₽|руб|шт|%)|\{\{\s*[\w.|\s]+\}\}'
                   r'|(?:\+?7|8)[\s(-]*(?:999|000)[\s)-]*(?:999|000)[\s-]*(?:99|00)[\s-]*(?:99|00)(?!\d)|(?:\+?7|8)[\s(-]*123[\s)-]*456[\s-]*78[\s-]*(?:90|9)(?!\d)'
                   r'|\b[\w.]+@(?:example|domain|yoursite|yourdomain|sitename)\.(?:com|ru|org|net)\b|\b(?:mail@mail|test@test|email@email|name@company|info@site)\.(?:ru|com)\b', re.I)
HINT = re.compile(r'формат|введите|например|маск|пример|placeholder|образец|[«"“]\s*lorem|рыб', re.I)
LOCAL = re.compile(r'^(?:localhost|127\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)$|\.(?:local|test|tilda\.ws)$', re.I)
DRAFT = re.compile(r'^(?:test|dev|stage|staging)\d*\.', re.I)
PRIVACY = re.compile(r'политик\w+|персональн\w+ данн|конфиденциальн|соглас\w+ на обработк|privacy', re.I)
LAW = re.compile(PRIVACY.pattern + r'|оферт', re.I)
SITE_NAMED = re.compile(r'(?:сайт\w*|интернет-ресурс\w*|домен\w*|адрес\w*|расположенн\w+)[^.!?\n]{0,70}?((?:https?://)?(?:www\.)?[a-zа-яё0-9-]+(?:\.[a-zа-яё0-9-]+)*\.(?:ru|рф|com|net|org|su|pro|online|site|shop|store|agency|digital|studio|group|info|biz|example))\b', re.I)
SERVICES = re.compile(r'yandex|яндекс|google|vk\.|mail\.ru|telegram|t\.me|whatsapp|facebook|instagram|bitrix|amocrm|calltouch|roistat|jivo|metri[ck]a|gov\.ru|rkn|consultant|garant|cookie|mozilla|opera|apple|microsoft|tilda|unisender|sendpulse|carrot', re.I)


def stubs(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        side = SIDE_PAGES.search(page.url)
        for line in page.lines:
            for m in STUBS.finditer(line):
                if HINT.search(line) or side and 'ipsum' in m[0].lower() or m[0].startswith('{{') and page.live_template:
                    continue
                quote = line[max(0, m.start() - 60):m.end() + 60].strip()
                name = m.start() and m[0].lower() == 'lorem ipsum' and 'dolor' not in line.lower()       # «директор, Lorem Ipsum, Тбилиси»: бывает и такая компания
                yield Finding(STUB, page.url, Side('На странице', quote, quote), Side('Это', 'текст-заготовка, а не содержание'), sure=not name and not m[0].startswith('{{'), text=m[0])
                break


def staging_links(site: Site) -> Iterator[Finding]:
    told: set[str] = set()
    for page in site.pages:
        for a in page.links:
            if a.scheme in ('http', 'https'):
                try:
                    host = (urlsplit(a.url).hostname or '').lower()
                except ValueError:
                    continue
                own = DRAFT.search(host) and host.endswith('.' + site.host)      # test.чужой-сайт.ru это не наша забота
                if (LOCAL.search(host) or own) and host != site.host and host not in told:
                    told.add(host)
                    yield Finding(TEST, page.url, Side('Ссылка', a.text or 'без подписи', a.text), Side('Ведёт на', a.href, a.raw), sure=False, href=a.raw, text=a.text)


def dead_links(site: Site) -> Iterator[Finding]:
    for b in site.broken:
        if '/cdn-cgi/' in b.url:           # так Cloudflare прячет почту от роботов, у человека ссылка работает
            continue
        law = PRIVACY.search(b.text) or re.search(r'polit|privac|soglas|personal', urlsplit(b.url).path, re.I)
        yield Finding(DEAD_LAW if law else DEAD, b.source, Side('Ссылка', b.text or 'без подписи', b.text), Side('Ответ сервера', f'{b.status}, {b.url}'), href=b.raw, text=b.text)


def foreign_policy(site: Site) -> Iterator[Finding]:
    """Чужой сайт в политике. Срабатывает, только если своего адреса в документе нет ни разу."""
    own = site.host
    name = own.rsplit('.', 1)[0].split('.')[-1]
    for page in site.pages:
        heading = page.title + ' ' + ' '.join(page.lines[:40])
        if not (LAW.search(page.url) or re.search(r'polit|privac|soglas|personal', page.url, re.I)) or not LAW.search(heading):
            continue
        text = page.main.lower()
        if len(text) < 1500 or own in text or len(name) > 3 and name in re.sub(r'[\s-]', '', text):
            continue
        for m in SITE_NAMED.finditer(page.main):
            other = host_of('https://' + re.sub(r'^https?://', '', m[1]))
            if other and other != own and not SERVICES.search(other):
                yield Finding(FOREIGN, page.url, Side('В политике', other, m[0]), Side('Сам сайт', own), sure=False, text=m[1])
                break


def checksum(value: str, *weights: tuple[int, ...]) -> bool:
    n = [int(c) for c in value]
    return all(sum(a * b for a, b in zip(w, n)) % 11 % 10 == n[len(w)] for w in weights)


def inn_ok(v: str) -> bool:
    if len(v) == 10:
        return checksum(v, (2, 4, 10, 3, 5, 9, 4, 6, 8))
    return len(v) == 12 and checksum(v, (7, 2, 4, 10, 3, 5, 9, 4, 6, 8), (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8))


def ogrn_ok(v: str) -> bool:
    return len(v) in (13, 15) and int(v[:-1]) % (11 if len(v) == 13 else 13) % 10 == int(v[-1])


def company_codes(site: Site) -> Iterator[Finding]:
    for page in site.pages:
        for line in page.lines:
            for name, rx, ok, size in (('ИНН', r'\bИНН(?:\s*/\s*КПП)?\s*[:№]?\s*(\d{8,14})(?!\d)', inn_ok, 'в ИНН 10 или 12 цифр'),
                                       ('ОГРН', r'\bОГРН(?:ИП)?\s*[:№]?\s*(\d{11,17})(?!\d)', ogrn_ok, 'в ОГРН 13 цифр, в ОГРНИП 15')):
                for m in re.finditer(rx, line):
                    if not ok(m[1]):
                        wrong = len(m[1]) not in ((10, 12) if name == 'ИНН' else (13, 15))
                        yield Finding(CODE, page.url, Side('На странице', m[0], m[0]), Side('Проверка', f'цифр {len(m[1])}, а {size}' if wrong else 'контрольная цифра не сходится'), text=m[0])


CHECKS = (stubs, staging_links, dead_links, foreign_policy, company_codes)
