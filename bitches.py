"""
bitches.py - $bitches: round up some bitches, Gone in 60 Seconds style.

Inspired by Syndus's bit: Great-Great-Grandaddy End3r Bobbert Sr.'s final wish
is for more bitches, and the fortune goes to whoever delivers them in time.

Commands:
    $bitches          - bitches for yourself
    $bitches <nick>   - bitches for someone else
    $bitch            - alias
"""

import random
import threading
import time

from sopel import plugin

COOLDOWN_SECONDS = 10  # per user, per channel

_last_used = {}
_last_reply = {}
_lock = threading.Lock()

# Each entry: (kind, template). kind 'me' -> /me action, 'say' -> normal line.
# Placeholders: {nick} = recipient, {sender} = who asked, {n} = random count.
REPLIES = [
    # Gone in 60 Seconds / heist deliveries
    ('me', "revs up the Mustang, hits the docks at midnight and delivers {n} bitches to {nick}, Gone in 60 Seconds style 🏎️💨"),
    ('me', "hands {nick} the list: 50 cars, one Eleanor, and a whole convoy of bitches. All delivered before the cops show up 🚓"),
    ('say', "⏱️ 60 seconds on the clock! {sender} rounds up {n} bitches for Great-Great-Grandaddy End3r Bobbert Sr. and delivers them to {nick}. The fortune is secure 💰"),
    ('say', "🏁 Gone in 60 Seconds: {nick} gets a flatbed truck loaded with {n} bitches, Eleanor riding shotgun. Grandaddy Bobbert Sr. would be proud."),
    ('me', "kicks down the garage door, hotwires a Shelby GT500 and rolls {n} bitches out to {nick} before the deadline 🔑🚗"),
    ('say', "👴📜 The will has been read: whoever delivers the most bitches inherits Great-Great-Grandaddy End3r Bobbert Sr.'s fortune. {nick} is currently in the lead with {n}."),
    ('say', "🚁 Helicopter getaway! {n} bitches airlifted straight to {nick}'s rooftop, one day before the will expires."),
    # Counts, audits, roasts and flexes
    ('say', "📡 Bitch radar scan for {nick}: {n} bitches detected. {verdict}"),
    ('say', "🧾 Bitch audit complete for {nick}: {n} bitches on the books. {verdict}"),
    ('say', "❓ No bitches? Checking {nick}... result: {n}. {verdict}"),
    ('say', "📊 Official bitch census: {nick} has {n} bitches. {verdict}"),
    ('say', "🧙‍♂️ Maidenless no more! {nick} has been blessed with {n} bitches by the Roundtable."),
    ('say', "💎 VIP drop: {n} bitches just pulled up to {nick}'s place in a stretch limo, red carpet included."),
    ('say', "🎰 {nick} pulled the bitch slot machine and hit {n}! Jackpot... or not. {verdict}"),
    # Deliveries and chaos
    ('me', "opens a portal and {n} bitches pour out, all headed straight for {nick} 🌀"),
    ('me', "airdrops a crate of bitches onto {nick}'s lawn 📦🪂"),
    ('say', "🚌 A party bus full of {n} bitches just screeched to a halt outside {nick}'s house. The driver says \"{sender} sent us.\""),
    ('say', "📞 {nick}, your order of {n} bitches is out for delivery. Tip your driver, {sender}."),
    ('me', "unleashes {n} bitches into the channel and points them all at {nick} 🏃‍♀️🏃‍♀️🏃‍♀️"),
    ('say', "🛻 {n} bitches delivered to {nick} in a monster truck. The neighbors are calling the cops."),
]

VERDICTS_ZERO = [
    "Absolutely maidenless. Thoughts and prayers. 🪦",
    "No bitches?! The fortune is slipping away. 😬",
    "Bitch count: zero. The radar is just sad beeping. 📉",
]
VERDICTS_LOW = [
    "A humble start, but Grandaddy wants MORE. 👴",
    "Not bad, not legendary. Keep rounding them up.",
    "Rookie numbers, but the clock is still ticking. ⏱️",
]
VERDICTS_HIGH = [
    "Certified bitch magnet. 🧲",
    "Grandaddy Bobbert Sr. is smiling down from heaven. 👴✨",
    "The fortune is as good as inherited. 💰",
    "Absolute legend. Somebody call Guinness. 🏆",
]


def _count():
    roll = random.random()
    if roll < 0.12:
        return 0
    if roll < 0.6:
        return random.randint(1, 20)
    if roll < 0.9:
        return random.randint(21, 500)
    return random.randint(501, 1000000)


def _verdict(n):
    if n == 0:
        return random.choice(VERDICTS_ZERO)
    if n <= 20:
        return random.choice(VERDICTS_LOW)
    return random.choice(VERDICTS_HIGH)


def _target(bot, trigger):
    try:
        raw = trigger.group(2)
    except (IndexError, AttributeError):
        raw = None
    if raw and raw.strip():
        return raw.strip().split()[0].lstrip('@')
    return str(trigger.nick)


def build_reply(nick, sender, choice=None):
    """Return (kind, text) for one $bitches reply."""
    kind, template = choice or random.choice(REPLIES)
    n = _count()
    text = template.format(nick=nick, sender=sender, n=f"{n:,}", verdict=_verdict(n))
    return kind, text


def _cooldown_ok(channel, nick, now=None):
    now = time.time() if now is None else now
    key = (str(channel).lower(), str(nick).lower())
    with _lock:
        if len(_last_used) > 1000:
            for k in [k for k, t in _last_used.items() if now - t > COOLDOWN_SECONDS]:
                _last_used.pop(k, None)
        if now - _last_used.get(key, 0) < COOLDOWN_SECONDS:
            return False
        _last_used[key] = now
        return True


@plugin.command('bitches', 'bitch')
@plugin.example('$bitches')
@plugin.example('$bitches Syndus')
def bitches(bot, trigger):
    """Round up some bitches for yourself or another nick."""
    if not _cooldown_ok(trigger.sender, trigger.nick):
        return
    nick = _target(bot, trigger)
    key = str(trigger.sender).lower()
    choices = [r for r in REPLIES if r != _last_reply.get(key)] or REPLIES
    choice = random.choice(choices)
    _last_reply[key] = choice
    kind, text = build_reply(nick, str(trigger.nick), choice)
    if kind == 'me':
        bot.action(text, trigger.sender)
    else:
        bot.say(text, trigger.sender)
