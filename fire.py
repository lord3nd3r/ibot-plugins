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
        [('say', "🚀 {s} launches photon torpedoes at {t}! Direct hit amidships. {d} dmg. Shields at 12%."),
         ('me', 'fires a photon torpedo spread at {t}. One smacks {t} right in the junk. {d} dmg 🚀')],
        [('say', "💥 CRITICAL! A photon torpedo flies right up {t}'s tailpipe. {d} dmg. Warp core breach in {t}'s pants."),
         ('say', "🚀💥 CRITICAL TORPEDO HIT! {t} catches it with their face and gets launched into the bulkhead. {d} dmg. Hull breach in {t}'s dignity.")],
        [('say', "🚀☠️ Full spread of photon torpedoes! {t}'s ship, body, and dating profile are vaporized. FATAL! {d} dmg."),
         ('say', '🚀☠️ {s} fires photon torpedoes at {t}. Direct hit on the warp core, which {t} was holding. FATAL! {d} dmg. Space dust and regret.')],
        [('say', "🚀 Torpedoes away! {t} drops chaff and they lock onto a passing pizza delivery drone instead. MISS!"),
         ('say', "🚀 {s} fires torpedoes at {t}, but {t} yells 'I'm a torpedo too!' and they fly right past in confusion. MISS!")],
        [('say', "🚀💥 Torpedo tube misfire! It loops around and nails {s} in the back. {d} self-dmg. Smooth."),
         ('say', "🚀🤦 {s} loads the torpedo backwards. It launches straight into {s}'s own engine room. {d} self-dmg.")]),
    'phasers': _W('phasers',
        [('say', "🖖 Phasers on stun! {s} zaps {t}. {d} dmg. {t} twitches on the floor drooling."),
         ('me', "sets phasers to 'mildly annoying' and zaps {t} in the butt. {d} dmg 🖖")],
        [('say', "🖖💥 {s} sets phasers to KILL. CRITICAL HIT on {t}. {d} dmg. Bones is yelling 'He's dead, Jim!'"),
         ('say', '🖖💥 CRITICAL PHASER SHOT! {s} hits {t} square in the combadge, which explodes like a tiny firework. {d} dmg.')],
        [('say', "🖖☠️ Phasers on maximum. {t} is disintegrated molecule by molecule. FATAL! {d} dmg. Nothing left but a smell."),
         ('say', "🖖☠️ {s} sets phasers to 'vaporize' and {t} sparkles out of existence. FATAL! {d} dmg. Beam them up? There's nothing left to beam.")],
        [('say', "🖖 {s} fires phasers, but {t} is hiding behind a redshirt. The redshirt dies. {t} is fine. MISS!"),
         ('say', '🖖 {s} fires phasers at {t}, but the shot hits a holodeck character instead. The holodeck files a complaint. MISS!')],
        [('say', "🖖🔧 {s} sets phasers to 'self-destruct' by accident. {d} self-dmg. The bridge crew is laughing."),
         ('say', "🖖😬 {s}'s phaser is set to 'tickle' and pointed the wrong way. {s} giggles uncontrollably. {d} self-dmg.")]),
    'nuke': _W('a tactical nuke',
        [('say', "☢️ {s} drops a tactical nuke near {t}. The shockwave sends {t} flying into next week. {d} dmg."),
         ('me', "lobs a tactical nuke at {t}. The blast wave removes {t}'s hair, eyebrows and most of their clothes. {d} dmg ☢️")],
        [('say', "☢️💥 CRITICAL NUKE! {t} is at ground zero, glowing, and growing a third nipple. {d} dmg."),
         ('say', "☢️💥 CRITICAL! {s}'s nuke lands in {t}'s lap mid-sentence. {t} is now glowing, bald, and furious. {d} dmg.")],
        [('say', "☢️☠️🍄 {s} nukes {t} off the face of the earth. FATAL! {d} dmg. {t}'s shadow is now burned into the wall."),
         ('say', "☢️💀 Tactical nuke delivered. {t} is now a fine radioactive mist. FATAL! {d} dmg. Respawning in 3... 2... 1...")],
        [('say', "☢️ {s} launches a nuke at {t}, but it lands on an uninhabited island full of very confused seagulls. MISS!"),
         ('say', "☢️ {s} launches a nuke at {t}, but it gets stuck in a traffic jam and detonates in a Denny's parking lot. MISS! 🥞")],
        [('say', "☢️🤦 {s} drops the nuke on their own foot while loading it. {d} self-dmg. Fallout spreads across the channel."),
         ('say', '☢️🤦 {s} presses the big red button while sitting on the warhead. {d} self-dmg. Rookie move.')]),
    'missiles': _W('missiles',
        [('say', "🎯 {s} fires a salvo of missiles at {t}. Boom, boom, boom! {d} dmg. {t} is picking shrapnel out of their butt."),
         ('me', 'unleashes a missile barrage on {t}. Three hit, one gets distracted by a shiny object. {d} dmg 🎯')],
        [('say', "💥 CRITICAL! A missile goes right down {t}'s throat mid-sentence. {d} dmg. That's one way to shut them up."),
         ('say', '🎯💥 CRITICAL MISSILE STRIKE! {t} takes a warhead to the kneecaps. {d} dmg. {t} is now fun-sized.')],
        [('say', "🚀☠️ Missile strike confirmed. {t} has been reduced to a smoking crater and a single shoe. FATAL! {d} dmg."),
         ('say', "🚀☠️ {s} calls in a full missile barrage on {t}. When the smoke clears there's just a pair of smoking boots. FATAL! {d} dmg.")],
        [('say', "🎯 Missiles incoming! {t} holds up a decoy and they swerve into a flock of geese. MISS! 🪿"),
         ('say', '🎯 {s} fires missiles at {t}, but {t} holds up a mirror and they admire themselves and fly off. MISS! 🪞')],
        [('say', "🚀😅 {s}'s missile does a U-turn and lands in {s}'s lap. {d} self-dmg. The guidance system says hi."),
         ('say', "🚀🤦 {s} lights the missile fuse while still holding it. {d} self-dmg. {s}'s eyebrows have left the channel.")]),
    'railgun': _W('the railgun',
        [('me', "charges the railgun and puts a hypersonic slug through {t}'s shoulder. {d} dmg ⚡"),
         ('say', "⚡ {s} fires the railgun at {t}! The slug passes through {t} and three walls behind them. {d} dmg.")],
        [('say', "⚡💥 CRITICAL RAILGUN! It punches clean through {t}'s ego, which was the toughest armor in the channel. {d} dmg."),
         ('say', "⚡💥 CRITICAL RAILGUN! The slug goes in {t}'s left ear and out the right, taking their last brain cell with it. {d} dmg.")],
        [('say', "⚡☠️ Railgun at full charge. {t} is now two separate people, neither of them alive. FATAL! {d} dmg."),
         ('say', "⚡☠️ {s} fires the railgun at Mach 'yes'. {t} is now a fine mist spread across three counties. FATAL! {d} dmg.")],
        [('say', "⚡ {s} fires the railgun, but the slug misses {t} and hits the moon. NASA is filing a complaint. MISS! 🌕"),
         ('say', '⚡ {s} fires the railgun at {t}, but {t} trips over a cable and the slug sails over their head into orbit. MISS!')],
        [('say', "⚡🔌 {s}'s railgun shorts out and electrocutes {s}. Hair standing straight up. {d} self-dmg."),
         ('say', "⚡🤦 {s} forgets to brace and the railgun's recoil launches {s} through the back wall. {d} self-dmg.")]),
    'orbital': _W('the orbital ion cannon',
        [('say', "🛰️ {s} calls in the orbital ion cannon on {t}. The beam from space fries {t}'s Wi-Fi and eyebrows. {d} dmg."),
         ('me', 'paints {t} with a targeting laser from orbit. The ion beam toasts {t} like a Pop-Tart. {d} dmg 🛰️')],
        [('say', "🛰️💥 CRITICAL ORBITAL STRIKE! {t} is lit up like a bug zapper. {d} dmg. You can see the glow from orbit."),
         ('say', "🛰️💥 CRITICAL ORBITAL STRIKE! The beam hits {t} and every electronic device within a mile, including {t}'s phone mid-selfie. {d} dmg.")],
        [('say', "🛰️☠️ Orbital strike authorized. {t} is a glass crater in the shape of their own screaming face. FATAL! {d} dmg."),
         ('say', "🛰️💀 Space laser online. {t} has been deleted from orbit. FATAL! {d} dmg. RIP bozo.")],
        [('say', "🛰️ The orbital cannon fires at {t}, but it's cloudy and the beam hits a weather balloon. MISS! 🎈"),
         ('say', '🛰️ The orbital cannon fires at {t}, but the satellite is buffering. By the time it shoots, {t} has gone for lunch. MISS! ⏳')],
        [('say', "🛰️🤦 {s} typed in their own coordinates. The orbital strike lands on {s}. {d} self-dmg."),
         ('say', '🛰️🤦 {s} requests the orbital strike on their own head because autocorrect changed the target. {d} self-dmg.')]),
    'cannon': _W('the BFG',
        [('say', "🟢 {s} unloads the BFG at {t}. Big friendly... nah, big fucking gun. {d} dmg."),
         ('me', "hefts the BFG and blasts {t} with a glowing green ball of plasma. {t}'s hair is now a new element. {d} dmg 🟢")],
        [('say', "🟢💥 BFG CRITICAL! {t} gets the full green plasma bath. {d} dmg. Glowing, and not in a good way."),
         ('say', '🟢💥 BFG CRITICAL! {t} gets blasted into a wall and slides down slowly, leaving a {t}-shaped smear. {d} dmg.')],
        [('say', "🟢☠️ The BFG 9000 says hi. {t} explodes into chunky salsa. FATAL! {d} dmg. Groovy."),
         ('say', '🟢☠️ {s} fires the BFG at {t}. {t} is reduced to chunky green paste and a single screaming echo. FATAL! {d} dmg.')],
        [('say', "🟢 {s} fires the BFG, but {t} hides behind a barrel. The barrel is now a legend. MISS!"),
         ('say', '🟢 {s} fires the BFG at {t}, but {t} ducks behind a health pack and just gets healed instead. MISS! ➕')],
        [('say', "🟢🔧 The BFG jams and plasma leaks all over {s}'s shoes. {d} self-dmg. Rip and tear... yourself."),
         ('say', "🟢🤦 {s} looks down the BFG barrel to see if it's loaded. It was. {d} self-dmg.")]),
    'bees': _W('the bees',
        [('me', "opens a jar of extremely pissed-off bees and launches them at {t}. {d} dmg 🐝🐝🐝"),
         ('say', "🐝 {s} launches the bees at {t}! {t} is running in circles screaming. {d} dmg.")],
        [('say', "🐝💥 CRITICAL BEE SWARM! The bees found every one of {t}'s holes. {d} dmg. {t} is 40% bee now."),
         ('say', "🐝💥 CRITICAL BEE SWARM! The bees go for {t}'s face, then {t}'s butt, then call their cousins. {d} dmg.")],
        [('say', "🐝☠️ NOT THE BEES! {t} is stung into the Shadow Realm. FATAL! {d} dmg. Nicolas Cage sends condolences."),
         ('say', '🐝☠️ {s} unleashes the bees on {t}. {t} swells up to the size of a parade float and pops. FATAL! {d} dmg.')],
        [('say', "🐝 {s} releases the bees at {t}, but they get distracted by flowers and pollinate {t} politely. MISS! 🌼"),
         ('say', '🐝 {s} launches the bees at {t}, but {t} is wearing a beekeeper suit and offers them a tiny cup of honey. MISS! 🍯')],
        [('say', "🐝😱 {s} opens the jar the wrong way and the bees swarm {s} instead. {d} self-dmg. Not the bees!"),
         ('say', "🐝🤦 {s} shakes the bee jar to 'wake them up' and opens it facing inward. {d} self-dmg.")]),
    'sharks': _W('sharks with laser beams',
        [('say', "🦈🔴 {s} releases sharks with frickin' laser beams on their heads at {t}. {d} dmg. Ill-tempered, too."),
         ('me', "releases a laser shark into the channel. It chomps {t}'s leg and lasers their hat off. {d} dmg 🦈")],
        [('say', "🦈💥 CRITICAL! A laser shark bites {t}'s leg off and lasers the other one for good measure. {d} dmg."),
         ('say', '🦈💥 CRITICAL! A laser shark bites {t} in half and the other half gets lasered out of spite. {d} dmg.')],
        [('say', "🦈☠️ The laser sharks frenzy-feed on {t}. FATAL! {d} dmg. Only a hat floats to the surface."),
         ('say', '🦈☠️ {s} releases the laser sharks on {t}. Frenzy. Lasers. Nothing left but a floating shoe. FATAL! {d} dmg.')],
        [('say', "🦈 {s} launches the laser sharks, but {t} throws a beach ball and they play with it instead. MISS! 🏖️"),
         ('say', '🦈 {s} launches the laser sharks at {t}, but {t} throws chum the other way and they chase that instead. MISS!')],
        [('say', "🦈🤦 {s} falls into the shark tank while releasing them. {d} self-dmg. Lasered and bitten."),
         ('say', '🦈🤦 {s} tries to pet the laser sharks before releasing them. Bad idea. {d} self-dmg.')]),
    'pigeons': _W('tactical pigeons',
        [('say', "🐦 {s} deploys tactical pigeons on {t}. They poop with military precision. {d} dmg to dignity."),
         ('me', 'releases tactical pigeons on {t}. They bomb {t} with precision droppings. {d} dmg 🐦💩')],
        [('say', "🐦💥 CRITICAL PIGEON STRIKE! A pigeon flies straight into {t}'s mouth mid-laugh. {d} dmg."),
         ('say', "🐦💥 CRITICAL PIGEON STRIKE! The whole flock dive-bombs {t}'s open mouth and fresh haircut. {d} dmg.")],
        [('say', "🐦☠️ The pigeons swarm {t} like it's a bread festival. FATAL! {d} dmg. Pecked to the bone."),
         ('say', '🐦☠️ {s} deploys the tactical pigeons on {t}. {t} is pecked, pooped, and buried under feathers. FATAL! {d} dmg.')],
        [('say', "🐦 {s} sends the pigeons after {t}, but someone threw fries and they all defect. MISS! 🍟"),
         ('say', '🐦 {s} sends the pigeons at {t}, but {t} starts doing pigeon impressions and they adopt {t} as their leader. MISS!')],
        [('say', "🐦💩 The pigeons turn on {s}, who is now covered head to toe in pigeon shit. {d} self-dmg."),
         ('say', '🐦💩 {s} opens the pigeon crate from the wrong end. Covered in feathers and regret. {d} self-dmg.')]),
    'ducks': _W('angry ducks',
        [('say', "🦆 {s} launches a furious flock of ducks at {t}. Quacking chaos and webbed-foot slaps everywhere. {d} dmg."),
         ('me', 'unleashes a squad of angry ducks on {t}. Feathers fly as they bite {t} on the ankles. {d} dmg 🦆')],
        [('say', "🦆💥 CRITICAL QUACK! A horse-sized duck body-slams {t} straight through the floor. {d} dmg."),
         ('say', "🦆💥 CRITICAL QUACK! The lead mallard dive-bombs {t} at Mach 2 with a stale baguette. {d} dmg.")],
        [('say', "🦆☠️ {s} fires the entire duck pond at {t}. {t} is quacked into oblivion. FATAL! {d} dmg. !bef won't save them now."),
         ('say', "🦆☠️ A hundred angry ducks descend on {t} like feathered piranhas. FATAL! {d} dmg. Not even breadcrumbs left.")],
        [('say', "🦆 {s} fires ducks at {t}, but {t} yells '!bef' and the whole flock becomes their best friends. MISS!"),
         ('say', "🦆 {s} launches ducks at {t}, but they spot a pond and fly away. ·°'`'°-.,¸¸.·°'` MISS!")],
        [('say', "🦆🤦 The ducks turn on {s} and chase them out of the channel, quacking furiously. {d} self-dmg."),
         ('say', "🦆🤦 {s} tries to load a duck into the cannon. The duck bites {s} and steals their wallet. {d} self-dmg.")]),
    'trebuchet': _W('the trebuchet',
        [('me', "loads the trebuchet and hurls a 90kg cow at {t}. {d} dmg 🐄"),
         ('say', "🏰 {s} fires the trebuchet at {t}. A flaming piano sails across the channel. {d} dmg 🎹🔥")],
        [('say', "🏰💥 CRITICAL TREBUCHET! A frozen porta-potty lands directly on {t}. {d} dmg. The smell is worse than the hit."),
         ('say', '🏰💥 CRITICAL TREBUCHET! A 90kg cow lands squarely on {t}, moos once, and walks away unbothered. {d} dmg.')],
        [('say', "🏰☠️ The trebuchet launches a grand piano. {t} is flattened into a cartoon pancake. FATAL! {d} dmg."),
         ('say', '🏰☠️ {s} launches the trebuchet at {t}. A flaming fridge flattens {t} into the floor. FATAL! {d} dmg.')],
        [('say', "🏰 The trebuchet fires, but the cow misses {t} and lands in the mods' laps. MISS! The cow is fine. 🐄"),
         ('say', '🏰 The trebuchet fires at {t}, but the cow gets cold feet mid-flight and lands in a haystack. MISS! 🐄')],
        [('say', "🏰😬 The trebuchet's counterweight swings back and clocks {s}. {d} self-dmg. Medieval problems."),
         ('say', "🏰🤦 {s} stands under the trebuchet to 'check the aim'. The payload drops straight down. {d} self-dmg.")]),
    'anvil': _W('an anvil',
        [('me', "drops an anvil on {t} from a great height, cartoon style. {d} dmg 🔨"),
         ('say', '🔨 {s} drops an anvil on {t}. {t} is now slightly shorter and very annoyed. {d} dmg.')],
        [('say', "🔨💥 CRITICAL ANVIL! It lands on {t}'s head and they accordion down to knee height. {d} dmg."),
         ('say', "🔨💥 CRITICAL ANVIL! It lands on {t}'s head and {t}'s eyes pop out on springs, cartoon style. {d} dmg. AHOOGA!")],
        [('say', "🔨☠️ Anvil drop. {t} is a flat outline on the floor with little stars circling. FATAL! {d} dmg."),
         ('say', "🔨☠️ Anvil incoming. {t} looks up just in time to see 'ACME' on the bottom. FATAL! {d} dmg. Th-th-that's all, folks.")],
        [('say', "🔨 {s} drops an anvil at {t}, but {t} steps aside and it squashes a houseplant. MISS! 🪴"),
         ('say', '🔨 {s} drops an anvil at {t}, but {t} catches it, shrugs, and starts a blacksmith business. MISS!')],
        [('say', "🔨🤦 {s} drops the anvil on their own toes. {d} self-dmg. @#$%!"),
         ('say', '🔨🤦 {s} tries to juggle the anvil to show off. It wins. {d} self-dmg.')]),
    'sink': _W('the kitchen sink',
        [('say', "🚰 {s} throws the kitchen sink at {t}. Everything but the kitchen sink had already been thrown. {d} dmg."),
         ('me', 'rips the kitchen sink out of the wall and hurls it at {t}. Faucet included. {d} dmg 🚰')],
        [('say', "🚰💥 CRITICAL! The kitchen sink hits {t}, plus the garbage disposal, which is still running. {d} dmg."),
         ('say', '🚰💥 CRITICAL! The kitchen sink hits {t}, and the dirty dishes inside finish the job. {d} dmg.')],
        [('say', "🚰☠️ {s} throws the kitchen sink and the whole kitchen after it. {t} is buried under appliances. FATAL! {d} dmg."),
         ('say', "🚰☠️ {s} throws the kitchen sink at {t}. It lands on {t}'s head, and the garbage disposal is still running. FATAL! {d} dmg.")],
        [('say', "🚰 The kitchen sink flies at {t}, but {t} catches it and installs it. Nice upgrade. MISS!"),
         ('say', '🚰 The kitchen sink flies at {t}, but {t} sidesteps and it crashes into the bar. The bartender is not amused. MISS! 🍺')],
        [('say', "🚰🤦 {s} throws the sink and pulls the plumbing out with it. Flooded. {d} self-dmg."),
         ('say', '🚰🤦 {s} throws the sink but forgets to let go of the faucet. {s} goes with it. {d} self-dmg.')]),
    'catapult': _W('the catapult',
        [('say', "🪨 {s} catapults a flaming barrel of fish at {t}. {d} dmg, and it smells terrible."),
         ('me', 'cranks the catapult and lobs a barrel of angry crabs at {t}. {d} dmg 🦀')],
        [('say', "🪨💥 CRITICAL CATAPULT! A sack of angry badgers lands on {t}. {d} dmg. Badgers everywhere."),
         ('say', '🪨💥 CRITICAL CATAPULT! A flaming cow launched by {s} lands on {t} and moos in triumph. {d} dmg.')],
        [('say', "🪨☠️ The catapult launches a boulder the size of {t}'s mom. FATAL! {d} dmg. Pancaked."),
         ('say', '🪨☠️ {s} catapults a boulder at {t}. {t} is now a two-dimensional chalk outline. FATAL! {d} dmg.')],
        [('say', "🪨 The catapult fires, but the rope snaps and the payload just rolls sadly toward {t}. MISS!"),
         ('say', '🪨 The catapult fires at {t}, but the payload is a sack of pillows and {t} takes a nap. MISS! 😴')],
        [('say', "🪨😬 {s} gets tangled in the catapult and gets launched instead. {d} self-dmg."),
         ('say', "🪨🤦 {s} stands in the catapult bucket to 'test it'. Launch successful. {d} self-dmg.")]),
    'florida': _W('Florida',
        [('say', "🐊🌴 {s} launches all of Florida at {t}. Gators, bath salts, and one guy named Dale. {d} dmg."),
         ('me', 'launches Florida at {t}. A gator, two retirees and a meth lab land on {t}. {d} dmg 🐊')],
        [('say', "🌴💥 CRITICAL FLORIDA! A Florida Man bites {t} and steals their wallet. {d} dmg. Police are baffled."),
         ('say', "🌴💥 CRITICAL FLORIDA! A gator bites {t}, a hurricane spins {t}, and Florida Man steals {t}'s shoes. {d} dmg.")],
        [('say', "🐊☠️ Florida Man, gators, and a hurricane hit {t} at once. FATAL! {d} dmg. Sent to the Shadow Realm."),
         ('say', '🐊☠️ {s} launches all of Florida at {t}. Gators, hurricanes, and a guy wrestling both. FATAL! {d} dmg. {t} is gone.')],
        [('say', "🌴 Florida flies at {t}, but {t} offers it a lottery ticket and it wanders off. MISS! 🎟️"),
         ('say', '🌴 Florida flies at {t}, but {t} offers a cold beer and it stops to complain about Yankees. MISS! 🍺')],
        [('say', "🐊🤦 {s} gets bitten by their own Florida Man. {d} self-dmg. Classic Florida."),
         ('say', '🐊🤦 {s} tries to ride Florida into battle and gets bucked off by a gator. {d} self-dmg.')]),
    'meme': _W('memes',
        [('say', "🐸 {s} blasts {t} with a barrage of dank memes. {d} psychic dmg. {t} cringes physically."),
         ('me', "blasts {t} with a nonstop barrage of cursed memes. {t}'s brain files for workers' comp. {d} psychic dmg 🐸")],
        [('say', "🐸💥 CRITICAL MEME! {s} hits {t} with their own embarrassing middle-school photos. {d} dmg to the soul."),
         ('say', "🐸💥 CRITICAL MEME! {s} posts {t}'s browser history as a meme. {d} dmg to the soul. Everyone screenshots it.")],
        [('say', "🐸☠️ Ratioed to death. {t} got destroyed in the replies and IRL. FATAL! {d} dmg."),
         ('say', '🐸☠️ {s} hits {t} with the forbidden meme. {t} cringes so hard they fold into another dimension. FATAL! {d} dmg.')],
        [('say', "🐸 {s} fires memes at {t}, but {t} doesn't have internet and doesn't get it. MISS!"),
         ('say', "🐸 {s} fires memes at {t}, but {t} replies 'lol' without looking and keeps scrolling. MISS!")],
        [('say', "🐸🤦 {s}'s meme backfires and {s} gets ratioed instead. {d} self-dmg. Account deleted."),
         ('say', "🐸🤦 {s}'s meme is from 2009 and everyone laughs at {s} instead. {d} self-dmg.")]),
    'tactical': _W('a tactical strike',
        [('say', "🎖️ {s} calls in a tactical strike on {t}. Precision, professionalism, {d} dmg."),
         ('me', "calls in a tactical strike on {t}. Precision bombing, mostly on {t}'s lunch. {d} dmg 🎖️")],
        [('say', "🎖️💥 CRITICAL TACTICAL STRIKE! Right in {t}'s tactical nuts. {d} dmg."),
         ('say', "🎖️💥 CRITICAL TACTICAL STRIKE! The strike lands on {t}'s exact position, plus {t}'s car, plus {t}'s pride. {d} dmg.")],
        [('say', "🎖️☠️ Tactical strike complete. {t} is neutralized, sanitized, and gone. FATAL! {d} dmg."),
         ('say', '🎖️☠️ Tactical strike confirmed by {s}. {t} is a smoking hole with a name tag. FATAL! {d} dmg.')],
        [('say', "🎖️ The tactical strike on {t} hits the wrong grid square. Somewhere a goat is furious. MISS! 🐐"),
         ('say', '🎖️ The tactical strike on {t} gets delayed by paperwork. {t} wanders off. MISS! 📄')],
        [('say', "🎖️🤦 Friendly fire! {s}'s tactical strike hits {s}'s own position. {d} self-dmg."),
         ('say', "🎖️🤦 {s} calls the tactical strike on the wrong frequency and it lands on {s}'s own squad. {d} self-dmg.")]),
}

EVERYTHING = _W('EVERYTHING',
    [('say', "🔥💥 {s} FIRES EVERYTHING at {t}! Lasers, torpedoes, nukes, bees, a flying sofa, the kitchen sink... {t} is still somehow standing. {d} dmg. Barely."),
     ('say', '🔥💥 {s} FIRES EVERYTHING at {t}! Nukes, lasers, bees, a flying recliner... {t} crawls out of the rubble, hair on fire, flipping {s} off. {d} dmg. Somehow alive.'),
     ('say', '🚀🦈🛋️ {s} unloads the whole arsenal on {t}. The smoke clears and {t} is standing there naked, bald, and holding a single flip-flop. {d} dmg. Still breathing, barely.'),
     ('me', 'fires EVERYTHING at {t}: lasers, missiles, a grand piano, three angry geese. {t} is left smoking and twitching but upright. {d} dmg 🔥'),
     ('say', '🔥 {s} dumps the entire armory on {t}! {t} survives by hiding inside a fridge, which is now modern art. {d} dmg. Indiana Jones would be jealous.')],
    [('say', "🔥💥☄️ {s} FIRES EVERYTHING at {t}! Lasers, photon torpedoes, nukes, railgun, orbital cannon, bees, laser sharks, a grand piano and the kitchen sink. CRITICAL OVERKILL! {d} dmg. {t} is a smoking crater with shoes."),
     ('say', "🔥💥☄️ CRITICAL OVERKILL! {s} FIRES EVERYTHING at {t}: railgun, nukes, laser sharks, a trebuchet'd porta-potty. {t} is embedded in the ceiling, upside down. {d} dmg."),
     ('say', '💥☢️🐝 CRITICAL! {s} unloads everything on {t}. Lasers, torpedoes, bees, Florida. {t} is now a smoking pile of limbs and bad decisions. {d} dmg. Medics refuse to come.'),
     ('say', "🔥💥 CRITICAL OVERKILL! {s} fires the whole arsenal at {t}. {t}'s skeleton jumps out, waves goodbye, and runs off. {d} dmg. 💀"),
     ('me', 'fires EVERYTHING at {t}. Orbital cannon, BFG, anvils, the kitchen sink. CRITICAL OVERKILL! {t} is flattened into a smoking pancake with shoes. {d} dmg 🥞💥'),
     ('say', "🚀🔴☢️ CRITICAL OVERKILL! {s} FIRES EVERYTHING at {t}. {t} is launched through the channel wall, the next channel's wall, and into a Denny's parking lot. {d} dmg."),
     ('say', '🔥💥🦈 CRITICAL! Everything hits {t} at once: missiles, phasers, tactical pigeons, a flying sofa. {t} is coughing up feathers and plasma. {d} dmg.'),
     ('say', '💥☠️🔥 CRITICAL OVERKILL! {s} unloads everything on {t}. {t} is left as a smoking crater shaped like a middle finger aimed at {s}. {d} dmg.')],
    [('say', "🔥💥☢️☠️ {s} FIRES EVERYTHING at {t}! Lasers, torpedoes, nukes, missiles, railgun, orbital ion cannon, BFG, bees, laser sharks, tactical pigeons, a trebuchet cow, anvils, Florida and the kitchen sink. {t} is vaporized, atomized and sent to the Shadow Realm. FATAL OVERKILL! {d} dmg. Respawning in 3... 2... 1..."),
     ('say', "🚀🔴☢️🐝🛋️🚰 {s} UNLOADS THE WHOLE ARSENAL on {t}! Every weapon, plus a flying sofa and grandma's urn. Nothing remains of {t} but a scorch mark and a bad smell. FATAL! {d} dmg. GG."),
     ('say', '🔥💥☢️☠️ {s} FIRES EVERYTHING at {t}! Nukes, railgun, orbital strike, bees, laser sharks. {t} is vaporized so hard the atoms filed for divorce. FATAL OVERKILL! {d} dmg. Respawning in 3... 2... 1...'),
     ('say', '🚀🔴🐝🛋️ {s} UNLOADS THE WHOLE ARSENAL on {t}! {t} is reduced to a fine mist, a bad smell, and one smoking boot. FATAL! {d} dmg. GG ez.'),
     ('say', '💥☠️🔥 FATAL OVERKILL! {s} fires everything at {t}. Lasers, torpedoes, a trebuchet cow, Florida, the kitchen sink. {t} is now part of the floor. {d} dmg. Press F to pay respects.'),
     ('say', '☢️🛰️🦈💀 {s} FIRES EVERYTHING at {t}! Orbital ion cannon, nukes, laser sharks, tactical pigeons. {t} is deleted from existence and from the user list. FATAL! {d} dmg.'),
     ('say', '🔥💥☠️ {s} dumps the entire arsenal on {t}. {t} explodes into confetti, and nobody claps. FATAL OVERKILL! {d} dmg. Sent to the Shadow Realm.'),
     ('me', "fires EVERYTHING at {t}: missiles, phasers, anvils, a flying sofa, grandma's urn. {t} is atomized. FATAL OVERKILL! {d} dmg. Respawning in 3... 2... 1... ☠️"),
     ('say', "🚀☢️🛋️🚰 FATAL! {s} FIRES EVERYTHING at {t}! When the smoke clears, there's a crater, a smoking sofa, and {t}'s ghost flipping everyone off. {d} dmg."),
     ('say', '🔥💥☄️☠️ OVERKILL! {s} unloads everything on {t}. {t} is vaporized, then the vapor is nuked, then the nuke residue is stung by bees. FATAL! {d} dmg. Thorough.'),
     ('say', "💥☢️🦈 {s} FIRES EVERYTHING at {t}! {t} is obliterated so completely that even {t}'s imaginary friends held a funeral. FATAL OVERKILL! {d} dmg. RIP."),
     ('say', '🔥☠️🚀 {s} UNLOADS THE WHOLE ARSENAL on {t}! Lasers, nukes, railgun, bees, Florida Man. {t} is now a scorch mark the mods will never clean. FATAL! {d} dmg. GG.')],
    [('say', "🔥 {s} fires EVERYTHING at {t}... and every single shot misses. The channel is destroyed, {t} is untouched. MISS! What are the odds?"),
     ('say', "🔥 {s} fires EVERYTHING at {t}... and {t} holds up a 'kick me' sign. Every shot hits the sign. MISS! {t} is fine, the sign is legendary."),
     ('say', '🚀💥 {s} unloads the whole arsenal at {t}, but {t} sneezes and ducks at the perfect moment. The channel is rubble. MISS!'),
     ('me', "fires EVERYTHING at {t}, but every shot curves around {t}'s massive ego and hits the ceiling. MISS! 🔥")],
    [('say', "🔥💥🤦 {s} tries to fire EVERYTHING at {t}, but the whole arsenal explodes in the armory. {s} is toast. {d} self-dmg."),
     ('say', "🔥💥🤦 {s} pulls the 'fire everything' lever, but the arsenal was pointed backwards. {s} is a scorch mark. {d} self-dmg."),
     ('say', "🚀☢️😱 The whole arsenal jams at once and detonates in {s}'s face. {t} didn't even look up from their phone. {d} self-dmg."),
     ('me', 'tries to fire EVERYTHING at {t}, trips over the missile rack, and sets off the whole armory on top of themselves. {d} self-dmg 💥🤦')])


ALIASES = {
    'laser': 'lasers', 'lasers': 'lasers', 'laserbeam': 'lasers', 'laserbeams': 'lasers',
    'torpedo': 'torpedoes', 'torpedoes': 'torpedoes', 'photon': 'torpedoes', 'photons': 'torpedoes',
    'photontorpedo': 'torpedoes', 'photontorpedoes': 'torpedoes',
    'phaser': 'phasers', 'phasers': 'phasers',
    'nuke': 'nuke', 'nukes': 'nuke', 'atomic': 'nuke', 'thermonuclear': 'nuke', 'bomb': 'nuke', 'bombs': 'nuke',
    'missile': 'missiles', 'missiles': 'missiles', 'rocket': 'missiles', 'rockets': 'missiles',
    'railgun': 'railgun', 'railguns': 'railgun',
    'orbital': 'orbital', 'ion': 'orbital', 'spacelaser': 'orbital', 'spacelasers': 'orbital',
    'orbitalcannon': 'orbital', 'orbitalioncannon': 'orbital', 'ioncannon': 'orbital',
    'cannon': 'cannon', 'cannons': 'cannon', 'bfg': 'cannon', 'bfg9000': 'cannon',
    'bee': 'bees', 'bees': 'bees', 'shark': 'sharks', 'sharks': 'sharks', 'lasersharks': 'sharks',
    'pigeon': 'pigeons', 'pigeons': 'pigeons',
    'duck': 'ducks', 'ducks': 'ducks', 'mallard': 'ducks', 'mallards': 'ducks',
    'trebuchet': 'trebuchet', 'trebuchets': 'trebuchet', 'anvil': 'anvil', 'anvils': 'anvil',
    'sink': 'sink', 'sinks': 'sink', 'kitchensink': 'sink', 'kitchensinks': 'sink',
    'catapult': 'catapult', 'catapults': 'catapult',
    'florida': 'florida', 'floridaman': 'florida', 'floridamen': 'florida',
    'meme': 'meme', 'memes': 'meme',
    'tactical': 'tactical', 'strike': 'tactical', 'strikes': 'tactical', 'airstrike': 'tactical', 'airstrikes': 'tactical',
    'everything': 'everything', 'all': 'everything', 'arsenal': 'everything',
}

# multi-word weapon phrases -> alias key
PHRASES = {
    'photon torpedoes': 'torpedoes', 'photon torpedo': 'torpedoes',
    'orbital cannon': 'orbital', 'orbital cannons': 'orbital', 'orbital ion cannon': 'orbital', 'orbital ion cannons': 'orbital', 'ion cannon': 'orbital', 'ion cannons': 'orbital',
    'space laser': 'orbital', 'space lasers': 'orbital',
    'kitchen sink': 'sink', 'kitchen sinks': 'sink', 'laser sharks': 'sharks', 'sharks with lasers': 'sharks',
    'laser beams': 'lasers', 'laser beam': 'lasers', 'florida man': 'florida', 'florida men': 'florida',
    'all weapons': 'everything', 'all the weapons': 'everything', 'the whole arsenal': 'everything',
    'whole arsenal': 'everything', 'everything you got': 'everything', "everything you've got": 'everything',
    'everything you have': 'everything', 'the works': 'everything',
    'tactical nuke': 'nuke', 'tactical nukes': 'nuke', 'tactical strike': 'tactical', 'tactical strikes': 'tactical',
    'rail gun': 'railgun', 'rail guns': 'railgun', 'tactical pigeons': 'pigeons',
    'angry ducks': 'ducks', 'attack ducks': 'ducks', 'flock of ducks': 'ducks', 'rubber duck': 'ducks', 'rubber ducks': 'ducks',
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
             'cannon/bfg', 'bees', 'sharks', 'pigeons', 'ducks', 'trebuchet', 'anvil', 'sink', 'catapult',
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


# Last template used per (channel, pool), so the same line is never picked
# twice in a row in a channel when the pool has 2+ templates.
_last_template = {}


def _pick_template(pool, channel, bucket, choice=None):
    if choice is not None:
        return choice
    key = (str(channel).lower() if channel else '*', bucket)
    last = _last_template.get(key)
    choices = [c for c in pool if c != last] if len(pool) > 1 else list(pool)
    picked = random.choice(choices or list(pool))
    if len(_last_template) > 5000:
        _last_template.clear()
    _last_template[key] = picked
    return picked


def build_attack(weapon, target, shooter, bot_nick='glitchy', outcome=None, choice=None,
                 channel=None):
    """Return (kind, text, outcome) for one attack."""
    shooter = str(shooter)
    bot_nick = str(bot_nick or 'glitchy')
    if weapon not in WEAPONS and weapon != 'everything':
        weapon = random.choice(sorted(WEAPONS))
    spec = EVERYTHING if weapon == 'everything' else WEAPONS[weapon]

    if target is None:
        kind, tpl = _pick_template(WILD_LINES, channel, 'wild', choice)
        return kind, tpl.format(s=shooter, b=bot_nick), 'wild'

    if target.lower() == bot_nick.lower():
        kind, tpl = _pick_template(BOT_LINES, channel, 'bot', choice)
        label = spec['label']
        label = re.sub(r'^(?:a|an|the)\s+', '', label)
        return kind, tpl.format(s=shooter, b=bot_nick, w=label, d=_fmt(_dmg(50, 2000))), 'deflect'

    if target.lower() == shooter.lower():
        kind, tpl = _pick_template(SELF_LINES, channel, 'self', choice)
        return kind, tpl.format(s=shooter, b=bot_nick, d=_fmt(_dmg(10, 500))), 'self'

    outcome = roll_outcome(weapon, outcome)
    kind, tpl = _pick_template(spec[outcome], channel, (weapon, outcome), choice)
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
    kind, text, _outcome = build_attack(weapon, target, str(trigger.nick), str(getattr(bot, 'nick', 'glitchy')),
                       channel=trigger.sender)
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
_TAIL = r"(?:\s+(?:for\s+(?:that|this|me)|right\s+now|please|pls|plz|now|already|again|lol|lmao|rofl|haha))*\s*[!.]*\s*$"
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
