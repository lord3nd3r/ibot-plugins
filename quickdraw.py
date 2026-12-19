# -*- coding: utf-8 -*-
"""quickdraw.py — fast reaction micro-game for ibot / Sopel.

  $quickdraw              start a round (aliases: $qd, $pinggame)
  $quickdraw stats [nick] fastest draw + wins
  $quickdraw top          leaderboard

Wait for the cue word, then be the first to type it. False starts are out.
Winner gets coins in the shared mug/bartender economy and the reaction time
is recorded in quickdraw.db.
"""
from __future__ import annotations

import logging
import os
import random
import re
import sqlite3
import sys
import threading
import time

from sopel import plugin

LOG = logging.getLogger(__name__)

MIN_WAIT = 2.5
MAX_WAIT = 6.5
REACTION_TIMEOUT = 15.0
COOLDOWN = 15.0
REWARD = 25

CUES = ('BANG', 'DRAW', 'FIRE', 'ZAP', 'BOOM', 'NOW', 'SHOOT', 'PEW')
PINGGAME_CUE = 'PONG'

# mIRC colors (dark-theme friendly)
_C = '\x03'
_R = '\x0f'
_B = '\x02'
_ORANGE = '07'
_YELLOW = '08'
_LGREEN = '09'
_CYAN = '11'
_RED = '04'
_GREY = '14'
_WHITE = '00'

_CTRL_RE = re.compile(r'[\x02\x0f\x16\x1d\x1f]|\x03\d{0,2}(?:,\d{1,2})?')

_lock = threading.RLock()
_rounds = {}     # channel_lower -> Round
_cooldowns = {}  # channel_lower -> monotonic time round ended
_db_lock = threading.Lock()
DB_PATH = None   # resolved lazily; tests override


class Round:
    def __init__(self, channel, starter, pinggame=False):
        self.channel = channel
        self.starter = starter
        self.pinggame = pinggame
        self.cue = PINGGAME_CUE if pinggame else random.choice(CUES)
        self.state = 'waiting'   # waiting -> live -> done
        self.signal_at = None
        self.dq = set()
        self.done = threading.Event()
        self.thread = None


def _db_path(bot=None):
    if DB_PATH:
        return DB_PATH
    home = None
    try:
        home = bot.config.core.homedir
    except Exception:
        home = None
    return os.path.join(home or os.path.expanduser('~/.sopel'), 'quickdraw.db')


def _conn(bot=None):
    conn = sqlite3.connect(_db_path(bot), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS quickdraw_stats (
            channel TEXT NOT NULL COLLATE NOCASE,
            nick    TEXT NOT NULL COLLATE NOCASE,
            display TEXT NOT NULL,
            wins    INTEGER NOT NULL DEFAULT 0,
            best_ms INTEGER,
            total_ms INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (channel, nick)
        )
    """)
    return conn


def record_win(bot, channel, nick, ms):
    with _db_lock, _conn(bot) as conn:
        conn.execute("""
            INSERT INTO quickdraw_stats (channel, nick, display, wins, best_ms, total_ms)
            VALUES (?, ?, ?, 1, ?, ?)
            ON CONFLICT(channel, nick) DO UPDATE SET
                wins = wins + 1,
                display = excluded.display,
                best_ms = MIN(COALESCE(best_ms, excluded.best_ms), excluded.best_ms),
                total_ms = total_ms + excluded.total_ms
        """, (channel, str(nick).lower(), str(nick), int(ms), int(ms)))
        conn.commit()


def get_stats(bot, channel, nick):
    with _db_lock, _conn(bot) as conn:
        return conn.execute(
            "SELECT * FROM quickdraw_stats WHERE channel=? AND nick=?",
            (channel, str(nick).lower())).fetchone()


def top_stats(bot, channel, limit=5):
    with _db_lock, _conn(bot) as conn:
        return conn.execute(
            "SELECT * FROM quickdraw_stats WHERE channel=? "
            "ORDER BY wins DESC, best_ms ASC LIMIT ?", (channel, limit)).fetchall()


def channel_record(bot, channel):
    with _db_lock, _conn(bot) as conn:
        return conn.execute(
            "SELECT * FROM quickdraw_stats WHERE channel=? AND best_ms IS NOT NULL "
            "ORDER BY best_ms ASC LIMIT 1", (channel,)).fetchone()


# ---------------------------------------------------------------- economy
_MUG_MODULE_NAMES = ('ibot_plugins.mug', 'sopel_modules.mug', 'scripts.mug', 'mug')


def _mug_module():
    for name in _MUG_MODULE_NAMES:
        mod = sys.modules.get(name)
        if (mod is not None and hasattr(mod, '_data_lock')
                and hasattr(mod, '_load_data') and hasattr(mod, '_save_data')):
            return mod
    return None


def award_coins(bot, nick, amount=REWARD):
    """Add coins to the unified mug/bartender economy. Returns True if credited."""
    mod = _mug_module()
    key = str(nick).strip().lower()
    try:
        if mod is not None:
            with mod._data_lock:
                data = mod._load_data(bot)
                users = data.setdefault('users', {})
                rec = users.get(key)
                if not isinstance(rec, dict):
                    rec = {'nick': str(nick), 'money': 0}
                    users[key] = rec
                rec['money'] = int(rec.get('money', 0) or 0) + int(amount)
            mod._save_data(bot)
            return True
        db = getattr(bot, 'db', None)
        if db is None:
            return False
        data = db.get_plugin_value('mug_game', 'data')
        if not isinstance(data, dict):
            return False
        users = data.setdefault('users', {})
        rec = users.get(key)
        if not isinstance(rec, dict):
            rec = {'nick': str(nick), 'money': 0}
            users[key] = rec
        rec['money'] = int(rec.get('money', 0) or 0) + int(amount)
        db.set_plugin_value('mug_game', 'data', data)
        return True
    except Exception:
        LOG.exception('quickdraw: coin award failed')
        return False


# ---------------------------------------------------------------- helpers
def _strip(text):
    return _CTRL_RE.sub('', str(text or '')).strip()


def _cue_match(text, cue):
    t = _strip(text).lower()
    t = t.lstrip('$!.')
    t = t.rstrip('!.,')
    return t == cue.lower()


def _is_channel(trigger):
    return not getattr(trigger, 'is_privmsg', False) and str(trigger.sender).startswith(('#', '&', '+', '!'))


def _say(bot, channel, text):
    try:
        bot.say(text, destination=channel)
    except Exception:
        LOG.exception('quickdraw: say failed')


def _finish(channel_key, rnd):
    with _lock:
        if _rounds.get(channel_key) is rnd:
            _rounds.pop(channel_key, None)
        _cooldowns[channel_key] = time.monotonic()
    rnd.done.set()


def _run_round(bot, key, rnd, wait=None):
    wait = random.uniform(MIN_WAIT, MAX_WAIT) if wait is None else wait
    if rnd.done.wait(wait):
        return
    with _lock:
        if _rounds.get(key) is not rnd or rnd.state != 'waiting':
            return
        rnd.state = 'live'
        rnd.signal_at = time.monotonic()
    _say(bot, rnd.channel, '%s%s%s!%s %s— type it now!%s' % (
        _B, _C + _YELLOW, rnd.cue, _R, _C + _GREY, _R))
    if rnd.done.wait(REACTION_TIMEOUT):
        return
    with _lock:
        if _rounds.get(key) is not rnd:
            return
        rnd.state = 'done'
    _finish(key, rnd)
    _say(bot, rnd.channel, '%s🤠 Nobody drew in time... %stumbleweeds.%s 🌾' % (
        _C + _GREY, _C + _ORANGE, _R))


def start_round(bot, trigger, pinggame=False, wait=None):
    if not _is_channel(trigger):
        bot.reply('Quickdraw only works in channels.')
        return False
    channel = str(trigger.sender)
    key = channel.lower()
    now = time.monotonic()
    with _lock:
        cur = _rounds.get(key)
        if cur is not None:
            bot.say('%s🤠 A quickdraw is already on in %s — eyes on the signal!%s' % (_C + _ORANGE, channel, _R))
            return False
        ended = _cooldowns.get(key)
        if ended is not None and now - ended < COOLDOWN:
            bot.say('%s🤠 Holster it — next quickdraw in %ds.%s' % (
                _C + _GREY, int(COOLDOWN - (now - ended)) + 1, _R))
            return False
        rnd = Round(channel, str(trigger.nick), pinggame)
        _rounds[key] = rnd
    label = 'PINGGAME' if pinggame else 'QUICKDRAW'
    _say(bot, channel, '🤠 %s%s%s%s! %sWait for the signal... false starts lose!%s' % (
        _B, _C + _ORANGE, label, _R, _C + _GREY, _R))
    t = threading.Thread(target=_run_round, args=(bot, key, rnd, wait), daemon=True,
                         name='quickdraw_%s' % key)
    rnd.thread = t
    t.start()
    return True


def _fmt_ms(ms):
    return '%dms' % int(ms) if ms is not None else '—'


def show_stats(bot, trigger, nick=None):
    channel = str(trigger.sender)
    nick = nick or str(trigger.nick)
    row = get_stats(bot, channel, nick)
    if not row:
        bot.say('🤠 %s has no quickdraw wins in %s yet.' % (nick, channel))
        return
    avg = int(row['total_ms'] / row['wins']) if row['wins'] else None
    bot.say('🤠 %s%s%s in %s: %s%d%s win%s | fastest %s%s%s | avg %s' % (
        _B, row['display'], _R, channel, _C + _LGREEN, row['wins'], _R,
        '' if row['wins'] == 1 else 's', _C + _CYAN, _fmt_ms(row['best_ms']), _R, _fmt_ms(avg)))


def show_top(bot, trigger):
    channel = str(trigger.sender)
    rows = top_stats(bot, channel)
    if not rows:
        bot.say('🤠 No quickdraw wins in %s yet. Start one with $quickdraw.' % channel)
        return
    medals = ['🥇', '🥈', '🥉', '4.', '5.']
    parts = ['%s %s (%d, %s)' % (medals[i], r['display'], r['wins'], _fmt_ms(r['best_ms']))
             for i, r in enumerate(rows)]
    rec = channel_record(bot, channel)
    tail = ''
    if rec:
        tail = ' | ⚡ record: %s %s' % (rec['display'], _fmt_ms(rec['best_ms']))
    bot.say('🤠 Quickdraw top in %s: %s%s' % (channel, ' | '.join(parts), tail))


@plugin.command('quickdraw', 'qd', 'pinggame')
@plugin.example('$quickdraw')
def quickdraw_command(bot, trigger):
    """Fast reaction game: $quickdraw. $quickdraw stats [nick] / $quickdraw top."""
    args = (trigger.group(2) or '').strip()
    parts = args.split()
    sub = parts[0].lower() if parts else ''
    if sub in ('stats', 'stat', 'me'):
        if not _is_channel(trigger):
            bot.reply('Quickdraw stats are per channel.')
            return
        show_stats(bot, trigger, parts[1].lstrip('@') if len(parts) > 1 else None)
        return
    if sub in ('top', 'leaderboard', 'best'):
        if not _is_channel(trigger):
            bot.reply('Quickdraw stats are per channel.')
            return
        show_top(bot, trigger)
        return
    if sub in ('help', '?'):
        bot.say('🤠 $quickdraw (or $qd / $pinggame): wait for the cue, then type it first to win coins. '
                '$quickdraw stats [nick] / $quickdraw top')
        return
    pinggame = str(getattr(trigger, 'group', lambda i: '')(1) or '').lower().lstrip('$.!') == 'pinggame'
    start_round(bot, trigger, pinggame=pinggame)


@plugin.rule(r'.*')
def quickdraw_listener(bot, trigger):
    """Watch channel chatter for false starts and winning draws."""
    if not _is_channel(trigger):
        return
    key = str(trigger.sender).lower()
    with _lock:
        rnd = _rounds.get(key)
    if rnd is None:
        return
    text = _strip(trigger)
    if text.startswith(('$',)) and text.split()[0].lower() in ('$quickdraw', '$qd', '$pinggame'):
        return
    nick = str(trigger.nick)
    nl = nick.lower()
    cue_hit = _cue_match(text, rnd.cue)
    pong_hit = rnd.pinggame and _cue_match(text, 'PONG')
    with _lock:
        if _rounds.get(key) is not rnd:
            return
        if rnd.state == 'waiting':
            if (cue_hit or pong_hit) and nl not in rnd.dq:
                rnd.dq.add(nl)
                early = True
            else:
                early = False
            win = False
        elif rnd.state == 'live':
            early = False
            win = (cue_hit or pong_hit) and nl not in rnd.dq
            if win:
                rnd.state = 'done'
                ms = int(round((time.monotonic() - rnd.signal_at) * 1000))
        else:
            return
    if early:
        _say(bot, rnd.channel, '%s🚫 %s%s%s jumped the gun! False start — out for this round.%s' % (
            _C + _RED, _B, nick, _R + _C + _RED, _R))
        return
    if win:
        _finish(key, rnd)
        try:
            record_win(bot, rnd.channel, nick, ms)
        except Exception:
            LOG.exception('quickdraw: stats save failed')
        paid = award_coins(bot, nick, REWARD)
        extra = ' %s(+%d coins)%s' % (_C + _YELLOW, REWARD, _R) if paid else ''
        _say(bot, rnd.channel, '⚡ %s%s%s drew in %s%s%dms%s!%s' % (
            _B, nick, _R, _B, _C + _CYAN, ms, _R, extra))


def shutdown(bot):
    with _lock:
        rounds = list(_rounds.values())
        _rounds.clear()
        _cooldowns.clear()
    for r in rounds:
        r.done.set()
