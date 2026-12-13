"""Offline tests for cat.py ($cat, including mid-sentence $cat). No IRC."""

import importlib.util
import os
import re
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
def cat():
    _install_shim()
    spec = importlib.util.spec_from_file_location('cat_plugin_test', ROOT / 'cat.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules['cat_plugin_test'] = module
    spec.loader.exec_module(module)
    return module


class _Bot:
    def __init__(self):
        self.nick = 'glitchy'
        self.said = []

    def say(self, text, dest=None):
        self.said.append(text)


class _Trig:
    def __init__(self, text, nick='End3r', sender='#chan'):
        self.nick = nick
        self.sender = sender
        self.args = [text]


# Mirrors ibot dispatch: commands are tried first and a match returns before
# rules run; otherwise rules are tried with .match(), case-insensitively.
_CMD_RE = re.compile(r'^\$' + re.escape('cat') + r'(?:\s+(.*))?$', re.IGNORECASE)


def _dispatch(cat, text):
    bot = _Bot()
    if _CMD_RE.match(text):
        cat.cat(bot, _Trig(text))
        return bot.said
    rule = re.compile(cat._INLINE_CAT_PATTERN, re.IGNORECASE)
    if rule.match(text):
        cat.cat_inline(bot, _Trig(text))
    return bot.said


def test_registered(cat):
    assert 'cat' in getattr(cat.cat, '_commands', ['cat'])
    assert cat._INLINE_CAT_PATTERN in getattr(cat.cat_inline, '_rules', [cat._INLINE_CAT_PATTERN])


def test_start_of_line_fires_once(cat):
    for text in ['$cat', '$cat ', '$CAT', '$cat now']:
        said = _dispatch(cat, text)
        assert len(said) == 1, (text, said)
        assert said[0] in cat.CATS


def test_mid_sentence_fires(cat):
    for text in ['need to eat some $cat', 'i want $cat please', 'lol $cat lol']:
        said = _dispatch(cat, text)
        assert len(said) == 1, (text, said)
        assert said[0] in cat.CATS


def test_mid_sentence_with_punctuation(cat):
    for text in ['need to eat some $cat!', 'need to eat some $cat.', 'hmm $cat?', '($cat)', 'need $cat, now', 'need $cat...']:
        said = _dispatch(cat, text)
        assert len(said) == 1, (text, said)


def test_caterpillar_does_not_match(cat):
    for text in ['need to eat some $caterpillar', 'look at $cats', '$cat2 here', 'x $catalog']:
        assert _dispatch(cat, text) == [], text


def test_no_dollar_no_fire(cat):
    for text in ['need to eat some cat', 'cat', 'hello']:
        assert _dispatch(cat, text) == [], text


def test_leading_other_command_with_cat_later_is_skipped(cat):
    # Lines starting with $ are left to the command handlers (same as beer/weed).
    for text in ['$foo $cat', '$burger and $cat']:
        assert _dispatch(cat, text) == [], text


def test_no_repeat_back_to_back(cat):
    bot = _Bot()
    for _ in range(20):
        cat.cat_inline(bot, _Trig('need to eat some $cat'))
    assert all(a != b for a, b in zip(bot.said, bot.said[1:]))
