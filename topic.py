# -*- coding: utf-8 -*-
"""topic.py - segmented channel-topic manager for ibot / Sopel.

  $topic                 list the topic's segments, numbered from 0
  $topic list            same
  $topic help            one-line usage
  $topic add <text>      append <text> as a new segment            (ops+)
  $topic del [index]     delete the last segment, or segment index  (ops+)
  $topic set <index> <text>   replace segment index (alias: replace) (ops+)
  $topic swap <i> <j>    swap two segments (alias: move)            (ops+)
  $topic sep [separator] show or set the channel separator          (ops+)
  $topic sep reset       go back to auto-detecting the separator   (ops+)

Segments are split on the separator found in the topic: a separator saved
with "$topic sep", otherwise " • ", " | ", " :: ", " // " (first one found),
otherwise " | ".
Edits are allowed for channel halfops and up (+h, +o, +a, +q), glitchy
channel admins, and bot admins/owner. Viewing is open to everyone.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import sys

from sopel import plugin

LOG = logging.getLogger(__name__)

DEFAULT_SEP = ' | '
KNOWN_SEPS = (' • ', ' | ', ' :: ', ' // ')
SEP_KEY = 'topic_separator'
MAX_TOPIC_BYTES = 390          # used when the server does not advertise TOPICLEN
MAX_SEP_LEN = 5

HALFOP = 2                     # ibot privilege bits: VOICE=1 HALFOP=2 OP=4 ADMIN=8 OWNER=16

HELP = ('Usage: $topic [list] | $topic add <text> | $topic del [index] | '
        '$topic set <index> <text> | $topic swap <i> <j> | $topic sep [separator|reset] '
        '(edits: channel halfops/ops, channel admins, bot admins)')

DENIED = 'Only channel halfops/ops, channel admins, or bot admins can edit the topic.'


# ---------------------------------------------------------------- helpers

def _clean(text):
    """Collapse a topic to one line (IRC topics cannot contain line breaks)."""
    return ' '.join(str(text or '').replace('\r', ' ').replace('\n', ' ').split())


def _nbytes(text):
    return len(str(text).encode('utf-8'))


def _topic_limit(bot):
    for obj in (bot, getattr(bot, '_bot', None)):
        iso = getattr(obj, 'isupport', None)
        if isinstance(iso, dict):
            try:
                v = int(iso.get('TOPICLEN') or 0)
                if v > 0:
                    return v
            except (TypeError, ValueError):
                pass
    return MAX_TOPIC_BYTES


def _channel_obj(bot, channel):
    try:
        chans = getattr(bot, 'channels', None) or {}
        if channel in chans:
            return chans[channel]
        low = str(channel).lower()
        for k, v in chans.items():
            if str(k).lower() == low:
                return v
    except Exception:
        pass
    return None


def current_topic(bot, channel):
    chan = _channel_obj(bot, channel)
    return str(getattr(chan, 'topic', '') or '') if chan is not None else ''


def _privs(bot, channel, nick):
    chan = _channel_obj(bot, channel)
    if chan is None:
        return 0
    privs = getattr(chan, 'privileges', None)
    if privs is None:
        return 0
    for key in (nick, str(nick), str(nick).lower()):
        try:
            v = privs.get(key, None)
        except Exception:
            v = None
        if isinstance(v, int):
            return v
    return 0


def _glitchy_channel_admins(bot, channel):
    """Nicks glitchy has recorded as channel admins (grok_channel_admins)."""
    path = None
    for name in ('ibot_plugins.ai-multi', 'sopel_modules.ai-multi', 'ai_multi_plugin'):
        mod = sys.modules.get(name)
        if mod is not None and hasattr(mod, '_db_get_channel_admins'):
            try:
                return {str(n).lower() for n in mod._db_get_channel_admins(bot, str(channel).lower())}
            except Exception:
                pass
        if mod is not None and hasattr(mod, '_get_grok_db_path') and path is None:
            try:
                path = mod._get_grok_db_path(bot)
            except Exception:
                path = None
    if not path:
        mem = getattr(bot, 'memory', None)
        try:
            path = mem.get('grok_db_path') if mem is not None else None
        except Exception:
            path = None
    if not path:
        base = os.environ.get('AI_GROK_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'grok_data')
        path = os.path.join(base, 'grok.sqlite3')
    if not os.path.isfile(path):
        return set()
    try:
        conn = sqlite3.connect('file:%s?mode=ro' % path, uri=True, timeout=5.0)
        try:
            rows = conn.execute('SELECT nick FROM grok_channel_admins WHERE channel = ?',
                                (str(channel).lower(),)).fetchall()
        finally:
            conn.close()
        return {str(r[0]).lower() for r in rows if r and r[0]}
    except Exception:
        return set()


def can_edit(bot, trigger, channel):
    """True if the speaker may change the topic in *channel*."""
    if getattr(trigger, 'admin', False) or getattr(trigger, 'owner', False):
        return True
    nick = str(trigger.nick)
    try:
        cfg_admins = getattr(bot.config.core, 'admins', None)
        if isinstance(cfg_admins, str):
            cfg_admins = [a.strip() for a in cfg_admins.split(',')]
        if isinstance(cfg_admins, (list, tuple, set)) and nick.lower() in {str(a).lower() for a in cfg_admins}:
            return True
    except Exception:
        pass
    if _privs(bot, channel, nick) >= HALFOP:
        return True
    return nick.lower() in _glitchy_channel_admins(bot, channel)


def get_saved_sep(bot, channel):
    try:
        v = bot.db.get_channel_value(str(channel).lower(), SEP_KEY, None)
    except Exception:
        v = None
    if isinstance(v, str) and v.strip():
        return ' ' + v.strip() + ' '
    return None


def set_saved_sep(bot, channel, sep):
    try:
        bot.db.set_channel_value(str(channel).lower(), SEP_KEY, sep.strip() if sep else None)
        return True
    except Exception:
        LOG.exception('topic: could not save separator')
        return False


def detect_sep(topic, saved=None):
    """Separator used by *topic*: saved one if present, else first known one found."""
    t = str(topic or '')
    if saved and saved in t:
        return saved
    for sep in KNOWN_SEPS:
        if sep in t:
            return sep
    return None


def split_topic(topic, saved=None):
    """Return (segments, separator_for_joining)."""
    t = _clean(topic)
    found = detect_sep(t, saved)
    join_sep = saved or found or DEFAULT_SEP
    if not t:
        return [], join_sep
    if not found:
        return [t], join_sep
    return [s.strip() for s in t.split(found)], join_sep


def join_segments(segments, sep):
    return sep.join(s for s in segments)


def _send_topic(bot, channel, new_topic):
    new_topic = _clean(new_topic)
    if hasattr(bot, 'write'):
        bot.write(('TOPIC', str(channel)), new_topic)
    else:  # pragma: no cover - very old cores
        bot.send_raw('TOPIC %s :%s' % (channel, new_topic))
    # Update the local cache right away so back-to-back edits see the change;
    # the server's TOPIC echo sets the same value again.
    chan = _channel_obj(bot, channel)
    if chan is not None:
        try:
            chan.topic = new_topic
        except Exception:
            pass


def _bot_lacks_topic_rights(bot, channel):
    p = _privs(bot, channel, getattr(bot, 'nick', ''))
    return p < HALFOP


def _apply(bot, channel, segments, sep, announce=None):
    new_topic = join_segments(segments, sep)
    limit = _topic_limit(bot)
    size = _nbytes(new_topic)
    if size > limit:
        bot.say('That would make the topic %d bytes, over the %d byte limit. Shorten it or delete a segment first.'
                % (size, limit), channel)
        return False
    _send_topic(bot, channel, new_topic)
    if announce:
        bot.say(announce, channel)
    if _bot_lacks_topic_rights(bot, channel):
        bot.say("(If this channel is +t and the topic doesn't change, I need +h or +o to set it.)", channel)
    return True


def _parse_index(tok):
    tok = str(tok or '').strip().lstrip('#')
    if tok.isdigit():
        return int(tok)
    return None


def _bad_index(bot, channel, idx, n):
    if n == 0:
        bot.say('The topic has no segments.', channel)
    else:
        bot.say('No segment %s. Valid indexes are 0-%d.' % (idx, n - 1), channel)


def _segments(bot, channel):
    saved = get_saved_sep(bot, channel)
    return split_topic(current_topic(bot, channel), saved)


# ---------------------------------------------------------------- command

@plugin.command('topic')
@plugin.example('$topic')
@plugin.example('$topic add Tonight: PPV watch party')
def topic_command(bot, trigger):
    """Show or edit the channel topic as numbered segments."""
    channel = str(trigger.sender)
    if not channel.startswith(('#', '&', '!', '+')):
        bot.reply('$topic only works in a channel.')
        return

    raw = trigger.group(2) or ''
    raw = raw.strip()
    if not raw:
        sub, rest = 'list', ''
    else:
        parts = raw.split(None, 1)
        sub = parts[0].lower()
        rest = parts[1].strip() if len(parts) > 1 else ''

    if sub == 'help':
        bot.say(HELP, channel)
        return

    if sub in ('list', 'show', 'ls'):
        segs, _sep = _segments(bot, channel)
        if not segs:
            bot.say('The channel topic is empty.', channel)
            return
        for i, s in enumerate(segs):
            bot.say('%d: %s' % (i, s if s else '(empty)'), channel)
        return

    known = ('add', 'append', 'del', 'delete', 'remove', 'rm', 'set', 'replace',
             'swap', 'move', 'sep', 'separator')
    if sub not in known:
        bot.say('Unknown $topic option "%s". %s' % (sub, HELP), channel)
        return

    # Showing the separator is read-only, so anyone may do it.
    if not (sub in ('sep', 'separator') and not rest) and not can_edit(bot, trigger, channel):
        bot.say(DENIED, channel)
        return

    segs, sep = _segments(bot, channel)

    if sub in ('add', 'append'):
        text = _clean(rest)
        if not text:
            bot.say('Usage: $topic add <text>', channel)
            return
        new = list(segs) + [text]
        _apply(bot, channel, new, sep, 'Added segment %d: %s' % (len(new) - 1, text))
        return

    if sub in ('del', 'delete', 'remove', 'rm'):
        if not segs:
            bot.say('The topic has no segments.', channel)
            return
        if not rest:
            idx = len(segs) - 1
        else:
            idx = _parse_index(rest.split()[0])
            if idx is None:
                bot.say('Usage: $topic del [index]', channel)
                return
        if idx < 0 or idx >= len(segs):
            _bad_index(bot, channel, rest.split()[0] if rest else idx, len(segs))
            return
        gone = segs[idx]
        new = segs[:idx] + segs[idx + 1:]
        _apply(bot, channel, new, sep, 'Deleting: %s' % (gone if gone else '(empty)'))
        return

    if sub in ('set', 'replace'):
        parts = rest.split(None, 1)
        if len(parts) < 2:
            bot.say('Usage: $topic %s <index> <text>' % sub, channel)
            return
        idx = _parse_index(parts[0])
        text = _clean(parts[1])
        if idx is None:
            bot.say('Usage: $topic %s <index> <text>' % sub, channel)
            return
        if not text:
            bot.say('Usage: $topic %s <index> <text>' % sub, channel)
            return
        if idx < 0 or idx >= len(segs):
            _bad_index(bot, channel, parts[0], len(segs))
            return
        new = list(segs)
        new[idx] = text
        _apply(bot, channel, new, sep, 'Set segment %d: %s' % (idx, text))
        return

    if sub in ('swap', 'move'):
        parts = rest.split()
        if len(parts) != 2 or _parse_index(parts[0]) is None or _parse_index(parts[1]) is None:
            bot.say('Usage: $topic %s <i> <j>' % sub, channel)
            return
        i, j = _parse_index(parts[0]), _parse_index(parts[1])
        for idx, tok in ((i, parts[0]), (j, parts[1])):
            if idx < 0 or idx >= len(segs):
                _bad_index(bot, channel, tok, len(segs))
                return
        if i == j:
            bot.say('Those are the same segment.', channel)
            return
        new = list(segs)
        new[i], new[j] = new[j], new[i]
        _apply(bot, channel, new, sep, 'Swapped segments %d and %d.' % (i, j))
        return

    if sub in ('sep', 'separator'):
        saved = get_saved_sep(bot, channel)
        if not rest:
            found = detect_sep(current_topic(bot, channel), saved)
            if saved:
                bot.say('Topic separator for %s: "%s" (saved).' % (channel, saved.strip()), channel)
            elif found:
                bot.say('Topic separator for %s: "%s" (auto-detected).' % (channel, found.strip()), channel)
            else:
                bot.say('Topic separator for %s: "%s" (default).' % (channel, DEFAULT_SEP.strip()), channel)
            return
        if rest.lower() in ('reset', 'auto', 'default', 'clear'):
            set_saved_sep(bot, channel, None)
            bot.say('Topic separator for %s reset to auto-detect.' % channel, channel)
            return
        val = rest.strip()
        if len(val) > MAX_SEP_LEN or any(c.isspace() for c in val) or '\x00' in val:
            bot.say('Separator must be 1-%d characters with no spaces, e.g. | • :: //' % MAX_SEP_LEN, channel)
            return
        if not set_saved_sep(bot, channel, val):
            bot.say('Could not save the separator.', channel)
            return
        bot.say('Topic separator for %s set to "%s". New edits will join segments with " %s ".'
                % (channel, val, val), channel)
        return


# ---------------------------------------------------------------- plain English

import re as _re

_NL_POLITE = _re.compile(
    r"^(?:(?:can|could|would|will)\s+(?:you|u)\s+|please\s+|pls\s+|plz\s+|kindly\s+)+", _re.IGNORECASE)
_NL_TAIL = _re.compile(r"(?:\s+(?:please|pls|plz|thanks|thank\s+you|thx))?\s*[.!?]*\s*$", _re.IGNORECASE)

_NL_SHOW = _re.compile(
    r"^(?:(?:show|list|display|read|print)(?:\s+me)?\s+(?:the\s+|all\s+(?:the\s+)?)?(?:channel\s+)?topic"
    r"(?:\s+(?:segments?|items?|parts?|sections?|entries))?"
    r"|(?:what(?:'s|s|\s+is)(?:\s+in)?|whats\s+in)\s+the\s+(?:channel\s+)?topic"
    r"|topic(?:\s+(?:list|segments?|items?))?)$", _re.IGNORECASE)
_NL_HELP = _re.compile(r"^(?:topic\s+help|help\s+(?:with\s+)?(?:the\s+)?topic(?:\s+commands?)?)$", _re.IGNORECASE)

_NL_ADD_TO = _re.compile(
    r"^(?:add|append|put)\s+(.+?)\s+(?:to|into|in|onto|on)\s+the\s+(?:channel\s+)?topic$", _re.IGNORECASE)
_NL_ADD_COLON = _re.compile(
    r"^(?:add|append)\s+(?:to\s+)?(?:the\s+)?(?:channel\s+)?topic\s*[:,]\s*(.+)$", _re.IGNORECASE)
_NL_ADD_PLAIN = _re.compile(
    r"^(?:add|append)\s+(?:to\s+)?(?:the\s+)?(?:channel\s+)?topic\s+(?:segment\s+|item\s+)?(.+)$", _re.IGNORECASE)

_NL_DEL_LAST = _re.compile(
    r"^(?:remove|delete|drop|clear)\s+(?:the\s+)?last\s+(?:(?:channel\s+)?topic\s+)?"
    r"(?:item|segment|part|section|entry)(?:\s+(?:from|of|in)\s+the\s+(?:channel\s+)?topic)?$"
    r"|^(?:remove|delete|drop)\s+(?:the\s+)?last\s+(?:channel\s+)?topic$", _re.IGNORECASE)
_NL_DEL_IDX = _re.compile(
    r"^(?:remove|delete|drop)\s+(?:the\s+)?(?:(?:channel\s+)?topic\s+(?:item\s+|segment\s+|part\s+|section\s+|entry\s+)?#?(\d+)"
    r"|(?:item|segment|part|section|entry)\s+#?(\d+)\s+(?:from|of|in)\s+the\s+(?:channel\s+)?topic)$",
    _re.IGNORECASE)

_NL_SET = _re.compile(
    r"^(?:set|replace|change|edit)\s+(?:the\s+)?(?:channel\s+)?topic\s+(?:item\s+|segment\s+|part\s+)?#?(\d+)"
    r"\s+(?:to|with)\s+(.+)$", _re.IGNORECASE)
_NL_SWAP = _re.compile(
    r"^(swap|move)\s+(?:the\s+)?(?:channel\s+)?topic\s+(?:items?\s+|segments?\s+)?#?(\d+)\s+"
    r"(?:and|with|&|to)\s+#?(\d+)$", _re.IGNORECASE)
_NL_SEP_SHOW = _re.compile(
    r"^(?:(?:show|what(?:'s|s|\s+is))\s+(?:me\s+)?(?:the\s+)?)?(?:channel\s+)?topic\s+separator$", _re.IGNORECASE)
_NL_SEP_SET = _re.compile(
    r"^(?:set|change|use)\s+(?:the\s+)?(?:channel\s+)?topic\s+separator\s+(?:to\s+)?(\S+)$", _re.IGNORECASE)


def _unquote(text):
    t = (text or '').strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in '"\'':
        t = t[1:-1].strip()
    return t


def parse_plain_english(body):
    """Map a plain-English topic request (bot address already removed) to
    "$topic" arguments. Returns '' for a plain list, a string of args, or
    None if the line is not a topic request."""
    b = _NL_POLITE.sub('', (body or '').strip())
    b = _NL_TAIL.sub('', b).strip()
    if not b or 'topic' not in b.lower():
        return None
    if _NL_HELP.match(b):
        return 'help'
    if _NL_SHOW.match(b):
        return ''
    m = _NL_ADD_TO.match(b) or _NL_ADD_COLON.match(b) or _NL_ADD_PLAIN.match(b)
    if m:
        text = _unquote(m.group(1))
        if text and text.lower() not in ('segment', 'item'):
            return 'add ' + text
        return None
    if _NL_DEL_LAST.match(b):
        return 'del'
    m = _NL_DEL_IDX.match(b)
    if m:
        return 'del ' + (m.group(1) or m.group(2))
    m = _NL_SET.match(b)
    if m:
        text = _unquote(m.group(2))
        return ('set %s %s' % (m.group(1), text)) if text else None
    m = _NL_SWAP.match(b)
    if m:
        return '%s %s %s' % (m.group(1).lower(), m.group(2), m.group(3))
    m = _NL_SEP_SET.match(b)
    if m:
        return 'sep ' + m.group(1)
    if _NL_SEP_SHOW.match(b):
        return 'sep'
    return None
