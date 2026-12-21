"""Unhinged mode session tracking in ai-multi.py: only the bot's own lines sent while
unhinged was on are left out of normal-mode context (per-user history, channel log,
reviews, chime-ins, PM directives, in-flight replies)."""

import datetime
import tempfile
import logging
import os
import sqlite3
import threading
import time
from collections import deque
from types import SimpleNamespace

import pytest

ai = None
TMP = None


@pytest.fixture(autouse=True)
def _bind(request, tmp_path):
    global ai, TMP
    ai = request.getfixturevalue('ai')
    TMP = str(tmp_path)
    while not ai.API_TASK_QUEUE.empty():
        ai.API_TASK_QUEUE.get_nowait()
    yield


class Bot:
    logger = logging.getLogger('t')
    def __init__(self, db):
        self.nick = 'glitchy'
        self.memory = {'grok_db_path': db, 'grok_channel_settings_cache': {}, 'grok_channel_log': {},
                       'grok_say_lock': threading.Lock(), 'grok_history': {}, 'grok_locks': {},
                       'grok_locks_lock': threading.Lock()}
        self.said = []
        self.channels = {}
    def say(self, text, dest=None):
        self.said.append((dest, text)); ai._log_bot_channel_line(self, dest, text)
    def action(self, text, dest=None): self.say(text, dest)
    def reply(self, text): self.said.append((None, text))

def newbot(name='a'):
    b = Bot(os.path.join(TMP, name + '.sqlite3')); ai._init_db(b); ai._load_unhinged_intervals(b); return b
def iso(ts): return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).replace(tzinfo=None).isoformat()


def test_toggle_intervals_casefold_repeats_persist():
    b = newbot('toggle')
    assert ai._db_set_channel_unhinged(b, '#CyberSpace', True)
    on1 = ai._unhinged_intervals(b, '#cyberspace')[0][0]
    ai._db_set_channel_unhinged(b, '#cyberspace', True)          # on/on no-op
    assert len(ai._unhinged_intervals(b, '#CYBERSPACE')) == 1
    time.sleep(0.01); ai._db_set_channel_unhinged(b, '#Cyberspace', False)
    ai._db_set_channel_unhinged(b, '#cyberspace', False)          # off/off no-op
    ivs = ai._unhinged_intervals(b, '#cyberspace'); assert len(ivs) == 1 and ivs[0][1] > on1
    ai._db_set_channel_unhinged(b, '#cyberspace', True); ai._db_set_channel_unhinged(b, '#cyberspace', False)
    assert len(ai._unhinged_intervals(b, '#cyberspace')) == 2
    assert ai._unhinged_intervals(b, '#other') == []              # isolation
    # restart: fresh memory, same DB
    b2 = Bot(b.memory['grok_db_path']); ai._init_db(b2); ai._load_unhinged_intervals(b2)
    assert ai._unhinged_intervals(b2, '#cyberspace') == ivs + [ai._unhinged_intervals(b, '#cyberspace')[1]]
    assert 'grok_unhinged_off_at' not in b2.memory

def test_boundaries_and_on_mode_no_filter():
    b = newbot('bound')
    ai._unhinged_record(b, '#c', True, now=1000.0); ai._unhinged_record(b, '#c', False, now=2000.0)
    ai._unhinged_record(b, '#c', True, now=3000.0); ai._unhinged_record(b, '#c', False, now=4000.0)
    b.memory['grok_channel_settings_cache']['#c'] = {'unhinged': 0}
    h = ai._unhinged_hidden_intervals(b, '#C')
    for ts, exp in [(999.99, False), (1000.0, True), (1500, True), (2000.0, True), (2000.01, False),
                    (2500, False), (3000, True), (4000.5, False), (iso(1500), True), (iso(2500), False)]:
        assert ai._unhinged_ts_hidden(h, ts) == exp, (ts, exp)
    assert ai._unhinged_hidden_intervals(b, '#d') == []
    b.memory['grok_channel_settings_cache']['#c'] = {'unhinged': 1}
    assert ai._unhinged_hidden_intervals(b, '#c') == []           # on: nothing hidden
    assert ai._unhinged_hidden_intervals(b, 'SomeNick') == []

def test_legacy_migration_no_fabrication():
    db = os.path.join(TMP, 'legacy.sqlite3'); b = Bot(db); ai._init_db(b)
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO grok_channel_settings (channel, talkback, enabled, unhinged) VALUES ('#cyberspace',1,1,1)")
    now = time.time()
    b.memory['grok_unhinged_off_at'] = {'#Oldoff': now - 100, '#ancient': now - 90 * 86400}
    ai._load_unhinged_intervals(b)
    assert ai._unhinged_intervals(b, '#cyberspace') == [[None, None]]
    assert ai._unhinged_intervals(b, '#oldoff') == [[None, now - 100]]
    assert ai._unhinged_intervals(b, '#ancient') == []
    ai._load_unhinged_intervals(b)                                # idempotent on reload
    assert ai._unhinged_intervals(b, '#cyberspace') == [[None, None]]
    ai._db_set_channel_unhinged(b, '#cyberspace', False)
    iv = ai._unhinged_intervals(b, '#cyberspace'); assert iv[0][0] is None and iv[0][1] is not None
    h = ai._unhinged_hidden_intervals(b, '#cyberspace')
    assert ai._unhinged_ts_hidden(h, 0.0) and not ai._unhinged_ts_hidden(h, time.time() + 5)
    assert ai._unhinged_recently_off(b, '#cyberspace')

def test_pruning():
    b = newbot('prune'); now = time.time(); keep = ai.UNHINGED_INTERVAL_KEEP_SECS
    ai._unhinged_record(b, '#p', True, now=now - keep - 200); ai._unhinged_record(b, '#p', False, now=now - keep - 100)
    ai._unhinged_record(b, '#p', True, now=now); ai._unhinged_record(b, '#p', False, now=now + 1)
    assert len(ai._unhinged_intervals(b, '#p')) == 1
    b2 = Bot(b.memory['grok_db_path']); ai._load_unhinged_intervals(b2); assert len(ai._unhinged_intervals(b2, '#p')) == 1

def test_span_and_snapshot_marker():
    b = newbot('span')
    ai._unhinged_record(b, '#s', True, now=100.0)
    ai._unhinged_add_span(b, '#s', 150, 160); assert len(ai._unhinged_intervals(b, '#s')) == 1   # covered by open
    ai._unhinged_record(b, '#s', False, now=200.0)
    ai._unhinged_add_span(b, '#s', 205, 210); assert ai._unhinged_intervals(b, '#s')[-1] == [205.0, 210.0]
    ai._unhinged_add_span(b, 'nick', 1, 2); assert ai._unhinged_intervals(b, 'nick') == []
    assert ai._messages_unhinged([{'role': 'system', 'content': 'x\n\n' + ai._UNHINGED_PROMPT}])
    assert not ai._messages_unhinged([{'role': 'system', 'content': 'log: UNHINGED MODE: lol'}])
    assert not ai._messages_unhinged([{'role': 'user', 'content': ai._UNHINGED_PROMPT}])

def test_history_with_ts():
    b = newbot('hist')
    ai._db_add_turn(b, 'End3r', 'user', 'hi', '#c'); ai._db_add_turn(b, 'End3r', 'assistant', 'yo', '#c')
    rows = ai._db_get_recent(b, 'end3r', channel='#c', with_ts=True)
    assert [r[:2] for r in rows] == [('user', 'hi'), ('assistant', 'yo')] and isinstance(rows[0][2], str)
    assert ai._db_get_recent(b, 'end3r', channel='#c') == [('user', 'hi'), ('assistant', 'yo')]
    ts = ai._unhinged_ts_hidden([[time.time() - 60, time.time() + 60]], rows[1][2]); assert ts

def test_directive_context_filters_only_unhinged_bot_lines():
    b = newbot('dir')
    b.config = SimpleNamespace(ai_multi=SimpleNamespace(system_prompt='persona'))
    log = b.memory['grok_channel_log']['#c'] = deque(maxlen=300)
    log.extend([('glitchy', 'tame before', 100.0), ('snOwbLAzE', 'user during', 150.0), ('glitchy', 'VULGAR during', 150.0),
                ('glitchy', 'tame after', 250.0)])
    ai._unhinged_record(b, '#c', True, now=120.0); ai._unhinged_record(b, '#c', False, now=200.0)
    b.memory['grok_channel_settings_cache']['#c'] = {'unhinged': 0}
    ai._enqueue_channel_directive(b, SimpleNamespace(nick='End3r', sender='End3r'), '#c', 'say hi')
    blob = repr(ai.API_TASK_QUEUE.get_nowait()['messages'])
    assert 'tame before' in blob and 'tame after' in blob and 'user during' in blob and 'VULGAR during' not in blob, blob[:400]

def test_worker_inflight_off_transition_marks_reply():
    b = newbot('worker'); b.memory['grok_session'] = object(); b.memory['grok_chat_session'] = None
    b.memory['grok_api_failures'] = {}; b.memory['grok_stats'] = ai._fresh_ai_stats(time.time())
    b.config = SimpleNamespace(ai_multi=SimpleNamespace(chat_backend='ollama', search_backend='none', model='m',
                               ollama_url='http://x', ollama_model='m', system_prompt='p'))
    ai._db_set_channel_unhinged(b, '#w', True)
    msgs = [{'role': 'system', 'content': 'p'}, {'role': 'system', 'content': ai._UNHINGED_PROMPT},
            {'role': 'user', 'content': 'roast me'}]
    def fake_api(bot, messages, *a, **k):
        ai._db_set_channel_unhinged(b, '#w', False)   # op turns it off while the request is in flight
        time.sleep(0.01)
        return 'savage inflight line', []
    o1, o2, o3 = ai._call_chat_completions_api, ai.TYPING_DELAY_MIN, ai.TYPING_DELAY_MAX
    ai._call_chat_completions_api = fake_api; ai.TYPING_DELAY_MIN = ai.TYPING_DELAY_MAX = 0
    try:
        tr = SimpleNamespace(nick='End3r', sender='#w', group=lambda n=0: 'glitchy roast me', tags={}, account=None)
        ai._api_worker(bot=b, trigger=tr, messages=msgs, review_mode=False, is_pm=False, bot_nick='glitchy',
                       chan_lock=threading.Lock(), stop_event=threading.Event())
    finally:
        ai._call_chat_completions_api, ai.TYPING_DELAY_MIN, ai.TYPING_DELAY_MAX = o1, o2, o3
    assert any('savage inflight line' in t for _, t in b.said), b.said
    h = ai._unhinged_hidden_intervals(b, '#w')
    line = [e for e in b.memory['grok_channel_log']['#w'] if 'savage inflight' in e[1]][0]
    assert ai._unhinged_ts_hidden(h, line[2]), (h, line)
    rows = ai._db_get_recent(b, 'end3r', channel='#w', with_ts=True)
    asst = [r for r in rows if r[0] == 'assistant']; assert asst and ai._unhinged_ts_hidden(h, asst[-1][2]), (h, rows)
    # PM directive into a channel (is_pm=True + target_channel) is marked too
    ai._db_set_channel_unhinged(b, '#w2', True)
    ai._call_chat_completions_api = lambda bot, m, *a, **k: (ai._db_set_channel_unhinged(b, '#w2', False), ('directive savage', []))[1]
    ai.TYPING_DELAY_MIN = ai.TYPING_DELAY_MAX = 0
    try:
        tr = SimpleNamespace(nick='End3r', sender='End3r', group=lambda n=0: 'x', tags={}, account=None)
        ai._api_worker(bot=b, trigger=tr, messages=msgs, review_mode=False, is_pm=True, bot_nick='glitchy',
                       chan_lock=threading.Lock(), stop_event=threading.Event(), target_channel='#w2', admin_pm_nick='End3r')
    finally:
        ai._call_chat_completions_api, ai.TYPING_DELAY_MIN, ai.TYPING_DELAY_MAX = o1, o2, o3
    l2 = [e for e in b.memory['grok_channel_log']['#w2'] if 'directive savage' in e[1]][0]
    assert ai._unhinged_ts_hidden(ai._unhinged_hidden_intervals(b, '#w2'), l2[2])
    # a tame reply produced after off is not hidden
    assert not ai._unhinged_ts_hidden(h, time.time() + 1)


class Cfg:
    def __init__(self, **kw): self.__dict__.update(kw)
    def __getattr__(self, name):
        attr = ai.AiMultiSection.__dict__.get(name)
        d = getattr(attr, 'default', None)
        if d is None: raise AttributeError(name)
        return d

def _handle_messages(b, text, nick='End3r', chan='#h'):
    while not ai.API_TASK_QUEUE.empty(): ai.API_TASK_QUEUE.get_nowait()
    tr = SimpleNamespace(nick=nick, sender=chan, group=lambda n=0: text, groups=lambda: (text,), tags={},
                         account=None, hostmask=f'{nick}!u@h', host='h', user='u', ctcp=None, is_privmsg=False,
                         admin=False, owner=False, plain=text, args=[chan, text], event='PRIVMSG', raw='', match=None,
                         time=datetime.datetime.now(datetime.timezone.utc), urls=())
    ai.handle(b, tr, _intent_decided=True)
    tasks = []
    while not ai.API_TASK_QUEUE.empty(): tasks.append(ai.API_TASK_QUEUE.get_nowait())
    assert tasks, ('no task', b.said)
    return repr(tasks[-1].get('messages'))

def test_handle_history_and_log_filtering():
    b = newbot('handle')
    b.memory.update({'grok_session': object(), 'grok_chat_session': None, 'grok_api_disabled': False,
                     'grok_last': ai._BoundedTTLCache(), 'grok_dedup_cache': ai._BoundedTTLCache(),
                     'grok_user_last_cache': ai._BoundedTTLCache(), 'grok_api_failures': {}, 'grok_chimein_last': {},
                     'grok_channel_personality': {}, 'grok_user_personality': {}, 'grok_learn_counters': {},
                     'grok_stats': ai._fresh_ai_stats(time.time()), 'grok_last_prompt': {}, 'grok_fallback_openai': None,
                     'grok_admin_ignored': set()})
    b.config = SimpleNamespace(ai_multi=Cfg(system_prompt='persona'), core=SimpleNamespace(owner='x', admins=[], prefix=r'\$', help_prefix='$'))
    now = time.time()
    # two sessions, tame replies in between and after
    ai._unhinged_record(b, '#h', True, now=now - 600); ai._unhinged_record(b, '#h', False, now=now - 500)
    ai._unhinged_record(b, '#h', True, now=now - 300); ai._unhinged_record(b, '#h', False, now=now - 200)
    b.memory['grok_channel_settings_cache']['#h'] = {'unhinged': 0}
    log = b.memory['grok_channel_log']['#h'] = deque(maxlen=300)
    with sqlite3.connect(b.memory['grok_db_path']) as c:
        for off, role, text in [(700, 'user', 'U-early'), (690, 'assistant', 'TAME-early'), (550, 'user', 'U-s1'),
                                (549, 'assistant', 'VULGAR-s1'), (400, 'user', 'U-mid'), (399, 'assistant', 'TAME-mid'),
                                (250, 'user', 'U-s2'), (249, 'assistant', 'VULGAR-s2'), (100, 'user', 'U-late'), (99, 'assistant', 'TAME-late')]:
            c.execute('INSERT INTO grok_user_history (nick, source, role, text, ts) VALUES (?,?,?,?,?)', ('end3r', '#h', role, text, iso(now - off)))
            log.append(('End3r' if role == 'user' else 'glitchy', 'LOG-' + text, now - off))
    log.append(('glitchy', 'LOG-boundary-on', now - 300)); log.append(('glitchy', 'LOG-boundary-off', now - 200))
    log.append(('Other', 'LOG-other-during', now - 260))
    blob = _handle_messages(b, 'glitchy what is up')
    for keep in ('U-early', 'TAME-early', 'U-s1', 'U-mid', 'TAME-mid', 'U-s2', 'U-late', 'TAME-late',
                 'LOG-TAME-early', 'LOG-TAME-mid', 'LOG-TAME-late', 'LOG-U-s1', 'LOG-other-during'):
        assert keep in blob, ('missing', keep, blob[:3000])
    for drop in ('VULGAR-s1', 'VULGAR-s2', 'LOG-boundary-on', 'LOG-boundary-off'):
        assert drop not in blob, ('leaked', drop)
    assert 'Unhinged mode is now OFF' in blob
    # other channel unaffected by #h intervals
    b.memory['grok_channel_settings_cache']['#z'] = {'unhinged': 0}
    b.memory['grok_channel_log']['#z'] = deque([('glitchy', 'Z-own-line', now - 250)], maxlen=300)
    assert 'Z-own-line' in _handle_messages(b, 'glitchy hey', chan='#z')
    # on mode: unhinged prompt present, own lines kept (unchanged behavior)
    ai._db_set_channel_unhinged(b, '#h', True)
    blob = _handle_messages(b, 'glitchy roast me', nick='Raya')
    assert 'UNHINGED MODE:' in blob and 'LOG-VULGAR-s2' in blob and 'Unhinged mode is now OFF' not in blob


def test_handle_answers_newest_speaker_not_pending_roast():
    """2026-11-26 #Cyberspace: Golden1 asked for a roast of Vaggi, End3r said "fuck you glitchy"
    a second later, and End3r's reply was another Vaggi roast."""
    b = newbot('focus')
    b.memory.update({'grok_session': object(), 'grok_chat_session': None, 'grok_api_disabled': False,
                     'grok_last': ai._BoundedTTLCache(), 'grok_dedup_cache': ai._BoundedTTLCache(),
                     'grok_user_last_cache': ai._BoundedTTLCache(), 'grok_api_failures': {}, 'grok_chimein_last': {},
                     'grok_channel_personality': {}, 'grok_user_personality': {}, 'grok_learn_counters': {},
                     'grok_stats': ai._fresh_ai_stats(time.time()), 'grok_last_prompt': {}, 'grok_fallback_openai': None,
                     'grok_admin_ignored': set()})
    b.config = SimpleNamespace(ai_multi=Cfg(system_prompt='persona'), core=SimpleNamespace(owner='x', admins=[], prefix=r'\$', help_prefix='$'))
    now = time.time()
    ai._db_set_channel_unhinged(b, '#cy', True)
    b.memory['grok_channel_log']['#cy'] = deque([
        ('Golden1', '$unhinged on', now - 10),
        ('glitchy', 'Unhinged mode is ON for #cy.', now - 10),
        ('Golden1', 'glitchy roast Vaggi nickname and her jokes', now - 1),
        ('End3r', 'fuck you glitchy', now),
    ], maxlen=300)
    tr = SimpleNamespace(nick='End3r', sender='#cy', group=lambda n=0: 'fuck you glitchy',
                         groups=lambda: ('fuck you glitchy',), tags={}, account=None, hostmask='End3r!u@h', host='h',
                         user='u', ctcp=None, is_privmsg=False, admin=False, owner=False, plain='fuck you glitchy',
                         args=['#cy', 'fuck you glitchy'], event='PRIVMSG', raw='', match=None,
                         time=datetime.datetime.now(datetime.timezone.utc), urls=())
    while not ai.API_TASK_QUEUE.empty(): ai.API_TASK_QUEUE.get_nowait()
    ai.handle(b, tr, _intent_decided=True)
    tasks = []
    while not ai.API_TASK_QUEUE.empty(): tasks.append(ai.API_TASK_QUEUE.get_nowait())
    assert tasks, ('no task', b.said)
    msgs = tasks[-1]['messages']
    assert tasks[-1]['trigger'].nick == 'End3r'
    focus = [i for i, m in enumerate(msgs) if m['role'] == 'system' and 'The next user message is from End3r' in m['content']]
    assert focus, msgs
    note = msgs[focus[-1]]['content']
    assert 'comeback aimed at End3r' in note and 'Golden1' in note
    # Unhinged mode is still on, and the focus note comes after its reminder, right before the user turn.
    rem = [i for i, m in enumerate(msgs) if m['role'] == 'system' and m['content'] == ai._UNHINGED_REMINDER]
    assert rem and rem[-1] < focus[-1]
    assert any('UNHINGED MODE:' in str(m['content']) for m in msgs)
    assert msgs[-1]['role'] == 'user' and 'fuck you glitchy' in msgs[-1]['content']


def _focus_bot(name, unhinged):
    b = newbot(name)
    b.memory.update({'grok_session': object(), 'grok_chat_session': None, 'grok_api_disabled': False,
                     'grok_last': ai._BoundedTTLCache(), 'grok_dedup_cache': ai._BoundedTTLCache(),
                     'grok_user_last_cache': ai._BoundedTTLCache(), 'grok_api_failures': {}, 'grok_chimein_last': {},
                     'grok_channel_personality': {}, 'grok_user_personality': {}, 'grok_learn_counters': {},
                     'grok_stats': ai._fresh_ai_stats(time.time()), 'grok_last_prompt': {}, 'grok_fallback_openai': None,
                     'grok_admin_ignored': set()})
    b.config = SimpleNamespace(ai_multi=Cfg(system_prompt='persona'), core=SimpleNamespace(owner='x', admins=[], prefix=r'\$', help_prefix='$'))
    ai._db_set_channel_unhinged(b, '#cy', unhinged)
    b.memory['grok_channel_log']['#cy'] = deque(maxlen=300)
    return b


def _task_for(b, text, nick='suits', ctcp=None):
    tr = SimpleNamespace(nick=nick, sender='#cy', group=lambda n=0: text, groups=lambda: (text,), tags={},
                         account=None, hostmask=f'{nick}!u@h', host='h', user='u', ctcp=ctcp, is_privmsg=False,
                         admin=False, owner=False, plain=text, args=['#cy', text], event='PRIVMSG', raw='',
                         match=None, time=datetime.datetime.now(datetime.timezone.utc), urls=())
    while not ai.API_TASK_QUEUE.empty(): ai.API_TASK_QUEUE.get_nowait()
    ai._PENDING.pop('#cy', None)  # drained by hand, so the per-channel pending cap never resets itself
    ai.handle(b, tr, _intent_decided=True)
    tasks = []
    while not ai.API_TASK_QUEUE.empty(): tasks.append(ai.API_TASK_QUEUE.get_nowait())
    assert tasks, ('no task', b.said)
    return tasks[-1]


@pytest.mark.parametrize('unhinged', [False, True])
def test_handle_alive_dead_questions_search_and_carry_fact_guard(unhinged):
    """2026-11-29 #Cyberspace: 'did you hear charlie kirk is still alive' got 'yeah he's kicking'."""
    b = _focus_bot('fact%d' % unhinged, unhinged)
    for i, line in enumerate(('glitchy: did you hear charlie kirk is still alive', 'glitchy is charlie kirk dead?',
                              'glitchy but there was a funeral or wasnt there?')):
        task = _task_for(b, line, nick='asker%d' % i)
        assert task['search_mode'] is True, line
        blob = repr(task['messages'])
        assert 'never agree with a loaded or leading claim' in blob.lower()
        assert ('UNHINGED MODE:' in blob) is unhinged
        if unhinged:
            assert 'never confirm a loaded claim about a real person' in blob


@pytest.mark.parametrize('unhinged', [False, True])
def test_handle_roast_and_chat_do_not_search(unhinged):
    b = _focus_bot('plain%d' % unhinged, unhinged)
    for i, line in enumerate(('glitchy roast Vaggi nickname and her jokes', 'fuck you glitchy')):
        task = _task_for(b, line, nick='talker%d' % i)
        assert task['search_mode'] is False, line


def test_handle_does_not_reanswer_hidden_unhinged_question():
    """2026-12-02 #Cyberspace: after $unhinged off, 'review Citizen Vigilante'
    also re-answered End3r's earlier excuses question because that unhinged
    reply was stripped from context, leaving the question looking open.
    """
    b = _focus_bot('excuses', False)
    now = time.time()
    ai._unhinged_record(b, '#cy', True, now=now - 540)
    ai._unhinged_record(b, '#cy', False, now=now - 520)
    b.memory['grok_channel_settings_cache']['#cy'] = {'unhinged': 0}
    q = 'how do u call people who always make excuses and never admit their fault?'
    vulgar = "spineless blame-shifters who rewrite every fuckup as someone else's fault"
    b.memory['grok_channel_log']['#cy'] = deque([
        ('Golden1', 'glitchy ' + q, now - 720),
        ('glitchy', 'Golden1: excuse artists dodging blame like pros', now - 710),
        ('End3r', '$unhinged on', now - 540),
        ('glitchy', 'Unhinged mode is ON for #Cyberspace.', now - 540),
        ('End3r', 'glitchy ' + q, now - 535),
        ('glitchy', vulgar, now - 530),
        ('End3r', 'better', now - 525),
        ('End3r', '$unhinged off', now - 520),
        ('glitchy', 'Unhinged mode is OFF for #Cyberspace.', now - 520),
        ('Golden1', 'Katia review Citizen Vigilante', now - 20),
        ('KSCC', 'Golden1, Citizen Vigilante sounds like a clumsy, grim revenge thriller: critics fault its flat characters', now - 10),
        ('Golden1', 'lol', now - 5),
        ('End3r', 'glitchy review Citizen Vigilante', now),
    ], maxlen=300)
    with sqlite3.connect(b.memory['grok_db_path']) as c:
        c.execute(
            'INSERT INTO grok_user_history (nick, source, role, text, ts) VALUES (?,?,?,?,?)',
            ('end3r', '#cy', 'user', q, iso(now - 535)),
        )
        c.execute(
            'INSERT INTO grok_user_history (nick, source, role, text, ts) VALUES (?,?,?,?,?)',
            ('end3r', '#cy', 'assistant', vulgar, iso(now - 530)),
        )
    task = _task_for(b, 'glitchy review Citizen Vigilante', nick='End3r')
    msgs = task['messages']
    blob = repr(msgs)
    user_turns = [m['content'] for m in msgs if m['role'] == 'user']
    assert user_turns and 'review Citizen Vigilante' in user_turns[-1]
    for content in user_turns[:-1]:
        assert 'always make excuses' not in content, content
    assert vulgar not in blob
    assert 'spineless blame-shifters' not in blob
    assert ai._UNHINGED_REPLY_PLACEHOLDER in blob
    assert 'excuse artists dodging blame' in blob
    assert 'UNHINGED MODE:' not in blob
    assert 'Questions from that period were already answered' in blob
    assert 'never agree with a loaded or leading claim' in blob.lower()
    focus = [m['content'] for m in msgs if m['role'] == 'system' and 'The next user message is from End3r' in m['content']]
    assert focus and 'already answered' in focus[-1] and 'do not answer them again' in focus[-1]


@pytest.mark.parametrize('unhinged', [False, True])
def test_handle_goofy_action_and_banter_play_along(unhinged):
    """2026-12-03 #Cyberspace: fart /me's got shrugs/stands firm; 'my beef is Strong' got 'your source is all talk'."""
    b = _focus_bot('banter%d' % unhinged, unhinged)
    task = _task_for(b, 'farts on glitchy', nick='End3r', ctcp='ACTION')
    assert task['is_action'] is True
    assert task['search_mode'] is False
    blob = repr(task['messages'])
    assert 'Yes-and it' in blob
    assert 'short deadpan reaction' not in blob
    assert 'shrugging it off' in blob
    assert 'PLAY ALONG' in blob
    assert 'yes-and it' in blob
    assert 'Do NOT apply this rule to jokes, bits, roleplay' in blob
    assert 'talk about a "source"' in blob
    assert ('UNHINGED MODE:' in blob) is unhinged
    if unhinged:
        assert 'yes-and them' in blob
        assert 'Jokes and bits about you or the room are not news' in blob
        assert 'never confirm a loaded claim about a real person' in blob
    for i, line in enumerate((
        'glitchy you would be dead',
        'glitchy naw nigga, my beef is Strong!',
        'glitchy you are no fun',
    )):
        task = _task_for(b, line, nick='End3r%d' % i)
        assert task['search_mode'] is False, line
        assert task['is_action'] is False
        blob = repr(task['messages'])
        assert 'PLAY ALONG' in blob, line
        assert 'Do NOT apply this rule to jokes, bits, roleplay' in blob
        assert ('UNHINGED MODE:' in blob) is unhinged


@pytest.mark.parametrize('unhinged', [False, True])
def test_handle_includes_canon_powers_for_speaker_and_named(unhinged):
    """Powers for the speaker and nicks named in the line belong in the prompt; others do not."""
    pw = ai._load_power_module()
    assert pw is not None
    td = tempfile.TemporaryDirectory()
    pw.reset_for_tests()
    try:
        b = _focus_bot('pwr%d' % unhinged, unhinged)
        b.config.core.homedir = td.name
        pw.load(b)
        assert pw.set_channel_enabled(b, '#cy', True)
        assert pw.add_power(b, 'End3r', 'cast fireball', account='end3r')[0] == 'ok'
        assert pw.add_power(b, 'End3r', 'super fart', account='end3r')[0] == 'ok'
        assert pw.add_power(b, 'Golden1', 'laser eyes')[0] == 'ok'
        assert pw.add_power(b, 'Weasel', 'time stop')[0] == 'ok'
        now = time.time()
        b.memory['grok_channel_log']['#cy'] = deque([
            ('Golden1', 'hey', now - 10),
            ('Weasel', 'yo', now - 5),
        ], maxlen=300)
        def power_note(task):
            notes = [m['content'] for m in task['messages']
                     if m.get('role') == 'system' and 'CANON POWERS:' in m.get('content', '')]
            assert notes, ('missing canon powers note', task['messages'])
            return notes[-1]
        task = _task_for(b, 'glitchy i cast fireball at Golden1', nick='End3r')
        note = power_note(task)
        assert 'matches either power' in note
        assert 'End3r: cast fireball; super fart' in note
        assert "VALID CANON CAST: End3r is using their saved power 'cast fireball'" in note
        assert 'Golden1: laser eyes' in note
        assert 'Weasel' not in note and 'time stop' not in note
        assert 'Plain chat that is not claiming a power is unaffected' in note
        assert 'vivid, funny, specific' in note
        assert 'Name the power' in note
        assert "creative effect" in note
        assert "target's reaction" in note
        assert '1-2 short IRC lines' in note
        assert 'ACTION' in note
        assert 'Vary the wording' in note
        assert 'Preserve the exact capitalization of nicks' in note
        assert 'never lowercase a nick' in note
        assert 'End3r, not end3r' in note
        assert 'Golden1, not golden1' in note
        assert 'Mike-420' not in note
        assert 'Pomni' in note
        assert 'never invent a target' in note
        assert "End3r's fireball turn Pomni's eyebrows" in note
        assert 'tags X with a wink' in note
        assert 'Shields, wards, and other defensive powers' in note
        if unhinged:
            assert 'go fully explicit and savage' in note
            assert 'cheeky innuendo' not in note
            assert "saying 'keep it pg'" not in note
        else:
            assert 'cheeky innuendo' in note
            assert "saying 'keep it pg'" in note
            assert 'go fully explicit and savage' not in note
        assert 'Trust the VALID CANON CAST or NOT A MATCH verdict' in note
        blob = repr(task['messages'])
        assert ('UNHINGED MODE:' in blob) is unhinged
        # /me action also carries the caster and the target
        task = _task_for(b, 'casts fireball at Golden1 and glitchy', nick='SoulCareer', ctcp='ACTION')
        assert task['is_action'] is True
        note = power_note(task)
        assert 'SoulCareer: (none)' in note
        assert 'Golden1: laser eyes' in note
        assert 'Weasel' not in note
        # Plain chat is not a cast: no roster, and no vivid new-cast script.
        task = _task_for(b, 'glitchy hey there', nick='Talker0')
        note = power_note(task)
        assert 'not a cast' in note
        assert 'Do not narrate a new power result' in note
        assert 'Talker0: (none)' not in note
        assert 'Golden1: laser eyes' not in note
        assert 'Weasel' not in note and 'time stop' not in note
    finally:
        pw.reset_for_tests()
        td.cleanup()


def test_handle_omits_canon_powers_when_channel_off():
    pw = ai._load_power_module()
    assert pw is not None
    td = tempfile.TemporaryDirectory()
    pw.reset_for_tests()
    try:
        b = _focus_bot('pwroff', False)
        b.config.core.homedir = td.name
        pw.load(b)
        assert pw.add_power(b, 'End3r', 'cast fireball')[0] == 'ok'
        assert pw.channel_enabled(b, '#cy') is False
        task = _task_for(b, 'glitchy i cast fireball at Golden1', nick='End3r')
        notes = [m.get('content', '') for m in task['messages']
                 if m.get('role') == 'system' and 'CANON POWERS:' in m.get('content', '')]
        assert notes == []
    finally:
        pw.reset_for_tests()
        td.cleanup()



def test_load_power_module_prefers_rehashed_ibot_plugin():
    """$rehash reloads ibot_plugins.power but used to leave a stale sys.modules['power'] alias.

    2026-12-03 19:10 Central #Cyberspace: after $rehash, casts still came back
    'power nails pomni right on target' / 'power strikes pomni again' because
    the CANON POWERS note was served from the pre-rehash module.
    """
    import sys
    import types
    stale = types.ModuleType('power')
    stale.prompt_note = lambda *a, **k: (
        "CANON POWERS: each chatter has up to two saved superpowers. "
        "If it matches either power, treat it as canon and play along."
    )
    fresh = types.ModuleType('ibot_plugins.power')
    fresh.prompt_note = lambda *a, **k: (
        "CANON POWERS: each chatter has up to two saved superpowers. "
        "If it matches either power, it is a valid canon cast: narrate a vivid, funny, specific "
        "result. Name the power. Preserve the exact capitalization of nicks. "
        "Unhinged mode: go fully explicit and savage."
    )
    old_power = sys.modules.get('power')
    old_live = sys.modules.get('ibot_plugins.power')
    try:
        sys.modules['power'] = stale
        sys.modules['ibot_plugins.power'] = fresh
        mod = ai._load_power_module()
        assert mod is fresh
        assert sys.modules['power'] is fresh
        note = ai._powers_prompt_note(None, None, 'glitchy I cast fireball at Golden1', 'End3r', 'glitchy')
        assert 'vivid, funny, specific' in note
        assert 'Name the power' in note
        assert 'Preserve the exact capitalization of nicks' in note
        assert 'go fully explicit and savage' in note
        assert 'treat it as canon and play along' not in note
    finally:
        if old_power is not None:
            sys.modules['power'] = old_power
        else:
            sys.modules.pop('power', None)
        if old_live is not None:
            sys.modules['ibot_plugins.power'] = old_live
        else:
            sys.modules.pop('ibot_plugins.power', None)



@pytest.mark.parametrize('unhinged', [False, True])
def test_handle_canon_powers_prompt_keeps_nick_case_and_is_mode_aware(unhinged):
    """Inspect the actual messages payload sent for a cast (2026-12-03 19:38 Central).

    After the restart, unhinged was ON but the mixed note still said 'cheeky innuendo',
    and replies were 'tags pomni/mike-420 with a wink' with lowercased nicks.
    """
    pw = ai._load_power_module()
    assert pw is not None
    td = tempfile.TemporaryDirectory()
    pw.reset_for_tests()
    try:
        b = _focus_bot('castprompt%d' % unhinged, unhinged)
        b.config.core.homedir = td.name
        pw.load(b)
        assert pw.set_channel_enabled(b, '#cy', True)
        assert pw.add_power(b, 'Golden1', 'Anal sex')[0] == 'ok'
        b.users = {
            'Golden1': SimpleNamespace(nick='Golden1'),
            'Pomni': SimpleNamespace(nick='Pomni'),
            'Mike-420': SimpleNamespace(nick='Mike-420'),
            'End3r': SimpleNamespace(nick='End3r'),
        }
        b.channels = {
            '#cy': SimpleNamespace(users=dict(b.users)),
        }
        now = time.time()
        b.memory['grok_channel_log']['#cy'] = deque([
            ('Golden1', 'hey', now - 10),
            ('Pomni', 'yo', now - 5),
            ('Mike-420', 'sup', now - 3),
        ], maxlen=300)
        task = _task_for(b, 'glitchy i cast anal sex on Pomni', nick='Golden1')
        notes = [m['content'] for m in task['messages']
                 if m.get('role') == 'system' and 'CANON POWERS:' in m.get('content', '')]
        assert notes, ('missing canon powers note', task['messages'])
        note = notes[-1]
        # The prompt actually queued for the API (this is the payload, not a unit stub).
        assert 'Golden1: Anal sex' in note
        assert 'Pomni: (none)' in note
        assert 'pomni:' not in note
        assert "End3r's fireball turn Pomni's eyebrows" in note
        assert 'stop-drop-and-rolls into the snack table' in note
        assert 'tags X with a wink' in note
        assert 'never lowercase a nick' in note
        blob = repr(task['messages'])
        if unhinged:
            assert 'go fully explicit and savage' in note
            assert 'cheeky innuendo' not in note
            assert 'play along with cheeky innuendo' not in note
            assert 'UNHINGED MODE:' in blob
            assert ai._UNHINGED_PROMPT in blob
            assert ai._UNHINGED_OFF_NOTE not in blob
        else:
            assert 'cheeky innuendo' in note
            assert 'go fully explicit and savage' not in note
            assert 'UNHINGED MODE:' not in blob
            assert ai._UNHINGED_PROMPT not in blob
        # Temperature: unhinged bumps 0.95 by 0.1, capped at 1.1.
        assert ai._request_temperature(False, unhinged, False) == (1.05 if unhinged else 0.95)
        # Output casing is restored even if the model lowercases nicks.
        lowered = 'anal sex power tags pomni with a playful wink'
        fixed = pw.restore_nicks_in_reply(
            b, task['trigger'], lowered,
            'glitchy i cast anal sex on Pomni', 'Golden1', 'glitchy',
        )
        assert 'Pomni' in fixed and 'pomni' not in fixed
    finally:
        pw.reset_for_tests()
        td.cleanup()


def _power_iso_bot(name, unhinged, powers_on=True):
    pw = ai._load_power_module()
    assert pw is not None
    b = _focus_bot(name, unhinged)
    td = tempfile.mkdtemp(prefix='pwr-iso-')
    b.config.core.homedir = td
    pw.reset_for_tests()
    pw.load(b)
    if powers_on:
        assert pw.set_channel_enabled(b, '#cy', True)
    assert pw.add_power(b, 'End3r', 'anal sex', account='end3r')[0] == 'ok'
    assert pw.add_power(b, 'End3r', 'a lit joint', account='end3r')[0] == 'ok'
    assert pw.add_power(b, 'Golden1', 'laser eyes')[0] == 'ok'
    now = time.time()
    b.memory['grok_channel_log']['#cy'] = deque([
        ('End3r', 'This flavor is Dragon strawnana', now - 9000),
        ('jenny', 'glitchy what was the vape talk about', now - 4000),
        ('glitchy', 'jenny: you all were talking about vape flavors', now - 3990),
        ('Golden1', 'hey Golden1 here', now - 30),
        ('End3r', 'glitchy I use power 2 on Golden1', now),
    ], maxlen=300)
    with sqlite3.connect(b.memory['grok_db_path']) as c:
        c.execute('INSERT INTO grok_user_history (nick, source, role, text, ts) VALUES (?,?,?,?,?)',
                  ('end3r', '#cy', 'user', 'glitchy tell me a vape joke HISTVAPE', iso(now - 8000)))
        c.execute('INSERT INTO grok_user_history (nick, source, role, text, ts) VALUES (?,?,?,?,?)',
                  ('end3r', '#cy', 'assistant', 'HISTREPLY about dragonfruit pods', iso(now - 7990)))
        for nick, fact in (('end3r', 'End3r likes FACTVAPE mango ice'), ('golden1', 'Golden1 FACTGOLD trivia')):
            c.execute('INSERT INTO grok_user_profiles (nick, facts) VALUES (?,?)', (nick, json.dumps([fact])))
    return b, pw, td


import json
import shutil


@pytest.mark.parametrize('unhinged', [False, True])
@pytest.mark.parametrize('cast', ['glitchy I use power 2 on Golden1', 'glitchy I cast fireball at Golden1'])
def test_power_cast_prompt_is_isolated_from_old_context(unhinged, cast):
    """2026-12-20 #Cyberspace: 'glitchy I use power 2 on Golden1' narrated a
    'Dragon strawnana' cloud from vape talk hours earlier."""
    b, pw, td = _power_iso_bot('pwriso%d%s' % (unhinged, abs(hash(cast))), unhinged)
    try:
        task = _task_for(b, cast, nick='End3r')
        msgs = task['messages']
        blob = repr(msgs)
        notes = [m['content'] for m in msgs if m.get('role') == 'system' and 'CANON POWERS:' in m.get('content', '')]
        assert notes and 'End3r: anal sex; a lit joint' in notes[-1]
        assert 'Golden1: laser eyes' in notes[-1]
        assert msgs[-1]['role'] == 'user' and cast.replace('glitchy ', '', 1) in msgs[-1]['content']
        for leak in ('Dragon strawnana', 'vape talk', 'vape flavors', 'Recent channel conversation log',
                     'HISTVAPE', 'HISTREPLY', 'FACTVAPE', 'FACTGOLD', 'Profile for End3r', 'Profile for Golden1'):
            assert leak not in blob, (leak, blob)
        assert [m for m in msgs if m['role'] in ('user', 'assistant')] == [msgs[-1]]
        assert ('UNHINGED MODE:' in blob) is unhinged
    finally:
        pw.reset_for_tests()
        shutil.rmtree(td, ignore_errors=True)


@pytest.mark.parametrize('unhinged', [False, True])
def test_ordinary_chat_in_powers_on_channel_keeps_context(unhinged):
    b, pw, td = _power_iso_bot('pwrchat%d' % unhinged, unhinged)
    try:
        for i, line in enumerate(('glitchy what were people talking about?', 'glitchy hey there')):
            task = _task_for(b, line, nick='End3r' if i == 0 else 'Talker7')
            blob = repr(task['messages'])
            assert 'not a cast' in blob, line
            assert 'Dragon strawnana' in blob, (line, blob)
            assert 'Recent channel conversation log' in blob, line
            if i == 0:  # per-user history and profile belong to End3r
                assert 'HISTVAPE' in blob and 'HISTREPLY' in blob, (line, blob)
                assert 'FACTVAPE' in blob, (line, blob)
    finally:
        pw.reset_for_tests()
        shutil.rmtree(td, ignore_errors=True)


def test_cast_wording_in_powers_off_channel_keeps_context():
    b, pw, td = _power_iso_bot('pwrisooff', False, powers_on=False)
    try:
        task = _task_for(b, 'glitchy I cast fireball at Golden1', nick='End3r')
        blob = repr(task['messages'])
        assert 'CANON POWERS:' not in blob
        assert 'Dragon strawnana' in blob and 'HISTVAPE' in blob
    finally:
        pw.reset_for_tests()
        shutil.rmtree(td, ignore_errors=True)
