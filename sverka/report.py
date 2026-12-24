"""Отчёт: страница, которую можно переслать клиенту, таблица задач и данные для следующей сверки."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

import jinja2
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import claims, contacts, expired, leftovers, outside
from .claims import plural
from .expired import facts
from .model import Finding, Kind, Site

KINDS = [k for m in (contacts, outside, claims, leftovers, expired) for k in vars(m).values() if isinstance(k, Kind)]
KINDS = list(dict.fromkeys(KINDS))
GROUPS = list(dict.fromkeys(k.group for k in KINDS))
CLEAN = {'tel-drugoy': 'Телефон на экране и в ссылке', 'tel-oshibka': 'Запись номеров в ссылках', 'pochta-drugaya': 'Почта на экране и в ссылке', 'pochta-oshibka': 'Запись адресов почты',
         'whatsapp': 'Ссылки WhatsApp', 'soc-koren': 'Значки соцсетей', 'razmetka-tel': 'Телефон в разметке для поисковиков', 'pochta-domen': 'Домен почты принимает письма', 'telegram-net': 'Имена в Telegram',
         'cena-poisk': 'Цена в описании для поиска', 'cena-kartochka': 'Цены в карточках и на страницах услуг', 'stazh': 'Стаж и год основания', 'chisla': 'Числа о компании',
         'zaglushka': 'Заглушки', 'test-ssylka': 'Ссылки на тестовые адреса', 'bitaya': 'Внутренние ссылки', 'bitaya-politika': 'Документ о персональных данных', 'politika': 'Адрес сайта в политике', 'rekvizity': 'Контрольные цифры ИНН и ОГРН',
         'srok': 'Сроки акций', 'god-zagolovok': 'Год в заголовках', 'god-podval': 'Год в подвале', 'schetchik': 'Старый счётчик Google', 'fakt': 'База отменённых фактов'}


def address(url: str) -> str:
    p = urlsplit(url)
    return unquote((p.hostname or '') + p.path).rstrip('/') or url


def summary(items: list[dict]) -> str:
    if not items:
        return 'Расхождений не нашлось.'
    n = len(items)
    heavy = sum(f['weight'] == 3 and f['sure'] for f in items)
    ask = sum(not f['sure'] for f in items)
    text = f'{n} {plural(n, ("расхождение", "расхождения", "расхождений"))}.'
    if heavy:
        text += f' Из-за {"него" if n == 1 else "них"} теряются обращения или грозит штраф.' if heavy == n else f' {heavy} {plural(heavy, ("важное", "важных", "важных"))}: из-за {"него" if heavy == 1 else "них"} теряются обращения или грозит штраф.'
    if ask:
        text += f' По {ask} нужен ответ владельца сайта.' if ask < n else ' По каждому нужен ответ владельца сайта.'
    return text


def compare(now: list[dict], before: list[dict] | None) -> list[dict]:
    """Помечает новое и возвращает то, что с прошлого раза исправили."""
    if before is None:
        return []
    key = lambda f: (f['code'], f['left']['value'], f['right']['value'])
    old, new = {key(f) for f in before}, {key(f) for f in now}
    for f in now:
        f['state'] = 'осталось' if key(f) in old else 'новое'
    return [f for f in before if key(f) not in new]


def stack(items: list[dict]) -> list[tuple[dict, list[dict]]]:
    """Сорок битых ссылок это одна задача: первая показана целиком, остальные списком под ней."""
    kinds: dict[str, list[dict]] = {}
    for f in items:
        kinds.setdefault(f['code'], []).append(f)
    return [pair for same in kinds.values() for pair in ([(f, []) for f in same] if len(same) < 4 else [(same[0], same[1:])])]


def write(site: Site, found: list[Finding], folder: Path, *, before: list[dict] | None = None, intro: str = '') -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    items = [f.as_dict() for f in found]
    fixed = compare(items, before)
    data = {'site': site.host, 'day': site.today.isoformat(), 'pages': len(site.pages), 'limited': site.limited, 'closed': site.closed, 'skipped': site.skipped, 'found': items}
    (folder / 'sverka.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), 'utf-8')
    for f in items:
        shot = folder / f['shot'] if f['shot'] else None
        f['image'] = 'data:image/png;base64,' + base64.b64encode(shot.read_bytes()).decode() if shot and shot.exists() else ''
    env = jinja2.Environment(loader=jinja2.PackageLoader('sverka'), autoescape=True, trim_blocks=True, lstrip_blocks=True)
    env.filters |= {'address': address, 'pages': lambda n: plural(n, ('страница', 'страницы', 'страниц'))}
    bad = {f['code'] for f in items}
    page = env.get_template('report.html.j2').render(
        host=unhost(site.host), day=site.today.strftime('%d.%m.%Y'), pages=len(site.pages), limited=site.limited, closed=site.closed, summary=summary(items), intro=intro,
        groups=[(g, stack(sub)) for g in GROUPS if (sub := [f for f in items if f['group'] == g])], fixed=fixed, facts=len(facts()),
        clean=[t for code, t in CLEAN.items() if code not in bad and code not in site.skipped], skipped=[(CLEAN[code], why) for code, why in site.skipped.items()])
    (folder / 'index.html').write_text(page, 'utf-8')
    tasks(items, folder / 'zadachi.xlsx')
    return data


def unhost(host: str) -> str:
    try:
        return host.encode().decode('idna')
    except UnicodeError:
        return host


def tasks(items: list[dict], path: Path) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = 'Что исправить'
    head = ['№', 'Важность', 'Что не сходится', 'Одно', 'Другое', 'Страница', 'Ещё страниц', 'Что сделать', 'Кто решает', 'Статус']
    sheet.append(head)
    for i, f in enumerate(items, 1):
        sheet.append([i, {3: 'высокая', 2: 'средняя', 1: 'низкая'}[f['weight']], f['title'], f['left']['value'], f['right']['value'], f['url'], f['pages'] - 1,
                      f['fix'], 'можно править' if f['sure'] else 'спросить владельца', 'новое'])
        for cell in sheet[i + 1][2:]:
            if isinstance(cell.value, str):
                cell.data_type = 's'       # текст с чужого сайта не должен стать формулой
        sheet.cell(i + 1, 6).hyperlink = f['url']
    for cell in sheet[1]:
        cell.font, cell.fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='17201D')
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical='top')
    for i, width in enumerate((5, 11, 34, 34, 34, 40, 9, 40, 19, 14), 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    choice = DataValidation(type='list', formula1='"новое,в работе,исправлено,так и надо"', allow_blank=False)
    sheet.add_data_validation(choice)
    choice.add(f'J2:J{max(2, len(items) + 1)}')
    sheet.freeze_panes, sheet.auto_filter.ref = 'A2', f'A1:J{max(2, len(items) + 1)}'
    book.save(path)

