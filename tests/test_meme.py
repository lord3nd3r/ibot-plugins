"""Offline tests for meme.py. No network."""
import importlib.util
import os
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


@pytest.fixture
def meme():
    _install_shim()
    spec = importlib.util.spec_from_file_location('meme_plugin_test', ROOT / 'meme.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._cooldowns.clear()
    m._template_cache['ids'] = {'drake', 'db', 'doge', 'fry', 'buzz', 'success', 'fine', 'spongebob', 'cmm', 'ds',
                                'gb', 'stonks', 'disastergirl', 'aag', 'mordor', 'gru', 'harold', 'wonka', 'pigeon'}
    m._template_cache['at'] = 10**12
    return m


class Bot:
    def __init__(self):
        self.said = []
        self.noticed = []

    def say(self, text, destination=None):
        self.said.append(text)

    def notice(self, text, destination=None):
        self.noticed.append(text)


class Trig:
    def __init__(self, arg, nick='End3r'):
        self.nick = nick
        self.sender = '#test'
        self._arg = arg

    def group(self, i):
        return 'meme' if i == 1 else self._arg


def test_parse_args(meme):
    assert meme.parse_args('drake a | b') == ('drake', ['a', 'b'])
    assert meme.parse_args('drake just bottom') == ('drake', ['', 'just bottom'])
    assert meme.parse_args('db a | b | c') == ('db', ['a', 'b', 'c'])
    assert meme.parse_args('') == (None, None)


def test_encoding(meme):
    assert meme.encode_text('hello world') == 'hello_world'
    assert meme.encode_text('') == '_'
    assert meme.encode_text('why?') == 'why~q'
    assert meme.encode_text('a-b') == 'a--b'
    assert meme.encode_text('a_b') == 'a__b'
    url = meme.build_url('drake', ['bad memes', 'good memes'])
    assert url == 'https://api.memegen.link/images/drake/bad_memes/good_memes.png'


def test_resolve(meme):
    assert meme.resolve_template('distracted') == 'db'
    assert meme.resolve_template('two-buttons') == 'ds'
    assert meme.resolve_template('DRAKE') == 'drake'
    assert meme.resolve_template('pigeon') == 'pigeon'
    assert meme.resolve_template('nosuch') is None
    assert meme.resolve_template('../x') is None


def _wire(meme, monkeypatch, sharey=True):
    monkeypatch.setattr(meme, 'fetch_image', lambda url, session=None: b'\x89PNG fake')
    monkeypatch.setattr(meme, 'upload_sharey', lambda img, session=None: 'https://sharey.org/abc.png' if sharey else None)


def test_meme_posts_sharey(meme, monkeypatch):
    _wire(meme, monkeypatch)
    bot = Bot()
    meme.meme_command(bot, Trig('drake bad memes | good memes'))
    assert bot.said == ['https://sharey.org/abc.png']


def test_meme_falls_back_to_memegen(meme, monkeypatch):
    _wire(meme, monkeypatch, sharey=False)
    bot = Bot()
    meme.meme_command(bot, Trig('fry not sure | if meme'))
    assert bot.said == ['https://api.memegen.link/images/fry/not_sure/if_meme.png']


def test_list_help_unknown(meme):
    bot = Bot()
    meme.meme_command(bot, Trig('list'))
    meme.meme_command(bot, Trig('help'))
    meme.meme_command(bot, Trig(''))
    meme.meme_command(bot, Trig('nosuch hi'))
    assert bot.said[0].startswith('Meme templates: drake')
    assert all('\n' not in s for s in bot.said)
    assert 'Unknown meme template' in bot.said[3]


def test_cooldown(meme, monkeypatch):
    _wire(meme, monkeypatch)
    bot = Bot()
    meme.meme_command(bot, Trig('drake a | b'))
    meme.meme_command(bot, Trig('drake c | d'))
    assert len(bot.said) == 1 and bot.noticed
