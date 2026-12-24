"""Вторая проверка глазами браузера: находка видна посетителю или её на лету исправляет скрипт. Заодно снимок места для отчёта."""
from __future__ import annotations

import asyncio
import zlib
from collections import defaultdict
from pathlib import Path

from .contacts import MAIL, TEL, same
from .model import Finding
from .page import EMAIL, clean, dialed, phones

SHUT = 'страница не открылась'
FIND = """async ([href, text]) => {
  const flat = s => (s || '').replace(/[\\s\\u00a0\\u00ad\\u2000-\\u200d\\u202f\\u2060\\u3000]+/g, ' ').trim();
  const seen = r => r.width > 2 && r.height > 2;
  const shown = e => { const s = getComputedStyle(e); return seen(e.getBoundingClientRect()) && s.visibility !== 'hidden' && +s.opacity > 0.05; };
  let el = null;
  if (href) {
    const all = [...document.querySelectorAll('a[href]')].filter(a => a.getAttribute('href').trim() === href);
    if (!all.length) return {state: 'нет в браузере'};
    el = all.find(a => shown(a) && flat(a.textContent) === flat(text)) || all.find(shown);
    if (!el) return {state: 'не видно', label: flat(all[0].textContent)};
  } else {
    const need = flat(text);
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
    while (walk.nextNode()) { const e = walk.currentNode;
      if (!['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE'].includes(e.tagName) && flat(e.textContent).includes(need) && shown(e)) el = e; }
    if (!el) return {state: flat(document.body.textContent).includes(need) ? 'не видно' : 'нет в браузере'};
  }
  document.querySelectorAll('[data-sverka]').forEach(e => e.remove());
  document.documentElement.style.scrollBehavior = 'auto';
  const wait = ms => new Promise(done => setTimeout(done, ms));
  let r;
  for (let i = 0; i < 6; i++) {                       // страница может дорисовываться и сдвигать место
    el.scrollIntoView({block: 'center', behavior: 'instant'});
    await wait(200);
    const now = el.getBoundingClientRect();
    if (r && Math.abs(now.y - r.y) < 2 && now.y >= 0 && now.bottom <= innerHeight + now.height) { r = now; break; }
    r = now;
  }
  const x = r.x + Math.min(r.width / 2, 60), y = r.y + Math.min(r.height / 2, 40);
  const top = document.elementFromPoint(x, y);
  const clear = !!top && (el.contains(top) || top.contains(el));
  const mark = document.createElement('div');         // рамка своим слоем: стили сайта её не перебьют и не обрежут
  mark.setAttribute('data-sverka', '');
  mark.style.cssText = `all: initial; display: block !important; position: fixed !important; box-sizing: border-box; pointer-events: none; z-index: 2147483647;
    left: ${r.x - 7}px; top: ${r.y - 7}px; width: ${r.width + 14}px; height: ${r.height + 14}px; border: 3px solid #c2321f !important`;
  document.documentElement.append(mark);
  return {state: clear || r.y >= 0 && r.y < innerHeight ? 'видно' : 'не видно', clear, label: flat(el.innerText || el.textContent), box: [r.x, r.y, r.width, r.height]};
}"""


async def look(found: list[Finding], folder: Path, *, limit: int = 12, together: int = 4) -> None:
    """Открывает страницы с находками и записывает, что увидел. Разметку и описание для поиска браузер не показывает: их не трогаем."""
    from playwright.async_api import Error, async_playwright

    by_page = defaultdict(list)
    for f in found:
        if f.href or f.text and f.kind.code not in ('cena-poisk', 'god-zagolovok'):
            by_page[f.url].append(f)
    if not by_page:
        return
    folder.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        chrome = await p.chromium.launch()
        context = await chrome.new_context(viewport={'width': 1200, 'height': 800}, locale='ru-RU')

        async def one(url: str, items: list[Finding], gate: asyncio.Semaphore) -> None:
            async with gate:
                tab = await context.new_page()
                try:
                    await tab.goto(url, wait_until='domcontentloaded', timeout=20000)
                    await tab.wait_for_timeout(1500)
                    for f in items:
                        got = await tab.evaluate(FIND, [f.href, f.text])
                        f.seen = got['state']
                        if f.kind is TEL and f.seen == 'видно':
                            f.seen = 'исправляется на лету' if any(same(dialed(f.href.split(':', 1)[1]), n) for n in phones(got['label'])) else 'видно'
                        if f.kind is MAIL and f.seen == 'видно' and f.right.value in [e.lower() for e in EMAIL.findall(got['label'])]:
                            f.seen = 'исправляется на лету'
                        if f.seen == 'видно' and got['clear']:
                            x, y, w, h = got['box']
                            left, top = max(0, min(x - 160, 1200 - 760)), max(0, min(y + min(h, 200) / 2 - 130, 800 - 260))
                            name = f'{zlib.crc32(repr(f.key).encode()):08x}.png'
                            await tab.screenshot(path=folder / name, clip={'x': left, 'y': top, 'width': 760, 'height': 260})
                            f.shot = f'{folder.name}/{name}'
                except Error:
                    for f in items:
                        f.seen = f.seen or SHUT
                finally:
                    await tab.close()

        queue = list(by_page.items())[:limit]
        for tabs in (together, 1):         # медленный сайт получает вторую попытку, уже без соседей
            gate = asyncio.Semaphore(tabs)
            await asyncio.gather(*(one(u, items, gate) for u, items in queue))
            queue = [(u, items) for u, items in queue if any(f.seen == SHUT for f in items)]
            for f in (f for _, items in queue for f in items if tabs > 1):
                f.seen = ''
        await chrome.close()


async def words(url: str) -> str:
    """Видимый текст страницы, которую рисует скрипт."""
    from playwright.async_api import Error, async_playwright

    async with async_playwright() as p:
        chrome = await p.chromium.launch()
        try:
            tab = await chrome.new_page(locale='ru-RU')
            await tab.goto(url, wait_until='domcontentloaded', timeout=30000)
            await tab.wait_for_timeout(4000)
            return await tab.inner_text('body')
        except Error as e:
            raise OSError(e.message.splitlines()[0]) from e
        finally:
            await chrome.close()


def settled(found: list[Finding]) -> list[Finding]:
    """Что исправляет скрипт или чего нет в браузере, в отчёт не попадает. Скрытое остаётся с пометкой."""
    return [f for f in found if f.seen not in ('исправляется на лету', 'нет в браузере')]
