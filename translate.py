# -*- coding: utf-8 -*-
"""translate.py — quick single-line translation for ibot / Sopel.

  $tr <lang> <text>          translate <text> into <lang> (source auto-detected)
  $translate <lang> <text>   same
  $<src>-<dst> <text>        e.g. $de-en, $en-es, $ja-en, $zh-cn-en
  $tr langs | $tr help       one-line usage / language list

Backends: Google Translate (unofficial gtx endpoint, no key), falling back to
MyMemory (no key). Output is always one IRC line:  ↳ [de→en]: ...
"""
from __future__ import annotations

import logging
import re
import threading
import time
import urllib.parse

import requests
from sopel import plugin

LOG = logging.getLogger(__name__)

# mIRC colors (dark-theme friendly)
_C = '\x03'
_R = '\x0f'
_B = '\x02'
_TAG_COLOR = '11'    # cyan
_ARROW_COLOR = '14'  # dark grey
_ERR_COLOR = '04'

GTX_URL = 'https://translate.googleapis.com/translate_a/single'
MYMEMORY_URL = 'https://api.mymemory.translated.net/get'
HTTP_TIMEOUT = (5, 10)
USER_AGENT = 'glitchy-translate/1.0 (ibot plugin)'
MAX_INPUT_CHARS = 1000
MAX_OUTPUT_BYTES = 380
COOLDOWN = 2.0

# ISO 639-1 codes
ISO639_1 = frozenset("""
aa ab ae af ak am an ar as av ay az ba be bg bh bi bm bn bo br bs ca ce ch co cr cs cu cv cy da de dv dz
ee el en eo es et eu fa ff fi fj fo fr fy ga gd gl gn gu gv ha he hi ho hr ht hu hy hz ia id ie ig ii ik
io is it iu ja jv ka kg ki kj kk kl km kn ko kr ks ku kv kw ky la lb lg li ln lo lt lu lv mg mh mi mk ml
mn mr ms mt my na nb nd ne ng nl nn no nr nv ny oc oj om or os pa pi pl ps pt qu rm rn ro ru rw sa sc sd
se sg si sk sl sm sn so sq sr ss st su sv sw ta te tg th ti tk tl tn to tr ts tt tw ty ug uk ur uz ve vi
vo wa wo xh yi yo za zh zu
""".split())
# Extra targets accepted by Google Translate (and common aliases)
EXTRA_LANGS = {
    'zh-cn': 'zh-CN', 'zh-tw': 'zh-TW', 'zh-hk': 'zh-TW',
    'pt-br': 'pt', 'pt-pt': 'pt-PT', 'iw': 'he', 'jw': 'jv', 'fil': 'tl',
    'mni-mtei': None,
}
LANG_NAMES = {
    'english': 'en', 'german': 'de', 'deutsch': 'de', 'spanish': 'es', 'espanol': 'es', 'español': 'es',
    'french': 'fr', 'italian': 'it', 'portuguese': 'pt', 'dutch': 'nl', 'russian': 'ru', 'japanese': 'ja',
    'chinese': 'zh-CN', 'mandarin': 'zh-CN', 'korean': 'ko', 'arabic': 'ar', 'hindi': 'hi', 'turkish': 'tr',
    'polish': 'pl', 'swedish': 'sv', 'norwegian': 'no', 'danish': 'da', 'finnish': 'fi', 'greek': 'el',
    'hebrew': 'he', 'czech': 'cs', 'hungarian': 'hu', 'romanian': 'ro', 'ukrainian': 'uk', 'thai': 'th',
    'vietnamese': 'vi', 'indonesian': 'id', 'latin': 'la', 'irish': 'ga', 'welsh': 'cy', 'persian': 'fa',
    'farsi': 'fa', 'bengali': 'bn', 'urdu': 'ur', 'tagalog': 'tl', 'filipino': 'tl', 'swahili': 'sw',
    'esperanto': 'eo', 'catalan': 'ca', 'bulgarian': 'bg', 'croatian': 'hr', 'serbian': 'sr', 'slovak': 'sk',
    'slovenian': 'sl', 'estonian': 'et', 'latvian': 'lv', 'lithuanian': 'lt', 'icelandic': 'is',
    'malay': 'ms', 'tamil': 'ta', 'telugu': 'te', 'afrikaans': 'af', 'albanian': 'sq', 'yiddish': 'yi',
}

_PAIR_RE = re.compile(
    r'^\$([a-z]{2}(?:-[a-z]{2})?)-([a-z]{2}(?:-[a-z]{2})?)\s+(.+)$',
    re.IGNORECASE | re.DOTALL,
)
_CTRL_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')

_cooldown_lock = threading.Lock()
_last_use = {}


def normalize_lang(code):
    """Return the canonical language code, or None if it isn't a real language."""
    if not code:
        return None
    c = str(code).strip().lower().strip('.,:;!?')
    if c in LANG_NAMES:
        return LANG_NAMES[c]
    if c in EXTRA_LANGS:
        return EXTRA_LANGS[c]
    if c in ISO639_1:
        return c
    return None


def display_lang(code):
    return str(code or '?').lower()


class TranslateError(Exception):
    pass


def _clean_text(text):
    text = _CTRL_RE.sub('', str(text or ''))
    return ' '.join(text.split())


def _one_line(text):
    return ' '.join(str(text or '').replace('\u200b', '').split())


def _truncate_bytes(text, limit):
    raw = text.encode('utf-8')
    if len(raw) <= limit:
        return text
    cut = raw[:max(0, limit - 3)]
    # don't split a UTF-8 sequence
    while cut and (cut[-1] & 0xC0) == 0x80:
        cut = cut[:-1]
    if cut and cut[-1] >= 0xC0:
        cut = cut[:-1]
    out = cut.decode('utf-8', 'ignore').rstrip()
    sp = out.rfind(' ')
    if sp > len(out) * 0.6:
        out = out[:sp]
    return out + '…'


def _gtx(text, src, dst, session=requests):
    params = {'client': 'gtx', 'sl': src or 'auto', 'tl': dst, 'dt': 't', 'q': text}
    r = session.get(GTX_URL, params=params, timeout=HTTP_TIMEOUT,
                    headers={'User-Agent': USER_AGENT})
    if r.status_code != 200:
        raise TranslateError('gtx status %s' % r.status_code)
    data = r.json()
    if not isinstance(data, list) or not data or not isinstance(data[0], list):
        raise TranslateError('gtx bad payload')
    parts = [seg[0] for seg in data[0] if isinstance(seg, list) and seg and isinstance(seg[0], str)]
    out = ''.join(parts)
    detected = data[2] if len(data) > 2 and isinstance(data[2], str) else (src or '?')
    if not out.strip():
        raise TranslateError('gtx empty')
    return out, detected


def _mymemory(text, src, dst, session=requests):
    pair = '%s|%s' % (src or 'Autodetect', dst)
    r = session.get(MYMEMORY_URL, params={'q': text, 'langpair': pair}, timeout=HTTP_TIMEOUT,
                    headers={'User-Agent': USER_AGENT})
    if r.status_code != 200:
        raise TranslateError('mymemory status %s' % r.status_code)
    data = r.json()
    rd = data.get('responseData') if isinstance(data, dict) else None
    out = rd.get('translatedText') if isinstance(rd, dict) else None
    status = data.get('responseStatus') if isinstance(data, dict) else None
    if not isinstance(out, str) or not out.strip() or str(status) not in ('200',):
        raise TranslateError('mymemory bad payload')
    if re.match(r"^(?:'|\")?(?:AUTO)?DETECT", out.strip(), re.I) or 'INVALID' in out.upper()[:40]:
        raise TranslateError('mymemory error text')
    detected = src
    if not detected and isinstance(rd, dict):
        dl = rd.get('detectedLanguage')
        if isinstance(dl, str) and dl:
            detected = dl
    if not detected:
        for m in data.get('matches') or []:
            if isinstance(m, dict) and isinstance(m.get('source'), str) and '-' not in m['source'][:3]:
                detected = m['source']
                break
    return out, (detected or '?')


def translate(text, dst, src=None, session=requests):
    """Translate text. Returns (translated, detected_source). Raises TranslateError."""
    text = _clean_text(text)
    if not text:
        raise TranslateError('empty')
    errors = []
    for fn in (_gtx, _mymemory):
        try:
            out, detected = fn(text, src, dst, session=session)
            return _one_line(out), (detected or src or '?')
        except Exception as e:  # network, json, payload
            errors.append('%s: %s' % (fn.__name__, e))
    LOG.warning('translate failed: %s', '; '.join(errors))
    raise TranslateError('all backends failed')


def format_result(src, dst, translated, prefix_bytes=0):
    tag = '%s[%s→%s]%s' % (_C + _TAG_COLOR, display_lang(src), display_lang(dst), _R)
    head = '↳ %s: ' % tag
    budget = MAX_OUTPUT_BYTES - len(('↳ [%s→%s]: ' % (display_lang(src), display_lang(dst))).encode('utf-8')) - prefix_bytes
    return head + _truncate_bytes(_one_line(translated), max(40, budget))


def _check_cooldown(nick):
    now = time.monotonic()
    key = str(nick).lower()
    with _cooldown_lock:
        last = _last_use.get(key, 0)
        if now - last < COOLDOWN:
            return False
        _last_use[key] = now
        if len(_last_use) > 500:
            for k in [k for k, v in _last_use.items() if now - v > 60]:
                _last_use.pop(k, None)
    return True


LANGS_LINE = ('↳ Languages: en de es fr it pt nl ru ja zh-CN zh-TW ko ar hi tr pl sv no da fi el he cs '
              'uk th vi id … (any ISO 639-1 code, or a name like "german")')
HELP_LINE = ('↳ Usage: $tr <lang> <text>  |  $<src>-<dst> <text> (e.g. $de-en Guten Tag)  |  '
             '$translate es hello friend  |  $tr langs')


def do_translate(bot, nick, text, dst, src=None, session=requests):
    """Shared entry point (also used by ai-multi plain-English routing)."""
    dst_n = normalize_lang(dst)
    if not dst_n:
        bot.say('↳ Unknown language "%s". Try $tr langs.' % _truncate_bytes(_one_line(dst), 30))
        return False
    src_n = None
    if src and str(src).lower() != 'auto':
        src_n = normalize_lang(src)
        if not src_n:
            bot.say('↳ Unknown language "%s". Try $tr langs.' % _truncate_bytes(_one_line(src), 30))
            return False
    text = _clean_text(text)
    if not text:
        bot.say(HELP_LINE)
        return False
    if len(text) > MAX_INPUT_CHARS:
        bot.say('↳ Too long to translate (max %d characters).' % MAX_INPUT_CHARS)
        return False
    if src_n and src_n.split('-')[0] == dst_n.split('-')[0] and src_n == dst_n:
        bot.say(format_result(src_n, dst_n, text))
        return True
    if not _check_cooldown(nick):
        return False
    try:
        out, detected = translate(text, dst_n, src_n, session=session)
    except TranslateError:
        bot.say('%s↳ Translation service unavailable, try again in a bit.%s' % (_C + _ERR_COLOR, _R))
        return False
    bot.say(format_result(src_n or detected, dst_n, out))
    return True


@plugin.command('tr', 'translate')
@plugin.example('$tr en Guten Tag')
@plugin.example('$tr de hello friend')
def tr_command(bot, trigger):
    """Translate: $tr <lang> <text> (source auto-detected). $tr langs / $tr help."""
    args = (trigger.group(2) or '').strip()
    if not args or args.lower() in ('help', '?', 'usage'):
        bot.say(HELP_LINE)
        return
    if args.lower() in ('langs', 'lang', 'languages'):
        bot.say(LANGS_LINE)
        return
    parts = args.split(None, 1)
    dst = parts[0]
    text = parts[1] if len(parts) > 1 else ''
    # "$tr to german hello" / "$tr german: hello"
    if dst.lower() in ('to', 'into') and text:
        p2 = text.split(None, 1)
        dst = p2[0]
        text = p2[1] if len(p2) > 1 else ''
    src = None
    if '-' in dst and normalize_lang(dst) is None:
        a, _, b = dst.partition('-')
        if normalize_lang(a) and normalize_lang(b):
            src, dst = a, b
    dst = dst.rstrip(':,')
    do_translate(bot, trigger.nick, text, dst, src)


@plugin.rule(_PAIR_RE.pattern)
def pair_rule(bot, trigger):
    """Shorthand: $de-en <text>, $en-es <text>, $zh-cn-en <text>."""
    m = _PAIR_RE.match(str(trigger))
    if not m:
        return
    src, dst, text = m.group(1), m.group(2), m.group(3)
    if not normalize_lang(src) or not normalize_lang(dst):
        return  # not real language codes: stay silent
    do_translate(bot, trigger.nick, text, dst, src)
