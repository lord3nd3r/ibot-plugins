"""
cat.py - Print a unicode cat.

Author: Kristopher Craig
Commands:
    $cat - one of the cats below

Also fires when $cat appears mid-sentence (e.g. "need to eat some $cat").
"""

import random

from sopel import plugin

# Same blocky unicode look as ᓚᘏᗢ. No emoji cats.
CATS = [
    "ᓚᘏᗢ",
    "ᘛ⁐̤ᕐᐷ",
    "ᓚ₍ ^.ᗜ.^₎",
    "ᓚ₍ ^. .^₎",
    "/ᐠ｡ꞈ｡ᐟ\\",
    "/ᐠ.ꞈ.ᐟ\\",
    "/ᐠ｡‸｡ᐟ\\",
    "ฅᨓฅ",
    "ฅ^•ﻌ•^ฅ",
    "ᵔᴥᵔ",
    "(ᓀ ᓀ)",
    "ᓄᘏᗢ",
    "(ﾐචᆽචﾐ)",
    "(=චᆽච=)",
    "ᓚᘏᗢᗣ",
]

_last = None


@plugin.command('cat')
@plugin.example('$cat')
def cat(bot, trigger):
    """Print a cat."""
    global _last
    choices = [c for c in CATS if c != _last] or CATS
    picked = random.choice(choices)
    _last = picked
    bot.say(picked)


# Trigger when $cat appears mid-sentence. Same pattern as beer/weed inline
# rules: ^(?!\$) skips lines that START with the command prefix, which are
# left to @plugin.command above (otherwise "$cat" would fire twice). \b keeps
# $caterpillar and friends from matching.
_INLINE_CAT_PATTERN = r'^(?!\$).+\$cat\b'


@plugin.rule(_INLINE_CAT_PATTERN)
def cat_inline(bot, trigger):
    """Print a cat when $cat appears mid-sentence."""
    cat(bot, trigger)
