"""Программа целиком, как её запускает человек."""
import json

import pytest
from conftest import files, play, serve
from sverka.__main__ import main, options


def run(*sites, folder, times=1):
    async def go():
        server, base = await serve(files)
        try:
            for _ in range(times):
                code = await main([*(s.format(base=base.rstrip('/')) for s in sites), '--out', str(folder), '--delay', '0', '--no-browser'])
            return code
        finally:
            await server.cleanup()
    return play(go())


def test_one_site(tmp_path, quiet, capsys):
    assert run('{base}', folder=tmp_path) == 0
    data = json.loads((tmp_path / 'sverka.json').read_text('utf-8'))
    assert len(data['found']) == 15 and 'chisla' in data['skipped'] and (tmp_path / 'index.html').exists() and (tmp_path / 'zadachi.xlsx').exists()
    assert '15 расхождений' in capsys.readouterr().out


def test_second_look_at_the_same_site_shows_no_news(tmp_path, quiet):
    assert run('{base}', folder=tmp_path, times=2) == 0
    assert {f['state'] for f in json.loads((tmp_path / 'sverka.json').read_text('utf-8'))['found']} == {'осталось'}
    assert 'Появилось с прошлой проверки' not in (tmp_path / 'index.html').read_text('utf-8')


def test_dead_site_is_not_a_clean_site(tmp_path, quiet, capsys):
    assert run('http://127.0.0.1:9', folder=tmp_path) == 1
    assert not (tmp_path / 'index.html').exists()
    assert 'Расхождений не нашлось' not in capsys.readouterr().out


def test_list_of_sites_gets_a_summary(tmp_path, quiet):
    assert run('{base}', 'http://localhost:9', folder=tmp_path) == 0
    page = (tmp_path / 'index.html').read_text('utf-8')
    assert page.index('127.0.0.1') < page.index('localhost'), 'сверху сайт, где больше важного'


def test_addresses(tmp_path):
    names = tmp_path / 'sites.txt'
    names.write_text('# мои\nfirma.ru\n\nhttps://firma.ru\n', 'utf-8')
    assert options(['--list', str(names)]).sites == ['https://firma.ru']
    with pytest.raises(SystemExit):
        options([])
