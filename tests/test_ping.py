"""Offline tests for ping.py ($ping CTCP latency meter). No IRC."""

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


@pytest.fixture
def ping():
    _install_shim()
    spec = importlib.util.spec_from_file_location('ping_plugin_test', ROOT / 'ping.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules['ping_plugin_test'] = module
    spec.loader.exec_module(module)
    yield module
    module.shutdown(None)


def _strip_mirc(text: str) -> str:
    text = re.sub(r'\x03\d{1,2}(?:,\d{1,2})?', '', text)
    return text.replace('\x02', '').replace('\x0f', '').replace('\x1f', '')


class _Bot:
    def __init__(self, nick='glitchy'):
        self.nick = nick
        self.said = []
        self.noticed = []
        self.written = []

    def say(self, text, destination=None):
        self.said.append((destination, text))

    def notice(self, text, destination=None):
        self.noticed.append((destination, text))

    def write(self, args, text=None):
        self.written.append((list(args), text))


class _CmdTrig:
    def __init__(self, arg='', nick='End3r', sender='#computertech'):
        self.nick = nick
        self.sender = sender
        self._arg = arg

    def group(self, idx):
        if idx == 1:
            return 'ping'
        if idx == 2:
            return self._arg
        return None


class _NoticeTrig(str):
    def __new__(cls, text, nick='End3r', ctcp='PING'):
        obj = super().__new__(cls, text)
        obj.nick = nick
        obj.sender = nick
        obj.ctcp = ctcp
        return obj


def test_all_latency_tiers_and_byte_budget(ping):
    cases = [
        (0.042, 10, 'GODSPEED', '\u26a1', '\x0311'),
        (0.118,  9, 'CRISPY',   '\U0001f680', '\x0309'),
        (0.301,  7, 'SOLID',    '\U0001f4a8', '\x0303'),
        (0.750,  5, 'WARM',     '\U0001f4e1', '\x0308'),
        (1.500,  3, 'SLUDGE',   '\U0001f422', '\x0307'),
        (2.400,  1, 'DIAL-UP',  '\U0001f525', '\x0304'),
    ]
    for elapsed, filled, label, emoji, color in cases:
        out = ping.format_ping_reply('End3r', elapsed)
        assert len(out.encode('utf-8')) < 350
        assert color in out
        plain = _strip_mirc(out)
        assert f'[End3r]' in plain
        assert f'{elapsed:.3f}s' in plain
        assert f'({int(round(elapsed * 1000))}ms)' in plain
        assert label in plain
        assert emoji in plain
        assert plain.count('\u25b0') == filled
        assert plain.count('\u25b1') == 10 - filled


def test_self_ping_and_ctcp_notice_roundtrip(ping):
    bot = _Bot()
    ping.ping_command(bot, _CmdTrig('', nick='End3r', sender='#computertech'))
    assert len(bot.written) == 1
    args, text = bot.written[0]
    assert args == ['PRIVMSG', 'End3r']
    assert text.startswith('\x01PING gping-') and text.endswith('\x01')
    token = text.strip('\x01').split()[1]

    # Mismatched token is ignored
    ping.handle_ctcp_ping_reply(bot, _NoticeTrig('gping-wrongtoken', nick='End3r', ctcp='PING'))
    assert bot.said == []

    # Non-PING CTCP is ignored
    ping.handle_ctcp_ping_reply(bot, _NoticeTrig(token, nick='End3r', ctcp='VERSION'))
    assert bot.said == []

    # Case-insensitive nick + exact token matches
    ping.handle_ctcp_ping_reply(bot, _NoticeTrig(token, nick='end3r', ctcp='PING'))
    assert len(bot.said) == 1
    dest, msg = bot.said[0]
    assert dest == '#computertech'
    plain = _strip_mirc(msg)
    assert '[end3r]' in plain
    assert 'PING' in plain
    assert ping._PENDING == {}


def test_target_nick_ping_and_pm(ping):
    bot = _Bot()
    ping.ping_command(bot, _CmdTrig('Golden1', nick='End3r', sender='End3r'))
    assert len(bot.written) == 1
    assert bot.written[0][0] == ['PRIVMSG', 'Golden1']
    token = bot.written[0][1].strip('\x01').split()[1]
    ping.handle_ctcp_ping_reply(bot, _NoticeTrig(token, nick='Golden1', ctcp='PING'))
    assert len(bot.said) == 1
    assert bot.said[0][0] == 'End3r'
    assert '[Golden1]' in _strip_mirc(bot.said[0][1])


def test_bot_self_ping_loopback(ping):
    bot = _Bot(nick='glitchy')
    ping.ping_command(bot, _CmdTrig('Glitchy', nick='End3r', sender='#computertech'))
    assert bot.written == []
    assert len(bot.said) == 1
    plain = _strip_mirc(bot.said[0][1])
    assert '[glitchy]' in plain
    assert '0.000s' in plain
    assert 'LOOPBACK' in plain


def test_invalid_targets_rejected(ping):
    bot = _Bot()
    for bad in ('#computertech', 'foo bar', 'google.com', '123bad'):
        ping.ping_command(bot, _CmdTrig(bad, nick='End3r', sender='#computertech'))
    assert bot.written == []
    assert len(bot.said) == 4
    assert all('Usage: $ping [nick]' in msg for _, msg in bot.said)


def test_cooldown_enforced(ping):
    bot = _Bot()
    ping.ping_command(bot, _CmdTrig('', nick='End3r', sender='#computertech'))
    assert len(bot.written) == 1
    ping.ping_command(bot, _CmdTrig('', nick='End3r', sender='#computertech'))
    assert len(bot.written) == 1
    assert len(bot.noticed) == 1
    assert bot.noticed[0][0] == 'End3r'
    assert 'wait' in bot.noticed[0][1].lower()


def test_timeout_fires_and_cleans_pending(ping, monkeypatch):
    monkeypatch.setattr(ping, 'PING_TIMEOUT', 0.05)
    bot = _Bot()
    ping.ping_command(bot, _CmdTrig('GhostUser', nick='End3r', sender='#computertech'))
    assert len(bot.written) == 1
    time.sleep(0.15)
    assert len(bot.said) == 1
    dest, msg = bot.said[0]
    assert dest == '#computertech'
    plain = _strip_mirc(msg)
    assert '[GhostUser]' in plain
    assert 'timed out' in plain
    assert 'GHOSTED' in plain
    assert ping._PENDING == {}


def test_raw_ctcp_fallback_and_ibot_pretrigger(ping):
    from ibot.sopel_shim.trigger import PreTrigger
    bot = _Bot()
    ping.ping_command(bot, _CmdTrig('', nick='End3r', sender='#computertech'))
    token = bot.written[0][1].strip('\x01').split()[1]
    # Verify ibot PreTrigger parses NOTICE CTCP PING as expected
    pre = PreTrigger('glitchy', f':End3r!u@staff.rizon NOTICE glitchy :\x01PING {token}\x01')
    assert pre.event == 'NOTICE'
    assert pre.ctcp == 'PING'
    assert pre.args[-1] == token
    # Also verify raw fallback when trigger.ctcp is None
    ping.handle_ctcp_ping_reply(bot, _NoticeTrig(f'\x01PING {token}\x01', nick='End3r', ctcp=None))
    assert len(bot.said) == 1


def test_shutdown_cancels_pending(ping, monkeypatch):
    monkeypatch.setattr(ping, 'PING_TIMEOUT', 0.2)
    bot = _Bot()
    ping.ping_command(bot, _CmdTrig('Someone', nick='End3r', sender='#computertech'))
    assert len(ping._PENDING) == 1
    ping.shutdown(bot)
    assert ping._PENDING == {}
    assert ping._COOLDOWNS == {}
    time.sleep(0.25)
    assert bot.said == []


def test_ai_multi_plain_english_ping():
    _install_shim()
    spec = importlib.util.spec_from_file_location('ai_multi_ping_test', ROOT / 'ai-multi.py')
    ai = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ai)
    allowed = {'ping': {'name': 'ping'}}
    users = {'end3r': 'End3r', 'golden1': 'Golden1'}
    assert ai._nl_parse_action('ping me', {}, allowed, users, 'End3r', 'glitchy') == ('ping', '')
    assert ai._nl_parse_action('can you ping me please?', {}, allowed, users, 'End3r', 'glitchy') == ('ping', '')
    assert ai._nl_parse_action('check my ping', {}, allowed, users, 'End3r', 'glitchy') == ('ping', '')
    assert ai._nl_parse_action("what's my ping?", {}, allowed, users, 'End3r', 'glitchy') == ('ping', '')
    assert ai._nl_parse_action('ping golden1', {}, allowed, users, 'End3r', 'glitchy') == ('ping', 'Golden1')
    assert ai._nl_parse_action("check golden1's ping", {}, allowed, users, 'End3r', 'glitchy') == ('ping', 'Golden1')
    assert ai._nl_parse_action('ping yourself', {}, allowed, users, 'End3r', 'glitchy') == ('ping', 'glitchy')
    # Must not hijack general questions or hostnames
    assert ai._nl_parse_action('why is my ping high in cs2?', {}, allowed, users, 'End3r', 'glitchy') is None
    assert ai._nl_parse_action('ping google.com', {}, allowed, users, 'End3r', 'glitchy') is None
    assert ai._nl_parse_action('ping pong', {}, allowed, users, 'End3r', 'glitchy') is None
    # Respects nl_actions_deny = ping
    assert ai._nl_parse_action('ping me', {}, {}, users, 'End3r', 'glitchy') is None
