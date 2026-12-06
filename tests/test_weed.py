"""Offline tests for weed.py $in joins and countdown sessions. No IRC."""

import os
import time
import sys
import threading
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


def _load(name='weed_plugin'):
    import importlib.util
    _install_shim()
    spec = importlib.util.spec_from_file_location(name, ROOT / 'weed.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope='module')
def weed():
    return _load()


@pytest.fixture(autouse=True)
def _reset(weed):
    weed.reset_for_tests()
    yield
    weed.reset_for_tests()


class _Bot:
    def __init__(self, nick='glitchy'):
        self.nick = nick
        self.memory = {}
        self.channels = {}
        self.said = []
        self.notices = []
        self.actions = []

    def say(self, text, dest=None):
        self.said.append((text, dest))

    def notice(self, text, dest=None):
        self.notices.append((text, dest))

    def action(self, text, dest=None):
        self.actions.append((text, dest))


class _Trig:
    def __init__(self, nick, cmd='in', args=None, sender='#Cyberspace', account=None):
        self.nick = nick
        self.account = account
        self.sender = sender
        self._cmd = cmd
        self._args = args

    def group(self, index=0):
        if index == 1:
            return self._cmd
        if index == 2:
            return self._args
        rest = f' {self._args}' if self._args else ''
        return f'${self._cmd}{rest}'


def test_format_session_nicks_and_final(weed):
    assert weed._format_session_nicks(['Mike-420']) == 'Mike-420'
    assert weed._format_session_nicks(['Mike-420', 'Golden1']) == 'Mike-420 and Golden1'
    assert weed._format_session_nicks(['Mike-420', 'Golden1', 'End3r']) == (
        'Mike-420, Golden1 and End3r'
    )
    assert weed._format_session_final(
        ['Mike-420', 'Golden1', 'End3r'],
        'coughing is just your lungs applauding',
    ) == 'Mike-420, Golden1 and End3r — coughing is just your lungs applauding'
    assert weed._format_session_final([], 'solo puff') == 'solo puff'


def test_late_join_line_varies_by_item(weed):
    # 2026-12-06: End3r — after the final line, $in should name joiner + item/starter.
    assert weed._late_join_line('Golden1', 'End3r', 'weed') == (
        'Golden1 grabs the joint from End3r and joins the session 🔥'
    )
    assert weed._late_join_line('Golden1', 'End3r', 'dab') == (
        'Golden1 grabs the dab rig from End3r and joins the session 🔥'
    )
    assert 'tab' in weed._late_join_line('Golden1', 'End3r', 'acid')
    assert 'trip' in weed._late_join_line('Golden1', 'End3r', 'acid')
    assert 'hoss' in weed._late_join_line('Golden1', 'End3r', 'hoss')


def test_in_with_no_countdown_notices(weed):
    bot = _Bot()
    weed.in_command(bot, _Trig('Golden1', 'in'))
    assert bot.said == []
    assert bot.notices == [("Nothing's lit right now.", 'Golden1')]
    assert weed.LAST_USED == {}
    assert weed.PER_USER_LAST == {}


def test_in_joins_once_and_starter_cannot_join(weed):
    # Golden1's idea: others $in during a countdown; starter is already in.
    weed._open_session('#Cyberspace', 'Mike-420', 'dab')
    bot = _Bot()
    weed.in_command(bot, _Trig('Golden1', 'in'))
    weed.in_command(bot, _Trig('End3r', 'in'))
    weed.in_command(bot, _Trig('Golden1', 'in'))
    weed.in_command(bot, _Trig('Mike-420', 'in'))
    weed.in_command(bot, _Trig('mike-420', 'in'))
    assert bot.said == [
        ('Golden1 is in 🔥', '#Cyberspace'),
        ('End3r is in 🔥', '#Cyberspace'),
    ]
    assert ("You're already in.", 'Golden1') in bot.notices
    assert ("You're already in — you lit it.", 'Mike-420') in bot.notices
    assert ("You're already in — you lit it.", 'mike-420') in bot.notices
    sess = weed.ACTIVE_SESSIONS['#cyberspace']
    assert sess['nicks'] == ['Mike-420', 'Golden1', 'End3r']
    assert weed._format_session_final(
        sess['nicks'], 'coughing is just your lungs applauding',
    ) == 'Mike-420, Golden1 and End3r — coughing is just your lungs applauding'


def test_in_does_not_touch_cooldowns(weed):
    started = time.time()
    weed.LAST_USED['#Cyberspace'] = started
    weed.PER_USER_LAST[('#Cyberspace', 'Golden1')] = 456.0
    bot = _Bot()
    # A leftover LAST_USED with no live session is still "nothing lit".
    weed.in_command(bot, _Trig('End3r', 'in'))
    assert bot.notices == [("Nothing's lit right now.", 'End3r')]
    weed._open_session('#Cyberspace', 'Mike-420', 'acid', now=started)
    weed.in_command(bot, _Trig('Golden1', 'in'))
    assert ('Golden1 is in 🔥', '#Cyberspace') in bot.said
    assert weed.LAST_USED == {'#Cyberspace': started}
    assert weed.PER_USER_LAST == {('#Cyberspace', 'Golden1'): 456.0}
    # Late $in during the leftover cooldown also must not consume it.
    weed._mark_session_lit('#Cyberspace')
    weed.in_command(bot, _Trig('Pomni', 'in'))
    assert any(text.startswith('Pomni grabs') for text, dest in bot.said)
    assert weed.LAST_USED == {'#Cyberspace': started}
    assert weed.PER_USER_LAST == {('#Cyberspace', 'Golden1'): 456.0}


def test_in_pm_is_rejected(weed):
    bot = _Bot()
    weed.in_command(bot, _Trig('Golden1', 'in', sender='Golden1'))
    assert bot.said == []
    assert bot.notices == [('This command only works in channels.', 'Golden1')]
    assert weed.ACTIVE_SESSIONS == {}


def test_weed_commands_countdown_opens_session_with_starter(weed, monkeypatch):
    started = []

    def fake_start(bot, channel, cmd, cd, finals, source='command', starter=None):
        weed._open_session(channel, starter, cmd)
        started.append((channel, cmd, starter, source))

    monkeypatch.setattr(weed, '_start_countdown', fake_start)
    bot = _Bot()
    weed.weed_commands(bot, _Trig('Mike-420', 'dab'))
    assert started == [('#Cyberspace', 'dab', 'Mike-420', 'command')]
    assert weed.ACTIVE_SESSIONS['#cyberspace']['starter'] == 'Mike-420'
    assert weed.ACTIVE_SESSIONS['#cyberspace']['nicks'] == ['Mike-420']
    # Channel cooldown was claimed by $dab, as designed.
    assert '#Cyberspace' in weed.LAST_USED


def test_countdown_final_names_everyone_and_keeps_session_for_cooldown(weed, monkeypatch):
    # End3r: $in stays active as long as the 20-min cooldown is active.
    monkeypatch.setattr(weed.random, 'choice', lambda seq: seq[0])
    now = time.time()
    weed.LAST_USED['#Cyberspace'] = now
    weed._open_session('#Cyberspace', 'Mike-420', 'weed', now=now)
    assert weed._join_session('#Cyberspace', 'Golden1', now=now)[0] == 'ok'
    assert weed._join_session('#Cyberspace', 'End3r', now=now)[0] == 'ok'
    bot = _Bot()
    # Empty countdown skips the 6s sleeps and goes straight to the final line.
    weed._countdown_and_final(
        bot, '#Cyberspace', 'weed', [],
        ['coughing is just your lungs applauding'],
    )
    assert bot.said == [(
        'Mike-420, Golden1 and End3r — coughing is just your lungs applauding',
        '#Cyberspace',
    )]
    sess = weed.ACTIVE_SESSIONS['#cyberspace']
    assert sess['phase'] == 'lit'
    assert sess['nicks'] == ['Mike-420', 'Golden1', 'End3r']
    # Late join after "Puff puff pass!" still works during the cooldown.
    bot2 = _Bot()
    weed.in_command(bot2, _Trig('Pomni', 'in'))
    assert bot2.said == [(
        'Pomni grabs the joint from Mike-420 and joins the session 🔥',
        '#Cyberspace',
    )]
    assert bot2.notices == []
    # Already in / starter still get the existing notices, not another grab line.
    weed.in_command(bot2, _Trig('Golden1', 'in'))
    weed.in_command(bot2, _Trig('Mike-420', 'in'))
    assert ("You're already in.", 'Golden1') in bot2.notices
    assert ("You're already in — you lit it.", 'Mike-420') in bot2.notices
    assert bot2.said == [(
        'Pomni grabs the joint from Mike-420 and joins the session 🔥',
        '#Cyberspace',
    )]
    assert weed.LAST_USED['#Cyberspace'] == now


def test_in_after_cooldown_expires_closes_session(weed):
    started = 1_000_000.0
    weed.LAST_USED['#Cyberspace'] = started
    weed._open_session('#Cyberspace', 'End3r', 'joint', now=started)
    weed._mark_session_lit('#Cyberspace')
    late = started + weed.COOLDOWN + 1
    bot = _Bot()
    status, info = weed._join_session('#Cyberspace', 'Golden1', now=late)
    assert status == 'missing'
    assert weed.ACTIVE_SESSIONS == {}
    weed.in_command(bot, _Trig('Golden1', 'in'))
    assert bot.said == []
    assert bot.notices == [("Nothing's lit right now.", 'Golden1')]
    # The expired $in must not claim or extend the cooldown store.
    assert weed.LAST_USED['#Cyberspace'] == started


def test_aborted_countdown_closes_session(weed):
    weed._open_session('#Cyberspace', 'End3r', 'dab')
    weed._SHUTDOWN_EVENT.set()
    bot = _Bot()
    weed._countdown_and_final(
        bot, '#Cyberspace', 'dab',
        ['3...', '2...', '1...'],
        ['Puff puff pass!'],
    )
    assert weed.ACTIVE_SESSIONS == {}
    assert bot.said == []
    bot2 = _Bot()
    weed.in_command(bot2, _Trig('Golden1', 'in'))
    assert bot2.notices == [("Nothing's lit right now.", 'Golden1')]


def test_sessions_are_per_channel(weed):
    weed._open_session('#Cyberspace', 'Mike-420', 'dab')
    weed._open_session('#homescreen', 'End3r', 'weed')
    assert weed._join_session('#Cyberspace', 'Golden1')[0] == 'ok'
    assert weed._join_session('#homescreen', 'Golden1')[0] == 'ok'
    assert weed.ACTIVE_SESSIONS['#cyberspace']['nicks'] == ['Mike-420', 'Golden1']
    assert weed.ACTIVE_SESSIONS['#homescreen']['nicks'] == ['End3r', 'Golden1']


def test_join_session_is_thread_safe(weed):
    weed._open_session('#Cyberspace', 'Mike-420', 'bong')
    nicks = [f'User{i}' for i in range(40)]
    errors = []

    def join(nick):
        try:
            status, _info = weed._join_session('#Cyberspace', nick)
            if status != 'ok':
                errors.append((nick, status))
        except Exception as exc:
            errors.append((nick, exc))

    threads = [threading.Thread(target=join, args=(n,)) for n in nicks]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    got = weed.ACTIVE_SESSIONS['#cyberspace']['nicks']
    assert got[0] == 'Mike-420'
    assert sorted(got[1:]) == sorted(nicks)
    assert len(got) == 41
    # A second wave of the same nicks is rejected.
    assert weed._join_session('#Cyberspace', 'User0')[0] == 'already'
    assert len(weed.ACTIVE_SESSIONS['#cyberspace']['nicks']) == 41
