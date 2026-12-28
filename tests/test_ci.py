import json

import pytest

from sverka.ci import verdict


@pytest.mark.parametrize('code, sure, seen, fails', [
    ('tel-drugoy', True, 'видно', True),
    ('pochta-oshibka', True, 'видно', True),
    ('whatsapp', True, 'не видно', False),
    ('tel-drugoy', True, 'страница не открылась', False),
    ('tel-oshibka', True, '', False),
    ('pochta-domen', False, 'видно', False),
    ('tel-pages', False, 'видно', False),
    ('cena-poisk', True, '', True),
    ('cena-poisk', False, '', False),
    ('cena-kartochka', False, 'видно', False),
    ('bitaya-politika', True, 'видно', False),
    ('god-podval', True, 'видно', False),
])
def test_gate(tmp_path, code, sure, seen, fails):
    path = tmp_path / 'sverka.json'
    finding = {'code': code, 'sure': sure, 'seen': seen}
    path.write_text(json.dumps({'found': [finding]}), 'utf-8')
    assert verdict(path) == int(fails)


def test_missing_or_interrupted_report_warns(tmp_path, capsys):
    path = tmp_path / 'sverka.json'
    assert verdict(path) == 0 and '::warning::' in capsys.readouterr().out
    path.write_text(json.dumps({'found': [], 'error': '429'}), 'utf-8')
    assert verdict(path) == 0 and '::warning::' in capsys.readouterr().out
