"""Offline tests for bitches.py ($bitches). No IRC."""

import importlib.util
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _install_shim():
    if 'sopel' in sys.modules and hasattr(sys.modules['sopel'], 'module'):
        return
    ibot_root = Path(os.environ['IBOT_ROOT']) if os.environ.get('IBOT_ROOT') else ROOT.parent / 'ibot'
    sys.path.insert(0, str(ibot_root))
    from ibot.loader import install_sopel_shim
    install_sopel_shim()


@pytest.fixture
def bitches():
    _install_shim()
    spec = importlib.util.spec_from_file_location('bitches_plugin_test', ROOT / 'bitches.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules['bitches_plugin_test'] = module
    spec.loader.exec_module(module)
    module._last_used.clear()
    module._last_reply.clear()
    return module


class _Bot:
    def __init__(self):
        self.nick = 'glitchy'
        self.said = []
        self.actions = []

    def say(self, text, dest=None):
        self.said.append((text, dest))

    def action(self, text, dest=None):
        self.actions.append((text, dest))


class _Trig:
    def __init__(self, nick, args=None, sender='#chan'):
        self.nick = nick
        self.sender = sender
        self._args = args

    def group(self, index=0):
        if index == 2:
            return self._args
        return ''


def test_commands_registered(bitches):
    assert list(bitches.bitches._commands) == ['bitches', 'bitch']


def test_no_command_collisions(bitches):
    others = set()
    for path in sorted(ROOT.glob('*.py')):
        if path.name == 'bitches.py':
            continue
        src = path.read_text(encoding='utf-8', errors='replace')
        for m in re.finditer(r'@\w+(?:\.\w+)*\.(?:commands?|nickname_commands)\(((?:[^()]|\([^()]*\))*)\)', src):
            others.update(n.lower() for n in re.findall(r"""['"]([^'"]+)['"]""", m.group(1)))
    assert not ({'bitches', 'bitch'} & others)


def test_reply_pool_is_varied_and_formatted(bitches):
    assert len(bitches.REPLIES) >= 18
    assert len(set(bitches.REPLIES)) == len(bitches.REPLIES)
    assert {kind for kind, _t in bitches.REPLIES} == {'me', 'say'}
    blob = ' '.join(t for _k, t in bitches.REPLIES)
    assert 'Gone in 60 Seconds' in blob
    assert 'Bobbert Sr.' in blob
    assert 'radar' in blob and 'audit' in blob
    for choice in bitches.REPLIES:
        for _ in range(20):
            kind, text = bitches.build_reply('Syndus', 'End3r', choice)
            assert kind in ('me', 'say')
            assert '{' not in text and '}' not in text
            assert 'Syndus' in text


def test_self_and_target(bitches):
    bot = _Bot()
    bitches.bitches(bot, _Trig('Syndus'))
    out = bot.said + bot.actions
    assert len(out) == 1
    assert 'Syndus' in out[0][0]
    assert out[0][1] == '#chan'

    bitches._last_used.clear()  # same user twice would hit the cooldown
    bot = _Bot()
    bitches.bitches(bot, _Trig('Syndus', 'End3r'))
    out = bot.said + bot.actions
    assert len(out) == 1
    assert 'End3r' in out[0][0]


def test_cooldown_per_user(bitches):
    bot = _Bot()
    bitches.bitches(bot, _Trig('Syndus'))
    bitches.bitches(bot, _Trig('Syndus'))
    assert len(bot.said) + len(bot.actions) == 1
    bitches.bitches(bot, _Trig('Other'))
    assert len(bot.said) + len(bot.actions) == 2


def test_counts_span_zero_to_huge(bitches, monkeypatch):
    values = iter([0.05, 0.3, 0.7, 0.95])
    monkeypatch.setattr(bitches.random, 'random', lambda: next(values))
    assert bitches._count() == 0
    assert 1 <= bitches._count() <= 20
    assert 21 <= bitches._count() <= 500
    assert 501 <= bitches._count() <= 1000000
