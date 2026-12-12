"""Offline tests for beer.py bar food commands ($burger, $taco, ...). No IRC."""

import importlib.util
import inspect
import os
import re
import sys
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


def _load(name, filename):
    _install_shim()
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope='module')
def beer():
    return _load('beer_plugin_food_test', 'beer.py')


@pytest.fixture
def db(tmp_path):
    _install_shim()
    from sopel.db import SopelDB
    database = SopelDB(db_filename=str(tmp_path / 'beer.db'))
    yield database
    database.engine.dispose()


class _Bot:
    def __init__(self, database):
        self.db = database
        self.nick = 'glitchy'
        self.memory = {}
        self.channels = {}
        self.actions = []
        self.said = []
        self.notices = []

    def action(self, text, dest=None):
        self.actions.append(text)

    def say(self, text, dest=None):
        self.said.append((text, dest))

    def notice(self, text, dest=None):
        self.notices.append((text, dest))


class _Trig:
    def __init__(self, nick, args=None, sender='#chan'):
        self.nick = nick
        self.account = None
        self.user = 'u'
        self.host = 'h.example'
        self.sender = sender
        self.is_privmsg = not sender.startswith('#')
        self._args = args

    def group(self, index=0):
        if index == 2:
            return self._args
        return ''


class _Match:
    def __init__(self, groups):
        self._groups = groups

    def group(self, name):
        return self._groups.get(name)


class _InlineTrig(_Trig):
    def __init__(self, nick, cmd, target=None, sender='#chan'):
        super().__init__(nick, sender=sender)
        self.match = _Match({'incmd': cmd, 'intarget': target})


def _balance(beer, db, user):
    data = db.get_plugin_value(beer.MUG_GAME_PLUGIN, 'data') or {}
    rec = (data.get('users') or {}).get(beer._user_key(user)) or {}
    return rec.get('money')


FOOD_KEYS = [
    'burger', 'taco', 'fries', 'wings', 'hotdog', 'nachos', 'burrito', 'sushi',
    'steak', 'donut', 'ramen', 'bacon', 'sandwich', 'cookie', 'icecream',
    'popcorn', 'pretzel', 'cake', 'chips', 'doritos',
]


def test_requested_foods_exist(beer):
    for key in FOOD_KEYS:
        assert key in beer.BAR_FOODS
        assert key in beer.PRICES
        assert key in beer.SOBERING_FOOD_TYPES
    assert 'burgers' in beer.BAR_FOODS['burger'][0]
    assert 'tacos' in beer.BAR_FOODS['taco'][0]


def test_generated_commands_are_registered(beer):
    funcs = dict(inspect.getmembers(beer, inspect.isfunction))
    for key in FOOD_KEYS:
        func = funcs[key]
        assert getattr(func, '_ibot_plugin', False)
        assert list(func._commands) == list(beer.BAR_FOODS[key][0])


def test_food_lists_are_nonempty_and_unique(beer):
    for key, (_names, items, _label) in beer.BAR_FOODS.items():
        assert len(items) >= 4, key
        assert len(set(items)) == len(items), key


def test_no_command_collisions_with_other_plugins(beer):
    new_names = {n for names, _i, _l in beer.BAR_FOODS.values() for n in names}
    others = {}
    for path in sorted(ROOT.glob('*.py')):
        if path.name == 'beer.py' or path.name.startswith('_'):
            continue
        src = path.read_text(encoding='utf-8', errors='replace')
        for m in re.finditer(r'@\w+(?:\.\w+)*\.(?:commands?|nickname_commands)\(((?:[^()]|\([^()]*\))*)\)', src):
            for n in re.findall(r"""['"]([^'"]+)['"]""", m.group(1)):
                others.setdefault(n.lower(), path.name)
    assert not (new_names & set(others)), new_names & set(others)
    # And no clash with beer's own existing commands.
    own = set()
    for _name, func in inspect.getmembers(beer, inspect.isfunction):
        if func.__name__ not in FOOD_KEYS:
            own.update(c.lower() for c in getattr(func, '_commands', []) or [])
    assert not (new_names & own)


@pytest.mark.parametrize('key', FOOD_KEYS)
def test_food_command_serves_and_charges(beer, db, key):
    bot = _Bot(db)
    getattr(beer, key)(bot, _Trig('Golden1'))
    assert len(bot.actions) == 1
    assert 'Golden1' in bot.actions[0]
    price = beer.PRICES[key]
    assert any(f'Paid {price} coins' in text for text, _d in bot.notices)


def test_food_command_targets_nick(beer, db):
    bot = _Bot(db)
    beer.burger(bot, _Trig('Golden1', 'End3r'))
    assert len(bot.actions) == 1
    assert 'End3r' in bot.actions[0]


def test_food_given_to_bot_uses_food_reception(beer, db):
    bot = _Bot(db)
    beer.taco(bot, _Trig('Golden1', 'glitchy'))
    assert len(bot.actions) == 1
    assert 'Golden1' in bot.actions[0]


def test_inline_food_command_serves(beer, db):
    pattern = re.compile(beer._INLINE_BEER_PATTERN)
    for text, cmd in [('hey can I get a $burger', 'burger'), ('$tacos please', 'tacos'), ('mmm $burgers', 'burgers')]:
        if text.startswith('$'):
            assert pattern.match(text) is None  # leading $ is a normal command
            continue
        m = pattern.match(text)
        assert m and m.group('incmd') == cmd, text
    bot = _Bot(db)
    beer.beer_inline(bot, _InlineTrig('Golden1', 'burgers'))
    assert len(bot.actions) == 1
    assert 'Golden1' in bot.actions[0]


def test_barhelp_lists_new_foods(beer, db):
    bot = _Bot(db)
    beer.barhelp(bot, _Trig('Golden1'))
    pm = '\n'.join(text for text, dest in bot.said if dest == 'Golden1')
    for key, (names, _items, _label) in beer.BAR_FOODS.items():
        assert '$' + '/'.join(names) in pm, key
    assert '$pizza [user]' in pm
    assert '$burger/burgers [user]' in pm


def test_surprise_pool_includes_new_foods(beer):
    import itertools
    pool = beer.PIZZAS + beer.APPETIZERS + [item for _n, items, _l in beer.BAR_FOODS.values() for item in items]
    assert set(beer.BURGERS) <= set(pool)
    assert set(beer.TACOS) <= set(pool)


def test_chips_and_doritos_are_separate_commands(beer):
    names, items, _label = beer.BAR_FOODS['chips']
    assert tuple(names) == ('chips', 'potatochips', 'crisps')
    assert list(beer.chips._commands) == list(names)
    assert len(items) == 12
    assert not any('Doritos' in i for i in items)
    assert any('potato chips' in i for i in items)

    dnames, ditems, _dlabel = beer.BAR_FOODS['doritos']
    assert tuple(dnames) == ('doritos', 'dorito')
    assert list(beer.doritos._commands) == list(dnames)
    assert len(ditems) == 8
    assert all('Doritos' in i for i in ditems)
    for flavor in ('Nacho Cheese Doritos', 'Cool Ranch Doritos', 'Spicy Sweet Chili Doritos',
                   "Flamin' Hot Nacho Doritos", "Flamin' Hot Cool Ranch Doritos",
                   'Salsa Verde Doritos', 'Spicy Nacho Doritos', 'party-size bag of Doritos'):
        assert any(flavor in i for i in ditems), flavor
    for key in ('chips', 'doritos'):
        assert beer.PRICES[key] == 3
        assert key in beer.SOBERING_FOOD_TYPES
    for name in ('chips', 'potatochips', 'crisps', 'doritos', 'dorito'):
        assert name in beer._INLINE_DRINK_MAP


def test_doritos_command_serves_only_doritos(beer, db):
    seen = set()
    for i in range(60):
        bot = _Bot(db)
        beer.doritos(bot, _Trig(f'giver{i}'))
        assert len(bot.actions) == 1
        seen.add(bot.actions[0])
    assert seen and all('Doritos' in line for line in seen)
    bot = _Bot(db)
    beer.barhelp(bot, _Trig('Golden1'))
    pm = '\n'.join(text for text, dest in bot.said if dest == 'Golden1')
    assert '$doritos/dorito [user]' in pm
    assert '$chips/potatochips/crisps [user]' in pm


def test_chips_command_serves_target(beer, db):
    bot = _Bot(db)
    beer.chips(bot, _Trig('Golden1', 'End3r'))
    assert len(bot.actions) == 1
    assert 'End3r' in bot.actions[0]
    assert any('Paid 3 coins' in text for text, _d in bot.notices)


# --- $everclear ---------------------------------------------------------------

def test_everclear_registered_priced_and_strong(beer):
    assert list(beer.everclear._commands) == ['everclear']
    assert beer.PRICES['everclear'] == 12
    assert 'everclear' in beer.HARD_ALCOHOL_TYPES
    assert 'everclear' in beer.EXTRA_STRONG_ALCOHOL_TYPES
    assert len(beer.EVERCLEARS) >= 6
    assert 'everclear' in beer._INLINE_DRINK_MAP
    pool = beer.EVERCLEARS
    assert any('jungle juice' in i.lower() for i in pool)


def test_everclear_serves_and_charges(beer, db):
    bot = _Bot(db)
    beer.everclear(bot, _Trig('KnownSyntax', 'End3r'))
    assert len(bot.actions) == 1
    assert 'End3r' in bot.actions[0]
    assert any('Paid 12 coins' in text for text, _d in bot.notices)


def _bot_drunk_intensity(beer, bot):
    cache = beer._get_effects_cache(bot)
    return ((cache.get('#chan') or {}).get('drunk') or {}).get('intensity')


def test_everclear_hits_bot_harder_than_vodka(beer, db):
    bot = _Bot(db)
    beer.vodka(bot, _Trig('KnownSyntax', 'glitchy'))
    vodka_level = _bot_drunk_intensity(beer, bot)
    bot2 = _Bot(db)
    beer.everclear(bot2, _Trig('KnownSyntax', 'glitchy'))
    everclear_level = _bot_drunk_intensity(beer, bot2)
    assert vodka_level == 2
    assert everclear_level == 3
    assert any('glitchy is' in a for a in bot2.actions)


def test_barhelp_lists_everclear(beer, db):
    bot = _Bot(db)
    beer.barhelp(bot, _Trig('KnownSyntax'))
    pm = '\n'.join(text for text, dest in bot.said if dest == 'KnownSyntax')
    assert '$everclear [user]' in pm


# --- $md / Mountain Dew --------------------------------------------------------

def test_mountaindew_commands_and_flavors(beer):
    assert list(beer.mountaindew._commands) == ['md', 'mountaindew', 'mtndew', 'dew']
    flavors = beer.MOUNTAIN_DEWS
    assert len(flavors) >= 140
    assert len(set(f.lower() for f in flavors)) == len(flavors)
    for name in ('Baja Blast', 'Code Red', 'Voltage', 'Pitch Black', 'LiveWire', 'White Out',
                 'Voo-Dew', 'Major Melon', 'Hard Mountain Dew', 'Kickstart', 'Game Fuel',
                 'Blue Shock', 'Passionfruit Frenzy', 'Supernova', 'Flamin\' Hot'):
        assert any(name in f for f in flavors), name
    assert beer.PRICES['mountaindew'] == beer.PRICES['mocktail'] == 4
    assert 'mountaindew' in beer.SOBERING_HYDRATION_TYPES
    for alias in ('md', 'mountaindew', 'mtndew', 'dew'):
        assert alias in beer._INLINE_DRINK_MAP


def test_mountaindew_serves_and_charges(beer, db):
    bot = _Bot(db)
    beer.mountaindew(bot, _Trig('KnownSyntax', 'End3r'))
    assert len(bot.actions) == 1
    assert 'End3r' in bot.actions[0]
    assert any('Paid 4 coins' in text for text, _d in bot.notices)


def _md_intensity(beer, bot):
    cache = beer._get_effects_cache(bot)
    return ((cache.get('#chan') or {}).get('drunk') or {}).get('intensity')


def test_mountaindew_sobers_bot_but_hard_dew_does_not(beer, db):
    bot = _Bot(db)
    beer.vodka(bot, _Trig('KnownSyntax', 'glitchy'))
    assert _md_intensity(beer, bot) == 2
    soda = [f for f in beer.MOUNTAIN_DEWS if not beer._mountaindew_is_alcoholic(f)]
    beer._serve_item(bot, _Trig('KnownSyntax', 'glitchy'), 'mountaindew', soda[:1], beer.COCKTAIL_MESSAGES)
    assert (_md_intensity(beer, bot) or 0) < 2

    bot2 = _Bot(db)
    hard = [f for f in beer.MOUNTAIN_DEWS if 'Hard Mountain Dew' in f]
    assert hard
    beer._serve_item(bot2, _Trig('KnownSyntax', 'glitchy'), 'mountaindew', hard[:1], beer.COCKTAIL_MESSAGES)
    assert _md_intensity(beer, bot2) == 1


def test_barhelp_lists_mountaindew(beer, db):
    bot = _Bot(db)
    beer.barhelp(bot, _Trig('KnownSyntax'))
    pm = '\n'.join(text for text, dest in bot.said if dest == 'KnownSyntax')
    assert '$md/$mountaindew/$mtndew/$dew [user]' in pm
