# -*- coding: utf-8 -*-
"""meme.py — caption memes for ibot / Sopel.

  $meme <template> <top text> | <bottom text>
  $meme <template> <bottom text>            (no "|" -> all text goes on the bottom)
  $meme list                                 one-line list of template shortcuts
  $meme help                                 one-line usage

Renders with memegen.link (free, no key), re-uploads the PNG to sharey.org for a
short link like $img, and falls back to the direct memegen.link URL if the
upload fails.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time

import requests
from sopel import plugin

LOG = logging.getLogger(__name__)

MEMEGEN_BASE = 'https://api.memegen.link'
SHAREY_URL = 'https://sharey.org/api/upload'
SHAREY_EXPIRY = '30d'
HTTP_TIMEOUT = (5, 20)
MAX_IMAGE = 12 * 1024 * 1024
MAX_TEXT = 200
COOLDOWN = 5.0
USER_AGENT = 'glitchy-meme/1.0 (ibot plugin)'
_SHAREY_OK = re.compile(r'https://sharey\.org/(?:files/)?[A-Za-z0-9_-]{3,64}(?:\.[A-Za-z0-9]{2,5})?')
_CTRL = re.compile(r'[\x00-\x1f\x7f]')

# shortcut -> memegen template id
TEMPLATES = {
    'drake': 'drake',
    'distracted': 'db', 'db': 'db', 'boyfriend': 'db',
    'doge': 'doge',
    'fry': 'fry', 'futurama': 'fry',
    'buzz': 'buzz', 'everywhere': 'buzz',
    'success': 'success', 'successkid': 'success',
    'fine': 'fine', 'thisisfine': 'fine',
    'sponge': 'spongebob', 'spongebob': 'spongebob', 'mocking': 'spongebob',
    'change': 'cmm', 'cmm': 'cmm', 'changemymind': 'cmm',
    'two-buttons': 'ds', 'buttons': 'ds', 'ds': 'ds', 'dailystruggle': 'ds',
    'brain': 'gb', 'gb': 'gb', 'galaxybrain': 'gb',
    'stonks': 'stonks',
    'disaster': 'disastergirl', 'disastergirl': 'disastergirl',
    'aliens': 'aag', 'aag': 'aag',
    'one-does-not': 'mordor', 'mordor': 'mordor', 'boromir': 'mordor',
    'gru': 'gru',
    'harold': 'harold',
    'wonka': 'wonka',
    'pigeon': 'pigeon',
    'rollsafe': 'rollsafe',
    'exit': 'exit',
    'balloon': 'balloon',
    'handshake': 'handshake',
    'pooh': 'pooh',
    'spiderman': 'spiderman',
    'woman-cat': 'woman-cat', 'cat': 'woman-cat',
    'blb': 'blb', 'badluck': 'blb',
    'philosoraptor': 'philosoraptor',
    'same': 'same',
    'leo': 'leo',
    'interesting': 'interesting',
    'money': 'money',
    'kermit': 'kermit',
    'panik': 'panik-kalm-panik',
    'astronaut': 'astronaut',
    'facepalm': 'facepalm',
    'biw': 'biw',
    'both': 'both',
    'saltbae': 'saltbae',
    'slap': 'slap',
    'yuno': 'yuno',
    'morpheus': 'morpheus',
    'bad': 'bad',
    'ggg': 'ggg',
    'ackbar': 'ackbar',
    'patrick': 'patrick',
    'crow': 'crow',
    'tried': 'tried',
    'regret': 'regret',
    'firsttry': 'firsttry',
    'gone': 'gone',
    'keanu': 'keanu',
}
# Listed by $meme list (popular shortcuts)
LISTED = ['drake', 'distracted', 'doge', 'fry', 'buzz', 'success', 'fine', 'sponge', 'change',
          'two-buttons', 'brain', 'stonks', 'disaster', 'aliens', 'one-does-not', 'gru', 'harold',
          'wonka', 'pigeon', 'rollsafe', 'exit', 'handshake', 'pooh', 'spiderman', 'woman-cat',
          'astronaut', 'panik', 'facepalm', 'morpheus', 'same']

_lock = threading.Lock()
_cooldowns = {}
_template_cache = {'at': 0.0, 'ids': None}


class MemeError(Exception):
    pass


def _known_templates(session=requests):
    now = time.time()
    with _lock:
        if _template_cache['ids'] is not None and now - _template_cache['at'] < 86400:
            return _template_cache['ids']
    try:
        r = session.get(MEMEGEN_BASE + '/templates/', timeout=HTTP_TIMEOUT,
                        headers={'User-Agent': USER_AGENT})
        if r.status_code == 200:
            data = r.json()
            ids = {str(x.get('id')) for x in data if isinstance(x, dict) and x.get('id')}
            if ids:
                with _lock:
                    _template_cache['ids'] = ids
                    _template_cache['at'] = now
                return ids
    except Exception:
        pass
    return None


def resolve_template(name, session=requests):
    """Return memegen template id for a shortcut or raw id, or None."""
    key = str(name or '').strip().lower().strip(':,')
    if not key or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,40}', key):
        return None
    ids = _known_templates(session)
    cand = TEMPLATES.get(key)
    if cand and (ids is None or cand in ids):
        return cand
    if ids is None:
        # template list unavailable: trust shortcut/raw id if it looks sane
        return cand or key
    if key in ids:
        return key
    return None


def encode_text(text):
    """memegen.link path encoding."""
    t = _CTRL.sub('', str(text or '')).strip()
    if not t:
        return '_'
    t = t.replace('_', '__')
    t = t.replace('-', '--')
    t = t.replace(' ', '_')
    for ch, rep in (('?', '~q'), ('%', '~p'), ('#', '~h'), ('/', '~s'), ('"', "''"),
                    ('\n', '~n'), ('&', '~a'), ('<', '~l'), ('>', '~g')):
        t = t.replace(ch, rep)
    return requests.utils.quote(t, safe="~'_-.!*()")


def build_url(template_id, lines):
    parts = [encode_text(x) for x in lines] or ['_']
    return '%s/images/%s/%s.png' % (MEMEGEN_BASE, template_id, '/'.join(parts))


def parse_args(args):
    """Return (template, [lines]) or (None, usage-error)."""
    args = ' '.join(_CTRL.sub('', str(args or '')).split())
    if not args:
        return None, None
    template, _, rest = args.partition(' ')
    rest = rest.strip()
    if not rest:
        return template, []
    if '|' in rest:
        lines = [p.strip() for p in rest.split('|')]
        lines = [l for l in lines if l != ''] or ['']
    else:
        lines = ['', rest]
    return template, lines[:4]


def fetch_image(url, session=requests):
    with session.get(url, timeout=HTTP_TIMEOUT, stream=True,
                     headers={'User-Agent': USER_AGENT}) as r:
        if r.status_code != 200:
            raise MemeError('memegen status %s' % r.status_code)
        ctype = (r.headers.get('Content-Type') or '').lower()
        buf = bytearray()
        for chunk in r.iter_content(65536):
            buf.extend(chunk)
            if len(buf) > MAX_IMAGE:
                raise MemeError('image too big')
    img = bytes(buf)
    if not img.startswith(b'\x89PNG') and 'image' not in ctype:
        raise MemeError('not an image')
    return img


def upload_sharey(img, session=requests):
    try:
        r = session.post(SHAREY_URL, files={'file': ('meme.png', img, 'image/png')},
                         data={'expiry': SHAREY_EXPIRY}, timeout=(10, 60))
        if r.status_code in (200, 201):
            j = r.json()
            urls = j.get('urls') if isinstance(j, dict) else None
            if isinstance(urls, list) and urls and isinstance(urls[0], str) and _SHAREY_OK.fullmatch(urls[0]):
                return urls[0]
    except Exception:
        pass
    LOG.warning('meme: sharey upload failed; using direct memegen link')
    return None


def _cooldown_ok(nick):
    now = time.monotonic()
    key = str(nick).lower()
    with _lock:
        last = _cooldowns.get(key, 0)
        if now - last < COOLDOWN:
            return False, COOLDOWN - (now - last)
        _cooldowns[key] = now
    return True, 0


HELP_LINE = 'Usage: $meme <template> <top text> | <bottom text>  —  e.g. $meme drake bad memes | glitchy memes  —  $meme list'


def make_meme(bot, nick, args, session=requests):
    """Shared entry (also used by ai-multi plain-English routing)."""
    template, lines = parse_args(args)
    if not template or not lines:
        bot.say(HELP_LINE)
        return False
    if sum(len(l) for l in lines) > MAX_TEXT:
        bot.say('Meme text too long (max %d characters).' % MAX_TEXT)
        return False
    tid = resolve_template(template, session)
    if not tid:
        bot.say('Unknown meme template "%s". Try $meme list.' % template[:30])
        return False
    ok, wait = _cooldown_ok(nick)
    if not ok:
        bot.notice('Easy there — wait %ds before another meme.' % int(wait + 1), destination=str(nick))
        return False
    url = build_url(tid, lines)
    try:
        img = fetch_image(url, session)
    except Exception as e:
        LOG.warning('meme: render failed: %s', e)
        bot.say('Meme generator unavailable, try again in a bit.')
        return False
    bot.say(upload_sharey(img, session) or url)
    return True


@plugin.command('meme')
@plugin.example('$meme drake bad memes | good memes')
def meme_command(bot, trigger):
    """Make a caption meme: $meme <template> <top> | <bottom>. $meme list / $meme help."""
    args = (trigger.group(2) or '').strip()
    low = args.lower()
    if not args or low in ('help', '?'):
        bot.say(HELP_LINE)
        return
    if low in ('list', 'templates', 'ls'):
        bot.say('Meme templates: ' + ', '.join(LISTED) + ' (or any memegen.link id) — $meme <template> top | bottom')
        return
    make_meme(bot, trigger.nick, args)
