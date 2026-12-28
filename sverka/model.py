"""Из чего состоит результат: сайт, находка и две стороны, которые не сошлись."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .page import Page, host_of


@dataclass(frozen=True)
class Kind:
    """Вид ошибки. weight: 3 теряются обращения или грозит штраф, 2 страдает доверие, 1 порядок."""
    code: str
    title: str
    group: str
    weight: int
    why: str
    fix: str


@dataclass
class Side:
    """Одна из двух сторон: что написано и где. quote обязана быть на странице дословно."""
    label: str
    value: str
    quote: str = ''
    url: str = ''


@dataclass
class Finding:
    kind: Kind
    url: str
    left: Side
    right: Side
    sure: bool = True          # False: по странице не решить, нужен ответ владельца
    note: str = ''
    href: str = ''             # по чему искать место в браузере: ссылка или кусок текста
    text: str = ''
    pages: int = 1
    seen: str = ''             # что показал браузер: «видно», «не видно», «исправляется на лету»
    shot: str = ''
    title: str = ''
    urls: set[str] = field(default_factory=set)  # все страницы, где встретилась находка
    evidence: set[str] = field(default_factory=set)  # страницы для сравнения

    @property
    def key(self) -> tuple:
        return self.kind.code, self.left.value, self.right.value, self.left.label if self.evidence else ''

    def as_dict(self) -> dict:
        side = lambda s: {'label': s.label, 'value': s.value, 'url': s.url or self.url}
        return {'evidence': sorted(self.evidence), 'urls': sorted(self.urls or {self.url}), 'code': self.kind.code, 'title': self.title or self.kind.title, 'group': self.kind.group,
                'weight': self.kind.weight, 'sure': self.sure, 'url': self.url, 'pages': self.pages,
                'left': side(self.left), 'right': side(self.right), 'note': self.note if self.kind.fix else '', 'seen': self.seen,
                'why': self.kind.why, 'fix': self.kind.fix or self.note, 'shot': self.shot}


@dataclass
class Broken:
    """Ссылка, по которой страницы нет."""
    url: str
    status: int
    source: str
    text: str
    zone: str
    raw: str


@dataclass
class Site:
    base: str
    pages: list[Page]
    broken: list[Broken] = field(default_factory=list)
    today: date = field(default_factory=date.today)
    limited: bool = False      # обход остановлен пределом, на сайте есть ещё страницы
    closed: int = 0            # сколько адресов закрыл robots.txt
    error: str = ''
    skipped: dict[str, str] = field(default_factory=dict)     # что не проверено и почему: в отчёте это не «всё в порядке»

    @property
    def host(self) -> str:
        return host_of(self.pages[0].url if self.pages else self.base)

    def page(self, url: str) -> Page | None:
        if not hasattr(self, '_index'):
            self._index = {p.url.split('#')[0].rstrip('/'): p for p in self.pages}
        return self._index.get(url.split('#')[0].rstrip('/'))
