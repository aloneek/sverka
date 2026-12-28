"""Пересобрать пример как при первом запуске sverka --demo."""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sverka.demo import demo  # noqa: E402

if __name__ == '__main__':
    folder = ROOT / 'docs' / 'primer'
    data = asyncio.run(demo(folder, compare=False))
    print(data['summary'], folder / 'index.html')
