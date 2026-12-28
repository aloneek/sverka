import json
from unittest.mock import patch

import pytest

from conftest import play
from sverka.__main__ import main


def test_demo_is_offline_and_repeatable(tmp_path, capsys):
    with patch('sverka.__main__.session', side_effect=AssertionError), patch('sverka.browser.look', side_effect=AssertionError):
        for run in range(2):
            assert play(main(['--demo', '--out', str(tmp_path)])) == 0
            data = json.loads((tmp_path / 'sverka.json').read_text('utf-8'))
            assert data['site'] == 'belaya-vorona.example' and data['day'] == '2026-12-24'
            assert len(data['found']) == 15 and data['pages'] == 10 and data['closed'] == 1
            price = next(f for f in data['found'] if f['code'] == 'cena-poisk')
            assert price['right']['value'] == '3 200 ₽'
            assert set(data['skipped']) >= {'chisla', 'pochta-domen', 'telegram-net'}
            assert (tmp_path / 'zadachi.xlsx').is_file()
            assert 'выдуман' in (tmp_path / 'index.html').read_text('utf-8')
            if run:
                assert {item['state'] for item in data['found']} == {'осталось'}
    assert '15 расхождений' in capsys.readouterr().out


@pytest.mark.parametrize('args', [['--facts'], ['--model', 'http://model.example'], ['firma.example']])
def test_demo_cannot_trigger_network_operations(args):
    with pytest.raises(SystemExit), patch('sverka.__main__.session', side_effect=AssertionError):
        play(main(['--demo', *args]))
