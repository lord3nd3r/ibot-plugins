"""Plain-English routing for translate / quickdraw / meme in ai-multi.py."""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, fname):
    spec = importlib.util.spec_from_file_location(name, ROOT / fname)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def ai():
    if not ('sopel' in sys.modules and hasattr(sys.modules['sopel'], 'plugin')):
        ibot_root = Path(os.environ['IBOT_ROOT']) if os.environ.get('IBOT_ROOT') else ROOT.parent / 'ibot'
        sys.path.insert(0, str(ibot_root))
        from ibot.loader import install_sopel_shim
        install_sopel_shim()
    return _load('ai_multi_nlfeat', 'ai-multi.py')


@pytest.fixture
def mods():
    return _load('translate_for_nl', 'translate.py'), _load('meme_for_nl', 'meme.py')


def body(ai, line, pm=False):
    return ai._nl_strip_address(line, 'glitchy', pm)


def test_strip_address(ai):
    assert body(ai, 'glitchy translate hi to german') == 'translate hi to german'
    assert body(ai, 'glitchy: quickdraw') == 'quickdraw'
    assert body(ai, 'hey glitchy start quickdraw') == 'start quickdraw'
    assert body(ai, 'translate hi to german, glitchy') == 'translate hi to german'
    assert body(ai, 'translate hi to german') is None
    assert body(ai, 'translate hi to german', pm=True) == 'translate hi to german'
    assert body(ai, 'glitchygirl translate hi to german') is None


@pytest.mark.parametrize('line,expected', [
    ('translate Guten Tag to english', ('Guten Tag', 'english', None)),
    ('translate to german: good morning', ('good morning', 'german', None)),
    ('translate to german good morning', ('good morning', 'german', None)),
    ('can you translate bonjour to english?', ('bonjour', 'english', None)),
    ('translate hello from english to spanish', ('hello', 'spanish', 'english')),
    ('translate de-en Guten Tag', ('Guten Tag', 'en', 'de')),
    ('translate "hello there" into french', ('hello there', 'french', None)),
])
def test_parse_translate(ai, mods, line, expected):
    assert ai._nl_parse_translate(line, mods[0]) == expected


@pytest.mark.parametrize('line', [
    'what does translate mean?',
    'translate this',
    'how do I translate a file',
    'translate hello to klingon',
])
def test_parse_translate_ignores(ai, mods, line):
    assert ai._nl_parse_translate(line, mods[0]) is None


@pytest.mark.parametrize('line,cmd', [
    ('quickdraw', 'quickdraw'),
    ('start quickdraw', 'quickdraw'),
    ("let's play quickdraw", 'quickdraw'),
    ('start a quick draw game', 'quickdraw'),
    ('pinggame', 'pinggame'),
    ('start a ping game', 'pinggame'),
    ('can you start quickdraw please', 'quickdraw'),
])
def test_quickdraw_regex(ai, line, cmd):
    b = ai._NL_POLITE_RE.sub('', line)
    m = ai._NL_QD_RE.match(b)
    assert m
    assert ('pinggame' if 'ping' in m.group('game').lower() else 'quickdraw') == cmd


@pytest.mark.parametrize('line', ['quickdraw mcgraw was a cartoon', 'ping me', 'ping'])
def test_quickdraw_regex_ignores(ai, line):
    assert not ai._NL_QD_RE.match(ai._NL_POLITE_RE.sub('', line))


def test_quickdraw_stats_regex(ai):
    m = ai._NL_QD_STATS_RE.match('quickdraw stats Bob')
    assert m and m.group('what') == 'stats' and m.group('nick') == 'Bob'
    m = ai._NL_QD_STATS_RE.match('quickdraw top')
    assert m and m.group('what') == 'top'


@pytest.mark.parametrize('line,expected', [
    ('meme drake a | b', 'drake a | b'),
    ('meme list', 'list'),
    ('make a drake meme: bad memes | good memes', 'drake bad memes | good memes'),
    ('make me a distracted meme with irc | discord | slack', 'distracted irc | discord | slack'),
    ('create a meme using the drake template with a | b', 'drake a | b'),
])
def test_parse_meme(ai, mods, line, expected):
    assert ai._nl_parse_meme(line, mods[1]) == expected


@pytest.mark.parametrize('line', ['make a meme', 'that meme was funny', 'make a sandwich', 'do you like memes'])
def test_parse_meme_ignores(ai, mods, line):
    assert ai._nl_parse_meme(line, mods[1]) is None
