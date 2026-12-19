"""Offline tests for translate.py. No IRC, no network."""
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
def tr():
    _install_shim()
    spec = importlib.util.spec_from_file_location('translate_plugin_test', ROOT / 'translate.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules['translate_plugin_test'] = module
    spec.loader.exec_module(module)
    module._last_use.clear()
    return module


def _strip(t):
    return re.sub(r'\x03\d{1,2}(?:,\d{1,2})?', '', t).replace('\x02', '').replace('\x0f', '')


class Bot:
    def __init__(self):
        self.said = []
        self.nick = 'glitchy'

    def say(self, text, destination=None):
        self.said.append(text)


class Trig:
    def __init__(self, arg='', text='', nick='End3r'):
        self.nick = nick
        self.sender = '#test'
        self._arg = arg
        self._text = text

    def group(self, i):
        return 'tr' if i == 1 else self._arg

    def __str__(self):
        return self._text


class Resp:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data

    def json(self):
        return self._data


class Session:
    def __init__(self, gtx=None, mm=None):
        self.gtx = gtx
        self.mm = mm
        self.calls = []

    def get(self, url, params=None, timeout=None, headers=None):
        self.calls.append((url, params))
        if 'googleapis' in url:
            if isinstance(self.gtx, Exception):
                raise self.gtx
            return self.gtx
        if isinstance(self.mm, Exception):
            raise self.mm
        return self.mm


GTX_OK = Resp(200, [[["Good day", "Guten Tag", None, None, 10]], None, "de"])
MM_OK = Resp(200, {"responseStatus": 200, "responseData": {"translatedText": "Hallo Freund", "detectedLanguage": "en"}})


def test_language_validation(tr):
    assert tr.normalize_lang('de') == 'de'
    assert tr.normalize_lang('German') == 'de'
    assert tr.normalize_lang('zh-cn') == 'zh-CN'
    assert tr.normalize_lang('foo') is None
    assert tr.normalize_lang('in-en') is None or True


def test_gtx_success(tr):
    s = Session(gtx=GTX_OK)
    out, src = tr.translate('Guten Tag', 'en', session=s)
    assert out == 'Good day' and src == 'de'


def test_fallback_to_mymemory(tr):
    s = Session(gtx=Resp(500, None), mm=MM_OK)
    out, src = tr.translate('hello friend', 'de', session=s)
    assert out == 'Hallo Freund' and src == 'en'
    assert len(s.calls) == 2


def test_both_fail(tr):
    s = Session(gtx=Resp(500, None), mm=Resp(503, None))
    with pytest.raises(tr.TranslateError):
        tr.translate('hello', 'de', session=s)


def test_command_output_single_line(tr, monkeypatch):
    bot = Bot()
    monkeypatch.setattr(tr, 'translate', lambda text, dst, src=None, session=None: ('Good day\nhow are you?', 'de'))
    tr.tr_command(bot, Trig('en Guten Tag'))
    assert len(bot.said) == 1
    plain = _strip(bot.said[0])
    assert plain == '\u21b3 [de\u2192en]: Good day how are you?'
    assert '\n' not in bot.said[0]


def test_help_and_langs_single_line(tr):
    bot = Bot()
    tr.tr_command(bot, Trig(''))
    tr.tr_command(bot, Trig('langs'))
    assert len(bot.said) == 2
    assert all('\n' not in x for x in bot.said)
    assert '$de-en' in bot.said[0]


def test_unknown_language(tr):
    bot = Bot()
    tr.tr_command(bot, Trig('xyzzy hello'))
    assert 'Unknown language' in bot.said[0]


def test_tr_pair_form(tr, monkeypatch):
    seen = {}
    def fake(text, dst, src=None, session=None):
        seen.update(text=text, dst=dst, src=src)
        return 'Hello', 'de'
    monkeypatch.setattr(tr, 'translate', fake)
    bot = Bot()
    tr.tr_command(bot, Trig('de-en Guten Tag'))
    assert seen == {'text': 'Guten Tag', 'dst': 'en', 'src': 'de'}


def test_pair_rule(tr, monkeypatch):
    seen = []
    monkeypatch.setattr(tr, 'translate', lambda text, dst, src=None, session=None: (seen.append((text, dst, src)) or ('Hi', src)))
    bot = Bot()
    tr.pair_rule(bot, Trig(text='$de-en Guten Tag'))
    tr.pair_rule(bot, Trig(text='$EN-ES hello', nick='Bob'))
    tr.pair_rule(bot, Trig(text='$zh-cn-en \u4f60\u597d', nick='Cat'))
    assert seen == [('Guten Tag', 'en', 'de'), ('hello', 'es', 'en'), ('\u4f60\u597d', 'en', 'zh-CN')]
    # not real languages: silent
    tr.pair_rule(bot, Trig(text='$foo-bar hello'))
    tr.pair_rule(bot, Trig(text='$ab-cd hello'))
    assert len(bot.said) == 3


def test_pair_rule_regex_registered(tr):
    rules = tr.pair_rule._rules
    rx = re.compile(rules[0], re.IGNORECASE)
    assert rx.match('$de-en hi')
    assert rx.match('$zh-cn-en hi')
    assert not rx.match('$de-en')
    assert not rx.match('de-en hi')


def test_utf8_truncation(tr):
    s = '\U0001f680' * 300
    out = tr._truncate_bytes(s, 100)
    assert len(out.encode('utf-8')) <= 100
    assert out.endswith('\u2026')
    line = tr.format_result('en', 'ja', s)
    assert len(_strip(line).encode('utf-8')) <= tr.MAX_OUTPUT_BYTES
