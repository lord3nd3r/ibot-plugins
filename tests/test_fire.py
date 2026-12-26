"""Offline tests for fire.py (bMotion-style $fire weapons). No IRC."""

import importlib.util
import os
import random
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

COMMANDS = {'fire', 'arsenal', 'nuke', 'laser', 'lasers', 'torpedo', 'torpedoes', 'photons', 'phaser',
            'phasers', 'railgun', 'missile', 'missiles', 'rocket', 'rockets', 'orbital', 'blast',
            'fireeverything', 'everything'}


def _install_shim():
    if 'sopel' in sys.modules and hasattr(sys.modules['sopel'], 'module'):
        return
    ibot_root = Path(os.environ['IBOT_ROOT']) if os.environ.get('IBOT_ROOT') else ROOT.parent / 'ibot'
    sys.path.insert(0, str(ibot_root))
    from ibot.loader import install_sopel_shim
    install_sopel_shim()


@pytest.fixture
def fire():
    _install_shim()
    spec = importlib.util.spec_from_file_location('fire_plugin_test', ROOT / 'fire.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules['fire_plugin_test'] = module
    spec.loader.exec_module(module)
    module._last_used.clear()
    return module


class _Bot:
    def __init__(self):
        self.nick = 'glitchy'
        self.said = []
        self.actions = []

    def say(self, text, dest=None):
        self.said.append((text, dest))

    def action(self, text, dest=None):
        self.actions.append((text, dest))

    def out(self):
        return self.said + self.actions


class _Trig:
    def __init__(self, nick, args=None, sender='#chan'):
        self.nick = nick
        self.sender = sender
        self._args = args

    def group(self, index=0):
        if index == 2:
            return self._args
        return ''


def test_commands_registered(fire):
    got = set()
    for name, v in vars(fire).items():
        cmds = getattr(v, '_commands', None)
        if cmds and callable(v):
            got.update(c.lower() for c in cmds)
    assert got == COMMANDS
    assert 'shoot' not in got  # $shoot is the hunting game's


def test_no_command_collisions(fire):
    others = set()
    for path in sorted(ROOT.glob('*.py')):
        if path.name == 'fire.py':
            continue
        src = path.read_text(encoding='utf-8', errors='replace')
        for m in re.finditer(r'@\w+(?:\.\w+)*\.(?:commands?|nickname_commands)\(((?:[^()]|\([^()]*\))*)\)', src):
            others.update(n.lower() for n in re.findall(r"""['"]([^'"]+)['"]""", m.group(1)))
    ibot_root = Path(os.environ.get('IBOT_ROOT', ROOT.parent / 'ibot'))
    for path in ibot_root.rglob('*.py'):
        src = path.read_text(encoding='utf-8', errors='replace')
        for m in re.finditer(r'@\w+(?:\.\w+)*\.(?:commands?|nickname_commands)\(((?:[^()]|\([^()]*\))*)\)', src):
            others.update(n.lower() for n in re.findall(r"""['"]([^'"]+)['"]""", m.group(1)))
    assert not (COMMANDS & others), COMMANDS & others


@pytest.mark.parametrize('args,expected', [
    ('Bob', ('random', 'Bob', 'attack')),
    ('lasers Bob', ('lasers', 'Bob', 'attack')),
    ('lasers at Bob', ('lasers', 'Bob', 'attack')),
    ('the lasers on Bob', ('lasers', 'Bob', 'attack')),
    ('photon torpedoes at Bob', ('torpedoes', 'Bob', 'attack')),
    ('orbital cannon at Bob', ('orbital', 'Bob', 'attack')),
    ('kitchen sink at Bob', ('sink', 'Bob', 'attack')),
    ('everything at Bob', ('everything', 'Bob', 'attack')),
    ('everything on Bob', ('everything', 'Bob', 'attack')),
    ('all weapons at Bob', ('everything', 'Bob', 'attack')),
    ('all Bob', ('everything', 'Bob', 'attack')),
    ('at Bob', ('random', 'Bob', 'attack')),
    ('@Bob', ('random', 'Bob', 'attack')),
    ('Bob!', ('random', 'Bob', 'attack')),
    ('', ('random', None, 'attack')),
    ('list', (None, None, 'list')),
    ('help', (None, None, 'list')),
])
def test_parse_args(fire, args, expected):
    assert fire.parse_args(args) == expected


def test_shortcut_default_weapon(fire):
    assert fire.parse_args('Bob', 'nuke') == ('nuke', 'Bob', 'attack')
    assert fire.parse_args('at Bob', 'nuke') == ('nuke', 'Bob', 'attack')
    assert fire.parse_args('', 'everything') == ('everything', None, 'attack')


def test_every_weapon_has_every_outcome(fire):
    assert len(fire.WEAPONS) >= 15
    for key, spec in list(fire.WEAPONS.items()) + [('everything', fire.EVERYTHING)]:
        for outcome in ('hit', 'crit', 'fatal', 'miss', 'backfire'):
            assert spec[outcome], (key, outcome)
            for kind, tpl in spec[outcome]:
                assert kind in ('me', 'say')
                fields = set(re.findall(r'\{(\w+)\}', tpl))
                assert fields <= {'t', 's', 'd', 'b'}, (key, outcome, fields)


def test_templates_format_and_stay_short(fire):
    random.seed(1)
    for key in list(fire.WEAPONS) + ['everything', 'random']:
        spec = fire.EVERYTHING if key == 'everything' else fire.WEAPONS.get(key)
        for outcome in ('hit', 'crit', 'fatal', 'miss', 'backfire'):
            choices = spec[outcome] if spec else [None]
            for choice in choices:
                kind, text, got = fire.build_attack(key, 'SomeLongNickname', 'End3r', 'glitchy', outcome, choice)
                assert got == outcome
                assert '{' not in text and '}' not in text
                if outcome != 'backfire':
                    assert 'SomeLongNickname' in text
                assert len(text) < 400, (key, outcome, len(text))


@pytest.mark.parametrize('outcome,marker', [
    ('crit', 'CRITICAL'),
    ('fatal', 'FATAL'),
    ('miss', 'MISS'),
    ('backfire', 'self-dmg'),
    ('hit', 'dmg'),
])
def test_outcomes(fire, outcome, marker):
    for key in list(fire.WEAPONS) + ['everything']:
        _kind, text, got = fire.build_attack(key, 'Bob', 'End3r', 'glitchy', outcome)
        assert got == outcome
        assert marker in text, (key, outcome, text)


def test_outcome_distribution(fire):
    random.seed(7)
    seen = {fire.roll_outcome('nuke') for _ in range(3000)}
    assert seen == {'hit', 'crit', 'fatal', 'miss', 'backfire'}
    ev = [fire.roll_outcome('everything') for _ in range(3000)]
    assert (ev.count('fatal') + ev.count('crit')) / len(ev) > 0.8


def test_everything_is_chaotic(fire):
    blob = ' '.join(t for o in ('hit', 'crit', 'fatal') for _k, t in fire.EVERYTHING[o])
    for word in ('Lasers', 'torpedoes', 'sofa', 'kitchen sink'):
        assert word in blob


def test_self_target(fire):
    kind, text, outcome = fire.build_attack('nuke', 'end3r', 'End3r', 'glitchy')
    assert outcome == 'self'
    assert 'End3r' in text


def test_bot_target_deflects(fire):
    for _ in range(20):
        kind, text, outcome = fire.build_attack('everything', 'Glitchy', 'End3r', 'glitchy')
        assert outcome == 'deflect'
        assert 'glitchy' in text or kind == 'me'


def test_no_target_fires_wild(fire):
    kind, text, outcome = fire.build_attack('random', None, 'End3r', 'glitchy')
    assert outcome == 'wild'
    assert '$fire' in text


def test_fire_command_outputs_one_line(fire):
    bot = _Bot()
    fire.fire(bot, _Trig('End3r', 'lasers at Bob'))
    assert len(bot.out()) == 1
    assert 'Bob' in bot.out()[0][0]
    assert bot.out()[0][1] == '#chan'


def test_shortcuts_use_their_weapon(fire, monkeypatch):
    monkeypatch.setattr(fire, 'roll_outcome', lambda w, force=None: 'fatal')
    bot = _Bot()
    fire.cmd_nuke(bot, _Trig('End3r', 'Bob'))
    text = bot.out()[0][0]
    assert 'Bob' in text and ('nuke' in text.lower() or 'Nuke' in text or '☢' in text)
    bot = _Bot()
    fire.cmd_fireeverything(bot, _Trig('Other', 'Bob'))
    assert 'Bob' in bot.out()[0][0]
    assert 'EVERYTHING' in bot.out()[0][0] or 'ARSENAL' in bot.out()[0][0]


def test_me_maps_to_shooter(fire):
    bot = _Bot()
    fire.fire(bot, _Trig('End3r', 'me'))
    assert 'End3r' in bot.out()[0][0]
    assert 'self-dmg' in bot.out()[0][0]


def test_list_and_arsenal(fire):
    for fn, args in ((fire.fire, 'list'), (fire.fire, 'help'), (fire.arsenal, None)):
        bot = _Bot()
        fn(bot, _Trig('End3r', args))
        assert len(bot.said) == 1
        text = bot.said[0][0]
        for w in ('everything', 'lasers', 'nuke', 'bees', 'trebuchet', 'florida'):
            assert w in text


def test_cooldown_per_user(fire):
    bot = _Bot()
    fire.fire(bot, _Trig('End3r', 'Bob'))
    fire.fire(bot, _Trig('End3r', 'Bob'))
    fire.cmd_nuke(bot, _Trig('End3r', 'Bob'))
    assert len(bot.out()) == 1
    fire.fire(bot, _Trig('Other', 'Bob'))
    assert len(bot.out()) == 2
    fire.fire(bot, _Trig('End3r', 'Bob', sender='#elsewhere'))
    assert len(bot.out()) == 3


def test_list_ignores_cooldown(fire):
    bot = _Bot()
    fire.fire(bot, _Trig('End3r', 'Bob'))
    fire.fire(bot, _Trig('End3r', 'list'))
    assert len(bot.said) == 2


# --- plain-English parsing ------------------------------------------------------

@pytest.mark.parametrize('line,expected', [
    ('glitchy fire everything at Bob', 'everything Bob'),
    ('glitchy fire everything on Bob', 'everything Bob'),
    ('glitchy fire everything Bob', 'everything Bob'),
    ('glitchy fire all weapons at Bob', 'everything Bob'),
    ('glitchy, fire all at Bob!', 'everything Bob'),
    ('Glitchy fire lasers at Bob', 'lasers Bob'),
    ('glitchy fire photon torpedoes at Bob', 'torpedoes Bob'),
    ('glitchy fire the orbital cannon at Bob', 'orbital Bob'),
    ('glitchy fire a nuke at Bob', 'nuke Bob'),
    ('glitchy fire the kitchen sink on Bob', 'sink Bob'),
    ('glitchy shoot Bob', 'Bob'),
    ('glitchy shjoot Bob', 'Bob'),
    ('glitchy shoot at Bob', 'Bob'),
    ('glitchy shoot Bob with lasers', 'lasers Bob'),
    ('glitchy shoot Bob with the railgun', 'railgun Bob'),
    ('glitchy nuke Bob', 'nuke Bob'),
    ('glitchy vaporize Bob', 'orbital Bob'),
    ('glitchy obliterate Bob', 'orbital Bob'),
    ('glitchy blast Bob', 'Bob'),
    ('glitchy open fire on Bob', 'Bob'),
    ('glitchy fire at Bob', 'Bob'),
    ('glitchy fire Bob', 'Bob'),
    ('glitchy launch missiles at Bob', 'missiles Bob'),
    ('glitchy launch the bees at Bob', 'bees Bob'),
    ('fire everything at Bob glitchy', 'everything Bob'),
    ('hey glitchy, shoot me', 'me'),
    ('glitchy shoot Bob please', 'Bob'),
    ('glitchy can you shoot Bob?', 'Bob'),
    ('glitchy could you fire everything at Bob?', 'everything Bob'),
    ('please glitchy shoot Bob', 'Bob'),
])
def test_plain_english_positive(fire, line, expected):
    assert fire.parse_plain_english(line, 'glitchy') == expected


@pytest.mark.parametrize('line', [
    'glitchy shoot me a link',
    'glitchy shoot me a message',
    'glitchy shoot me an email',
    'glitchy fire up the grill',
    'glitchy fire up',
    'glitchy how do you shoot a basketball?',
    'glitchy what is a railgun?',
    'glitchy what is a nuke?',
    'glitchy shoot the shit with Bob',
    'glitchy fire away',
    'glitchy throw a party at Bob',
    'glitchy send a beer to Bob',
    'glitchy send some bitches to Bob',
    'glitchy use my first ability on Bob',
    'glitchy use my 2nd power on Bob',
    'glitchy shoot',
    'shoot Bob',
    'fire everything at Bob',
    'glitchy do you shoot Bob?',
    'glitchy how do you shoot Bob?',
    'glitchy shoot Bob?',
    'glitchy launch the website',
    'glitchy nuke the fridge',
    'glitchy give Bob a burger',
    'glitchy remind me to shoot Bob at 4pm',
    'the glitchy bot can shoot Bob',
])
def test_plain_english_negative(fire, line):
    assert fire.parse_plain_english(line, 'glitchy') is None


def test_plain_english_pm_without_address(fire):
    assert fire.parse_plain_english('shoot Bob', 'glitchy', addressed=True) == 'Bob'
    assert fire.parse_plain_english('fire everything at Bob', 'glitchy', addressed=True) == 'everything Bob'
    assert fire.parse_plain_english('shoot Bob', 'glitchy', addressed=False) is None



# --- no-repeat template tracking ---------------------------------------------

def _track_picks(fire, monkeypatch):
    picks = []
    orig = fire._pick_template

    def spy(pool, channel, bucket, choice=None):
        picked = orig(pool, channel, bucket, choice)
        picks.append((str(channel), bucket, picked, len(pool)))
        return picked

    monkeypatch.setattr(fire, '_pick_template', spy)
    return picks


def _assert_no_back_to_back(picks):
    prev = {}
    for channel, bucket, picked, size in picks:
        key = (channel, bucket)
        if size > 1 and key in prev:
            assert prev[key] != picked, (key, picked)
        prev[key] = picked


def test_every_pool_has_at_least_two_templates(fire):
    for key, spec in list(fire.WEAPONS.items()) + [('everything', fire.EVERYTHING)]:
        for outcome in ('hit', 'crit', 'fatal', 'miss', 'backfire'):
            assert len(spec[outcome]) >= 2, (key, outcome)
            assert len(set(spec[outcome])) == len(spec[outcome]), (key, outcome)
    for pool in (fire.SELF_LINES, fire.BOT_LINES, fire.WILD_LINES):
        assert len(pool) >= 2
    assert len(fire.EVERYTHING['fatal']) >= 10
    assert len(fire.EVERYTHING['crit']) >= 6


def test_everything_never_repeats_back_to_back(fire, monkeypatch):
    picks = _track_picks(fire, monkeypatch)
    bot = _Bot()
    for i in range(400):
        fire._last_used.clear()
        fire.cmd_fireeverything(bot, _Trig('User%d' % (i % 7), 'Bob'))
    assert len(picks) == 400
    _assert_no_back_to_back(picks)
    # every everything outcome actually came up
    assert {b[1] for _c, b, _p, _s in picks if isinstance(b, tuple)} == {'hit', 'crit', 'fatal', 'miss', 'backfire'}


def test_normal_weapons_never_repeat_back_to_back(fire, monkeypatch):
    picks = _track_picks(fire, monkeypatch)
    bot = _Bot()
    cmds = [fire.fire, fire.cmd_nuke, fire.cmd_lasers, fire.cmd_torpedo, fire.cmd_phaser,
            fire.cmd_railgun, fire.cmd_missiles, fire.cmd_orbital, fire.cmd_blast]
    n = 0
    for i in range(1500):
        fire._last_used.clear()
        fn = cmds[i % len(cmds)]
        args = 'Bob' if fn is not fire.fire else ('%s Bob' % list(fire.WEAPONS)[i % len(fire.WEAPONS)])
        fn(bot, _Trig('User%d' % (i % 5), args))
        n += 1
    assert len(picks) == n
    assert all(size > 1 for _c, _b, _p, size in picks)
    _assert_no_back_to_back(picks)


def test_no_repeat_is_per_channel(fire):
    fire._last_template.clear()
    pool = [('say', 'a'), ('say', 'b')]
    fire._last_template[('#one', 'x')] = pool[0]
    assert fire._pick_template(pool, '#one', 'x') == pool[1]
    # other channel has its own memory
    fire._last_template[('#two', 'x')] = pool[1]
    assert fire._pick_template(pool, '#two', 'x') == pool[0]


def test_single_template_pool_still_works(fire):
    only = [('say', 'only')]
    assert fire._pick_template(only, '#c', 'solo') == only[0]
    assert fire._pick_template(only, '#c', 'solo') == only[0]


def test_special_lines_no_repeat(fire, monkeypatch):
    picks = _track_picks(fire, monkeypatch)
    bot = _Bot()
    for i in range(60):
        fire._last_used.clear()
        fire.fire(bot, _Trig('End3r', 'End3r'))
        fire._last_used.clear()
        fire.fire(bot, _Trig('End3r', 'glitchy'))
        fire._last_used.clear()
        fire.fire(bot, _Trig('End3r', None))
    _assert_no_back_to_back(picks)


def test_all_templates_format_and_fit_one_line(fire):
    for key, spec in list(fire.WEAPONS.items()) + [('everything', fire.EVERYTHING)]:
        for outcome in ('hit', 'crit', 'fatal', 'miss', 'backfire'):
            for choice in spec[outcome]:
                for target in ('Bob', 'SomeLongNickname'):
                    _kind, text, got = fire.build_attack(key, target, 'End3r', 'glitchy', outcome, choice)
                    assert got == outcome
                    assert '{' not in text and '}' not in text
                    assert '\n' not in text
                    assert len(text) <= 400, (key, outcome, len(text))
                    if key == 'everything':
                        assert len(text) <= 360, (outcome, len(text), text)


def test_plural_weapons_and_trailing_phrases(fire):
    assert fire.parse_args("kitchen sinks at Golden1") == ("sink", "Golden1", "attack")
    assert fire.parse_args("sinks at Golden1") == ("sink", "Golden1", "attack")
    assert fire.parse_plain_english("glitchy fire a kitchen sinks at Golden1") == "sink Golden1"
    assert fire.parse_plain_english("glitchy fire some kitchen sinks at Pomni for that") == "sink Pomni"
    assert fire.parse_plain_english("glitchy shoot some kitchen sinks at Pomni for that") == "sink Pomni"
    assert fire.parse_plain_english("glitchy nuke Bob right now please") == "nuke Bob"
    assert fire.parse_plain_english("glitchy fire rail guns at Bob for me lol") == "railgun Bob"


def test_ducks_weapon(fire):
    assert "ducks" in fire.WEAPONS
    assert "ducks" in fire.weapon_list_text()
    assert fire.parse_args("ducks at Pomni") == ("ducks", "Pomni", "attack")
    assert fire.parse_args("duck at Pomni") == ("ducks", "Pomni", "attack")
    assert fire.parse_plain_english("glitchy fire ducks at Pomni") == "ducks Pomni"
    assert fire.parse_plain_english("glitchy shoot some angry ducks at Pomni for that") == "ducks Pomni"
