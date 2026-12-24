"""Offline tests for topic.py and its plain-English routing in ai-multi.py."""
import importlib.util
import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _shim():
    if 'sopel' in sys.modules and hasattr(sys.modules['sopel'], 'plugin'):
        return
    ibot_root = Path(os.environ['IBOT_ROOT']) if os.environ.get('IBOT_ROOT') else ROOT.parent / 'ibot'
    sys.path.insert(0, str(ibot_root))
    from ibot.loader import install_sopel_shim
    install_sopel_shim()


def _load(name, fname):
    spec = importlib.util.spec_from_file_location(name, ROOT / fname)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def tp(tmp_path):
    _shim()
    # No grok db unless a test makes one.
    os.environ['AI_GROK_DIR'] = str(tmp_path / 'nogrok')
    return _load('topic_plugin_test', 'topic.py')


class Chan:
    def __init__(self, topic='', privs=None):
        self.topic = topic
        self.privileges = dict(privs or {})
        self.privileges.setdefault('glitchy', 4)


class DB:
    def __init__(self):
        self.d = {}

    def get_channel_value(self, ch, key, default=None):
        return self.d.get((ch, key), default)

    def set_channel_value(self, ch, key, value):
        self.d[(ch, key)] = value


class Core:
    admins = []


class Cfg:
    core = Core()


class Bot:
    def __init__(self, topic='', privs=None, channel='#test'):
        self.said = []
        self.written = []
        self.nick = 'glitchy'
        self.channels = {channel: Chan(topic, privs)}
        self.db = DB()
        self.memory = {}
        self.config = Cfg()
        self.isupport = {}

    def say(self, text, destination=None):
        self.said.append(text)

    def reply(self, text, destination=None, **k):
        self.said.append(text)

    def write(self, args, text=None):
        self.written.append((tuple(args), text))

    @property
    def topic(self):
        return list(self.channels.values())[0].topic

    @property
    def new_topic(self):
        return self.written[-1][1] if self.written else None


class Trig:
    def __init__(self, arg='', nick='End3r', sender='#test', admin=False, owner=False):
        self.nick = nick
        self.sender = sender
        self._arg = arg
        self.admin = admin
        self.owner = owner

    def group(self, i):
        return 'topic' if i == 1 else self._arg

    def __str__(self):
        return ('$topic ' + self._arg).strip()


def run(tp, bot, arg='', **kw):
    bot.said.clear()
    bot.written.clear()
    tp.topic_command(bot, Trig(arg, **kw))
    return bot


# ---------------------------------------------------------- separators

@pytest.mark.parametrize('topic,expected', [
    ('a • b • c', ['a', 'b', 'c']),
    ('a | b | c', ['a', 'b', 'c']),
    ('a :: b :: c', ['a', 'b', 'c']),
    ('a // b // c', ['a', 'b', 'c']),
    ('just one segment', ['just one segment']),
    ('', []),
    ('bullet first • then | pipe', ['bullet first', 'then | pipe']),
])
def test_split_detect(tp, topic, expected):
    segs, _sep = tp.split_topic(topic)
    assert segs == expected


def test_join_separator_choice(tp):
    assert tp.split_topic('a • b')[1] == ' • '
    assert tp.split_topic('a | b')[1] == ' | '
    assert tp.split_topic('a :: b')[1] == ' :: '
    assert tp.split_topic('a // b')[1] == ' // '
    assert tp.split_topic('single')[1] == ' | '
    assert tp.split_topic('')[1] == ' | '
    assert tp.split_topic('single', ' • ')[1] == ' • '
    assert tp.split_topic('a // b', ' :: ')[1] == ' :: '


def test_sep_show_and_set(tp):
    bot = Bot('a | b')
    run(tp, bot, 'sep')
    assert bot.said == ['Topic separator for #test: "|" (auto-detected).']
    run(tp, bot, 'sep •', nick='OpNick')
    assert 'Only channel' in bot.said[0]
    run(tp, bot, 'sep •', admin=True)
    assert bot.db.d[('#test', 'topic_separator')] == '•'
    run(tp, bot, 'sep')
    assert 'saved' in bot.said[0] and '"•"' in bot.said[0]
    run(tp, bot, 'add c', admin=True)
    assert bot.new_topic == 'a • b • c'
    run(tp, bot, 'sep reset', admin=True)
    assert bot.db.d[('#test', 'topic_separator')] is None
    run(tp, bot, 'sep', admin=True)
    bot2 = Bot('plain')
    run(tp, bot2, 'sep')
    assert bot2.said == ['Topic separator for #test: "|" (default).']


def test_sep_validation(tp):
    bot = Bot('a | b')
    run(tp, bot, 'sep toolong', admin=True)
    assert 'Separator must be' in bot.said[0]
    assert ('#test', 'topic_separator') not in bot.db.d


# ---------------------------------------------------------- viewing

def test_list_empty(tp):
    bot = run(tp, Bot(''), '')
    assert bot.said == ['The channel topic is empty.']
    run(tp, bot, 'list')
    assert bot.said == ['The channel topic is empty.']


def test_list_segments(tp):
    bot = run(tp, Bot('Welcome • Rules here • https://example.com/card'), '')
    assert bot.said == ['0: Welcome', '1: Rules here', '2: https://example.com/card']
    run(tp, bot, 'list')
    assert bot.said[1] == '1: Rules here'
    run(tp, bot, 'LIST')
    assert len(bot.said) == 3


def test_help(tp):
    bot = run(tp, Bot('x'), 'help')
    assert len(bot.said) == 1 and '$topic add <text>' in bot.said[0]


def test_pm_rejected(tp):
    bot = Bot('a | b')
    run(tp, bot, 'add x', sender='End3r', admin=True)
    assert bot.said == ['$topic only works in a channel.']
    assert bot.written == []


def test_unknown_option(tp):
    bot = run(tp, Bot('a'), 'frobnicate')
    assert 'Unknown $topic option' in bot.said[0]


# ---------------------------------------------------------- editing

def test_add(tp):
    bot = run(tp, Bot('Welcome | Rules'), 'add Tonight: PPV', admin=True)
    assert bot.written == [(('TOPIC', '#test'), 'Welcome | Rules | Tonight: PPV')]
    assert bot.said == ['Added segment 2: Tonight: PPV']
    assert bot.topic == 'Welcome | Rules | Tonight: PPV'


def test_add_to_empty_and_single(tp):
    bot = run(tp, Bot(''), 'add First', admin=True)
    assert bot.new_topic == 'First'
    bot = run(tp, Bot('Only'), 'add Second', admin=True)
    assert bot.new_topic == 'Only | Second'
    bot = run(tp, Bot('a • b'), 'add c', admin=True)
    assert bot.new_topic == 'a • b • c'


def test_add_usage(tp):
    bot = run(tp, Bot('a'), 'add', admin=True)
    assert bot.said == ['Usage: $topic add <text>']
    assert bot.written == []


def test_add_strips_newlines(tp):
    bot = run(tp, Bot('a'), 'add b\r\nJOIN #evil', admin=True)
    assert '\n' not in bot.new_topic and '\r' not in bot.new_topic


def test_del_last(tp):
    bot = run(tp, Bot('a | b | c'), 'del', admin=True)
    assert bot.new_topic == 'a | b'
    assert bot.said == ['Deleting: c']


def test_del_index(tp):
    bot = run(tp, Bot('a • b • c'), 'del 1', admin=True)
    assert bot.new_topic == 'a • c'
    assert bot.said == ['Deleting: b']
    bot = run(tp, Bot('a • b • c'), 'del 0', admin=True)
    assert bot.new_topic == 'b • c'


def test_del_only_segment_clears(tp):
    bot = run(tp, Bot('only'), 'del', admin=True)
    assert bot.written == [(('TOPIC', '#test'), '')]
    assert bot.said == ['Deleting: only']
    bot = run(tp, Bot('a | b'), 'del 0', admin=True)
    run(tp, bot, 'del 0', admin=True)
    assert bot.new_topic == ''


def test_del_bounds(tp):
    bot = run(tp, Bot('a | b'), 'del 5', admin=True)
    assert bot.said == ['No segment 5. Valid indexes are 0-1.']
    assert bot.written == []
    run(tp, bot, 'del abc', admin=True)
    assert bot.said == ['Usage: $topic del [index]']
    run(tp, Bot(''), 'del', admin=True)
    bot = run(tp, Bot(''), 'del', admin=True)
    assert bot.said == ['The topic has no segments.']


def test_set_and_replace(tp):
    bot = run(tp, Bot('a | b | c'), 'set 1 BEE', admin=True)
    assert bot.new_topic == 'a | BEE | c'
    assert bot.said == ['Set segment 1: BEE']
    bot = run(tp, Bot('a :: b'), 'replace 0 Ayy', admin=True)
    assert bot.new_topic == 'Ayy :: b'


def test_set_errors(tp):
    bot = run(tp, Bot('a | b'), 'set 1', admin=True)
    assert bot.said == ['Usage: $topic set <index> <text>']
    run(tp, bot, 'set x y', admin=True)
    assert bot.said == ['Usage: $topic set <index> <text>']
    run(tp, bot, 'set 7 z', admin=True)
    assert bot.said == ['No segment 7. Valid indexes are 0-1.']
    assert bot.written == []


def test_swap(tp):
    bot = run(tp, Bot('a | b | c'), 'swap 0 2', admin=True)
    assert bot.new_topic == 'c | b | a'
    bot = run(tp, Bot('a | b | c'), 'move 2 1', admin=True)
    assert bot.new_topic == 'a | c | b'
    bot = run(tp, Bot('a | b'), 'swap 0 9', admin=True)
    assert bot.written == [] and 'No segment 9' in bot.said[0]


def test_length_limit(tp):
    bot = Bot('a' * 380)
    run(tp, bot, 'add ' + 'b' * 20, admin=True)
    assert bot.written == []
    assert 'over the 390 byte limit' in bot.said[0]
    bot.isupport = {'TOPICLEN': '450'}
    run(tp, bot, 'add ' + 'b' * 20, admin=True)
    assert bot.new_topic is not None
    bot = Bot('é' * 190)  # 380 bytes
    run(tp, bot, 'add ' + 'ü' * 10, admin=True)  # +3 +20 bytes
    assert bot.written == []


# ---------------------------------------------------------- permissions

EDIT_ARGS = ['add x', 'del', 'del 0', 'set 0 y', 'replace 0 y', 'swap 0 1', 'sep •']


@pytest.mark.parametrize('arg', EDIT_ARGS)
def test_non_op_blocked(tp, arg):
    bot = Bot('a | b', {'VoiceGuy': 1, 'Normie': 0})
    run(tp, bot, arg, nick='Normie')
    assert bot.written == [] and bot.said == [tp.DENIED]
    run(tp, bot, arg, nick='VoiceGuy')
    assert bot.written == [] and bot.said == [tp.DENIED]


@pytest.mark.parametrize('nick,priv', [('Half', 2), ('Op', 4), ('Admin', 8), ('Owner', 16)])
def test_channel_privs_allowed(tp, nick, priv):
    bot = Bot('a | b', {nick: priv})
    run(tp, bot, 'add c', nick=nick)
    assert bot.new_topic == 'a | b | c'


def test_bot_admin_owner_allowed(tp):
    bot = run(tp, Bot('a | b'), 'add c', nick='Nobody', admin=True)
    assert bot.new_topic == 'a | b | c'
    bot = run(tp, Bot('a | b'), 'add c', nick='Nobody', owner=True)
    assert bot.new_topic == 'a | b | c'


def test_view_allowed_for_non_op(tp):
    bot = run(tp, Bot('a | b'), '', nick='Normie')
    assert bot.said == ['0: a', '1: b']


def test_glitchy_channel_admin_allowed(tp, tmp_path):
    d = tmp_path / 'g'
    d.mkdir()
    conn = sqlite3.connect(str(d / 'grok.sqlite3'))
    conn.execute('CREATE TABLE grok_channel_admins (channel TEXT, nick TEXT)')
    conn.execute("INSERT INTO grok_channel_admins VALUES ('#test', 'chanadmin')")
    conn.commit()
    conn.close()
    os.environ['AI_GROK_DIR'] = str(d)
    bot = run(tp, Bot('a | b'), 'add c', nick='ChanAdmin')
    assert bot.new_topic == 'a | b | c'
    bot = run(tp, Bot('a | b'), 'add c', nick='OtherGuy')
    assert bot.written == []


def test_bot_without_op_warns(tp):
    bot = Bot('a | b')
    bot.channels['#test'].privileges['glitchy'] = 0
    run(tp, bot, 'add c', admin=True)
    assert bot.new_topic == 'a | b | c'
    assert any('+t' in s for s in bot.said)
    bot = Bot('a | b')
    run(tp, bot, 'add c', admin=True)
    assert not any('+t' in s for s in bot.said)


# ---------------------------------------------------------- plain English

@pytest.mark.parametrize('line,expected', [
    ('show the topic', ''),
    ('show me the topic', ''),
    ('list topic segments', ''),
    ('list the topic', ''),
    ("what's the topic?", ''),
    ('what is in the topic', ''),
    ('topic', ''),
    ('topic help', 'help'),
    ('add Movie night to the topic', 'add Movie night'),
    ('please add "Movie night" to the topic please', 'add Movie night'),
    ('append PPV Sunday to the topic', 'add PPV Sunday'),
    ('put PPV Sunday in the topic', 'add PPV Sunday'),
    ('add to the topic: PPV Sunday', 'add PPV Sunday'),
    ('remove the last topic item', 'del'),
    ('delete the last topic segment', 'del'),
    ('delete topic 2', 'del 2'),
    ('remove topic segment 1', 'del 1'),
    ('remove segment 1 from the topic', 'del 1'),
    ('set topic 1 to New text', 'set 1 New text'),
    ('replace topic segment 0 with Fresh', 'set 0 Fresh'),
    ('swap topic 0 and 2', 'swap 0 2'),
    ('topic separator', 'sep'),
    ('set the topic separator to •', 'sep •'),
])
def test_nl_parse(tp, line, expected):
    assert tp.parse_plain_english(line) == expected


@pytest.mark.parametrize('line', [
    'what is the topic of this conversation',
    "let's change the topic",
    'tell me a joke about the topic',
    'add milk to the list',
    'delete topic',
    'what does topic mean',
    'the topic is boring',
])
def test_nl_parse_ignores(tp, line):
    assert tp.parse_plain_english(line) is None


class Disp:
    """Minimal stand-in for ibot's dispatcher: routes $topic to topic.py."""
    def __init__(self, tp, bot):
        import re
        self.bot = bot
        self._command_handlers = [(re.compile('^' + re.escape('$') + 'topic(?:' + chr(92) + 's+(.*))?$', re.I), tp.topic_command, 'topic')]
        self.ran = []

    def _dispatch_to_func(self, func, synthetic, pname, match=None):
        self.ran.append(synthetic.text)
        t = Trig(match.group(1) or '', nick=str(synthetic.nick), sender=str(synthetic.sender))
        func(self.bot, t)


class NLTrig(Trig):
    def __init__(self, line, nick='Saturn', sender='#test'):
        super().__init__('', nick=nick, sender=sender)
        self.line = line
        self.hostmask = nick + '!u@host'
        self._pretrigger = None

    def group(self, i=0):
        return self.line


def _nl(aim, tp, bot, line, nick='Saturn'):
    from sopel.trigger import PreTrigger
    bot.said.clear()
    bot.written.clear()
    bot.memory.pop('grok_nl_last', None)
    t = NLTrig(line, nick=nick)
    t._pretrigger = PreTrigger('glitchy', ':Saturn!u@host PRIVMSG #test :' + line)
    return aim._nl_features_try(bot, t, line, False)


def test_nl_dispatch_through_ai_multi(tp):
    _shim()
    aim = _load('ai_multi_topic_test', 'ai-multi.py')
    bot = Bot('Welcome | Rules', {'Saturn': 4})
    bot.dispatcher = Disp(tp, bot)

    assert _nl(aim, tp, bot, 'glitchy show the topic') is True
    assert bot.said == ['0: Welcome', '1: Rules']

    assert _nl(aim, tp, bot, 'glitchy add Movie night to the topic') is True
    assert bot.new_topic == 'Welcome | Rules | Movie night'

    assert _nl(aim, tp, bot, 'glitchy remove the last topic item') is True
    assert bot.new_topic == 'Welcome | Rules'
    assert 'Deleting: Movie night' in bot.said

    assert _nl(aim, tp, bot, 'glitchy delete topic 0') is True
    assert bot.new_topic == 'Rules'

    # same permission checks as $topic
    bot2 = Bot('a | b')
    bot2.dispatcher = Disp(tp, bot2)
    assert _nl(aim, tp, bot2, 'glitchy add nope to the topic', nick='Normie') is True
    assert bot2.written == [] and bot2.said == [tp.DENIED]

    # unrelated topic talk stays with the AI
    assert _nl(aim, tp, bot, "glitchy let's change the topic") is False
    assert _nl(aim, tp, bot, 'glitchy what is the topic of this conversation') is False
    # not addressed to the bot
    assert _nl(aim, tp, bot, 'show the topic') is False
