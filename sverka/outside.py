"""Проверки, которым мало самой страницы: принимает ли домен почту и есть ли такое имя в Telegram."""
from __future__ import annotations

import asyncio
import re
from collections import Counter, defaultdict

import aiohttp

from .contacts import G
from .leftovers import LAW
from .model import Finding, Kind, Side, Site
from .page import EMAIL, clean, host_of

DNS = 'https://dns.google/resolve'
MAIL_DOMAIN = Kind('pochta-domen', 'Письма на этот адрес не дойдут', G, 3,
                   'Домен после @ не принимает почту: заявка вернётся отправителю.', 'Указать рабочий адрес или настроить почту домена.')
TELEGRAM = Kind('telegram-net', 'Ссылка Telegram ведёт на имя, которого нет', G, 3,
                'Человек нажимает «написать», а писать некому.', 'Исправить имя в ссылке.')
NAME = re.compile(r'https?://(?:www\.)?(?:t|telegram)\.me/([a-z]\w{3,31})/?(?:\?.*)?$', re.I)
NOT_NAMES = {'joinchat', 'share', 'proxy', 'socks', 'addstickers', 'addtheme', 'iv', 'setlanguage', 'addlist', 'boost', 'login'}


async def mail_state(session: aiohttp.ClientSession, domain: str) -> str | None:
    """Почему письмо не дойдёт. Пустая строка: домен принимает почту. None: проверить не удалось."""
    async def ask(kind: str) -> dict | None:
        try:
            async with session.get(DNS, params={'name': domain, 'type': kind}) as r:
                return await r.json(content_type=None) if r.status == 200 else None
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return None

    mx = await ask('MX')
    if mx is None or mx.get('Status') not in (0, 3):
        return None
    if mx['Status'] == 3:
        return 'такого домена нет'
    records = [a['data'] for a in mx.get('Answer', []) if a.get('type') == 15]
    if records:
        return 'домен отказался от почты' if all(r.split()[-1] == '.' for r in records) else ''
    a = await ask('A')
    if a is None or a.get('Status') != 0:
        return None
    return '' if a.get('Answer') else 'у домена нет ни почтового, ни обычного сервера'


async def telegram_exists(session: aiohttp.ClientSession, name: str) -> bool | None:
    try:
        async with session.get(f'https://t.me/{name}') as r:
            text = await r.text() if r.status == 200 else ''
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return None
    if 'tgme_page_title' in text:
        return True
    return False if re.search(r'og:title"\s+content="Telegram: Contact @', text) else None


async def outside(session: aiohttp.ClientSession, site: Site, cache: dict | None = None) -> list[Finding]:
    cache = {} if cache is None else cache
    mails, names = defaultdict(list), defaultdict(list)
    for page in site.pages:
        for a in page.links:
            if a.scheme == 'mailto':
                for e in EMAIL.findall(a.href[7:].split('?')[0]):
                    mails[e.lower()].append((page, a.raw, a.text))
            m = NAME.match(a.href)
            if m and m[1].lower() not in NOT_NAMES:
                names[m[1]].append((page, a.raw, a.text))
        for e in page.mails:
            mails[e].append((page, '', e))

    async def once(key: tuple, make) -> object:
        if key not in cache:
            cache[key] = asyncio.ensure_future(make())
        return await cache[key]

    found, silent = [], Counter()
    for mail, places in mails.items():
        domain = mail.split('@')[1]
        guest = all(LAW.search(p.title) for p, _, _ in places) and host_of('https://' + domain) != site.host
        if guest or re.match(r'(?:.+\.)?(?:example|test|localhost)(?:\.\w+)?$|x{3}', domain):
            continue                       # образец в подсказке, а не адрес компании
        why = await once(('mx', domain), lambda d=domain: mail_state(session, d))
        if why is None:
            silent[MAIL_DOMAIN.code] += 1
        elif why:
            page, raw, text = places[0]
            found.append(Finding(MAIL_DOMAIN, page.url, Side('На сайте', mail, raw or text), Side('Проверка', why), href=raw, text=clean(text) or mail, pages=len({p.url for p, _, _ in places})))
    for name, places in names.items():
        there = await once(('tg', name.lower()), lambda n=name: telegram_exists(session, n))
        if there is None:
            silent[TELEGRAM.code] += 1
        elif not there:
            page, raw, text = places[0]
            found.append(Finding(TELEGRAM, page.url, Side('В ссылке', '@' + name, raw), Side('Telegram', 'имени и фото нет'), sure=False,
                                 note='Страница t.me открывается пустой: так бывает, когда имя не занято или его сменили.', href=raw, text=text, pages=len({p.url for p, _, _ in places})))
    for code, n in silent.items():
        site.skipped[code] = f'внешний сервис не ответил, адресов: {n}'
    return found
