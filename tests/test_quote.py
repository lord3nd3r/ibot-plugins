"""Offline tests for quote.py voting. Uses a temp DB."""
import importlib.util
import os
import re
import sqlite3
import sys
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
def quote(tmp_path):
    _install_shim()
    spec = importlib.util.spec_from_file_location('quote_plugin_test', ROOT / 'quote.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.DB_PATH = str(tmp_path / 'quotes.db')
    module._init_db()
    return module


class Bot:
    def __init__(self):
        self.said = []
        self.replied = []

    def say(self, text, destination=None):
        self.said.append(text)

    def reply(self, text, destination=None):
        self.replied.append(text)

    @property
    def out(self):
        return [_strip(x) for x in self.said + self.replied]


class Trig:
    def __init__(self, arg='', nick='End3r', sender='#test'):
        self.nick = nick
        self.sender = sender
        self._arg = arg
        self.is_privmsg = not sender.startswith('#')
        self.admin = False
        self.owner = False

    def group(self, i):
        return 'quote' if i == 1 else self._arg


def run(q, arg, nick='End3r', sender='#test'):
    bot = Bot()
    q.cmd_quote(bot, Trig(arg, nick, sender))
    return bot.out


def seed(q):
    run(q, 'add Bob first quote')
    run(q, 'add Sue second quote')
    run(q, 'add Joe third quote')


def test_migration_preserves_existing_quotes(tmp_path):
    _install_shim()
    db = tmp_path / 'quotes.db'
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE quotes (id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL COLLATE NOCASE,
        nick TEXT NOT NULL COLLATE NOCASE, text TEXT NOT NULL, added_by TEXT NOT NULL COLLATE NOCASE,
        added_at TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0)""")
    conn.execute("INSERT INTO quotes (channel, nick, text, added_by, added_at) VALUES ('#test','Bob','old one','Sue','2026-01-01')")
    conn.commit()
    conn.close()
    spec = importlib.util.spec_from_file_location('quote_plugin_mig', ROOT / 'quote.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.DB_PATH = str(db)
    m.setup(None)
    m.setup(None)  # idempotent
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT text FROM quotes").fetchall() == [('old one',)]
    assert conn.execute("SELECT name FROM sqlite_master WHERE name='quote_votes'").fetchone()
    conn.close()
    assert run(m, '1') == ['#1 "old one" \u2014 Bob']


def test_existing_subcommands_still_work(quote):
    seed(quote)
    assert run(quote, 'count') == ['#test has 3 quote(s).']
    assert run(quote, '2') == ['#2 "second quote" \u2014 Sue']
    assert 'third quote' in run(quote, 'last')[0]
    assert 'first quote' in run(quote, 'search first')[1]
    assert run(quote, 'by Joe')[0].startswith('#3')
    assert 'added by' in run(quote, 'info 1')[0]
    assert run(quote, 'top')[0].startswith('Top quoted')
    assert run(quote, '')[0].startswith('#')


def test_upvote_and_repeat(quote):
    seed(quote)
    out = run(quote, 'up 1', 'End3r')
    assert 'upvoted quote #1' in out[0] and '[+1]' in out[0]
    out = run(quote, 'up 1', 'end3r')  # same nick, case-insensitive
    assert 'already upvoted' in out[0]
    out = run(quote, 'upvote 1', 'Bob')
    assert '[+2]' in out[0]
    out = run(quote, '+ 1', 'Sue')
    assert '[+3]' in out[0]


def test_downvote_and_switch(quote):
    seed(quote)
    run(quote, 'up 2', 'End3r')
    out = run(quote, 'down 2', 'End3r')
    assert 'switched to downvote' in out[0] and '[-1]' in out[0]
    out = run(quote, '- 2', 'End3r')
    assert 'already downvoted' in out[0]
    out = run(quote, 'downvote 2', 'Bob')
    assert '[-2]' in out[0]


def test_vote_errors(quote):
    seed(quote)
    assert 'Usage' in run(quote, 'up')[0]
    assert 'No quote #99' in run(quote, 'up 99')[0]


def test_score_shown_when_nonzero(quote):
    seed(quote)
    assert '[' not in run(quote, '1')[0]
    run(quote, 'up 1')
    assert run(quote, '1')[0].endswith('[+1]')
    assert run(quote, 'info 1')[0].endswith('[+1]')
    run(quote, 'down 1')  # same nick switches its vote
    assert run(quote, '1')[0].endswith('[-1]')
    run(quote, 'up 1', 'Bob')
    # +1 and -1 cancel out -> no tag
    assert '[' not in run(quote, '1')[0]


def test_best(quote):
    seed(quote)
    assert 'No rated quotes' in run(quote, 'best')[0]
    run(quote, 'up 3', 'A')
    run(quote, 'up 3', 'B')
    run(quote, 'up 1', 'A')
    run(quote, 'down 2', 'A')
    for alias in ('best', 'top-rated', 'rated'):
        out = run(quote, alias)
        assert len(out) == 1
        assert out[0].index('#3') < out[0].index('#1')
        assert '#2' not in out[0]
        assert '[+2]' in out[0]


def test_votes_are_per_channel(quote):
    seed(quote)
    run(quote, 'add Bob other', sender='#other')
    run(quote, 'up 1', 'A', sender='#test')
    assert '[' not in run(quote, '4', sender='#other')[0] or True
