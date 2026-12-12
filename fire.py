"""
fire.py - bMotion-style weapons: $fire <target>, $fire <weapon> at <target>,
$fire everything at <target>.

Inspired by bMotion's "fire everything at <target>" bit. Pick a weapon (or the
whole arsenal), aim at a nick, and watch them take damage, get critted, get
obliterated, dodge it, or watch it blow up in your own face.

Commands:
    $fire <target>                     random weapon at <target>
    $fire <weapon> [at|on] <target>    a chosen weapon
    $fire everything [at] <target>     the whole arsenal ($fire all ...)
    $fire list | $fire help | $arsenal the weapon list
    $fireeverything <target>           same as everything ($everything)
    $nuke, $laser(s), $torpedo(es), $phaser(s), $railgun, $missile(s),
    $rocket(s), $orbital, $blast       shortcuts: $nuke <target>

$shoot belongs to the hunting game (hunt.py), so this plugin never registers it.
Plain-English requests addressed to the bot ("glitchy fire everything at Bob",
"glitchy shoot Bob", "glitchy nuke Bob") are routed here by ai-multi.py.
"""

import random
import re
import threading
import time

from sopel import plugin

COOLDOWN_SECONDS = 8  # per user, per channel

_last_used = {}
_lock = threading.Lock()

OUTCOME_WEIGHTS = (('hit', 50), ('crit', 18), ('fatal', 12), ('miss', 13), ('backfire', 7))
EVERYTHING_WEIGHTS = (('fatal', 55), ('crit', 35), ('hit', 5), ('miss', 3), ('backfire', 2))

FUNNY_DMG = [69, 420, 666, 1337, 9001, 42, 80085, 404, 187, 777, 360]


def _dmg(lo, hi):
    if random.random() < 0.3:
        return random.choice(FUNNY_DMG)
    return random.randint(lo, hi)


def _fmt(n):
    return f"{n:,}"


def _W(label, hit, crit, fatal, miss, backfire):
    return {'label': label, 'hit': hit, 'crit': crit, 'fatal': fatal, 'miss': miss, 'backfire': backfire}


# Placeholders: {t} target, {s} shooter, {d} damage, {b} bot nick.
# Entry: (kind, template); kind 'me' -> /me action, 'say' -> normal line.
WEAPONS = {
    'lasers': _W('lasers',
        [('me', "locks the laser array onto {t} and carves a smoking line across their ass. {d} dmg 🔴"),
         ('say', "🔴 Pew pew! {s} lights {t} up with lasers. {d} dmg, and their eyebrows are gone.")],
        [('say', "💥 CRITICAL! {s}'s lasers hit {t} right in the taint. {d} dmg. They'll be walking funny for a week."),
         ('me', "fires lasers straight through {t}'s sunglasses and into their soul. CRITICAL HIT! {d} dmg 😎🔥")],
        [('say', "☠️ {s}'s lasers slice {t} into neat little cubes. FATAL! {d} dmg. Respawning in 3... 2... 1..."),
         ('say', "🔴💀 Laser grid activated. {t} tried to dance through it like in a movie. {t} did not make it. FATAL! {d} dmg.")],
        [('say', "🔴 {s} fires lasers at {t}, but {t} ducks and the beam melts the channel topic instead. MISS!"),
         ('say', "Lasers? {t} holds up a disco ball and {s}'s laser show turns into a rave. MISS! 🪩")],
        [('say', "🔧 {s}'s laser overheats and burns a hole straight through {s}'s own pants. {d} self-dmg. Nice shot, dumbass."),
         ('say', "😬 {s} forgot the laser safety goggles. Flashbang to the retinas, {d} self-dmg.")]),
    'torpedoes': _W('photon torpedoes',
        [('say', "🚀 {s} launches photon torpedoes at {t}! Direct hit amidships. {d} dmg. Shields at 12%.")],
        [('say', "💥 CRITICAL! A photon torpedo flies right up {t}'s tailpipe. {d} dmg. Warp core breach in {t}'s pants.")],
        [('say', "🚀☠️ Full spread of photon torpedoes! {t}'s ship, body, and dating profile are vaporized. FATAL! {d} dmg.")],
        [('say', "🚀 Torpedoes away! {t} drops chaff and they lock onto a passing pizza delivery drone instead. MISS!")],
        [('say', "🚀💥 Torpedo tube misfire! It loops around and nails {s} in the back. {d} self-dmg. Smooth.")]),
    'phasers': _W('phasers',
        [('say', "🖖 Phasers on stun! {s} zaps {t}. {d} dmg. {t} twitches on the floor drooling.")],
        [('say', "🖖💥 {s} sets phasers to KILL. CRITICAL HIT on {t}. {d} dmg. Bones is yelling 'He's dead, Jim!'")],
        [('say', "🖖☠️ Phasers on maximum. {t} is disintegrated molecule by molecule. FATAL! {d} dmg. Nothing left but a smell.")],
        [('say', "🖖 {s} fires phasers, but {t} is hiding behind a redshirt. The redshirt dies. {t} is fine. MISS!")],
        [('say', "🖖🔧 {s} sets phasers to 'self-destruct' by accident. {d} self-dmg. The bridge crew is laughing.")]),
    'nuke': _W('a tactical nuke',
        [('say', "☢️ {s} drops a tactical nuke near {t}. The shockwave sends {t} flying into next week. {d} dmg.")],
        [('say', "☢️💥 CRITICAL NUKE! {t} is at ground zero, glowing, and growing a third nipple. {d} dmg.")],
        [('say', "☢️☠️🍄 {s} nukes {t} off the face of the earth. FATAL! {d} dmg. {t}'s shadow is now burned into the wall."),
         ('say', "☢️💀 Tactical nuke delivered. {t} is now a fine radioactive mist. FATAL! {d} dmg. Respawning in 3... 2... 1...")],
        [('say', "☢️ {s} launches a nuke at {t}, but it lands on an uninhabited island full of very confused seagulls. MISS!")],
        [('say', "☢️🤦 {s} drops the nuke on their own foot while loading it. {d} self-dmg. Fallout spreads across the channel.")]),
    'missiles': _W('missiles',
        [('say', "🎯 {s} fires a salvo of missiles at {t}. Boom, boom, boom! {d} dmg. {t} is picking shrapnel out of their butt.")],
        [('say', "💥 CRITICAL! A missile goes right down {t}'s throat mid-sentence. {d} dmg. That's one way to shut them up.")],
        [('say', "🚀☠️ Missile strike confirmed. {t} has been reduced to a smoking crater and a single shoe. FATAL! {d} dmg.")],
        [('say', "🎯 Missiles incoming! {t} holds up a decoy and they swerve into a flock of geese. MISS! 🪿")],
        [('say', "🚀😅 {s}'s missile does a U-turn and lands in {s}'s lap. {d} self-dmg. The guidance system says hi.")]),
    'railgun': _W('the railgun',
        [('me', "charges the railgun and puts a hypersonic slug through {t}'s shoulder. {d} dmg ⚡"),
         ('say', "⚡ {s} fires the railgun at {t}! The slug passes through {t} and three walls behind them. {d} dmg.")],
        [('say', "⚡💥 CRITICAL RAILGUN! It punches clean through {t}'s ego, which was the toughest armor in the channel. {d} dmg.")],
        [('say', "⚡☠️ Railgun at full charge. {t} is now two separate people, neither of them alive. FATAL! {d} dmg.")],
        [('say', "⚡ {s} fires the railgun, but the slug misses {t} and hits the moon. NASA is filing a complaint. MISS! 🌕")],
        [('say', "⚡🔌 {s}'s railgun shorts out and electrocutes {s}. Hair standing straight up. {d} self-dmg.")]),
    'orbital': _W('the orbital ion cannon',
        [('say', "🛰️ {s} calls in the orbital ion cannon on {t}. The beam from space fries {t}'s Wi-Fi and eyebrows. {d} dmg.")],
        [('say', "🛰️💥 CRITICAL ORBITAL STRIKE! {t} is lit up like a bug zapper. {d} dmg. You can see the glow from orbit.")],
        [('say', "🛰️☠️ Orbital strike authorized. {t} is a glass crater in the shape of their own screaming face. FATAL! {d} dmg."),
         ('say', "🛰️💀 Space laser online. {t} has been deleted from orbit. FATAL! {d} dmg. RIP bozo.")],
        [('say', "🛰️ The orbital cannon fires at {t}, but it's cloudy and the beam hits a weather balloon. MISS! 🎈")],
        [('say', "🛰️🤦 {s} typed in their own coordinates. The orbital strike lands on {s}. {d} self-dmg.")]),
    'cannon': _W('the BFG',
        [('say', "🟢 {s} unloads the BFG at {t}. Big friendly... nah, big fucking gun. {d} dmg.")],
        [('say', "🟢💥 BFG CRITICAL! {t} gets the full green plasma bath. {d} dmg. Glowing, and not in a good way.")],
        [('say', "🟢☠️ The BFG 9000 says hi. {t} explodes into chunky salsa. FATAL! {d} dmg. Groovy.")],
        [('say', "🟢 {s} fires the BFG, but {t} hides behind a barrel. The barrel is now a legend. MISS!")],
        [('say', "🟢🔧 The BFG jams and plasma leaks all over {s}'s shoes. {d} self-dmg. Rip and tear... yourself.")]),
    'bees': _W('the bees',
        [('me', "opens a jar of extremely pissed-off bees and launches them at {t}. {d} dmg 🐝🐝🐝"),
         ('say', "🐝 {s} launches the bees at {t}! {t} is running in circles screaming. {d} dmg.")],
        [('say', "🐝💥 CRITICAL BEE SWARM! The bees found every one of {t}'s holes. {d} dmg. {t} is 40% bee now.")],
        [('say', "🐝☠️ NOT THE BEES! {t} is stung into the Shadow Realm. FATAL! {d} dmg. Nicolas Cage sends condolences.")],
        [('say', "🐝 {s} releases the bees at {t}, but they get distracted by flowers and pollinate {t} politely. MISS! 🌼")],
        [('say', "🐝😱 {s} opens the jar the wrong way and the bees swarm {s} instead. {d} self-dmg. Not the bees!")]),
    'sharks': _W('sharks with laser beams',
        [('say', "🦈🔴 {s} releases sharks with frickin' laser beams on their heads at {t}. {d} dmg. Ill-tempered, too.")],
        [('say', "🦈💥 CRITICAL! A laser shark bites {t}'s leg off and lasers the other one for good measure. {d} dmg.")],
        [('say', "🦈☠️ The laser sharks frenzy-feed on {t}. FATAL! {d} dmg. Only a hat floats to the surface.")],
        [('say', "🦈 {s} launches the laser sharks, but {t} throws a beach ball and they play with it instead. MISS! 🏖️")],
        [('say', "🦈🤦 {s} falls into the shark tank while releasing them. {d} self-dmg. Lasered and bitten.")]),
    'pigeons': _W('tactical pigeons',
        [('say', "🐦 {s} deploys tactical pigeons on {t}. They poop with military precision. {d} dmg to dignity.")],
        [('say', "🐦💥 CRITICAL PIGEON STRIKE! A pigeon flies straight into {t}'s mouth mid-laugh. {d} dmg.")],
        [('say', "🐦☠️ The pigeons swarm {t} like it's a bread festival. FATAL! {d} dmg. Pecked to the bone.")],
        [('say', "🐦 {s} sends the pigeons after {t}, but someone threw fries and they all defect. MISS! 🍟")],
        [('say', "🐦💩 The pigeons turn on {s}, who is now covered head to toe in pigeon shit. {d} self-dmg.")]),
    'trebuchet': _W('the trebuchet',
        [('me', "loads the trebuchet and hurls a 90kg cow at {t}. {d} dmg 🐄"),
         ('say', "🏰 {s} fires the trebuchet at {t}. A flaming piano sails across the channel. {d} dmg 🎹🔥")],
        [('say', "🏰💥 CRITICAL TREBUCHET! A frozen porta-potty lands directly on {t}. {d} dmg. The smell is worse than the hit.")],
        [('say', "🏰☠️ The trebuchet launches a grand piano. {t} is flattened into a cartoon pancake. FATAL! {d} dmg.")],
        [('say', "🏰 The trebuchet fires, but the cow misses {t} and lands in the mods' laps. MISS! The cow is fine. 🐄")],
        [('say', "🏰😬 The trebuchet's counterweight swings back and clocks {s}. {d} self-dmg. Medieval problems.")]),
    'anvil': _W('an anvil',
        [('me', "drops an anvil on {t} from a great height, cartoon style. {d} dmg 🔨")],
        [('say', "🔨💥 CRITICAL ANVIL! It lands on {t}'s head and they accordion down to knee height. {d} dmg.")],
        [('say', "🔨☠️ Anvil drop. {t} is a flat outline on the floor with little stars circling. FATAL! {d} dmg.")],
        [('say', "🔨 {s} drops an anvil at {t}, but {t} steps aside and it squashes a houseplant. MISS! 🪴")],
        [('say', "🔨🤦 {s} drops the anvil on their own toes. {d} self-dmg. @#$%!")]),
    'sink': _W('the kitchen sink',
        [('say', "🚰 {s} throws the kitchen sink at {t}. Everything but the kitchen sink had already been thrown. {d} dmg.")],
        [('say', "🚰💥 CRITICAL! The kitchen sink hits {t}, plus the garbage disposal, which is still running. {d} dmg.")],
        [('say', "🚰☠️ {s} throws the kitchen sink and the whole kitchen after it. {t} is buried under appliances. FATAL! {d} dmg.")],
        [('say', "🚰 The kitchen sink flies at {t}, but {t} catches it and installs it. Nice upgrade. MISS!")],
        [('say', "🚰🤦 {s} throws the sink and pulls the plumbing out with it. Flooded. {d} self-dmg.")]),
    'catapult': _W('the catapult',
        [('say', "🪨 {s} catapults a flaming barrel of fish at {t}. {d} dmg, and it smells terrible.")],
        [('say', "🪨💥 CRITICAL CATAPULT! A sack of angry badgers lands on {t}. {d} dmg. Badgers everywhere.")],
        [('say', "🪨☠️ The catapult launches a boulder the size of {t}'s mom. FATAL! {d} dmg. Pancaked.")],
        [('say', "🪨 The catapult fires, but the rope snaps and the payload just rolls sadly toward {t}. MISS!")],
        [('say', "🪨😬 {s} gets tangled in the catapult and gets launched instead. {d} self-dmg.")]),
    'florida': _W('Florida',
        [('say', "🐊🌴 {s} launches all of Florida at {t}. Gators, bath salts, and one guy named Dale. {d} dmg.")],
        [('say', "🌴💥 CRITICAL FLORIDA! A Florida Man bites {t} and steals their wallet. {d} dmg. Police are baffled.")],
        [('say', "🐊☠️ Florida Man, gators, and a hurricane hit {t} at once. FATAL! {d} dmg. Sent to the Shadow Realm.")],
        [('say', "🌴 Florida flies at {t}, but {t} offers it a lottery ticket and it wanders off. MISS! 🎟️")],
        [('say', "🐊🤦 {s} gets bitten by their own Florida Man. {d} self-dmg. Classic Florida.")]),
    'meme': _W('memes',
        [('say', "🐸 {s} blasts {t} with a barrage of dank memes. {d} psychic dmg. {t} cringes physically.")],
        [('say', "🐸💥 CRITICAL MEME! {s} hits {t} with their own embarrassing middle-school photos. {d} dmg to the soul.")],
        [('say', "🐸☠️ Ratioed to death. {t} got destroyed in the replies and IRL. FATAL! {d} dmg.")],
        [('say', "🐸 {s} fires memes at {t}, but {t} doesn't have internet and doesn't get it. MISS!")],
        [('say', "🐸🤦 {s}'s meme backfires and {s} gets ratioed instead. {d} self-dmg. Account deleted.")]),
    'tactical': _W('a tactical strike',
        [('say', "🎖️ {s} calls in a tactical strike on {t}. Precision, professionalism, {d} dmg.")],
        [('say', "🎖️💥 CRITICAL TACTICAL STRIKE! Right in {t}'s tactical nuts. {d} dmg.")],
        [('say', "🎖️☠️ Tactical strike complete. {t} is neutralized, sanitized, and gone. FATAL! {d} dmg.")],
        [('say', "🎖️ The tactical strike on {t} hits the wrong grid square. Somewhere a goat is furious. MISS! 🐐")],
        [('say', "🎖️🤦 Friendly fire! {s}'s tactical strike hits {s}'s own position. {d} self-dmg.")]),
}

EVERYTHING = _W('EVERYTHING',
    [('say', "🔥💥 {s} FIRES EVERYTHING at {t}! Lasers, torpedoes, nukes, bees, a flying sofa, the kitchen sink... {t} is still somehow standing. {d} dmg. Barely.")],
    [('say', "🔥💥☄️ {s} FIRES EVERYTHING at {t}! Lasers, photon torpedoes, nukes, railgun, orbital cannon, bees, laser sharks, a grand piano and the kitchen sink. CRITICAL OVERKILL! {d} dmg. {t} is a smoking crater with shoes.")],
    [('say', "🔥💥☢️☠️ {s} FIRES EVERYTHING at {t}! Lasers, torpedoes, nukes, missiles, railgun, orbital ion cannon, BFG, bees, laser sharks, tactical pigeons, a trebuchet cow, anvils, Florida and the kitchen sink. {t} is vaporized, atomized and sent to the Shadow Realm. FATAL OVERKILL! {d} dmg. Respawning in 3... 2... 1..."),
     ('say', "🚀🔴☢️🐝🛋️🚰 {s} UNLOADS THE WHOLE ARSENAL on {t}! Every weapon, plus a flying sofa and grandma's urn. Nothing remains of {t} but a scorch mark and a bad smell. FATAL! {d} dmg. GG.")],
    [('say', "🔥 {s} fires EVERYTHING at {t}... and every single shot misses. The channel is destroyed, {t} is untouched. MISS! What are the odds?")],
    [('say', "🔥💥🤦 {s} tries to fire EVERYTHING at {t}, but the whole arsenal explodes in the armory. {s} is toast. {d} self-dmg.")])


ALIASES = {
    'laser': 'lasers', 'lasers': 'lasers', 'laserbeam': 'lasers', 'laserbeams': 'lasers',
    'torpedo': 'torpedoes', 'torpedoes': 'torpedoes', 'photon': 'torpedoes', 'photons': 'torpedoes',
    'photontorpedo': 'torpedoes', 'photontorpedoes': 'torpedoes',
    'phaser': 'phasers', 'phasers': 'phasers',
    'nuke': 'nuke', 'nukes': 'nuke', 'atomic': 'nuke', 'thermonuclear': 'nuke', 'bomb': 'nuke',
    'missile': 'missiles', 'missiles': 'missiles', 'rocket': 'missiles', 'rockets': 'missiles',
    'railgun': 'railgun', 'railguns': 'railgun',
    'orbital': 'orbital', 'ion': 'orbital', 'spacelaser': 'orbital', 'spacelasers': 'orbital',
    'orbitalcannon': 'orbital', 'orbitalioncannon': 'orbital', 'ioncannon': 'orbital',
    'cannon': 'cannon', 'cannons': 'cannon', 'bfg': 'cannon', 'bfg9000': 'cannon',
    'bee': 'bees', 'bees': 'bees', 'shark': 'sharks', 'sharks': 'sharks', 'lasersharks': 'sharks',
    'pigeon': 'pigeons', 'pigeons': 'pigeons',
    'trebuchet': 'trebuchet', 'trebuchets': 'trebuchet', 'anvil': 'anvil', 'anvils': 'anvil',
    'sink': 'sink', 'kitchensink': 'sink',
    'catapult': 'catapult', 'catapults': 'catapult',
    'florida': 'florida', 'floridaman': 'florida',
    'meme': 'meme', 'memes': 'meme',
    'tactical': 'tactical', 'strike': 'tactical', 'airstrike': 'tactical',
    'everything': 'everything', 'all': 'everything', 'arsenal': 'everything',
}

# multi-word weapon phrases -> alias key
PHRASES = {
    'photon torpedoes': 'torpedoes', 'photon torpedo': 'torpedoes',
    'orbital cannon': 'orbital', 'orbital ion cannon': 'orbital', 'ion cannon': 'orbital',
    'space laser': 'orbital', 'space lasers': 'orbital',
    'kitchen sink': 'sink', 'laser sharks': 'sharks', 'sharks with lasers': 'sharks',
    'laser beams': 'lasers', 'laser beam': 'lasers', 'florida man': 'florida',
    'all weapons': 'everything', 'all the weapons': 'everything', 'the whole arsenal': 'everything',
    'whole arsenal': 'everything', 'everything you got': 'everything', "everything you've got": 'everything',
    'everything you have': 'everything', 'the works': 'everything',
    'tactical nuke': 'nuke', 'tactical nukes': 'nuke', 'tactical strike': 'tactical',
    'rail gun': 'railgun', 'tactical pigeons': 'pigeons',
}

# command name -> fixed weapon (None = random)
SHORTCUTS = {
    'nuke': 'nuke', 'laser': 'lasers', 'lasers': 'lasers',
    'torpedo': 'torpedoes', 'torpedoes': 'torpedoes', 'photons': 'torpedoes',
    'phaser': 'phasers', 'phasers': 'phasers', 'railgun': 'railgun',
    'missile': 'missiles', 'missiles': 'missiles', 'rocket': 'missiles', 'rockets': 'missiles',
    'orbital': 'orbital', 'blast': None,
    'fireeverything': 'everything', 'everything': 'everything',
}

LIST_WORDS = ('help', 'list', 'weapons', 'arsenal', 'options')
FILLER = ('the', 'a', 'an', 'some', 'my', 'your', 'our')
PREPS = ('at', 'on', 'toward', 'towards', 'against')


def weapon_list_text():
    names = ['everything', 'lasers', 'torpedoes', 'phasers', 'nuke', 'missiles', 'railgun', 'orbital',
             'cannon/bfg', 'bees', 'sharks', 'pigeons', 'trebuchet', 'anvil', 'sink', 'catapult',
             'florida', 'meme', 'tactical']
    return ("🎯 Arsenal: " + ", ".join(names) +
            " | $fire <target> | $fire <weapon> at <target> | $fire everything at <target>")


def _clean_nick(tok):
    return (tok or '').strip().strip('.,!?;:"\'').lstrip('@').strip()


def _norm(w):
    return w.lower().strip('.,!?;:"\'')


def parse_args(argstr, default_weapon=None):
    """Parse '$fire' arguments. Returns (weapon, target or None, mode).
    weapon is a key, or 'random'. mode is 'attack' or 'list'."""
    words = (argstr or '').split()
    if not words:
        return (default_weapon or 'random'), None, 'attack'
    low = [_norm(w) for w in words]
    if len(words) == 1 and low[0] in LIST_WORDS and default_weapon is None:
        return None, None, 'list'
    # tokens: (normalized, display)
    toks = list(zip(low, words))
    # merge multi-word phrases
    merged = []
    i = 0
    phrases = sorted(PHRASES, key=lambda p: -len(p.split()))
    while i < len(toks):
        hit = None
        for p in phrases:
            n = len(p.split())
            if ' '.join(t[0] for t in toks[i:i + n]) == p and i + n <= len(toks):
                hit = (PHRASES[p], ' '.join(t[1] for t in toks[i:i + n]), n)
                break
        if hit:
            merged.append((hit[0], hit[1]))
            i += hit[2]
        else:
            merged.append(toks[i])
            i += 1

    weapon = default_weapon
    rest = []
    seen_prep = False
    for idx, (w, disp) in enumerate(merged):
        if not rest and w in FILLER and not seen_prep:
            continue
        if not rest and w in PREPS:
            seen_prep = True
            continue
        key = w.replace('-', '')
        if weapon is None and not rest and not seen_prep and key in ALIASES:
            # "$fire all Bob": 'all' is everything only when something follows
            weapon = ALIASES[key]
            continue
        rest.append(disp)
    target = _clean_nick(rest[0]) if rest else None
    return (weapon or 'random'), (target or None), 'attack'


def _weighted(weights):
    total = sum(w for _k, w in weights)
    r = random.uniform(0, total)
    for k, w in weights:
        r -= w
        if r <= 0:
            return k
    return weights[-1][0]


def roll_outcome(weapon, force=None):
    if force:
        return force
    return _weighted(EVERYTHING_WEIGHTS if weapon == 'everything' else OUTCOME_WEIGHTS)


SELF_LINES = [
    ('say', "🤦 {s} aims at themselves and pulls the trigger. {d} self-dmg. Bold strategy."),
    ('say', "🔫 {s} tries to shoot themselves for attention. It works. {d} self-dmg, and everyone saw it."),
    ('me', "watches {s} fire at their own foot and sighs. {d} self-dmg 🦶"),
]

BOT_LINES = [
    ('say', "🛡️ Shields up! {s} fires {w} at {b}, but it bounces right back at {s}. UNO REVERSE! {d} dmg to {s}."),
    ('say', "🤖 Nice try, {s}. {b} catches your {w} mid-air and puts it in the lost and found."),
    ('say', "😎 {b} sidesteps the attack ({w}) from {s}, sips coolant, and says: \"You'll have to do better than that.\""),
    ('me', "deflects the attack ({w}) from {s} with a soup ladle and raises an eyebrow 🥄"),
]

WILD_LINES = [
    ('say', "💥 {s} fires wildly into the ceiling. A light fixture falls on {s}'s head. Pick a target next time: $fire <nick>"),
    ('say', "🔫 {s} pulls the trigger with nobody in the sights and shoots their own foot. $fire <target>, champ."),
]


def build_attack(weapon, target, shooter, bot_nick='glitchy', outcome=None, choice=None):
    """Return (kind, text, outcome) for one attack."""
    shooter = str(shooter)
    bot_nick = str(bot_nick or 'glitchy')
    if weapon not in WEAPONS and weapon != 'everything':
        weapon = random.choice(sorted(WEAPONS))
    spec = EVERYTHING if weapon == 'everything' else WEAPONS[weapon]

    if target is None:
        kind, tpl = choice or random.choice(WILD_LINES)
        return kind, tpl.format(s=shooter, b=bot_nick), 'wild'

    if target.lower() == bot_nick.lower():
        kind, tpl = choice or random.choice(BOT_LINES)
        label = spec['label']
        label = re.sub(r'^(?:a|an|the)\s+', '', label)
        return kind, tpl.format(s=shooter, b=bot_nick, w=label, d=_fmt(_dmg(50, 2000))), 'deflect'

    if target.lower() == shooter.lower():
        kind, tpl = choice or random.choice(SELF_LINES)
        return kind, tpl.format(s=shooter, b=bot_nick, d=_fmt(_dmg(10, 500))), 'self'

    outcome = roll_outcome(weapon, outcome)
    kind, tpl = choice or random.choice(spec[outcome])
    if outcome == 'fatal' or (weapon == 'everything' and outcome in ('crit', 'hit')):
        d = random.choice([9001, 999999, 1000000, 420420, 69420]) if random.random() < 0.5 \
            else random.randint(10000, 999999)
    elif outcome == 'crit':
        d = 9001 if random.random() < 0.35 else _dmg(2000, 9000)
    else:
        d = _dmg(20, 1500)
    text = tpl.format(t=target, s=shooter, d=_fmt(d), b=bot_nick)
    return kind, text, outcome


def _cooldown_ok(channel, nick, now=None):
    now = time.time() if now is None else now
    key = (str(channel).lower(), str(nick).lower())
    with _lock:
        if len(_last_used) > 1000:
            for k in [k for k, t0 in _last_used.items() if now - t0 > COOLDOWN_SECONDS]:
                _last_used.pop(k, None)
        if now - _last_used.get(key, 0) < COOLDOWN_SECONDS:
            return False
        _last_used[key] = now
        return True


def _run(bot, trigger, default_weapon=None):
    try:
        raw = trigger.group(2)
    except (IndexError, AttributeError):
        raw = None
    weapon, target, mode = parse_args(raw, default_weapon)
    if target and target.lower() in ('me', 'myself'):
        target = str(trigger.nick)
    elif target and target.lower() in ('yourself', 'you'):
        target = str(getattr(bot, 'nick', 'glitchy'))
    if mode == 'list':
        bot.say(weapon_list_text(), trigger.sender)
        return
    if not _cooldown_ok(trigger.sender, trigger.nick):
        return
    kind, text, _outcome = build_attack(weapon, target, str(trigger.nick), str(getattr(bot, 'nick', 'glitchy')))
    if kind == 'me':
        bot.action(text, trigger.sender)
    else:
        bot.say(text, trigger.sender)


@plugin.command('fire')
@plugin.example('$fire Bob')
@plugin.example('$fire lasers at Bob')
@plugin.example('$fire everything at Bob')
def fire(bot, trigger):
    """Fire a weapon (or everything) at a target. $fire list shows the arsenal."""
    _run(bot, trigger)


@plugin.command('arsenal')
def arsenal(bot, trigger):
    """Show the $fire weapon list."""
    bot.say(weapon_list_text(), trigger.sender)


def _make_shortcut(weapon):
    def shortcut(bot, trigger):
        _run(bot, trigger, weapon)
    shortcut.__doc__ = f"Fire {weapon or 'a random weapon'} at a target."
    return shortcut


for _name, _weapon in SHORTCUTS.items():
    _fn = _make_shortcut(_weapon)
    _fn.__name__ = 'fire_' + _name
    plugin.command(_name)(_fn)
    globals()['cmd_' + _name] = _fn


# ---------------------------------------------------------------------------
# Plain-English parsing (used by ai-multi.py for lines addressed to the bot)
# ---------------------------------------------------------------------------

_NL_QUESTION_RE = re.compile(
    r"\?|^\s*(?:how|what|whats|what's|why|when|where|who|which|whose|is|are|was|were|do|does|did|"
    r"can\s+(?:i|we|he|she|they|it)|could\s+(?:i|we)|would\s+(?:i|we)|should|if|tell\s+me|explain|define)\b",
    re.IGNORECASE)

# Words that follow "shoot"/"fire" in ordinary chat, never a target nick.
_NL_NOT_TARGETS = frozenset((
    'a', 'an', 'the', 'some', 'link', 'links', 'message', 'messages', 'msg', 'text', 'texts', 'email',
    'pic', 'pics', 'picture', 'pictures', 'photo', 'photos', 'dm', 'pm', 'up', 'off', 'away', 'out',
    'back', 'hoops', 'basketball', 'baskets', 'ball', 'balls', 'pool', 'video', 'videos', 'screenshot',
    'screenshots', 'it', 'that', 'this', 'them', 'him', 'her', 'something', 'anything', 'over',
    'through', 'for', 'into', 'in', 'to', 'from', 'with', 'your', 'my', 'shot', 'shots', 'load',
    'blanks', 'first', 'again', 'once', 'twice', 'and', 'or', 'but', 'then', 'please', 'pls', 'you',
    'u', 'yourself', 'one', 'two', 'at', 'on', 'everything', 'all', 'sale', 'drill', 'hose', 'works',
    'department', 'truck', 'engine', 'place', 'alarm', 'pit', 'starter', 'extinguisher', 'escape',
    'code', 'codes', 'emoji', 'emojis', 'gif', 'gifs', 'dice',
))
_NL_SELF = frozenset(('me', 'myself'))
_NICK_CHARS = "A-Za-z0-9\\[\\]\\\\" + chr(96) + "_^{|}\\-"
_NICK_FIRST = "A-Za-z\\[\\]\\\\" + chr(96) + "_^{|}"

_NL_POLITE_ORDER_RE = re.compile(
    r"^\s*(?:(?:please|pls|plz)\s+)?(?:can|could|would|will)\s+(?:you|u|ya)\b", re.IGNORECASE)

_LEAD = r"(?:(?:please|pls|plz|go|now|just|hey|yo|ok|okay)\s+)*"
_POLITE = r"(?:(?:can|could|would|will)\s+(?:you|u|ya)\s+(?:please\s+)?)?"
_NICK = r"(?P<t>@?[^\s,!?;:]+)"
_TAIL = r"(?:\s+(?:please|pls|plz|now|lol|lmao))?\s*[!.]*\s*$"
_WPN = r"(?P<w>(?:(?:the|a|an|some|your|my)\s+)?[a-z][a-z '\-]*?)"

_NL_EVERYTHING_RE = re.compile(
    r"^" + _LEAD + _POLITE + r"(?:fire|launch|shoot|unload|unleash)\s+(?:with\s+)?"
    r"(?:everything|all(?:\s+weapons|\s+the\s+weapons)?|the\s+whole\s+arsenal|the\s+arsenal|"
    r"everything\s+(?:you\s+got|you've\s+got|you\s+have)|the\s+works)"
    r"(?:\s+(?:at|on|towards?|against))?\s+" + _NICK + _TAIL, re.IGNORECASE)

_NL_FIRE_WEAPON_RE = re.compile(
    r"^" + _LEAD + _POLITE + r"(?:fire|launch|shoot|throw|drop|send|lob|hurl|deploy|release)\s+(?:off\s+)?"
    + _WPN + r"\s+(?:at|on|towards?|against)\s+" + _NICK + _TAIL, re.IGNORECASE)

_NL_SHOOT_WITH_RE = re.compile(
    r"^" + _LEAD + _POLITE + r"(?:shoot|blast|hit|zap)\s+" + _NICK + r"\s+with\s+" + _WPN + _TAIL,
    re.IGNORECASE)

_NL_VERB_TARGET_RE = re.compile(
    r"^" + _LEAD + _POLITE + r"(?P<v>nuke|vaporize|vaporise|obliterate|annihilate)\s+" + _NICK + _TAIL,
    re.IGNORECASE)

_NL_SHOOT_RE = re.compile(
    r"^" + _LEAD + _POLITE + r"(?:shoot|shjoot|shtooot|blast|zap)\s+(?:at\s+)?" + _NICK + _TAIL,
    re.IGNORECASE)

_NL_FIRE_TARGET_RE = re.compile(
    r"^" + _LEAD + _POLITE + r"(?:fire\s+(?:at|on)|open\s+fire\s+(?:on|at)|fire)\s+" + _NICK + _TAIL,
    re.IGNORECASE)

# Verbs that only count when the thing thrown is a known weapon.
_NL_SOFT_VERB_RE = re.compile(
    r"^" + _LEAD + _POLITE + r"(?:throw|send|drop|lob|hurl|deploy|release|launch)\b", re.IGNORECASE)

_IRC_CODES_RE = re.compile(r'[\x02\x03\x0f\x16\x1d\x1e\x1f](?:\d{1,2}(?:,\d{1,2})?)?')


def _weapon_key(phrase):
    p = (phrase or '').lower().strip()
    p = re.sub(r"^(?:the|a|an|some|your|my)\s+", '', p).strip()
    if p in PHRASES:
        return ALIASES.get(PHRASES[p], PHRASES[p])
    return ALIASES.get(p.replace(' ', '').replace('-', ''))


def strip_address(text, bot_nick):
    """Return (body, addressed) with the bot's vocative removed from the start or end."""
    t = _IRC_CODES_RE.sub('', text or '').strip()
    nick = re.escape(str(bot_nick or ''))
    if not nick:
        return t, False
    m = re.match(rf'^\s*(?:(?:hey|hi|yo|hello|ok|okay|oi|ayo|please|pls)[\s,]+)?@?{nick}(?![A-Za-z0-9_])'
                 rf'\s*[:,;>»›!.\-]*\s*', t, flags=re.IGNORECASE)
    if m:
        return t[m.end():].strip(), True
    m = re.search(rf'[\s,]+@?{nick}(?![A-Za-z0-9_])\s*[!?.,]*\s*$', t, flags=re.IGNORECASE)
    if m:
        return t[:m.start()].strip(), True
    return t, False


def _target_ok(tok):
    t = _clean_nick(tok)
    if not t:
        return None
    low = t.lower()
    if low in _NL_SELF:
        return 'me'
    if low in _NL_NOT_TARGETS or low in ALIASES:
        return None
    if not re.fullmatch("[" + _NICK_FIRST + "][" + _NICK_CHARS + "]*", t):
        return None
    return t


def parse_plain_english(line, bot_nick='glitchy', addressed=None):
    """If an addressed line is a weapons request, return the '$fire' arguments to
    run (e.g. 'everything Bob', 'lasers Bob', 'Bob', 'nuke me'); otherwise None.
    When addressed is None, the bot nick must appear as the address."""
    body, found = strip_address(line, bot_nick)
    if addressed is None:
        addressed = found
    elif addressed and not found and bot_nick:
        # Mid-line address the AI handler already accepted ("please glitchy shoot Bob").
        nb = re.sub(rf'(?<![A-Za-z0-9_])@?{re.escape(str(bot_nick))}(?![A-Za-z0-9_])\s*[:,]?\s*',
                    '', body, count=1, flags=re.IGNORECASE).strip()
        if nb != body:
            body = nb
    if not addressed or not body or len(body) > 160:
        return None
    # A trailing "?" on a polite order ("can you shoot Bob?") is still an order.
    body_q = body.rstrip(' ?')
    if _NL_QUESTION_RE.search(body_q + ('?' if body.endswith('?') and not _NL_POLITE_ORDER_RE.match(body_q) else '')):
        return None
    body = body_q if _NL_POLITE_ORDER_RE.match(body_q) else body

    m = _NL_EVERYTHING_RE.match(body)
    if m:
        t = _target_ok(m.group('t'))
        return f"everything {t}" if t else None

    m = _NL_SHOOT_WITH_RE.match(body)
    if m:
        w = _weapon_key(m.group('w'))
        t = _target_ok(m.group('t'))
        if w and t:
            return f"{w} {t}"
        # "shoot Bob with kindness": let the AI answer.
        return None

    m = _NL_FIRE_WEAPON_RE.match(body)
    if m:
        w = _weapon_key(m.group('w'))
        t = _target_ok(m.group('t'))
        if w and t:
            return f"{w} {t}"
        if _NL_SOFT_VERB_RE.match(body):
            return None
        # "fire <unknown thing> at Bob": still an attack, random weapon.
        t = _target_ok(m.group('t'))
        if t and re.match(r"^\s*(?:please\s+)?(?:fire|shoot)\b", body, re.IGNORECASE):
            return t
        return None

    m = _NL_VERB_TARGET_RE.match(body)
    if m:
        t = _target_ok(m.group('t'))
        if not t:
            return None
        return f"nuke {t}" if m.group('v').lower() == 'nuke' else f"orbital {t}"

    m = _NL_SHOOT_RE.match(body)
    if m:
        t = _target_ok(m.group('t'))
        return t if t else None

    m = _NL_FIRE_TARGET_RE.match(body)
    if m:
        t = _target_ok(m.group('t'))
        return t if t else None
    return None
