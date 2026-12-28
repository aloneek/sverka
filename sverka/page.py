"""Разбор страницы: видимый текст по блокам, ссылки с их подписью, разметка для поисковиков."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import cached_property
from urllib.parse import unquote, urljoin, urlsplit

import lxml.html
from lxml import etree

BLOCK = frozenset('''address article aside blockquote br button dd details div dl dt fieldset figcaption figure footer
form h1 h2 h3 h4 h5 h6 header hr label legend li main nav ol option p pre section select summary table tbody td tfoot
th thead title tr ul'''.split())
DROP = '//script|//style|//noscript|//template|//svg|//iframe|//object|//textarea'
DATA = re.compile(r'"\s*:\s*["\[{\d].*"\s*:')          # строка с данными скрипта, а не текст для человека
SPACE = re.compile(r'[\s\u00a0\u00ad\u2000-\u200d\u202f\u205f\u2060\u3000\ufeff]+')
EMAIL = re.compile(r'(?<![a-z0-9_.+-])[a-z0-9_+-](?:[a-z0-9_.+-]*[a-z0-9_+-])?@[a-zа-яё0-9](?:[a-zа-яё0-9-]*[a-zа-яё0-9])?(?:\.[a-zа-яё0-9-]+)*\.[a-zа-яё]{2,}', re.I)
EXAMPLE = re.compile(r'\b(?:вида|например|типа|формата|вроде)[\s:,«("]*$', re.I)
PHONE = re.compile(r'(?<![\d+])(?:\+\s?|\()?(?:\d[\s().\-‑–/]{0,3}){9,14}\d(?!\d)')
PRICE = re.compile(r'(?:\b(от|до)\s*)?(?<![\d.,])(\d{1,3}(?:[ .]\d{3})+|\d{3,8}|\d{1,3}(?=\s*тыс))(?:,\d\d)?\s*(тыс\.?|т\.)?\s*(?:₽|руб\b|руб\.|рублей|рубля|р\.)', re.I)


def clean(text: str | None) -> str:
    """Все виды пробелов в один обычный."""
    return SPACE.sub(' ', text or '').strip()


def digits(text: str | None) -> str:
    return re.sub(r'\D', '', text or '')


def phones(text: str) -> list[str]:
    """Телефоны в тексте как цифры с кодом страны. ИНН, даты и счета сюда не попадают."""
    found = []
    for m in PHONE.finditer(text):
        raw, d = m[0], digits(m[0])
        if raw.startswith('+') and len(d) >= 10 or len(d) == 11 and d[0] in '78' or re.match(r'\(\d{3,5}\)', raw) and len(d) == 10:
            number = dialed(raw)
            found.append(number[:11] if number[0] == '7' else number)   # «+7 495 1234567 8 800…»: второй номер приклеился
    return found


def main_number(raw: str) -> str:
    """Добавочный номер и параметры tel: не входят в основной номер."""
    return re.split(r'[,;?]|доб|ext', raw, maxsplit=1, flags=re.I)[0].strip()


def dialed(raw: str) -> str:
    """Что на самом деле наберёт телефон. Плюс впереди отменяет привычную замену 8 на 7."""
    raw = main_number(raw)
    d = digits(raw)
    if raw.startswith('+'):
        return d
    if len(d) == 11 and d[0] == '8':
        return '7' + d[1:]
    return '7' + d if len(d) == 10 else d


def pretty(number: str) -> str:
    n = number
    return f'+7 {n[1:4]} {n[4:7]}-{n[7:9]}-{n[9:]}' if len(n) == 11 and n[0] == '7' else f'+{n}'


NOT_PRICE = re.compile(r'бюджет\D{0,16}$|штраф|коап|\b(?:экономи[ияю]|расход(?:а|ы|ов|е|у)?\b|выручк|оборот|зарплат|оклад)[^₽]{0,60}$', re.I)


def prices(text: str) -> list[tuple[str, int]]:
    """Цены в рублях: ('от', 42000). Приставка пустая, если её нет. Рекламный бюджет, штраф или экономия это не цена услуги."""
    out, text = [], clean(text)
    for m in PRICE.finditer(text):
        if NOT_PRICE.search(text[max(0, m.start() - 300):m.start()]):
            continue
        value = int(digits(m[2])) * (1000 if m[3] else 1)
        out.append(((m[1] or '').lower(), value))
    return out


def is_frame(el: lxml.html.HtmlElement) -> str:
    """Шапка, меню или подвал: по тегу или по имени класса. Пустая строка, если это обычный блок."""
    if el.tag in ('html', 'body', 'main'):
        return ''
    name = f'{el.get("class", "")} {el.get("id", "")}'.lower()
    if el.tag == 'footer' or re.search(r'(?:^|\s)(?:site-|page-|b-|l-|t-)?(?:footer|podval)', name):
        return 'подвал'
    return 'шапка' if el.tag in ('header', 'nav') or re.search(r'(?:^|\s)(?:site-|page-|b-|l-|t-)?(?:header|topbar|shapka)', name) else ''


def host_of(url: str) -> str:
    """Имя сайта для сравнения: без www, кириллица и punycode сводятся к одному виду."""
    try:
        host = (urlsplit(url).hostname or '').lower().removeprefix('www.')
    except ValueError:
        return ''
    try:
        return host.encode('idna').decode() if not host.isascii() else host
    except UnicodeError:
        return host


@dataclass(eq=False)
class Link:
    raw: str
    url: str
    text: str
    zone: str
    element: lxml.html.HtmlElement = field(repr=False)

    @property
    def href(self) -> str:
        return unquote(self.raw)

    @property
    def scheme(self) -> str:
        return self.href.split(':', 1)[0].lower() if re.match(r'[a-z]+:', self.href, re.I) else ''

    @cached_property
    def card(self) -> str:
        """Текст карточки вокруг ссылки: поднимаемся, пока в блоке нет других адресов."""
        box = self.element
        for parent in self.element.iterancestors():
            others = {(a.get('href') or '').strip() for a in parent.iter('a')} - {self.raw, ''}
            text = clean(' '.join(parent.itertext()))
            if others or len(text) > 600:
                break
            box = parent
        return clean(' '.join(box.itertext()))


class Page:
    """Одна страница. Исходник остаётся в html: по нему проверяется, что цитата настоящая."""

    def __init__(self, url: str, html: str, source: str | None = None):
        self.url, self.html, self.source = url, html, source
        raw = re.sub(r'^\s*<\?xml[^>]*\?>', '', html)
        try:
            self.root = lxml.html.document_fromstring(raw)
        except (etree.ParserError, ValueError):
            self.root = lxml.html.document_fromstring('<html><body></body></html>')
        self.markup = [s.text or '' for s in self.root.xpath('//script[@type="application/ld+json"]')]
        self.title = clean(self.root.findtext('.//title'))
        self.description = clean(' '.join(self.root.xpath('//meta[translate(@name,"DESCRIPTION","description")="description"]/@content')))
        self.live_template = bool(re.search(r'\bv-(?:if|for|bind|cloak)\b|\bng-(?:app|controller|if|repeat)\b|\bx-(?:data|text)\b|createApp\(|new Vue\(', html))
        for el in self.root.xpath(DROP):
            if el.getparent() is not None:
                el.drop_tree()

    @cached_property
    def lines(self) -> list[str]:
        """Видимый текст: одна строка на блок, чтобы цитата не склеивалась из соседних."""
        return self._lines()

    @cached_property
    def main(self) -> str:
        """Текст без шапки, меню и подвала: только то, ради чего страница существует."""
        return '\n'.join(self._lines(frame=False))

    def _lines(self, frame: bool = True) -> list[str]:
        out: list[str] = []
        buf: list[str] = []

        def flush() -> None:
            line = clean(''.join(buf))
            buf.clear()
            if line and not DATA.search(line):
                out.append(line)

        body = self.root.find('.//body')
        root = self.root if body is None else body
        walk = etree.iterwalk(root, events=('start', 'end', 'comment', 'pi'))
        for event, el in walk:
            if event == 'start' and not frame and el is not root and is_frame(el):
                walk.skip_subtree()
            elif event == 'start':
                if el.tag in BLOCK:
                    flush()
                buf.append(el.text or '')
            else:
                if event == 'end' and el.tag in BLOCK:
                    flush()
                if el is not root:
                    buf.append(el.tail or '')
        flush()
        return out

    @cached_property
    def text(self) -> str:
        return '\n'.join(self.lines)

    @cached_property
    def links(self) -> list[Link]:
        base = self.root.xpath('string(//base/@href)') or self.url
        base = urljoin(self.url, base)
        out = []
        for a in self.root.iter('a'):
            href = (a.get('href') or '').strip()
            if not href:
                continue
            try:
                url = urljoin(base, href)
            except ValueError:
                url = href
            label = clean(' '.join(a.itertext()))      # соседние блоки не склеиваются: «Почта» и адрес рядом это два слова
            out.append(Link(href, url, label, self._zone(a), a))
        return out

    @staticmethod
    def _zone(el: lxml.html.HtmlElement) -> str:
        return next((zone for up in el.iterancestors() if (zone := is_frame(up))), 'текст')

    @cached_property
    def structured(self) -> list[dict]:
        """Все узлы JSON-LD одним списком: так их читают поисковики и ИИ-помощники."""
        nodes: list[dict] = []

        def walk(x) -> None:
            if isinstance(x, dict):
                nodes.append(x)
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)

        for raw in self.markup:
            try:
                walk(json.loads(raw.strip(), strict=False))
            except (ValueError, RecursionError):
                continue
        return nodes

    def has(self, quote: str) -> bool:
        """Есть ли цитата на странице дословно: в тексте, в заголовке, в описании или в исходнике. Пробелы не считаются."""
        q = SPACE.sub('', quote)
        return bool(q) and any(q in place for place in self._solid) or bool(quote) and quote in self.html

    @cached_property
    def _solid(self) -> tuple[str, ...]:
        return tuple(SPACE.sub('', s) for s in (self.text, self.title, self.description))

    @cached_property
    def mails(self) -> list[str]:
        """Адреса почты, которые видит человек."""
        return [m[0].lower() for line in self.root.itertext() for m in EMAIL.finditer(line) if not EXAMPLE.search(line[:m.start()])]
