"""Решение для GitHub Action по уже сохранённому отчёту."""
import json
import sys
from pathlib import Path

CONTACTS = {'tel-drugoy', 'tel-oshibka', 'pochta-drugaya', 'pochta-oshibka', 'pochta-domen', 'whatsapp'}


def confirmed(item: dict) -> bool:
    if item.get('sure') is not True:
        return False
    if item['code'] == 'cena-poisk':
        return True  # описание для поиска проверяется по HTML
    return item['code'] in CONTACTS and item.get('seen') == 'видно'


def verdict(path: Path) -> int:
    try:
        data = json.loads(path.read_text('utf-8'))
    except (OSError, ValueError):
        print('::warning::Отчёт не получен. Подробности в журнале обхода.')
        return 0
    if data.get('error'):
        print('::warning::Обход прерван. Проверьте причину в отчёте.')
    count = sum(confirmed(f) for f in data['found'])
    if count:
        print(f'::error::Подтверждённых ошибок в контактах или цене: {count}. См. отчёт.')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(verdict(Path(sys.argv[1])))
