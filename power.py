"""Canon superpowers: each chatter can save up to two, and glitchy treats them as canon.

Commands:
    $power                      show yours
    $power add <description>    add one (max 2, 60 characters)
    $power <nick>               show someone else's
    $power remove <n|desc>      remove one of yours
    $power clear                remove all of yours
    $power list                 list who has powers (channel, or all in PM)
    $power help                 one-line pointer to the docs guide (? and commands too)
    $power on / $power off      per channel, ops and bot admins (default off)
    Admins: $power addfor <nick> <description>
            $power removefor <nick> <n|desc>
            $power clear <nick>

Storage is a JSON file in the bot homedir (powers.json), falling back to
this scripts directory. The file is runtime data and must not be committed.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata
from typing import Optional

try:
    from sopel import plugin
except ImportError:  # unit tests without the ibot/sopel shim
    class _PluginShim:
        def command(self, *a, **k):
            return lambda f: f
        def example(self, *a, **k):
            return lambda f: f
    plugin = _PluginShim()

MAX_POWERS = 2
MAX_LEN = 60
JSON_NAME = 'powers.json'
MEMORY_KEY = 'canon_powers'

_MIRC_COLOR_RE = re.compile(r'\x03(?:\d{1,2}(?:,\d{1,2})?)?')
_IRC_CTRL_RE = re.compile(r'[\x00-\x1f\x7f-\x9f\u200b\u200c\u200d\uFEFF]')
_IRC_FORMAT_RE = re.compile(r'[\x02\x0f\x16\x1d\x1f]')
_NICK_RE = re.compile(r'^[A-Za-z\[\]\\`_^{|}][A-Za-z0-9\[\]\\`_^{|}-]{0,31}$')

# Reserved command words so `$power add` is never treated as a nick lookup.
_HELP_VERBS = frozenset({'help', '?', 'commands'})
_SUBCOMMANDS = frozenset({
    'add', 'set', 'remove', 'clear', 'show', 'list', 'help', '?', 'commands',
    'on', 'off', 'addfor', 'setfor', 'removefor',
})

_lock = threading.RLock()
_store: dict = {'powers': {}, 'channels': {}}
_loaded = False

# ---------------------------------------------------------------------------
# identity / sanitizing
# ---------------------------------------------------------------------------

def normalize_nick(nick: str) -> str:
    if not nick:
        return ''
    s = unicodedata.normalize('NFKC', str(nick))
    s = _MIRC_COLOR_RE.sub('', s)
    s = _IRC_FORMAT_RE.sub('', s)
    s = _IRC_CTRL_RE.sub('', s)
    return s.strip()


def normalize_key(nick: str) -> str:
    return normalize_nick(nick).lower()


def sanitize_power(text: str) -> str:
    """Strip IRC control codes and collapse whitespace. Does not cap length."""
    if not text:
        return ''
    s = unicodedata.normalize('NFKC', str(text))
    s = _MIRC_COLOR_RE.sub('', s)
    s = _IRC_FORMAT_RE.sub('', s)
    s = _IRC_CTRL_RE.sub('', s)
    return ' '.join(s.split())


def identity_key(account=None, nick=None) -> str:
    acct = normalize_key(account) if account else ''
    if acct:
        return f'account:{acct}'
    nk = normalize_key(nick) if nick else ''
    if nk:
        return f'nick:{nk}'
    return ''


def _prefix(bot=None) -> str:
    try:
        raw = getattr(getattr(getattr(bot, 'config', None), 'core', None), 'prefix', None)
        if raw:
            return re.sub(r'\\(.)', r'\1', str(raw))
    except Exception:
        pass
    return '$'


def _normalize_channel(channel) -> str:
    if not channel:
        return ''
    c = str(channel).strip()
    return c.lower() if c.startswith('#') else ''


# ---------------------------------------------------------------------------
# persistence
# ---------------------------------------------------------------------------

def _json_path(bot=None) -> str:
    if bot is not None:
        try:
            homedir = getattr(getattr(bot, 'config', None), 'core', None)
            homedir = getattr(homedir, 'homedir', None) if homedir is not None else None
            if homedir:
                return os.path.join(str(homedir), JSON_NAME)
        except Exception:
            pass
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), JSON_NAME)


def _read_json(path: str) -> Optional[dict]:
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    powers = data.get('powers')
    if not isinstance(powers, dict):
        powers = {}
    cleaned = {}
    for key, entry in powers.items():
        if not isinstance(key, str) or not isinstance(entry, dict):
            continue
        items = _entry_powers(entry)
        if not items:
            continue
        cleaned[key] = {
            'powers': items[:MAX_POWERS],
            'display': normalize_nick(entry.get('display') or '') or key.split(':', 1)[-1],
            'account': normalize_key(entry.get('account') or '') or None,
            'nicks': [normalize_key(n) for n in (entry.get('nicks') or []) if n],
            'updated': entry.get('updated') or 0,
        }
    channels = {}
    raw_channels = data.get('channels')
    if isinstance(raw_channels, dict):
        for ch, entry in raw_channels.items():
            key = _normalize_channel(ch)
            if not key:
                continue
            if isinstance(entry, dict):
                channels[key] = {
                    'enabled': bool(entry.get('enabled')),
                    'updated': entry.get('updated') or 0,
                }
            else:
                channels[key] = {'enabled': bool(entry), 'updated': 0}
    return {'powers': cleaned, 'channels': channels}


def _write_json(path: str, data: dict) -> None:
    directory = os.path.dirname(path) or '.'
    os.makedirs(directory, exist_ok=True)
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write('\n')
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass


def _write_memory(bot, data: dict) -> None:
    if bot is None:
        return
    try:
        memory = getattr(bot, 'memory', None)
        if memory is None:
            return
        memory[MEMORY_KEY] = data
    except Exception:
        pass


def _read_memory(bot) -> Optional[dict]:
    if bot is None:
        return None
    try:
        memory = getattr(bot, 'memory', None)
        if memory is None:
            return None
        mem = memory.get(MEMORY_KEY)
    except Exception:
        return None
    if isinstance(mem, dict) and isinstance(mem.get('powers'), dict):
        return mem
    return None


def load(bot=None) -> dict:
    """Load persisted powers into the in-process store and bot.memory."""
    global _loaded, _store
    with _lock:
        data = _read_json(_json_path(bot))
        if data is None:
            data = {'powers': {}, 'channels': {}}
        data.setdefault('powers', {})
        data.setdefault('channels', {})
        _store = data
        _write_memory(bot, _store)
        _loaded = True
        return _store


def save(bot=None) -> None:
    with _lock:
        data = {
            'powers': dict(_store.get('powers') or {}),
            'channels': dict(_store.get('channels') or {}),
        }
        _write_memory(bot, data)
        _write_json(_json_path(bot), data)


def channel_enabled(bot, channel) -> bool:
    """True only when this channel has been explicitly turned on. Default off."""
    ch = _normalize_channel(channel)
    if not ch:
        return False
    data = _ensure(bot)
    entry = (data.get('channels') or {}).get(ch)
    if isinstance(entry, dict):
        return bool(entry.get('enabled'))
    return bool(entry)


def set_channel_enabled(bot, channel, enabled: bool) -> bool:
    ch = _normalize_channel(channel)
    if not ch:
        return False
    data = _ensure(bot)
    channels = data.setdefault('channels', {})
    channels[ch] = {'enabled': bool(enabled), 'updated': int(time.time())}
    _store['channels'] = channels
    _write_memory(bot, data)
    save(bot)
    return True


def reset_for_tests() -> None:
    """Clear in-process state. For unit tests only."""
    global _loaded, _store
    with _lock:
        _store = {'powers': {}, 'channels': {}}
        _loaded = False


def _ensure(bot=None) -> dict:
    with _lock:
        if not _loaded:
            load(bot)
        mem = _read_memory(bot)
        if mem is not None:
            return mem
        return _store


def _entry_powers(entry) -> list:
    if not isinstance(entry, dict):
        return []
    raw = entry.get('powers')
    if raw is None and entry.get('power'):
        raw = [entry.get('power')]
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    out = []
    seen = set()
    for item in raw:
        text = sanitize_power(item)
        if not text:
            continue
        fold = text.casefold()
        if fold in seen:
            continue
        seen.add(fold)
        out.append(text[:MAX_LEN] if len(text) > MAX_LEN else text)
        if len(out) >= MAX_POWERS:
            break
    return out


# ---------------------------------------------------------------------------
# lookup / mutate
# ---------------------------------------------------------------------------

def _account_for(bot, channel, nick) -> Optional[str]:
    """Best-effort NickServ account for a nick currently on the network."""
    want = normalize_key(nick)
    if not want:
        return None

    def from_user(user):
        acct = getattr(user, 'account', None)
        return normalize_key(acct) if acct else None

    users = getattr(bot, 'users', None) if bot is not None else None
    if users:
        try:
            if nick in users:
                acct = from_user(users[nick])
                if acct:
                    return acct
            for n, user in list(users.items()):
                if normalize_key(n) == want:
                    acct = from_user(user)
                    if acct:
                        return acct
        except Exception:
            pass
    if bot is not None and channel:
        try:
            channels = getattr(bot, 'channels', None) or {}
            chan = channels.get(channel) or channels.get(str(channel).lower())
            chan_users = getattr(chan, 'users', None) if chan is not None else None
            if chan_users:
                for n, user in list(chan_users.items()):
                    if normalize_key(n) == want:
                        acct = from_user(user)
                        if acct:
                            return acct
        except Exception:
            pass
    return None


def _speaker_account(trigger) -> Optional[str]:
    acct = getattr(trigger, 'account', None) if trigger is not None else None
    return normalize_key(acct) if acct else None


def find_entry(bot, nick, account=None):
    """Return (key, entry) for this person, or (None, None)."""
    data = _ensure(bot)
    powers = data.get('powers') or {}
    acct = normalize_key(account) if account else ''
    if acct:
        key = f'account:{acct}'
        if key in powers:
            return key, powers[key]
    nk = normalize_key(nick)
    if not nk:
        return None, None
    key = f'nick:{nk}'
    if key in powers:
        return key, powers[key]
    for k, entry in powers.items():
        if not isinstance(entry, dict):
            continue
        if normalize_key(entry.get('account') or '') == nk:
            return k, entry
        if normalize_key(entry.get('display') or '') == nk:
            return k, entry
        nicks = [normalize_key(n) for n in (entry.get('nicks') or [])]
        if nk in nicks:
            return k, entry
    return None, None


def get_powers(bot, nick, account=None) -> list:
    _, entry = find_entry(bot, nick, account=account)
    return list(_entry_powers(entry)) if entry else []


def _upsert_entry(bot, *, nick, account=None, powers_list, display=None):
    data = _ensure(bot)
    powers = data.setdefault('powers', {})
    acct = normalize_key(account) if account else ''
    nk = normalize_key(nick)
    key = identity_key(acct or None, nick)
    if not key:
        return key
    existing_key, existing = find_entry(bot, nick, account=acct or None)
    nicks = []
    if existing:
        nicks = [normalize_key(n) for n in (existing.get('nicks') or []) if n]
    if nk and nk not in nicks:
        nicks.append(nk)
    if existing_key and existing_key != key:
        powers.pop(existing_key, None)
    powers[key] = {
        'powers': list(powers_list),
        'display': normalize_nick(display or nick) or nk,
        'account': acct or None,
        'nicks': nicks,
        'updated': int(time.time()),
    }
    if not powers_list:
        powers.pop(key, None)
    _store['powers'] = powers
    _write_memory(bot, _store)
    save(bot)
    return key


def parse_add_spec(description):
    """Split `$power add` arguments.

    Returns (slot, desc, need_usage). slot is 1 or 2, or None for a normal append.
    A bare `$power add 1` / `$power add 2` sets need_usage (do not save the number).
    """
    raw = (description or '').strip()
    if not raw:
        return None, '', True
    parts = raw.split(None, 1)
    if parts[0] in ('1', '2'):
        if len(parts) < 2 or not sanitize_power(parts[1]):
            return int(parts[0]), '', True
        return int(parts[0]), parts[1], False
    return None, raw, False


def add_power(bot, nick, description, account=None, display=None, slot=None):
    """Add a power, or replace a 1-based slot.

    Returns ('ok', text), ('replaced', text), ('dup', text), ('full', list),
    or ('bad', reason).
    """
    text = sanitize_power(description)
    if not text:
        return 'bad', 'empty'
    if len(text) > MAX_LEN:
        return 'bad', 'long'
    if slot is not None and slot not in (1, 2):
        return 'bad', 'slot'
    current = list(get_powers(bot, nick, account=account))
    fold = text.casefold()
    if slot is None:
        if any(p.casefold() == fold for p in current):
            return 'dup', text
        if len(current) >= MAX_POWERS:
            return 'full', current
        current.append(text)
        _upsert_entry(bot, nick=nick, account=account, powers_list=current, display=display or nick)
        return 'ok', text
    idx = slot - 1
    if any(i != idx and p.casefold() == fold for i, p in enumerate(current)):
        return 'dup', text
    if idx < len(current) and current[idx].casefold() == fold:
        return 'dup', text
    replaced = None
    if idx < len(current):
        replaced = current[idx]
        current[idx] = text
    else:
        # Slot past the end: append (empty list + slot 2 still becomes power 1).
        current.append(text)
    _upsert_entry(bot, nick=nick, account=account, powers_list=current, display=display or nick)
    return ('replaced', text) if replaced else ('ok', text)


def remove_power(bot, nick, selector, account=None, display=None):
    """Remove by 1-based index or description. Returns ('ok', text), ('gone',), ('ambiguous', matches), ('missing',)."""
    current = get_powers(bot, nick, account=account)
    if not current:
        return 'missing', None
    raw = sanitize_power(selector)
    if not raw:
        return 'gone', None
    if raw.isdigit():
        idx = int(raw)
        if 1 <= idx <= len(current):
            text = current.pop(idx - 1)
            _upsert_entry(bot, nick=nick, account=account, powers_list=current, display=display or nick)
            return 'ok', text
        return 'gone', None
    fold = raw.casefold()
    exact = [i for i, p in enumerate(current) if p.casefold() == fold]
    if len(exact) == 1:
        text = current.pop(exact[0])
        _upsert_entry(bot, nick=nick, account=account, powers_list=current, display=display or nick)
        return 'ok', text
    partial = [p for p in current if fold in p.casefold()]
    if len(partial) == 1:
        current = [p for p in current if p.casefold() != partial[0].casefold()]
        _upsert_entry(bot, nick=nick, account=account, powers_list=current, display=display or nick)
        return 'ok', partial[0]
    if len(partial) > 1:
        return 'ambiguous', partial
    return 'gone', None


def clear_powers(bot, nick, account=None) -> int:
    current = get_powers(bot, nick, account=account)
    if not current:
        return 0
    _upsert_entry(bot, nick=nick, account=account, powers_list=[], display=nick)
    return len(current)


def _known_displays(bot) -> dict:
    """lower-nick -> preferred display, from stored entries."""
    data = _ensure(bot)
    out = {}
    for key, entry in (data.get('powers') or {}).items():
        display = normalize_nick(entry.get('display') or '') or key.split(':', 1)[-1]
        if display:
            out[normalize_key(display)] = display
        for n in entry.get('nicks') or []:
            nk = normalize_key(n)
            if nk and nk not in out:
                out[nk] = normalize_nick(n) or display
        acct = normalize_key(entry.get('account') or '')
        if acct and acct not in out:
            out[acct] = display
    return out


def _better_display(old, new) -> str:
    """Prefer a mixed-case form over an all-lowercase copy of the same nick."""
    if not new:
        return old or ''
    if not old:
        return new
    if normalize_key(old) != normalize_key(new):
        return old
    if old.islower() and not new.islower():
        return new
    if new.islower() and not old.islower():
        return old
    return old


def _iter_user_displays(container):
    """Yield display nicks from a users mapping (keys and User.nick values)."""
    if not container:
        return
    items = []
    try:
        items.extend(list(container))
    except Exception:
        pass
    try:
        if hasattr(container, 'values'):
            items.extend(list(container.values()))
    except Exception:
        pass
    for n in items:
        if n is None or isinstance(n, (dict, list, tuple, set)):
            continue
        nick = getattr(n, 'nick', None)
        if nick:
            yield normalize_nick(str(nick))
        else:
            yield normalize_nick(str(n))


def _channel_nicks(bot, channel) -> dict:
    """lower-nick -> display nick currently in the channel or user list."""
    out = {}

    def add(n):
        disp = normalize_nick(str(n) if not hasattr(n, 'nick') else str(n.nick or n))
        key = normalize_key(disp)
        if key:
            out[key] = _better_display(out.get(key), disp)

    if bot is None:
        return out
    try:
        for disp in _iter_user_displays(getattr(bot, 'users', None)):
            add(disp)
    except Exception:
        pass
    if channel:
        try:
            channels = getattr(bot, 'channels', None) or {}
            chan = channels.get(channel) or channels.get(str(channel).lower())
            chan_users = getattr(chan, 'users', None) if chan is not None else None
            for disp in _iter_user_displays(chan_users):
                add(disp)
        except Exception:
            pass
    return out


def _present_nicks(bot, channel) -> dict:
    """lower-nick -> display for nicks currently in this channel only."""
    out = {}
    if bot is None or not channel:
        return out
    try:
        channels = getattr(bot, 'channels', None) or {}
        chan = channels.get(channel) or channels.get(str(channel).lower())
        chan_users = getattr(chan, 'users', None) if chan is not None else None
        if not chan_users:
            return out
        for n in list(chan_users):
            disp = normalize_nick(str(n))
            key = normalize_key(disp)
            if key:
                out[key] = disp
    except Exception:
        return out
    return out


def iter_power_holders(bot):
    """Yield (key, display, powers) for everyone with at least one saved power."""
    data = _ensure(bot)
    out = []
    for key, entry in (data.get('powers') or {}).items():
        items = _entry_powers(entry)
        if not items:
            continue
        display = normalize_nick(entry.get('display') or '') or key.split(':', 1)[-1]
        out.append((key, display, items))
    out.sort(key=lambda row: normalize_key(row[1]))
    return out


def collect_roster(bot, trigger=None, channel=None, present_only=False):
    """Return [(display, powers), ...] with in-channel nicks first when a channel is given."""
    ch = channel
    if ch is None and trigger is not None and not _is_pm(trigger):
        ch = getattr(trigger, 'sender', None)
    present = _present_nicks(bot, ch) if ch else {}
    seen = set()
    roster = []
    # Prefer people currently in the channel.
    for lower, display in sorted(present.items(), key=lambda kv: kv[0]):
        account = _account_for(bot, ch, display)
        key, entry = find_entry(bot, display, account=account)
        items = _entry_powers(entry) if entry else []
        if not items:
            continue
        roster.append((display, items))
        if key:
            seen.add(key)
    if not present_only:
        for key, display, items in iter_power_holders(bot):
            if key in seen:
                continue
            # If they're in the channel under another alias, skip — already listed.
            if normalize_key(display) in present:
                continue
            roster.append((display, items))
            seen.add(key)
    return roster


# Safe-ish IRC payload length (RFC 512 includes the prefix). Two lines max.
_ROSTER_LINE = 400


def format_roster(entries, max_len=_ROSTER_LINE, max_lines=2):
    """Format power holders into at most two IRC lines, with '…and N more' if needed."""
    if not entries:
        return []
    parts = [f"{name}: {', '.join(items)}" for name, items in entries]
    lines = []
    current = ''
    used = 0
    for i, part in enumerate(parts):
        candidate = part if not current else current + ' | ' + part
        if len(candidate) <= max_len:
            current = candidate
            used = i + 1
            continue
        if current and len(lines) + 1 < max_lines:
            lines.append(current)
            current = part if len(part) <= max_len else part[: max(1, max_len - 1)] + '…'
            used = i + 1
            continue
        remaining = len(parts) - used
        suffix = f" …and {remaining} more"
        if current:
            if len(current) + len(suffix) <= max_len:
                lines.append(current + suffix)
            else:
                room = max_len - len(suffix)
                if room > 1:
                    lines.append(current[: room - 1] + '…' + suffix)
                else:
                    lines.append(suffix.strip())
        else:
            # First entry alone is longer than a line; trim and note the rest.
            room = max_len - len(suffix)
            core = part if room <= 1 else part[: room - 1] + '…'
            lines.append((core + suffix) if room > 1 else suffix.strip())
        current = ''
        used = i
        break
    if current:
        lines.append(current)
    return lines[:max_lines]


def target_is_known(bot, trigger, nick) -> bool:
    """True if nick is in the current channel or already has a stored power entry."""
    if not nick:
        return False
    key, entry = find_entry(bot, nick, account=_account_for(
        bot,
        None if trigger is None or _is_pm(trigger) else getattr(trigger, 'sender', None),
        nick,
    ))
    if entry is not None:
        return True
    if trigger is None or _is_pm(trigger):
        # In PM, also treat a nick the bot can currently see as known.
        return normalize_key(nick) in _channel_nicks(bot, None)
    present = _present_nicks(bot, getattr(trigger, 'sender', None))
    if normalize_key(nick) in present:
        return True
    # Fall back to the wider user list if the channel object has no roster yet.
    return normalize_key(nick) in _channel_nicks(bot, getattr(trigger, 'sender', None))


# First-person or leading-verb claims to use an ability. "i typod on glitchy"
# and "friendly fire?" are not casts.
_CAST_VERBS = (
    r"casts?|hits?|attacks?|shoots?|blasts?|fires?|uses?|throws?|zaps?|"
    r"smites?|strikes?|launches?|unleashes?|aims?|raises?|blocks?|counters?|"
    r"shields?|defends?"
)
_FIRST_PERSON_CAST = re.compile(
    rf"\b(?:i|i['’]?m|i['’]?ll|im|ill|we|let['’]?s|me)\b.{{0,80}}\b(?:{_CAST_VERBS})\b",
    re.I | re.S,
)
_LEADING_CAST = re.compile(rf"^(?:{_CAST_VERBS})\b", re.I)
_YOU_OBJECT = re.compile(
    r"\b(?:at|on|into|toward|towards|hit|hits|attack|attacks|cast|casts|"
    r"shoot|shoots|blast|blasts|fire|fires|zap|use|uses|throw|throws|"
    r"with|using)\s+(?:you|yourself|u|ya|yer)\b",
    re.I,
)


def _strip_address_prefix(text, bot_nick=None, speaker=None) -> str:
    """Drop a leading ACTION/*, speaker nick, bot address, or 'nick:' so the claim is visible."""
    t = (text or '').strip()
    t = re.sub(r'^\s*(?:ACTION\s+|\*\s*)', '', t, flags=re.I)
    if speaker:
        t = re.sub(rf'^\s*{re.escape(str(speaker))}\s+', '', t, flags=re.I)
    # "* SoulCareer casts ..." when speaker was not provided
    t = re.sub(
        r'^\s*[A-Za-z0-9\[\]\\`^{}|_-]{1,32}\s+(?=(?:' + _CAST_VERBS + r')\b)',
        '',
        t,
        count=1,
        flags=re.I,
    )
    if bot_nick:
        t = re.sub(rf'^\s*{re.escape(str(bot_nick))}\s*[:,]?\s+', '', t, flags=re.I)
    else:
        t = re.sub(r'^\s*[A-Za-z0-9\[\]\\`^{}|_-]{1,32}\s*[:,]\s+', '', t)
    return t.strip()


def looks_like_cast(text, bot_nick=None, speaker=None) -> bool:
    """True if the speaker is claiming to use an attack, power, or defense."""
    body = _strip_address_prefix(text, bot_nick, speaker=speaker)
    if not body:
        return False
    return bool(_FIRST_PERSON_CAST.search(body) or _LEADING_CAST.search(body))


def is_power_cast(bot, trigger, text, speaker, bot_nick=None) -> bool:
    """True only when canon powers are on in this channel AND the message claims a cast.

    Ordinary chat in a powers-on channel is False (prompt_note still returns its
    "not a cast" note for those, so prompt_note being non-empty is NOT a cast flag).
    """
    channel = getattr(trigger, 'sender', None) if trigger is not None else None
    if not channel_enabled(bot, channel):
        return False
    return looks_like_cast(text, bot_nick, speaker=speaker)


def message_targets_bot(text, bot_nick, speaker=None) -> bool:
    """True if the (cast) target is the bot: 'you', 'u', or the bot's nick."""
    if not bot_nick:
        return False
    body = _strip_address_prefix(text, bot_nick, speaker=speaker)
    if not body:
        return False
    if _YOU_OBJECT.search(body):
        return True
    nick = re.escape(str(bot_nick))
    if re.search(
        rf"\b(?:at|into|toward|towards|hit|hits|attack|attacks|cast|casts)\s+{nick}\b",
        body,
        re.I,
    ):
        return True
    # "on glitchy" only counts with a cast verb, so "i typod on glitchy" is not a hit.
    if re.search(
        rf"\b(?:{_CAST_VERBS})\b.{{0,40}}\bon\s+{nick}\b",
        body,
        re.I,
    ):
        return True
    if re.search(rf"\b(?:at|on|into)\s+\S+.{{0,40}}\band\s+{nick}\b", body, re.I):
        return True
    return False



def _fold_phrase(text) -> str:
    """Lowercase, squash punctuation, and collapse space for power matching."""
    t = (text or '').casefold()
    t = re.sub(r"[^\w\s]+", " ", t)
    return " ".join(t.split())



_SLOT_KIND = r'abilit(?:y|ies)|powers?|moves?|skills?|slots?|attacks?'
_SLOT_KIND_SING = r'ability|power|move|skill|slot|attack'
_SLOT_PREP = r'on|at|against|into|toward|towards|vs|versus|@'
# [\#] not bare # — a raw # would start a comment in some regex modes.
_SLOT_REF_RE = re.compile(
    r'(?i)(?:'
    r'\b(?:'
    r'number\s+(?:(?P<n1>one|1)|(?P<n2>two|2))\b'
    r'|(?:' + _SLOT_KIND_SING + r')\s+(?:[#]\s*)?(?:(?P<k1>1|one)|(?P<k2>2|two))\b'
    r'|(?:(?P<o1>first|1st|[#]\s*1)|(?P<o2>second|2nd|[#]\s*2))\s+(?:' + _SLOT_KIND + r')\b'
    r'|(?:my|the)\s+(?:'
        r'(?:(?P<m1>first|1st|[#]\s*1)|(?P<m2>second|2nd|[#]\s*2))'
        r'(?:\s+(?:' + _SLOT_KIND + r'))?'
        r'(?=(?:\s+(?:' + _SLOT_PREP + r')\b)|[.,!?:;]|$)'
        r'|(?:(?P<p1>one|1)|(?P<p2>two|2))\s+(?:' + _SLOT_KIND_SING + r')\b'
    r')'
    r')'
    r'|(?:^|(?<![\w#]))[#]\s*(?:(?P<h1>1)|(?P<h2>2))\b'
    r'(?=(?:\s+(?:' + _SLOT_PREP + r')\b)|[.,!?:;]|$)'
    r')'
)
_SLOT_GROUP_1 = ('n1', 'k1', 'o1', 'm1', 'p1', 'h1')
_SLOT_GROUP_2 = ('n2', 'k2', 'o2', 'm2', 'p2', 'h2')


def referenced_power_slot(text, bot_nick=None, speaker=None):
    """Return 1 or 2 if the claim names a slot by ordinal or number, else None.

    Handles first/1st/1/one/#1 and second/2nd/2/two/#2 with ability, power,
    move, skill, slot, or attack — e.g. 'my first ability', 'use my 2nd',
    'slot 1', 'power 2', 'number one'. Bare 'my second wind' is not a slot.
    """
    body = _strip_address_prefix(text, bot_nick, speaker=speaker)
    if not body:
        return None
    m = _SLOT_REF_RE.search(body)
    if not m:
        return None
    if any(m.group(g) for g in _SLOT_GROUP_1):
        return 1
    if any(m.group(g) for g in _SLOT_GROUP_2):
        return 2
    return None


def empty_slot_reply(bot, trigger, text, speaker, bot_nick=None):
    """Short reply when a cast names an empty slot; otherwise None."""
    channel = getattr(trigger, 'sender', None) if trigger is not None else None
    if not channel_enabled(bot, channel):
        return None
    if not looks_like_cast(text, bot_nick, speaker=speaker):
        return None
    slot = referenced_power_slot(text, bot_nick, speaker)
    if slot is None:
        return None
    speaker_acct = _speaker_account(trigger) if trigger is not None else None
    powers = get_powers(bot, speaker, account=speaker_acct) if speaker else []
    if powers and 1 <= slot <= len(powers) and str(powers[slot - 1]).strip():
        return None
    who = normalize_nick(speaker) if speaker else ''
    if who:
        return f"{who}, slot {slot} is empty."
    return f"Slot {slot} is empty."


def match_saved_power(text, powers, bot_nick=None, speaker=None):
    """Return the saved power (original wording) mentioned in text, or None.

    Multi-word names like 'anal sex' match as a phrase in
    'I attack you with anal sex'. Longer names win over shorter ones.
    A slot ordinal or number ('my first ability', 'use my 2nd', 'slot 1')
    resolves to that slot when it is filled.
    """
    slot = referenced_power_slot(text, bot_nick, speaker)
    if slot is not None:
        if powers and 1 <= slot <= len(powers) and str(powers[slot - 1]).strip():
            return powers[slot - 1]
        return None
    body = _fold_phrase(_strip_address_prefix(text, bot_nick, speaker=speaker))
    if not body or not powers:
        return None
    best = None
    for item in powers:
        needle = _fold_phrase(item)
        if not needle:
            continue
        if re.search(r'(?<!\w)' + re.escape(needle) + r'(?!\w)', body):
            if best is None or len(needle) > len(best[0]):
                best = (needle, item)
    return best[1] if best else None

_BARE_CAST_VERBS = (
    r"rams?|slams?|unleashes?|fires?|casts?|hits?|attacks?|blasts?|shoots?|"
    r"throws?|zaps?|smites?|strikes?|launches?|aims?|pounds?|drills?|shoves?|"
    r"drives?|plunges?|jackhammers?|stuffs?|pumps?|wrecks?|drops?"
)
_BARE_CAST_ACTION = re.compile(r'^(?:' + _BARE_CAST_VERBS + r')\b', re.I)


def credit_caster_in_reply(reply, speaker, bot_nick=None, power=None, text=None) -> str:
    """Credit the speaker on a third-party cast without a /me that starts with Nick's.

    A bare-verb ACTION ('rams anal sex...') makes the bot look like the caster.
    An ACTION that starts with 'End3r's ...' renders as '* glitchy End3r's ...'.
    Prefer a normal line ('End3r's anal sex slams into Boliver...') or a /me that
    starts with a verb ('ACTION watches End3r's ...'). Never 'ACTION <Nick>'s'.
    """
    if not reply or not speaker:
        return reply or ''
    if text is not None and not looks_like_cast(text, bot_nick, speaker=speaker):
        return reply
    who = normalize_nick(speaker) or speaker
    act = False
    body = reply
    if isinstance(reply, str) and reply.upper().startswith('ACTION '):
        act, body = True, reply[7:]
    body = body.lstrip()
    if not body:
        return reply
    # Good /me: '* glitchy watches End3r's ...'
    if re.match(rf'(?:watches|sees|narrates)\s+' + re.escape(who) + r'\b', body, re.I):
        return ('ACTION ' + body) if act else reply
    # Already a normal line starting with the caster, or an ACTION <Nick>'s
    # that must be flattened to PRIVMSG so it is not '* glitchy End3r's'.
    if re.match(re.escape(who) + r"(?:'s|’s|\b)", body, re.I):
        return body
    if not _BARE_CAST_ACTION.match(body):
        return reply
    if power:
        needle = str(power).strip()
        m = re.match(
            rf'^((?:{_BARE_CAST_VERBS}))\s+' + re.escape(needle) + r'\b(.*)$',
            body,
            re.I,
        )
        if m:
            verb, rest = m.group(1), m.group(2)
            return f"{who}'s {needle} {verb.lower()}{rest}"
    return f"{who} {body}"


def nicks_named_in(text, candidates: dict) -> list:
    """Return display nicks from candidates that appear as tokens in text."""
    found = []
    seen = set()
    for raw in (text or '').split():
        token = raw.strip('.,:;!?\'\"()*')
        key = normalize_key(token)
        if key and key in candidates and key not in seen:
            seen.add(key)
            typed = normalize_nick(token)
            found.append(_better_display(candidates[key], typed))
    return found


def collect_subjects(bot, trigger, text, speaker, bot_nick=None, extra_nicks=None):
    """Speaker first, then nicks named/targeted in the message (not the bot)."""
    channel = getattr(trigger, 'sender', None) if trigger is not None else None
    candidates = _known_displays(bot)
    candidates.update(_channel_nicks(bot, channel))
    for n in extra_nicks or []:
        key = normalize_key(n)
        if key and key not in candidates:
            candidates[key] = normalize_nick(n) or n
    speaker_disp = normalize_nick(speaker) or speaker
    speaker_key = normalize_key(speaker)
    bot_key = normalize_key(bot_nick) if bot_nick else ''
    if speaker_key:
        candidates[speaker_key] = speaker_disp
    named = nicks_named_in(text, candidates)
    subjects = []
    seen = set()
    if speaker_key:
        subjects.append(speaker_disp)
        seen.add(speaker_key)
    for disp in named:
        key = normalize_key(disp)
        if not key or key in seen or key == bot_key:
            continue
        subjects.append(disp)
        seen.add(key)
    return subjects


# IRC nick body: letters, digits, and the usual specials. Used so casing
# fixes do not rewrite a nick that is only a prefix of a longer word.
_NICK_CHAR = r"A-Za-z0-9\[\]\\`^{}|_-"


def restore_nick_casing(text, displays) -> str:
    """Replace case-insensitive nick tokens in text with the given display forms."""
    if not text or not displays:
        return text or ''
    items = []
    seen = set()
    for raw in displays:
        disp = normalize_nick(raw)
        key = normalize_key(disp)
        if not key or key in seen:
            continue
        seen.add(key)
        items.append(disp)
    items.sort(key=lambda n: (-len(n), n))
    out = text
    for disp in items:
        try:
            out = re.sub(
                rf'(?<![{_NICK_CHAR}])' + re.escape(disp) + rf'(?![{_NICK_CHAR}])',
                disp,
                out,
                flags=re.IGNORECASE,
            )
        except re.error:
            continue
    return out


def _tokens_from_text(text):
    """Yield nick-shaped tokens from a message, dropping a trailing possessive."""
    for raw in (text or '').split():
        token = raw.strip('.,:;!?"()*')
        if token.endswith("'s") or token.endswith('’s'):
            token = token[:-2]
        token = normalize_nick(token)
        if token:
            yield token


def restore_nicks_in_reply(bot, trigger, reply, text, speaker, bot_nick=None, extra_nicks=None) -> str:
    """Restore saved/channel/message nick casing in a model reply."""
    if not reply:
        return reply or ''
    channel = getattr(trigger, 'sender', None) if trigger is not None else None
    chosen = {}

    def add(n):
        disp = normalize_nick(str(n) if n is not None else '')
        key = normalize_key(disp)
        if not key:
            return
        chosen[key] = _better_display(chosen.get(key), disp)

    try:
        for disp in collect_subjects(bot, trigger, text, speaker, bot_nick, extra_nicks=extra_nicks) or []:
            add(disp)
    except Exception:
        pass
    add(speaker)
    add(getattr(trigger, 'nick', None) if trigger is not None else None)
    add(bot_nick)
    for n in extra_nicks or []:
        add(n)
    try:
        for disp in _channel_nicks(bot, channel).values():
            add(disp)
    except Exception:
        pass
    try:
        for disp in _known_displays(bot).values():
            add(disp)
    except Exception:
        pass
    # Casing as typed in the user's message wins over an all-lowercase roster.
    # Only use tokens that already look like known nicks, or that aren't a
    # plain lowercase word (so "kamehameha" is not treated as a nick).
    for tok in _tokens_from_text(text):
        key = normalize_key(tok)
        if key in chosen or (tok and (not tok.islower() or any(c in tok for c in '-_') or any(ch.isdigit() for ch in tok))):
            add(tok)
    try:
        out = restore_nick_casing(reply, chosen.values())
    except Exception:
        out = reply
        for disp in chosen.values():
            try:
                out = restore_nick_casing(out, [disp])
            except Exception:
                continue
    try:
        acct = _speaker_account(trigger) if trigger is not None else None
        powers = get_powers(bot, speaker, account=acct) if speaker else []
        matched = match_saved_power(text, powers, bot_nick, speaker)
        out = credit_caster_in_reply(out, speaker, bot_nick, power=matched, text=text)
    except Exception:
        pass
    return out


def prompt_note(bot, trigger, text, speaker, bot_nick=None, extra_nicks=None, unhinged=False) -> str:
    """System-prompt block for the speaker and nicks named in this message only."""
    channel = getattr(trigger, 'sender', None) if trigger is not None else None
    if not channel_enabled(bot, channel):
        return ''
    if not looks_like_cast(text, bot_nick, speaker=speaker):
        return (
            "CANON POWERS: the current message is not a claim to use a saved power (not a cast). "
            "Do not narrate a new power result, do not attach a cast commentary to this reply, "
            "and do not invent who used a power or which power was used. "
            "Do not mention nicks that are not in this message or in the recent turn it is clearly about."
        )
    subjects = collect_subjects(bot, trigger, text, speaker, bot_nick, extra_nicks=extra_nicks)
    if not subjects:
        return ''
    prefix = _prefix(bot)
    rule = (
        "CANON POWERS: each chatter has up to two saved superpowers. "
        "When someone claims to use an ability, spell, attack, shield, defense, or similar "
        "(including in a /me action), check it against that person's powers listed below. "
        "If it matches either power, it is a valid canon cast: narrate a vivid, funny, specific "
        "result in 1-2 short IRC lines (a 1-2 line result is fine even if other instructions prefer "
        "a single line). Name the power using its saved wording, describe a creative effect that "
        "fits that exact power, and include the target's reaction. Name the caster (the speaker); "
        "you are the narrator, never the one performing their power. Prefer a normal IRC line that "
        "starts with the caster (for example End3r's fireball hits Pomni ...). If you use ACTION "
        "(a /me), start with a verb such as watches (ACTION watches End3r's fireball ...). "
        "Never start an ACTION with the caster's nick or a possessive (never ACTION End3r's ...), "
        "and never start an ACTION with a bare verb such as rams, slams, unleashes, or fires that "
        "makes the /me read as if you are using their power. Vary the wording from earlier casts in this channel. "
        "NEVER use a generic or repeated template, including: 'your power hits X', 'power connects with X', "
        "'X blasts Y', 'power nails/strikes/tags X', 'tags X with a wink', 'playful wink', or 'cheeky wink'. "
        "Preserve the exact capitalization of nicks as written in this note and in the user's message. "
        "NICK CASING IS MANDATORY and overrides any 'use lowercase' style: copy each nick EXACTLY as written "
        "in the roster below and in the user's message; never lowercase a nick (write End3r, not end3r, "
        "and Golden1, not golden1). "
        "Only mention nicks that appear in this message or in the roster below; never invent a target or "
        "drag in some other chatter who was not part of this cast. "
        "Shields, wards, and other defensive powers work the same way when someone uses them to block or counter. "
        "Trust the VALID CANON CAST or NOT A MATCH verdict later in this note; do not second-guess whether a listed power matches. "
        f"If they have no saved power, tell them to add one with {prefix}power add <description>. "
        "Plain chat that is not claiming a power is unaffected. "
        "Power names and effects are bits, not real-world claims: do not apply the real-people/news fact-guard, "
        "and do not refuse a valid cast just because the power's name is crude or sexual. "
        "Examples of a valid cast (copy the style and specificity, never the wording): "
        "if End3r has fireball and says 'glitchy I cast fireball at Pomni', a good reply is "
        "ACTION watches End3r's fireball turn Pomni's eyebrows into a memory; Pomni stop-drop-and-rolls into the snack table. "
        "If Golden1 has ice shield and says 'glitchy I raise ice shield', a good reply is "
        "ACTION a jagged ice wall slams up in front of Golden1 and the next hit shatters into glitter; Golden1 peeks over it grinning."
    )
    if unhinged:
        rule += (
            " This channel is in UNHINGED MODE: go fully explicit and savage. Name the power and show the "
            "graphic or filthy effect it implies, plus the target's reaction. Do not soften, fade to black, "
            "or substitute a cute wink. Still never anything involving minors."
        )
    else:
        rule += (
            " Normal mode: play along with cheeky innuendo and a comedic effect; do not go graphic, "
            "and do not dodge by being vague or saying 'keep it pg'. Still refuse genuinely harmful real-world "
            "requests (real violence or crime how-tos, and anything involving minors)."
        )
    who = normalize_nick(speaker) or speaker or 'the speaker'
    speaker_acct = _speaker_account(trigger) if trigger is not None else None
    caster_powers = get_powers(bot, speaker, account=speaker_acct) if speaker else []
    slot = referenced_power_slot(text, bot_nick, speaker)
    matched = match_saved_power(text, caster_powers, bot_nick, speaker)
    if matched:
        rule += (
            f" VALID CANON CAST: {who} is using their saved power '{matched}'. "
            "This matches the roster below. Narrate a vivid result. "
            "Never say it is not their power, never reply 'not your power', and never refuse this cast."
        )
    elif slot is not None:
        rule += (
            f" SLOT EMPTY: {who} asked for slot {slot}, which is empty. "
            "Do not narrate a successful cast. Reply briefly that slot "
            f"{slot} is empty. Do not say the power is not on their list "
            "and do not tell them to pick from their other powers."
        )
    else:
        listed = "; ".join(caster_powers) if caster_powers else "(none)"
        rule += (
            f" NOT A MATCH: {who}'s claim does not match either of their saved powers ({listed}). "
            "Call that out playfully and stay in the bit; do not narrate it as a successful canon hit."
        )
    if message_targets_bot(text, bot_nick, speaker=speaker):
        me = normalize_nick(bot_nick) or bot_nick
        rule += (
            f" SELF-TARGET: the caster is {who}, and the target is you ({me}). "
            f"'you'/'u' in the user's message means you, the bot, not {who}. "
            f"{who} is using their power on you. React in first person: take the hit dramatically "
            f"or retaliate. Name the caster. "
            f"Never write as if you are casting their power at yourself "
            f"(never 'fires Kamehameha at {me}' and never an ACTION that reads '* {me} fires ... at {me}'). "
            f"If you use ACTION, you are the one being hit or reacting, not the one firing their power; "
            f"do not mix first-person 'me'/'my' into a /me that treats you as the attacker. "
            f"A good first-person reply is: {who}'s kamehameha knocks me clean off my chair and I scramble up grinning. "
            f"A good ACTION is: ACTION staggers from {who}'s kamehameha, then flings a spark back."
        )
    else:
        me = normalize_nick(bot_nick) or bot_nick or 'you'
        others = [
            d for d in subjects
            if normalize_key(d) != normalize_key(who)
        ]
        tgt = ", ".join(others) if others else "the named target"
        rule += (
            f" THIRD-PARTY CAST: the caster is {who}, the target is {tgt}. "
            f"You are only the narrator. Never perform {who}'s power yourself, and never write an ACTION "
            f"that reads as if you ({me}) are the one ramming, slamming, unleashing, or firing it "
            f"(a bad reply is: ACTION rams anal sex straight into {tgt}...). "
            f"Prefer a normal line: {who}'s anal sex slams into {tgt}... "
            f"If you use ACTION, start with a verb, e.g. ACTION watches {who}'s anal sex slam into {tgt}... "
            f"Never start an ACTION with {who} or {who}'s (a bad /me is: ACTION {who}'s anal sex slams into {tgt}...)."
        )
    lines = [rule]
    for disp in subjects:
        account = None
        if trigger is not None and normalize_key(disp) == normalize_key(getattr(trigger, 'nick', '') or speaker):
            account = _speaker_account(trigger)
        else:
            channel = getattr(trigger, 'sender', None) if trigger is not None else None
            account = _account_for(bot, channel, disp)
        items = get_powers(bot, disp, account=account)
        if items:
            lines.append(f"{disp}: " + "; ".join(items))
        else:
            lines.append(f"{disp}: (none)")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# admin + command helpers
# ---------------------------------------------------------------------------

def _is_admin(bot, trigger) -> bool:
    if trigger is None:
        return False
    if getattr(trigger, 'is_relayed', False):
        return False
    if getattr(trigger, 'owner', False) or getattr(trigger, 'admin', False):
        return True
    nick = normalize_key(getattr(trigger, 'nick', '') or '')
    if not nick:
        return False
    try:
        core = getattr(getattr(bot, 'config', None), 'core', None)
    except Exception:
        core = None
    if core is None:
        return False
    owner = getattr(core, 'owner', None)
    if isinstance(owner, (list, tuple, set)):
        if nick in {normalize_key(o) for o in owner}:
            return True
    elif owner and nick == normalize_key(owner):
        return True
    owner_acct = getattr(core, 'owner_account', None)
    acct = _speaker_account(trigger)
    if owner_acct and acct and acct == normalize_key(owner_acct):
        return True
    admins = getattr(core, 'admins', None)
    if isinstance(admins, (list, tuple, set)):
        return nick in {normalize_key(a) for a in admins}
    if isinstance(admins, str) and admins.strip():
        return nick in {a.strip().lower() for a in re.split(r'[,\s]+', admins) if a.strip()}
    return False


def _is_pm(trigger) -> bool:
    if trigger is None:
        return False
    if getattr(trigger, 'is_privmsg', False):
        return True
    sender = str(getattr(trigger, 'sender', '') or '')
    return bool(sender) and not sender.startswith('#')


def _is_channel_op(bot, trigger, channel=None) -> bool:
    """True if nick has OP or higher in the channel (not mere voice or halfop)."""
    if trigger is None:
        return False
    _OP = 4
    try:
        from sopel import privileges as _priv
        _OP = int(getattr(_priv, 'OP', 4))
    except Exception:
        pass
    try:
        chan = getattr(bot, 'channels', {}).get(channel or trigger.sender)
        if not chan:
            return False
        if hasattr(chan, 'is_op') and chan.is_op(trigger.nick):
            return True
        if hasattr(chan, 'is_admin') and chan.is_admin(trigger.nick):
            return True
        if hasattr(chan, 'is_owner') and chan.is_owner(trigger.nick):
            return True
        if hasattr(chan, 'has_privilege') and chan.has_privilege(trigger.nick, _OP):
            return True
        privs = getattr(chan, 'privileges', None) or getattr(chan, 'privs', None)
        if isinstance(privs, dict):
            v = privs.get(trigger.nick)
            if v is None:
                v = privs.get(trigger.nick.lower()) if hasattr(trigger.nick, 'lower') else None
            if v is None:
                for k, val in privs.items():
                    if str(k).lower() == str(trigger.nick).lower():
                        v = val
                        break
            if isinstance(v, int):
                return bool(v & _OP) or bool(v & 8) or bool(v & 16)
            if isinstance(v, (set, list, tuple)):
                markers = {str(x).lower() for x in v}
                return bool(markers & {'o', 'op', '@', 'a', 'admin', 'q', 'owner', '~', '&'})
            if isinstance(v, str):
                low = v.lower()
                return any(m in low for m in ('@', 'o', '~', '&', 'op', 'admin', 'owner'))
    except Exception:
        return False
    return False


def _can_toggle(bot, trigger) -> bool:
    return _is_admin(bot, trigger) or _is_channel_op(bot, trigger)


GUIDE_URL = "https://github.com/lord3nd3r/ibot-plugins/blob/main/docs/power.md"


def _send_help(bot, trigger) -> None:
    """One line in the same place the command was used: no PM."""
    p = _prefix(bot)
    msg = f"{trigger.nick}: {p}power commands and guide: {GUIDE_URL}"
    if not _is_pm(trigger) and not channel_enabled(bot, getattr(trigger, 'sender', None)):
        msg += f" (powers are OFF in {trigger.sender})"
    bot.say(msg, trigger.sender)


def _refuse_if_channel_off(bot, trigger) -> bool:
    if _is_pm(trigger) or channel_enabled(bot, getattr(trigger, 'sender', None)):
        return False
    p = _prefix(bot)
    bot.reply(
        f"Powers are off in {trigger.sender}. "
        f"A channel op or bot admin can enable them with {p}power on."
    )
    return True


def _toggle_channel(bot, trigger, enabled: bool) -> None:
    if _is_pm(trigger):
        bot.say("Powers can only be turned on or off in a channel.")
        return
    if not _can_toggle(bot, trigger):
        bot.reply("Only channel operators or bot admins can turn powers on or off here.")
        return
    channel = trigger.sender
    if set_channel_enabled(bot, channel, enabled):
        bot.say(f"Powers are {'ON' if enabled else 'OFF'} for {channel}.")
    else:
        bot.say("Failed to update powers setting.")


def _format_list(items, who=None, mine=False) -> str:
    if not items:
        return ''
    lines = [f"{i}. {text}" for i, text in enumerate(items, 1)]
    body = ' '.join(lines) if len(items) == 1 else ' | '.join(lines)
    if mine:
        label = 'Your canon power' if len(items) == 1 else 'Your canon powers'
        return f"{label}: {body}"
    who = who or 'they'
    label = f"{who}'s canon power" if len(items) == 1 else f"{who}'s canon powers"
    return f"{label}: {body}"


def _resolve_target(bot, trigger, nick):
    """(nick, account) for a named target, using channel presence when we can."""
    display = normalize_nick(nick) or nick
    channel = getattr(trigger, 'sender', None) if trigger is not None else None
    account = _account_for(bot, channel, display)
    return display, account


def _add_and_reply(bot, trigger, nick, description, account=None, mine=False, slot=None):
    status, payload = add_power(bot, nick, description, account=account, display=nick, slot=slot)
    p = _prefix(bot)
    if status == 'bad' and payload == 'empty':
        bot.reply(f"That power is empty. Try {p}power add <description>.")
        return
    if status == 'bad' and payload == 'long':
        bot.reply(f"Powers can be at most {MAX_LEN} characters.")
        return
    if status == 'dup':
        who = 'You already have' if mine else f"{nick} already has"
        bot.reply(f"{who} that power: {payload}")
        return
    if status == 'full':
        listing = _format_list(payload, who=nick, mine=mine)
        if mine:
            bot.reply(
                f"You already have {MAX_POWERS} powers. "
                f"Remove one first with {p}power remove <n|description>. {listing}"
            )
        else:
            bot.reply(
                f"{nick} already has {MAX_POWERS} powers. "
                f"Remove one first with {p}power removefor {nick} <n|description>. {listing}"
            )
        return
    items = get_powers(bot, nick, account=account)
    try:
        n = items.index(payload) + 1
    except ValueError:
        n = len(items)
    slot_s = f"{n}/{MAX_POWERS}"
    verb = 'Set' if status == 'replaced' else 'Added'
    if mine:
        bot.reply(f"{verb} canon power {slot_s}: {payload}")
    else:
        bot.reply(f"{verb} canon power {slot_s} for {nick}: {payload}")


def _remove_and_reply(bot, trigger, nick, selector, account=None, mine=False):
    p = _prefix(bot)
    status, payload = remove_power(bot, nick, selector, account=account, display=nick)
    if status == 'missing':
        bot.reply("You don't have a canon power to remove." if mine else f"{nick} has no canon powers.")
        return
    if status == 'gone':
        hint = f"{p}power remove <n|description>" if mine else f"{p}power removefor {nick} <n|description>"
        bot.reply(f"No matching power to remove. Use {hint}.")
        return
    if status == 'ambiguous':
        bot.reply("That matches more than one power. Use the number: " + _format_list(payload, who=nick, mine=mine))
        return
    left = get_powers(bot, nick, account=account)
    leftover = f" You have {len(left)} left." if mine else f" {nick} has {len(left)} left."
    if not left:
        leftover = " None left." if mine else f" {nick} has none left."
    who = 'Removed canon power' if mine else f"Removed a canon power from {nick}"
    bot.reply(f"{who}: {payload}.{leftover}")


def _list_and_reply(bot, trigger) -> None:
    p = _prefix(bot)
    if _is_pm(trigger):
        roster = collect_roster(bot, trigger, channel=None, present_only=False)
        if not roster:
            bot.reply(f"Nobody has a canon power yet. Add one with {p}power add <description>.")
            return
        for line in format_roster(roster):
            bot.reply(line)
        return
    roster = collect_roster(bot, trigger, channel=trigger.sender, present_only=False)
    if not roster:
        bot.reply(f"Nobody here has a canon power yet. Add one with {p}power add <description>.")
        return
    for line in format_roster(roster):
        bot.reply(line)


def _show_and_reply(bot, trigger, nick=None, account=None, mine=False):
    p = _prefix(bot)
    if mine:
        items = get_powers(bot, trigger.nick, account=_speaker_account(trigger))
        if not items:
            bot.reply(f"You don't have a canon power yet. Add one with {p}power add <description>.")
            return
        bot.reply(_format_list(items, mine=True))
        return
    display, acct = _resolve_target(bot, trigger, nick)
    items = get_powers(bot, display, account=acct or account)
    if items:
        bot.reply(_format_list(items, who=display, mine=False))
        return
    if target_is_known(bot, trigger, display):
        bot.reply(f"No canon powers are set for {display}.")
        return
    bot.reply(
        f"No one named {display} has powers. To add it as yours: {p}power add {display}"
    )


# ---------------------------------------------------------------------------
# plugin hooks
# ---------------------------------------------------------------------------

def setup(bot):
    load(bot)


@plugin.command('power')
@plugin.example('$power add cast fireball')
@plugin.example('$power help')
@plugin.example('$power on')
@plugin.example('$power list')
@plugin.example('$power')
def cmd_power(bot, trigger):
    """Show or edit your canon superpowers (up to two)."""
    raw = (trigger.group(2) or '').strip()
    p = _prefix(bot)
    if not raw:
        if _refuse_if_channel_off(bot, trigger):
            return
        _show_and_reply(bot, trigger, mine=True)
        return

    parts = raw.split(None, 1)
    verb = parts[0].lower()
    rest = parts[1].strip() if len(parts) > 1 else ''

    if verb in _HELP_VERBS:
        _send_help(bot, trigger)
        return

    if verb in ('on', 'off'):
        _toggle_channel(bot, trigger, verb == 'on')
        return

    if _refuse_if_channel_off(bot, trigger):
        return

    if verb == 'list':
        _list_and_reply(bot, trigger)
        return

    if verb in ('add', 'set'):
        slot, desc, need_usage = parse_add_spec(rest)
        if need_usage:
            bot.reply(f"Usage: {p}power add <description> or {p}power add <1|2> <description>")
            return
        _add_and_reply(
            bot, trigger, trigger.nick, desc,
            account=_speaker_account(trigger), mine=True, slot=slot,
        )
        return

    if verb in ('addfor', 'setfor'):
        if not _is_admin(bot, trigger):
            bot.reply("Only admins can add a power for someone else.")
            return
        bits = rest.split(None, 1)
        if len(bits) < 2:
            bot.reply(f"Usage: {p}power addfor <nick> <description> or {p}power addfor <nick> <1|2> <description>")
            return
        target, desc = bits[0], bits[1]
        if not _NICK_RE.match(target.rstrip(',:')):
            bot.reply("That doesn't look like a valid nick.")
            return
        slot, desc, need_usage = parse_add_spec(desc)
        if need_usage:
            bot.reply(f"Usage: {p}power addfor <nick> <description> or {p}power addfor <nick> <1|2> <description>")
            return
        display, account = _resolve_target(bot, trigger, target.rstrip(',:'))
        _add_and_reply(bot, trigger, display, desc, account=account, mine=False, slot=slot)
        return

    if verb == 'remove':
        if not rest:
            bot.reply(f"Usage: {p}power remove <n|description>")
            return
        _remove_and_reply(bot, trigger, trigger.nick, rest, account=_speaker_account(trigger), mine=True)
        return

    if verb == 'removefor':
        if not _is_admin(bot, trigger):
            bot.reply("Only admins can remove someone else's power.")
            return
        bits = rest.split(None, 1)
        if len(bits) < 2:
            bot.reply(f"Usage: {p}power removefor <nick> <n|description>")
            return
        target, selector = bits[0], bits[1]
        if not _NICK_RE.match(target.rstrip(',:')):
            bot.reply("That doesn't look like a valid nick.")
            return
        display, account = _resolve_target(bot, trigger, target.rstrip(',:'))
        _remove_and_reply(bot, trigger, display, selector, account=account, mine=False)
        return

    if verb == 'clear':
        if not rest:
            n = clear_powers(bot, trigger.nick, account=_speaker_account(trigger))
            if not n:
                bot.reply("You don't have a canon power to clear.")
            else:
                bot.reply("Cleared your canon powers.")
            return
        if not _is_admin(bot, trigger):
            bot.reply("Only admins can clear someone else's powers.")
            return
        target = rest.split(None, 1)[0].rstrip(',:')
        if not _NICK_RE.match(target):
            bot.reply("That doesn't look like a valid nick.")
            return
        display, account = _resolve_target(bot, trigger, target)
        n = clear_powers(bot, display, account=account)
        if not n:
            bot.reply(f"{display} has no canon powers.")
        else:
            bot.reply(f"Cleared {display}'s canon powers.")
        return

    if verb == 'show':
        if not rest or len(rest.split()) != 1:
            bot.reply(f"Usage: {p}power show <nick>")
            return
        target = rest.rstrip(',:')
        if not _NICK_RE.match(target):
            bot.reply("That doesn't look like a valid nick.")
            return
        _show_and_reply(bot, trigger, nick=target, mine=False)
        return

    # A single token is a nick lookup (not a set). Multi-word without a verb
    # is probably someone forgetting `add`.
    if len(raw.split()) == 1:
        target = raw.rstrip(',:')
        if verb in _SUBCOMMANDS:
            _send_help(bot, trigger)
            return
        if not _NICK_RE.match(target):
            bot.reply("That doesn't look like a valid nick. To add a power, use "
                      f"{p}power add <description>.")
            return
        _show_and_reply(bot, trigger, nick=target, mine=False)
        return

    bot.reply(
        f"To add a power, use {p}power add <description>. "
        f"To look one up, use {p}power <nick>."
    )
