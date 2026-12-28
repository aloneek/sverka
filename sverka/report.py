"""Отчёт: страница, которую можно переслать клиенту, таблица задач и данные для следующей сверки."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

import jinja2
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import claims, contacts, expired, leftovers, outside
from .claims import plural
from .crawl import tidy
from .expired import facts
from .model import Finding, Kind, Site
from .page import host_of

KINDS = [k for m in (contacts, outside, claims, leftovers, expired) for k in vars(m).values() if isinstance(k, Kind)]
KINDS = list(dict.fromkeys(KINDS))
GROUPS = list(dict.fromkeys(k.group for k in KINDS))
CLEAN = {'tel-pages': 'Телефоны в шапке и подвале', 'mail-pages': 'Почта в шапке и подвале',
         'tel-drugoy': 'Телефон на экране и в ссылке', 'tel-oshibka': 'Запись номеров в ссылках', 'pochta-drugaya': 'Почта на экране и в ссылке', 'pochta-oshibka': 'Запись адресов почты',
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


def identity(item: dict) -> str:
    """У одной задачи может меняться первая страница, возраст скидки или текущий год."""
    code = item['code']
    left, right = item['left']['value'], item['right']['value']
    if code in ('srok', 'god-podval', 'god-zagolovok', 'razmetka-tel'):
        right = ''
    elif code == 'stazh':
        right = right.split(',')[0]
    if code in ('tel-pages', 'mail-pages'):
        left = item['left']['label'] + left
    key = [host_of(item['url']), code, left, right]
    return hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()[:24]


def evidence(item: dict) -> set[str]:
    urls = set(item.get('urls') or [item['url']])
    urls.update(item.get('evidence', []))
    for side in ('left', 'right'):
        url = item[side].get('url')
        if url and host_of(url) == host_of(item['url']):
            urls.add(url)
    return urls


def compare(now: list[dict], before: list[dict] | None) -> list[dict]:
    """Отсутствие в новом отчёте ещё не доказывает исправление."""
    for item in now:
        if 'url' in item:
            item['id'] = identity(item)
            item['evidence'] = sorted(evidence(item))
    if before is None:
        return []
    old = {}
    for previous in before:
        key = previous.get('id') or identity(previous)
        old[key] = dict(previous, id=key, evidence=sorted(evidence(previous)))
    for item in now:
        previous = old.pop(item['id'], None)
        item['state'] = 'осталось' if previous else 'новое'
        if previous:
            # При частичном обходе нельзя забывать остальные места той же ошибки.
            item['evidence'] = sorted(set(item['evidence']) | set(previous['evidence']))
    return list(old.values())


def checked_again(site: Site, item: dict, checked: set[str]) -> bool:
    if site.error or item['code'] in site.skipped or not checked.issuperset(item['evidence']):
        return False
    if item['code'] in ('bitaya', 'bitaya-politika'):
        # Страницу со ссылкой могли открыть, а до самой ссылки не дойти.
        target = item['right']['value'].partition(', ')[2]
        if target not in checked and any(tidy(a.url) == target for a in site.page(item['url']).links):
            return False
    return True


def changes(site: Site, items: list[dict], before: list[dict] | None) -> tuple[list, list]:
    checked = {p.url for p in site.pages}
    if before and any(host_of(f['url']) != site.host for f in before):
        before = None
    fixed, unchecked = [], []
    for item in compare(items, before):
        if not checked_again(site, item, checked):
            item['state'] = 'не перепроверено'
            unchecked.append(item)
        else:
            item['state'] = 'исправлено'
            fixed.append(item)
    return fixed, unchecked


def previous_run(path: Path, site: Site) -> list[dict] | None:
    if not path.exists():
        return None
    data = json.loads(path.read_text('utf-8'))
    if data['site'] != site.host or data.get('port') != urlsplit(site.base).port:
        return None
    return data['found'] + data.get('unchecked', [])


def stack(items: list[dict]) -> list[tuple[dict, list[dict]]]:
    """Сорок битых ссылок это одна задача: первая показана целиком, остальные списком под ней."""
    kinds: dict[str, list[dict]] = {}
    for f in items:
        kinds.setdefault(f['code'], []).append(f)
    return [pair for same in kinds.values() for pair in ([(f, []) for f in same] if len(same) < 4 else [(same[0], same[1:])])]


def write(site: Site, found: list[Finding], folder: Path, *, before: list[dict] | None = None, intro: str = '', history: bool = True) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    if history and before is None:
        before = previous_run(folder / 'sverka.json', site)
    items = [f.as_dict() for f in found]
    fixed, unchecked = changes(site, items, before)
    message = summary(items) if items or not (site.error or unchecked or site.limited) else ''
    if site.error:
        message = f'{site.error} {message}'.strip()
    elif site.limited:
        message = f'Проверена только часть сайта. {message}'.strip()
    if unchecked:
        message += f' Не перепроверено: {len(unchecked)}.'
    data = {'site': site.host, 'port': urlsplit(site.base).port, 'day': site.today.isoformat(),
            'pages': len(site.pages), 'checked': [p.url for p in site.pages], 'limited': site.limited,
            'closed': site.closed, 'skipped': site.skipped, 'error': site.error, 'summary': message.strip(),
            'found': items, 'fixed': fixed, 'unchecked': unchecked}
    # Один и тот же текст для JSON, HTML и Excel, включая фразы с чужого сайта.
    payload = json.dumps(data, ensure_ascii=False, indent=1).replace(chr(0x2014), '–')
    data = json.loads(payload)
    items, fixed, unchecked = data['found'], data['fixed'], data['unchecked']
    tasks(items + unchecked, folder / 'zadachi.xlsx', before)
    items = [dict(f) for f in items]
    for f in items:
        shot = folder / f['shot'] if f['shot'] else None
        f['image'] = 'data:image/png;base64,' + base64.b64encode(shot.read_bytes()).decode() if shot and shot.exists() else ''
    env = jinja2.Environment(loader=jinja2.PackageLoader('sverka'), autoescape=True, trim_blocks=True, lstrip_blocks=True)
    env.filters |= {'address': address, 'pages': lambda n: plural(n, ('страница', 'страницы', 'страниц'))}
    bad = {f['code'] for f in items + unchecked}
    page = env.get_template('report.html.j2').render(
        host=unhost(site.host), day=site.today.strftime('%d.%m.%Y'), pages=len(site.pages), limited=site.limited, closed=site.closed, summary=data['summary'], intro=intro, unchecked=unchecked, error=site.error,
        groups=[(g, stack(sub)) for g in GROUPS if (sub := [f for f in items if f['group'] == g])], fixed=fixed, facts=len(facts()),
        clean=[t for code, t in CLEAN.items() if code not in bad and code not in site.skipped], skipped=[(CLEAN[code], why) for code, why in site.skipped.items()])
    (folder / 'index.html').write_text(page.replace(chr(0x2014), '–'), 'utf-8')
    (folder / 'sverka.json').write_text(payload, 'utf-8')
    return data


def unhost(host: str) -> str:
    try:
        return host.encode().decode('idna')
    except UnicodeError:
        return host


def statuses(path: Path, before: list[dict] | None) -> dict[str, str]:
    if not path.exists() or not before:
        return {}
    # Старые таблицы без ID сопоставляем по значениям, даже если строки сортировали.
    legacy = {(f['title'], f['left']['value'], f['right']['value'], f['url']): identity(f) for f in before}
    book = load_workbook(path, read_only=True)
    try:
        result = {}
        for row in book.active.iter_rows(min_row=2, values_only=True):
            if len(row) >= 10 and row[9]:
                key = row[11] if len(row) >= 12 else legacy.get(row[2:6])
                if key:
                    result[key] = str(row[9]).replace(chr(0x2014), '–')
        return result
    finally:
        book.close()


def tasks(items: list[dict], path: Path, before: list[dict] | None = None) -> None:
    saved = statuses(path, before)
    book = Workbook()
    sheet = book.active
    sheet.title = 'Что исправить'
    head = ['№', 'Важность', 'Что не сходится', 'Одно', 'Другое', 'Страница', 'Ещё страниц', 'Что сделать', 'Кто решает', 'Статус', 'Сверка', 'ID']
    sheet.append(head)
    for i, f in enumerate(items, 1):
        sheet.append([i, {3: 'высокая', 2: 'средняя', 1: 'низкая'}[f['weight']], f['title'], f['left']['value'], f['right']['value'], f['url'], f['pages'] - 1,
                      f['fix'], 'можно править' if f['sure'] else 'спросить владельца', saved.get(f['id'], 'новое'), f.get('state', ''), f['id']])
        for cell in sheet[i + 1][2:]:
            if isinstance(cell.value, str):
                cell.data_type = 's'       # текст с чужого сайта не должен стать формулой
        sheet.cell(i + 1, 6).hyperlink = f['url']
    for cell in sheet[1]:
        cell.font, cell.fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='17201D')
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical='top')
    for i, width in enumerate((5, 11, 34, 34, 34, 40, 9, 40, 19, 14, 21), 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    choice = DataValidation(type='list', formula1='"новое,в работе,исправлено,так и надо"', allow_blank=False)
    sheet.add_data_validation(choice)
    choice.add(f'J2:J{max(2, len(items) + 1)}')
    sheet.freeze_panes, sheet.auto_filter.ref = 'A2', f'A1:L{max(2, len(items) + 1)}'
    sheet.column_dimensions['L'].hidden = True
    temp = path.with_suffix('.tmp.xlsx')
    book.save(temp)
    temp.replace(path)

