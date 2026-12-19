"""Offline tests for quickdraw.py."""
import importlib.util
import os
import re
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _install_shim():
    if 'sopel' in sys.modules and hasattr(sys.modules['sopel'], 'plugin'):
        return
    ibot_root = Path(os.environ['IBOT_ROOT']) if os.environ.get('IBOT_ROOT') else ROOT.parent / 'ibot'
    sys.path.insert(0, str(ibot_root))
    from ibot.loader import install_sopel_shim
    install_sopel_shim()


def _strip(t):
    return re.sub(r'\x03\d{1,2}(?:,\d{1,2})?', '', t).replace('\x02', '').replace('\x0f', '')


@pytest.fixture
def qd(tmp_path):
    _install_shim()
    spec = importlib.util.spec_from_file_location('quickdraw_plugin_test', ROOT / 'quickdraw.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.DB_PATH = str(tmp_path / 'quickdraw.db')
    m._rounds.clear()
    m._cooldowns.clear()
    yield m
    m.shutdown(None)


class Bot:
    def __init__(self):
        self.said = []
        self.noticed = []
        self.nick = 'glitchy'
        self.db = None

    def say(self, text, destination=None):
        self.said.append((destination, _strip(text)))

    def reply(self, text, destination=None):
        self.said.append((destination, _strip(text)))

    def notice(self, text, destination=None):
        self.noticed.append(text)

    @property
    def lines(self):
        return [t for _, t in self.said]


class Trig(str):
    def __new__(cls, text='', nick='End3r', sender='#test', cmd='quickdraw', arg=''):
        o = super().__new__(cls, text)
        o.nick = nick
        o.sender = sender
        o.is_privmsg = not sender.startswith('#')
        o._cmd = cmd
        o._arg = arg
        return o

    def group(self, i):
        return self._cmd if i == 1 else self._arg


def wait_live(m, key='#test', timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        r = m._rounds.get(key)
        if r is not None and r.state == 'live':
            return r
        time.sleep(0.01)
    raise AssertionError('round never went live')


def test_commands_registered(qd):
    assert set(qd.quickdraw_command._commands) == {'quickdraw', 'qd', 'pinggame'}


def test_full_round_win_and_stats(qd, monkeypatch):
    coins = []
    monkeypatch.setattr(qd, 'award_coins', lambda bot, nick, amount=25: coins.append((nick, amount)) or True)
    bot = Bot()
    qd.quickdraw_command(bot, Trig('$quickdraw', cmd='quickdraw'))
    assert 'QUICKDRAW' in bot.lines[0]
    rnd = qd._rounds['#test']
    # false start
    qd.quickdraw_listener(bot, Trig(rnd.cue.lower(), nick='Early'))
    assert any('False start' in l for l in bot.lines)
    wait_live(qd)
    time.sleep(0.05)
    # disqualified player cannot win
    qd.quickdraw_listener(bot, Trig(rnd.cue, nick='Early'))
    assert '#test' in qd._rounds
    # unrelated chatter ignored
    qd.quickdraw_listener(bot, Trig('hello there', nick='Bob'))
    qd.quickdraw_listener(bot, Trig('$' + rnd.cue.lower() + '!', nick='Sue'))
    win = [l for l in bot.lines if 'drew in' in l]
    assert len(win) == 1 and 'Sue' in win[0] and '(+25 coins)' in win[0]
    assert coins == [('Sue', 25)]
    assert '#test' not in qd._rounds
    row = qd.get_stats(bot, '#test', 'sue')
    assert row['wins'] == 1 and row['best_ms'] >= 40
    qd.quickdraw_command(bot, Trig(arg='stats', nick='Sue'))
    assert 'Sue' in bot.lines[-1] and '1 win' in bot.lines[-1]
    qd.quickdraw_command(bot, Trig(arg='top'))
    assert 'Sue' in bot.lines[-1]


def test_one_round_per_channel_and_cooldown(qd):
    bot = Bot()
    qd.quickdraw_command(bot, Trig('$quickdraw'))
    qd.quickdraw_command(bot, Trig('$quickdraw', nick='Bob'))
    assert 'already on' in bot.lines[-1]
    # other channel independent
    qd.quickdraw_command(bot, Trig('$quickdraw', sender='#other'))
    assert '#other' in qd._rounds
    rnd = wait_live(qd)
    qd.quickdraw_listener(bot, Trig(rnd.cue, nick='Sue'))
    qd.quickdraw_command(bot, Trig('$quickdraw'))
    assert 'next quickdraw in' in bot.lines[-1]


def test_pinggame_uses_pong(qd, monkeypatch):
    monkeypatch.setattr(qd, 'award_coins', lambda *a, **k: False)
    bot = Bot()
    qd.quickdraw_command(bot, Trig('$pinggame', cmd='pinggame'))
    rnd = qd._rounds['#test']
    assert rnd.cue == 'PONG'
    wait_live(qd)
    assert any(l.startswith('PONG!') for l in bot.lines)
    qd.quickdraw_listener(bot, Trig('$pong', nick='Bob'))
    win = [l for l in bot.lines if 'drew in' in l]
    assert win and 'Bob' in win[0] and 'coins' not in win[0]


def test_timeout(qd, monkeypatch):
    monkeypatch.setattr(qd, 'REACTION_TIMEOUT', 0.2)
    bot = Bot()
    qd.start_round(bot, Trig('$quickdraw'), wait=0.05)
    end = time.time() + 3
    while time.time() < end and not any('tumbleweeds' in l for l in bot.lines):
        time.sleep(0.02)
    assert any('tumbleweeds' in l for l in bot.lines)
    assert '#test' not in qd._rounds


def test_pm_rejected(qd):
    bot = Bot()
    qd.quickdraw_command(bot, Trig('$quickdraw', sender='End3r'))
    assert 'channels' in bot.lines[-1]
    assert not qd._rounds


def test_award_coins_fallback_db(qd):
    class DB:
        def __init__(self):
            self.data = {'users': {'bob': {'nick': 'Bob', 'money': 10}}}

        def get_plugin_value(self, p, k):
            assert p == 'mug_game'
            return self.data

        def set_plugin_value(self, p, k, v):
            self.data = v
    bot = Bot()
    bot.db = DB()
    # Ensure no mug module is treated as live unless really loaded
    assert qd.award_coins(bot, 'Bob', 25) in (True,)
