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


def _clear_guard(weed, channel='#Cyberspace'):
    weed.ACTIVE_SESSIONS[channel.lower()].get('regrab_last', {}).clear()


def _snag_templates(weed):
    return (weed._GRAB_BACK_TEMPLATES + weed._GRAB_BACK_TRIP_TEMPLATES
            + weed._GRAB_BACK_MUNCHIES_TEMPLATES + weed._GRAB_BACK_EDIBLE_TEMPLATES)


def _is_snag(weed, text, nick, holder):
    for tpl in _snag_templates(weed):
        # Compare nick/holder positions by rendering with placeholder item/emoji.
        for item, emoji in (('joint', '🔥'), ('bowl', '🔥'), ('dab rig', '🔥'), ('tab', '🌈'),
                            ('shrooms', '🍄'), ('peyote', '🌵'), ('pipe', '🌀'), ('snacks', '🍕'),
                            ('edible', '🍪'), ('hoss', '🐴'), ('bong', '🔥'), ('blunt', '🔥'),
                            ('spliff', '🔥'), ('doobie', '🔥'), ('vape', '🔥'), ('hash', '🔥'),
                            ('keef', '🔥'), ('kief', '🔥')):
            if tpl.format(nick=nick, holder=holder, item=item, emoji=emoji) == text:
                return True
    return False


HOLDER_NOTICE = "It's already in your hands — pass it with $pass <nick>"


def test_in_joins_and_people_already_in_can_snag(weed):
    # 2026-12-13: End3r — anyone can snag it, even if in the rotation already.
    weed._open_session('#Cyberspace', 'Mike-420', 'dab')
    bot = _Bot()
    weed.in_command(bot, _Trig('Golden1', 'in'))
    weed.in_command(bot, _Trig('End3r', 'in'))
    assert bot.said == [
        ('Golden1 is in 🔥', '#Cyberspace'),
        ('End3r is in 🔥', '#Cyberspace'),
    ]
    # End3r holds it now; Golden1 (already in) snags it from End3r.
    weed.in_command(bot, _Trig('Golden1', 'in'))
    assert len(bot.said) == 3
    assert _is_snag(weed, bot.said[2][0], 'Golden1', 'End3r'), bot.said[2]
    assert 'dab rig' in bot.said[2][0]
    # The starter can snag it back too.
    weed.in_command(bot, _Trig('Mike-420', 'in'))
    weed.in_command(bot, _Trig('mike-420', 'in'))  # case-insensitive: holder repeats -> notice
    assert bot.notices == [(HOLDER_NOTICE, 'mike-420')]
    assert len(bot.said) == 4
    assert _is_snag(weed, bot.said[3][0], 'Mike-420', 'Golden1'), bot.said[3]
    _clear_guard(weed)
    weed.in_command(bot, _Trig('Mike-420', 'in'))
    assert bot.notices == [(HOLDER_NOTICE, 'mike-420'), (HOLDER_NOTICE, 'Mike-420')]
    assert len(bot.said) == 4
    sess = weed.ACTIVE_SESSIONS['#cyberspace']
    assert sess['nicks'] == ['Mike-420', 'Golden1', 'End3r']
    assert sess['holder'] == 'Mike-420'
    assert weed._format_session_final(
        sess['nicks'], 'coughing is just your lungs applauding',
    ) == 'Mike-420, Golden1 and End3r — coughing is just your lungs applauding'


def test_starter_holds_first_and_holder_notice(weed):
    weed._open_session('#Cyberspace', 'End3r', 'toke')
    assert weed.ACTIVE_SESSIONS['#cyberspace']['holder'] == 'End3r'
    bot = _Bot()
    weed.in_command(bot, _Trig('End3r', 'in'))
    assert bot.said == []
    assert bot.notices == [(HOLDER_NOTICE, 'End3r')]


def test_starter_snags_back_after_join(weed):
    # Channel log: End3r lit a bowl, DmD $in, End3r $in should take it back.
    weed._open_session('#Cyberspace', 'End3r', 'toke')
    bot = _Bot()
    weed.in_command(bot, _Trig('DmD', 'in'))
    weed.in_command(bot, _Trig('End3r', 'in'))
    assert bot.said[0] == ('DmD is in 🔥', '#Cyberspace')
    assert len(bot.said) == 2
    assert _is_snag(weed, bot.said[1][0], 'End3r', 'DmD'), bot.said[1]
    assert 'bowl' in bot.said[1][0]
    assert bot.notices == []
    assert weed.ACTIVE_SESSIONS['#cyberspace']['holder'] == 'End3r'
    assert weed.ACTIVE_SESSIONS['#cyberspace']['nicks'] == ['End3r', 'DmD']


def test_joiner_snags_from_starter(weed):
    weed._open_session('#Cyberspace', 'End3r', 'blunt')
    bot = _Bot()
    weed.in_command(bot, _Trig('DmD', 'in'))
    weed.in_command(bot, _Trig('End3r', 'in'))  # End3r takes it back
    weed.in_command(bot, _Trig('DmD', 'in'))    # DmD, already in, snags from starter
    assert len(bot.said) == 3
    assert _is_snag(weed, bot.said[2][0], 'DmD', 'End3r'), bot.said[2]
    assert weed.ACTIVE_SESSIONS['#cyberspace']['holder'] == 'DmD'


def test_back_and_forth_snagging_not_blocked_by_guard(weed):
    weed._open_session('#Cyberspace', 'End3r', 'bong')
    bot = _Bot()
    weed.in_command(bot, _Trig('DmD', 'in'))
    for i in range(6):
        weed.in_command(bot, _Trig('End3r', 'in'))
        weed.in_command(bot, _Trig('DmD', 'in'))
    # 1 join + 12 snags, all instant, none swallowed.
    assert len(bot.said) == 13
    assert bot.notices == []
    for idx in range(1, 13):
        text = bot.said[idx][0]
        if idx % 2 == 1:
            assert _is_snag(weed, text, 'End3r', 'DmD'), text
        else:
            assert _is_snag(weed, text, 'DmD', 'End3r'), text
    assert weed.ACTIVE_SESSIONS['#cyberspace']['holder'] == 'DmD'


def test_holder_repeat_is_silently_guarded(weed):
    weed._open_session('#Cyberspace', 'End3r', 'joint')
    bot = _Bot()
    weed.in_command(bot, _Trig('DmD', 'in'))
    weed.in_command(bot, _Trig('DmD', 'in'))
    assert bot.notices == [(HOLDER_NOTICE, 'DmD')]
    for _ in range(5):
        weed.in_command(bot, _Trig('DmD', 'in'))
    assert bot.notices == [(HOLDER_NOTICE, 'DmD')]
    assert len(bot.said) == 1
    # After the guard window, the notice comes back.
    weed.ACTIVE_SESSIONS['#cyberspace']['regrab_last']['dmd'] -= weed.IN_REGRAB_GUARD + 1
    weed.in_command(bot, _Trig('DmD', 'in'))
    assert bot.notices == [(HOLDER_NOTICE, 'DmD')] * 2


def test_snag_works_after_final_line_and_uses_session_item(weed):
    now = time.time()
    weed.LAST_USED['#Cyberspace'] = now
    weed._open_session('#Cyberspace', 'End3r', 'hoss', now=now)
    weed._mark_session_lit('#Cyberspace')
    bot = _Bot()
    weed.in_command(bot, _Trig('DmD', 'in'))
    assert bot.said == [('DmD grabs the hoss from End3r and joins the session 🐴', '#Cyberspace')]
    weed.in_command(bot, _Trig('End3r', 'in'))
    assert len(bot.said) == 2
    assert _is_snag(weed, bot.said[1][0], 'End3r', 'DmD')
    assert 'hoss' in bot.said[1][0]
    # A newcomer after the final line still gets the normal late-join line and becomes holder.
    weed.in_command(bot, _Trig('Pomni', 'in'))
    assert bot.said[2] == ('Pomni grabs the hoss from End3r and joins the session 🐴', '#Cyberspace')
    assert weed.ACTIVE_SESSIONS['#cyberspace']['holder'] == 'Pomni'
    assert weed.ACTIVE_SESSIONS['#cyberspace']['nicks'] == ['End3r', 'DmD', 'Pomni']


def test_snag_lines_have_several_variants_per_item(weed):
    for pool in (weed._GRAB_BACK_TEMPLATES, weed._GRAB_BACK_TRIP_TEMPLATES,
                 weed._GRAB_BACK_MUNCHIES_TEMPLATES, weed._GRAB_BACK_EDIBLE_TEMPLATES):
        assert len(pool) >= 3
    seen = {weed._grab_back_line('End3r', 'DmD', 'toke') for _ in range(200)}
    assert len(seen) >= 3
    assert all('bowl' in line and 'DmD' in line for line in seen)
    assert 'tab' in weed._grab_back_line('End3r', 'DmD', 'acid')
    assert 'snacks' in weed._grab_back_line('End3r', 'DmD', 'munchies')


def test_snag_does_not_touch_cooldowns(weed):
    started = time.time()
    weed.LAST_USED['#Cyberspace'] = started
    weed.PER_USER_LAST[('#Cyberspace', 'End3r')] = 123.0
    weed._open_session('#Cyberspace', 'End3r', 'toke', now=started)
    bot = _Bot()
    for nick in ('DmD', 'End3r', 'DmD', 'End3r', 'End3r', 'Jasper'):
        weed.in_command(bot, _Trig(nick, 'in'))
    assert weed.LAST_USED == {'#Cyberspace': started}
    assert weed.PER_USER_LAST == {('#Cyberspace', 'End3r'): 123.0}
    assert weed.ACTIVE_SESSIONS['#cyberspace']['started_at'] == started


def test_snag_nothing_lit_after_expiry(weed):
    started = 1_000_000.0
    weed.LAST_USED['#Cyberspace'] = started
    weed._open_session('#Cyberspace', 'End3r', 'toke', now=started)
    weed._mark_session_lit('#Cyberspace')
    bot = _Bot()
    # Force expiry by moving the channel cooldown start far into the past.
    weed.LAST_USED['#Cyberspace'] = time.time() - weed.COOLDOWN - 5
    weed.in_command(bot, _Trig('End3r', 'in'))
    assert bot.said == []
    assert bot.notices == [("Nothing's lit right now.", 'End3r')]
    assert weed.ACTIVE_SESSIONS == {}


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
    # Pomni holds it now, so Golden1 and the starter can snag it back.
    weed.in_command(bot2, _Trig('Golden1', 'in'))
    assert len(bot2.said) == 2
    assert _is_snag(weed, bot2.said[1][0], 'Golden1', 'Pomni')
    weed.in_command(bot2, _Trig('Mike-420', 'in'))
    assert len(bot2.said) == 3
    assert _is_snag(weed, bot2.said[2][0], 'Mike-420', 'Golden1')
    assert bot2.notices == []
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
    # A second wave of the same nicks never duplicates them in the session.
    # The last joiner (User39) holds it, so User0 snags it back.
    assert weed.ACTIVE_SESSIONS['#cyberspace']['holder'] == 'User39'
    assert weed._join_session('#Cyberspace', 'User0')[0] == 'grab'
    assert weed.ACTIVE_SESSIONS['#cyberspace']['holder'] == 'User0'
    assert weed._join_session('#Cyberspace', 'User0')[0] == 'holding'
    assert len(weed.ACTIVE_SESSIONS['#cyberspace']['nicks']) == 41
