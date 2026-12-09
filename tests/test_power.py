"""Tests for canon superpowers in power.py (no Sopel required)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import power as pw  # noqa: E402


class FakeUser:
    def __init__(self, nick, account=None):
        self.nick = nick
        self.account = account


class FakeChannel:
    def __init__(self, users):
        self.users = users


class FakeBot:
    def __init__(self, homedir, owner='End3r', admins=None):
        self.nick = 'glitchy'
        self.memory = {}
        self.users = {}
        self.channels = {}
        self.config = SimpleNamespace(
            core=SimpleNamespace(
                homedir=homedir,
                prefix=r'\$',
                owner=owner,
                admins=list(admins or []),
            )
        )
        self.replies = []
        self.said = []  # (text, dest) — dest is None for channel, nick for PM

    def reply(self, text):
        self.replies.append(text)

    def say(self, text, dest=None):
        self.said.append((text, dest))


def trig(nick, arg='', account=None, admin=False, owner=False, sender='#cy', is_privmsg=None):
    def group(n=0):
        if n == 2:
            return arg or None
        return arg
    if is_privmsg is None:
        is_privmsg = not str(sender).startswith('#')
    return SimpleNamespace(
        nick=nick, account=account, admin=admin, owner=owner,
        sender=sender, group=group, is_relayed=False, is_privmsg=is_privmsg,
    )


class PowerLibTests(unittest.TestCase):
    def setUp(self):
        pw.reset_for_tests()
        self.td = tempfile.TemporaryDirectory()
        self.homedir = self.td.name
        self.bot = FakeBot(self.homedir)

    def tearDown(self):
        pw.reset_for_tests()
        self.td.cleanup()

    def test_sanitize_strips_codes_and_collapses_space(self):
        self.assertEqual(pw.sanitize_power('  \x02cast\x0f   fireball  '), 'cast fireball')
        self.assertEqual(pw.normalize_key('\x03End3r'), 'end3r')

    def test_add_up_to_two_and_reject_third(self):
        st, text = pw.add_power(self.bot, 'End3r', 'cast fireball')
        self.assertEqual((st, text), ('ok', 'cast fireball'))
        st, text = pw.add_power(self.bot, 'End3r', 'laser eyes')
        self.assertEqual((st, text), ('ok', 'laser eyes'))
        st, cur = pw.add_power(self.bot, 'End3r', 'invisibility')
        self.assertEqual(st, 'full')
        self.assertEqual(cur, ['cast fireball', 'laser eyes'])
        self.assertEqual(pw.get_powers(self.bot, 'end3r'), ['cast fireball', 'laser eyes'])

    def test_parse_add_spec_and_slot_replace_when_full(self):
        self.assertEqual(pw.parse_add_spec('2'), (2, '', True))
        self.assertEqual(pw.parse_add_spec('1'), (1, '', True))
        self.assertEqual(pw.parse_add_spec(''), (None, '', True))
        self.assertEqual(pw.parse_add_spec('1 Kamehameha'), (1, 'Kamehameha', False))
        self.assertEqual(pw.parse_add_spec('Kamehameha'), (None, 'Kamehameha', False))
        pw.add_power(self.bot, 'Neo_Nemesis', '2')
        pw.add_power(self.bot, 'Neo_Nemesis', '1')
        st, text = pw.add_power(self.bot, 'Neo_Nemesis', 'Kamehameha', slot=1)
        self.assertEqual((st, text), ('replaced', 'Kamehameha'))
        self.assertEqual(pw.get_powers(self.bot, 'Neo_Nemesis'), ['Kamehameha', '1'])
        st, text = pw.add_power(self.bot, 'Neo_Nemesis', 'Kikoho', slot=2)
        self.assertEqual((st, text), ('replaced', 'Kikoho'))
        self.assertEqual(pw.get_powers(self.bot, 'Neo_Nemesis'), ['Kamehameha', 'Kikoho'])
        # append still refused when full and no slot
        st, cur = pw.add_power(self.bot, 'Neo_Nemesis', 'instant transmission')
        self.assertEqual(st, 'full')
        self.assertEqual(cur, ['Kamehameha', 'Kikoho'])

    def test_rejects_empty_too_long_and_duplicate(self):
        self.assertEqual(pw.add_power(self.bot, 'End3r', '   \x02  ')[0], 'bad')
        self.assertEqual(pw.add_power(self.bot, 'End3r', 'x' * 61)[0], 'bad')
        pw.add_power(self.bot, 'End3r', 'cast fireball')
        st, text = pw.add_power(self.bot, 'End3r', '  CAST FIREBALL  ')
        self.assertEqual((st, text), ('dup', 'CAST FIREBALL'))

    def test_persists_list_to_json_and_survives_reload(self):
        pw.add_power(self.bot, 'SoulCareer', 'cast fireball', account='soulcareer')
        pw.add_power(self.bot, 'SoulCareer', 'invisibility', account='soulcareer')
        path = os.path.join(self.homedir, pw.JSON_NAME)
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        entry = data['powers']['account:soulcareer']
        self.assertEqual(entry['powers'], ['cast fireball', 'invisibility'])
        pw.reset_for_tests()
        fresh = FakeBot(self.homedir)
        pw.load(fresh)
        self.assertEqual(pw.get_powers(fresh, 'SoulCareer', account='soulcareer'),
                         ['cast fireball', 'invisibility'])
        # lookup by stored display/nick without passing account
        self.assertEqual(pw.get_powers(fresh, 'SoulCareer'),
                         ['cast fireball', 'invisibility'])

    def test_account_key_preferred_and_migrates_nick_key(self):
        pw.add_power(self.bot, 'Jay', 'super punch')
        self.assertIn('nick:jay', pw._ensure(self.bot)['powers'])
        pw.add_power(self.bot, 'Jay', 'laser eyes', account='jayacct')
        keys = list(pw._ensure(self.bot)['powers'])
        self.assertIn('account:jayacct', keys)
        self.assertNotIn('nick:jay', keys)
        self.assertEqual(pw.get_powers(self.bot, 'Jay', account='jayacct'),
                         ['super punch', 'laser eyes'])

    def test_remove_by_number_desc_and_ambiguous(self):
        pw.add_power(self.bot, 'End3r', 'cast fireball')
        pw.add_power(self.bot, 'End3r', 'cast lightning')
        st, text = pw.remove_power(self.bot, 'End3r', '1')
        self.assertEqual((st, text), ('ok', 'cast fireball'))
        self.assertEqual(pw.get_powers(self.bot, 'End3r'), ['cast lightning'])
        pw.add_power(self.bot, 'End3r', 'cast fireball')
        st, text = pw.remove_power(self.bot, 'End3r', 'FIREBALL')
        self.assertEqual(st, 'ok')
        self.assertEqual(text.casefold(), 'cast fireball')
        pw.add_power(self.bot, 'End3r', 'cast fireball')
        st, matches = pw.remove_power(self.bot, 'End3r', 'cast')
        self.assertEqual(st, 'ambiguous')
        self.assertEqual(len(matches), 2)
        self.assertEqual(pw.remove_power(self.bot, 'End3r', 'nope')[0], 'gone')
        self.assertEqual(pw.remove_power(self.bot, 'Nobody', '1')[0], 'missing')

    def test_clear_powers(self):
        pw.add_power(self.bot, 'End3r', 'a')
        pw.add_power(self.bot, 'End3r', 'b')
        self.assertEqual(pw.clear_powers(self.bot, 'End3r'), 2)
        self.assertEqual(pw.get_powers(self.bot, 'End3r'), [])
        self.assertEqual(pw.clear_powers(self.bot, 'End3r'), 0)

    def test_collect_subjects_only_speaker_and_named(self):
        pw.add_power(self.bot, 'Weasel', 'time stop')
        pw.add_power(self.bot, 'Golden1', 'laser eyes')
        self.bot.users = {
            'End3r': FakeUser('End3r'),
            'Golden1': FakeUser('Golden1'),
            'Weasel': FakeUser('Weasel'),
            'glitchy': FakeUser('glitchy'),
        }
        tr = trig('End3r')
        subjects = pw.collect_subjects(
            self.bot, tr, 'i cast fireball at Golden1', 'End3r', 'glitchy',
        )
        self.assertEqual(subjects[0], 'End3r')
        self.assertIn('Golden1', subjects)
        self.assertNotIn('Weasel', subjects)
        self.assertNotIn('glitchy', subjects)
        # /me form with the actor in the text too
        subjects = pw.collect_subjects(
            self.bot, trig('SoulCareer'),
            '* SoulCareer casts fireball at Golden1',
            'SoulCareer', 'glitchy',
        )
        self.assertEqual(subjects[0], 'SoulCareer')
        self.assertIn('Golden1', subjects)

    def test_looks_like_cast_and_message_targets_bot(self):
        self.assertTrue(pw.looks_like_cast('glitchy I hit you with a kamehameha', 'glitchy'))
        self.assertTrue(pw.looks_like_cast('glitchy I cast fireball at Pomni', 'glitchy'))
        self.assertTrue(pw.looks_like_cast('glitchy I attack Golden1 with anal sex.', 'glitchy'))
        self.assertTrue(pw.looks_like_cast('casts fireball at Golden1 and glitchy', 'glitchy'))
        self.assertTrue(pw.looks_like_cast('ACTION hits End3r with Kikoho', 'glitchy'))
        self.assertTrue(pw.looks_like_cast('* SoulCareer casts fireball at Golden1 and glitchy', 'glitchy', speaker='SoulCareer'))
        self.assertTrue(pw.looks_like_cast('I hit you with a kamehameha', 'glitchy'))
        self.assertFalse(pw.looks_like_cast('i typod on glitchy', 'glitchy'))
        self.assertFalse(pw.looks_like_cast('forgot the c', 'glitchy'))
        self.assertFalse(pw.looks_like_cast('glitchy friendly fire?', 'glitchy'))
        self.assertFalse(pw.looks_like_cast('glitchy noob u attacked urself', 'glitchy'))
        self.assertFalse(pw.looks_like_cast('$shot', 'glitchy'))
        self.assertFalse(pw.looks_like_cast('glitchy: define pixelated ass-drool', 'glitchy'))
        self.assertTrue(pw.message_targets_bot('glitchy I hit you with a kamehameha', 'glitchy'))
        self.assertTrue(pw.message_targets_bot('I attack you with Kikoho', 'glitchy'))
        self.assertTrue(pw.message_targets_bot('casts fireball at glitchy', 'glitchy'))
        self.assertTrue(pw.message_targets_bot('casts fireball at Golden1 and glitchy', 'glitchy'))
        self.assertFalse(pw.message_targets_bot('i typod on glitchy', 'glitchy'))
        self.assertFalse(pw.message_targets_bot('glitchy I attack Golden1 with anal sex.', 'glitchy'))
        self.assertFalse(pw.message_targets_bot('glitchy friendly fire?', 'glitchy'))

    def test_match_saved_power_phrase_and_valid_cast_note(self):
        """2026-12-03 20:20 Central: 'I attack you with anal sex' was refused though it was saved."""
        powers = ['fire', 'anal sex']
        self.assertEqual(
            pw.match_saved_power('glitchy I attack you with anal sex', powers, 'glitchy', 'End3r'),
            'anal sex',
        )
        self.assertEqual(
            pw.match_saved_power('I attack you with anal sex', powers, 'glitchy', 'End3r'),
            'anal sex',
        )
        self.assertEqual(
            pw.match_saved_power('glitchy I cast fire at Golden1', powers, 'glitchy', 'End3r'),
            'fire',
        )
        # word boundaries: 'fire' is not a hit inside 'fireball'
        self.assertIsNone(pw.match_saved_power('I cast fireball at Pomni', ['fire'], 'glitchy', 'End3r'))
        self.assertIsNone(pw.match_saved_power('i typod on glitchy', powers, 'glitchy', 'End3r'))
        # longer phrase wins
        self.assertEqual(
            pw.match_saved_power('I hit you with anal sex', ['sex', 'anal sex'], 'glitchy', 'End3r'),
            'anal sex',
        )
        pw.set_channel_enabled(self.bot, '#cy', True)
        pw.add_power(self.bot, 'End3r', 'fire', account='end3r')
        pw.add_power(self.bot, 'End3r', 'anal sex', account='end3r')
        self.bot.users = {
            'End3r': FakeUser('End3r', account='end3r'),
            'glitchy': FakeUser('glitchy'),
        }
        note = pw.prompt_note(
            self.bot, trig('End3r', account='end3r'),
            'glitchy I attack you with anal sex', 'End3r', 'glitchy',
        )
        self.assertIn("VALID CANON CAST: End3r is using their saved power 'anal sex'", note)
        self.assertIn("never reply 'not your power'", note)
        self.assertIn('End3r: fire; anal sex', note)
        self.assertIn('SELF-TARGET: the caster is End3r', note)
        self.assertNotIn('NOT A MATCH:', note)
        # nick-only storage (live End3r entry has account: null) still matches
        pw.reset_for_tests()
        pw.load(self.bot)
        pw.set_channel_enabled(self.bot, '#cy', True)
        pw.add_power(self.bot, 'End3r', 'fire')
        pw.add_power(self.bot, 'End3r', 'anal sex')
        note = pw.prompt_note(
            self.bot, trig('End3r'),  # no account on the trigger
            'glitchy I attack you with anal sex', 'End3r', 'glitchy',
        )
        self.assertIn("VALID CANON CAST: End3r is using their saved power 'anal sex'", note)
        miss = pw.prompt_note(
            self.bot, trig('End3r'),
            'glitchy I attack you with kamehameha', 'End3r', 'glitchy',
        )
        self.assertIn('NOT A MATCH', miss)
        self.assertIn('does not match either of their saved powers (fire; anal sex)', miss)
        self.assertNotIn('VALID CANON CAST:', miss)


    def test_match_saved_power_resolves_slot_ordinals(self):
        """2026-12-06 17:51 Central #Cyberspace: 'use my first ability' was refused
        even though slot 1 was filled; 'use my 2nd ability' happened to work."""
        end3r = ['anal sex', 'A Sheep']
        golden = ['Anal sex', 'dirty rats fart']
        self.assertEqual(
            pw.match_saved_power(
                'glitchy use my first ability on Pomni', end3r, 'glitchy', 'End3r',
            ),
            'anal sex',
        )
        self.assertEqual(
            pw.match_saved_power(
                'glitchy use my 2nd ability on Pomni', golden, 'glitchy', 'Golden1',
            ),
            'dirty rats fart',
        )
        for text in (
            'glitchy use my 1st ability on Pomni',
            'glitchy use my 1st on Pomni',
            'glitchy use my first on Pomni',
            'glitchy use slot 1 on Pomni',
            'glitchy use power 1 on Pomni',
            'glitchy use ability 1 on Pomni',
            'glitchy use my #1 on Pomni',
            'glitchy use #1 on Pomni',
            'glitchy use number one on Pomni',
            'glitchy use number 1 on Pomni',
            'glitchy use my one ability on Pomni',
            'glitchy use 1st skill on Pomni',
            'glitchy use the first move on Pomni',
            'glitchy use attack 1 on Pomni',
        ):
            self.assertEqual(
                pw.match_saved_power(text, end3r, 'glitchy', 'End3r'),
                'anal sex',
                text,
            )
        for text in (
            'glitchy use my second ability on Pomni',
            'glitchy use my 2nd on Pomni',
            'glitchy use slot 2 on Pomni',
            'glitchy use power 2 on Pomni',
            'glitchy use my #2 on Pomni',
            'glitchy use #2 on Pomni',
            'glitchy use number two on Pomni',
            'glitchy use number 2 on Pomni',
            'glitchy use my two skill on Pomni',
            'glitchy use 2nd move on Pomni',
            'glitchy use the second attack on Pomni',
            'glitchy use ability two on Pomni',
        ):
            self.assertEqual(
                pw.match_saved_power(text, end3r, 'glitchy', 'End3r'),
                'A Sheep',
                text,
            )
        self.assertEqual(
            pw.match_saved_power(
                'glitchy I attack Pomni with anal sex', end3r, 'glitchy', 'End3r',
            ),
            'anal sex',
        )
        # "my second wind" is a name, not a slot-2 reference.
        self.assertIsNone(
            pw.match_saved_power(
                'glitchy use my second wind on Pomni', end3r, 'glitchy', 'End3r',
            ),
        )
        self.assertEqual(
            pw.match_saved_power(
                'glitchy use my second wind on Pomni',
                ['second wind', 'A Sheep'],
                'glitchy',
                'End3r',
            ),
            'second wind',
        )
        self.assertIsNone(
            pw.match_saved_power('glitchy I have 2 powers', end3r, 'glitchy', 'End3r'),
        )
        self.assertEqual(
            pw.referenced_power_slot(
                'glitchy use my 2nd ability on Pomni', 'glitchy', 'End3r',
            ),
            2,
        )
        self.assertIsNone(
            pw.match_saved_power(
                'glitchy use my 2nd ability on Pomni', ['anal sex'], 'glitchy', 'End3r',
            ),
        )

        pw.set_channel_enabled(self.bot, '#cy', True)
        pw.add_power(self.bot, 'End3r', 'anal sex')
        pw.add_power(self.bot, 'End3r', 'A Sheep')
        note = pw.prompt_note(
            self.bot, trig('End3r'),
            'glitchy use my first ability on Pomni', 'End3r', 'glitchy',
        )
        self.assertIn("VALID CANON CAST: End3r is using their saved power 'anal sex'", note)
        self.assertNotIn('NOT A MATCH:', note)
        note2 = pw.prompt_note(
            self.bot, trig('End3r'),
            'glitchy use my 2nd ability on Pomni', 'End3r', 'glitchy',
        )
        self.assertIn("VALID CANON CAST: End3r is using their saved power 'A Sheep'", note2)
        self.assertNotIn('NOT A MATCH:', note2)

        # Drop slot 2 here; reloading would revive both powers from the temp json.
        pw.remove_power(self.bot, 'End3r', '2')
        self.assertEqual(
            pw.empty_slot_reply(
                self.bot, trig('End3r'),
                'glitchy use my 2nd ability on Pomni', 'End3r', 'glitchy',
            ),
            'End3r, slot 2 is empty.',
        )
        self.assertIsNone(
            pw.empty_slot_reply(
                self.bot, trig('End3r'),
                'glitchy use my first ability on Pomni', 'End3r', 'glitchy',
            ),
        )
        empty_note = pw.prompt_note(
            self.bot, trig('End3r'),
            'glitchy use my 2nd ability on Pomni', 'End3r', 'glitchy',
        )
        self.assertIn('SLOT EMPTY', empty_note)
        self.assertIn('slot 2', empty_note)
        self.assertNotIn('NOT A MATCH:', empty_note)

    def test_credit_caster_in_third_party_action(self):
        """2026-12-03 21:12 Central #Canada: * glitchy rams anal sex into Phoenix..."""
        live = (
            "ACTION rams anal sex straight into Phoenix's guts like a jackhammer on steroids, "
            "stretching that hole into a gaping cum-dumpster; Phoenix howls and collapses "
            "in a twitching puddle of his own mess."
        )
        text = "glitchy I attack Phoenix with anal sex."
        out = pw.credit_caster_in_reply(live, 'End3r', 'glitchy', power='anal sex', text=text)
        self.assertTrue(out.startswith("End3r's anal sex rams straight into Phoenix's guts"), out)
        self.assertFalse(out.upper().startswith("ACTION "), out)
        self.assertNotIn('ACTION rams ', out)
        self.assertNotIn("ACTION End3r's", out)
        # ACTION <Nick>'s ... must become a normal line, not '* glitchy End3r's'.
        ok = "ACTION End3r's anal sex power leaves Ozymandias wobbling like a shocked penguin"
        self.assertEqual(
            pw.credit_caster_in_reply(ok, 'End3r', 'glitchy', power='anal sex',
                                      text='glitchy I attack Ozymandias with anal sex'),
            "End3r's anal sex power leaves Ozymandias wobbling like a shocked penguin",
        )
        boliver = (
            "ACTION End3r's anal sex power pegs Boliver silly with a dildo twirl; "
            "Boliver spins away giggling like a duck on helium."
        )
        self.assertEqual(
            pw.credit_caster_in_reply(
                boliver, 'End3r', 'glitchy', power='anal sex',
                text='glitchy I attack Boliver with anal sex',
            ),
            "End3r's anal sex power pegs Boliver silly with a dildo twirl; "
            "Boliver spins away giggling like a duck on helium.",
        )
        watch = "ACTION watches End3r's fireball turn Pomni's eyebrows into a memory"
        self.assertEqual(
            pw.credit_caster_in_reply(watch, 'End3r', 'glitchy', power='fireball',
                                      text='glitchy I cast fireball at Pomni'),
            watch,
        )
        # Plain (non-/me) narrator lines do not make the bot the caster.
        plain = "anal sex rams Golden1's mind shield so hard it fractures"
        self.assertEqual(
            pw.credit_caster_in_reply(plain, 'End3r', 'glitchy', power='anal sex',
                                      text='glitchy I attack Golden1 with anal sex.'),
            plain,
        )
        # No power name after the verb: still credit the speaker.
        self.assertEqual(
            pw.credit_caster_in_reply('ACTION unleashes a blast at Phoenix', 'End3r', 'glitchy',
                                      power='anal sex', text=text),
            'End3r unleashes a blast at Phoenix',
        )
        pw.set_channel_enabled(self.bot, '#cy', True)
        pw.add_power(self.bot, 'End3r', 'anal sex')
        self.bot.users = {
            'End3r': FakeUser('End3r'),
            'Phoenix': FakeUser('Phoenix'),
            'glitchy': FakeUser('glitchy'),
        }
        note = pw.prompt_note(
            self.bot, trig('End3r'), text, 'End3r', 'glitchy', unhinged=True,
        )
        self.assertIn('THIRD-PARTY CAST: the caster is End3r, the target is Phoenix', note)
        self.assertIn("End3r's anal sex slams into Phoenix", note)
        self.assertIn("ACTION watches End3r's anal sex slam into Phoenix", note)
        self.assertIn("Never start an ACTION with End3r or End3r's", note)
        self.assertIn('ACTION rams anal sex straight into Phoenix', note)  # as a bad-example warning
        self.assertIn('you are the narrator, never the one performing their power', note)
        self.assertNotIn('SELF-TARGET', note)
        # Self-target notes must not get the third-party rule.
        self_note = pw.prompt_note(
            self.bot, trig('End3r'),
            'glitchy I attack you with anal sex', 'End3r', 'glitchy',
        )
        self.assertIn('SELF-TARGET', self_note)
        self.assertNotIn('THIRD-PARTY CAST', self_note)
        # restore_nicks_in_reply also applies the post-check.
        fixed = pw.restore_nicks_in_reply(
            self.bot, trig('End3r'), live, text, 'End3r', 'glitchy',
        )
        self.assertTrue(fixed.startswith("End3r's anal sex rams straight into Phoenix's guts"), fixed)
        self.assertFalse(fixed.upper().startswith("ACTION "), fixed)

    def test_prompt_note_self_target_and_non_cast(self):
        pw.set_channel_enabled(self.bot, '#cy', True)
        pw.add_power(self.bot, 'Neo_Nemesis', 'Kamehameha')
        pw.add_power(self.bot, 'Neo_Nemesis', 'Kikoho')
        self.bot.users = {
            'Neo_Nemesis': FakeUser('Neo_Nemesis'),
            'Golden1': FakeUser('Golden1'),
            'glitchy': FakeUser('glitchy'),
        }
        note = pw.prompt_note(
            self.bot, trig('Neo_Nemesis'),
            'glitchy I hit you with a kamehameha', 'Neo_Nemesis', 'glitchy',
        )
        self.assertIn('SELF-TARGET', note)
        self.assertIn('the caster is Neo_Nemesis', note)
        self.assertIn('the target is you (glitchy)', note)
        self.assertIn('React in first person', note)
        self.assertIn("Neo_Nemesis's kamehameha knocks me", note)
        self.assertIn('never an ACTION that reads', note)
        self.assertIn('Neo_Nemesis: Kamehameha; Kikoho', note)
        self.assertIn("Never write as if you are casting their power at yourself", note)
        # Non-cast follow-ups must not get a vivid new-cast script.
        chat = pw.prompt_note(
            self.bot, trig('Neo_Nemesis'),
            'i typod on glitchy', 'Neo_Nemesis', 'glitchy',
        )
        self.assertIn('not a cast', chat)
        self.assertIn('Do not narrate a new power result', chat)
        self.assertIn('do not invent who used a power', chat)
        self.assertNotIn('SELF-TARGET', chat)
        self.assertNotIn('Neo_Nemesis: Kamehameha', chat)
        self.assertNotIn('vivid, funny, specific', chat)
        follow = pw.prompt_note(
            self.bot, trig('Golden1'),
            'glitchy friendly fire?', 'Golden1', 'glitchy',
        )
        self.assertIn('not a cast', follow)
        self.assertIn('Do not mention nicks that are not in this message', follow)
        self.assertNotIn('vivid, funny, specific', follow)
        self.assertNotIn('Mike-420', follow)
        after_cmd = pw.prompt_note(
            self.bot, trig('Golden1'),
            'glitchy noob u attacked urself', 'Golden1', 'glitchy',
        )
        self.assertIn('not a cast', after_cmd)
        self.assertIn('do not attach a cast commentary', after_cmd)

    def test_prompt_note_lists_either_power_and_skips_unmentioned(self):
        pw.set_channel_enabled(self.bot, '#cy', True)
        pw.add_power(self.bot, 'End3r', 'cast fireball', account='end3r')
        pw.add_power(self.bot, 'End3r', 'super fart', account='end3r')
        pw.add_power(self.bot, 'Golden1', 'laser eyes')
        pw.add_power(self.bot, 'Weasel', 'time stop')
        self.bot.users = {
            'End3r': FakeUser('End3r', account='end3r'),
            'Golden1': FakeUser('Golden1'),
            'Weasel': FakeUser('Weasel'),
        }
        note = pw.prompt_note(
            self.bot, trig('End3r', account='end3r'),
            'i cast fireball at Golden1', 'End3r', 'glitchy',
        )
        self.assertIn('up to two saved superpowers', note)
        self.assertIn('matches either power', note)
        self.assertIn('$power add', note)
        self.assertIn('Plain chat that is not claiming a power is unaffected', note)
        self.assertIn('vivid, funny, specific', note)
        self.assertIn('Name the power', note)
        self.assertIn("creative effect", note)
        self.assertIn("target's reaction", note)
        self.assertIn('1-2 short IRC lines', note)
        self.assertIn('ACTION', note)
        self.assertIn('Vary the wording', note)
        self.assertIn('your power hits X', note)
        self.assertIn('tags X with a wink', note)
        self.assertIn('Preserve the exact capitalization of nicks', note)
        self.assertIn('never lowercase a nick', note)
        self.assertIn('End3r, not end3r', note)
        self.assertIn('Golden1, not golden1', note)
        self.assertNotIn('Mike-420', note)
        self.assertIn('Pomni', note)
        self.assertIn('never invent a target', note)
        self.assertIn("End3r's fireball turn Pomni's eyebrows", note)
        self.assertIn('Shields, wards, and other defensive powers', note)
        self.assertIn('fact-guard', note)
        self.assertIn('cheeky innuendo', note)
        self.assertIn("saying 'keep it pg'", note)
        self.assertIn('do not go graphic', note)
        self.assertNotIn('go fully explicit and savage', note)
        self.assertIn('anything involving minors', note)
        self.assertIn('VALID CANON CAST', note)
        self.assertIn("End3r is using their saved power 'cast fireball'", note)
        self.assertIn('Trust the VALID CANON CAST or NOT A MATCH verdict', note)
        self.assertIn('End3r: cast fireball; super fart', note)
        self.assertIn('Golden1: laser eyes', note)
        self.assertNotIn('Weasel', note)
        self.assertNotIn('time stop', note)
        # no saved power
        note2 = pw.prompt_note(
            self.bot, trig('NewGuy'), 'casts fireball at glitchy', 'NewGuy', 'glitchy',
        )
        self.assertIn('NewGuy: (none)', note2)
        self.assertNotIn('End3r:', note2)
        pw.set_channel_enabled(self.bot, '#cy', False)
        self.assertEqual(
            pw.prompt_note(self.bot, trig('End3r', account='end3r'),
                           'i cast fireball at Golden1', 'End3r', 'glitchy'),
            '',
        )

    def test_prompt_note_unhinged_is_explicit_not_cheeky(self):
        pw.set_channel_enabled(self.bot, '#cy', True)
        pw.add_power(self.bot, 'Golden1', 'Anal sex')
        self.bot.users = {
            'Golden1': FakeUser('Golden1'),
            'Pomni': FakeUser('Pomni'),
            'Mike-420': FakeUser('Mike-420'),
        }
        note = pw.prompt_note(
            self.bot, trig('Golden1'),
            'glitchy i cast anal sex on Pomni', 'Golden1', 'glitchy',
            unhinged=True,
        )
        self.assertIn('go fully explicit and savage', note)
        self.assertIn('Golden1: Anal sex', note)
        self.assertIn('Pomni: (none)', note)
        self.assertNotIn('pomni:', note)
        self.assertIn('cheeky wink', note)  # banned template list
        self.assertNotIn('cheeky innuendo', note)
        self.assertNotIn("saying 'keep it pg'", note)
        self.assertIn("End3r's fireball turn Pomni's eyebrows", note)

    def test_restore_nick_casing_fixes_lowercased_targets(self):
        self.assertEqual(
            pw.restore_nick_casing(
                'anal sex power tags pomni with a playful wink',
                ['Pomni', 'Golden1', 'Mike-420'],
            ),
            'anal sex power tags Pomni with a playful wink',
        )
        self.assertEqual(
            pw.restore_nick_casing(
                'anal sex power tags mike-420 with a cheeky wink',
                ['Pomni', 'Mike-420'],
            ),
            'anal sex power tags Mike-420 with a cheeky wink',
        )
        # Do not rewrite a longer token that only starts with the nick.
        self.assertEqual(pw.restore_nick_casing('pomnidot waved', ['Pomni']), 'pomnidot waved')
        # Channel/message casing wins even if extra_nicks were lowercased.
        pw.set_channel_enabled(self.bot, '#cy', True)
        self.bot.users = {'Pomni': FakeUser('Pomni'), 'Mike-420': FakeUser('Mike-420')}
        self.bot.channels = {'#cy': FakeChannel({'Pomni': True, 'Mike-420': True})}
        fixed = pw.restore_nicks_in_reply(
            self.bot, trig('Golden1'),
            'power tags pomni and mike-420',
            'glitchy i cast fireball on Pomni and Mike-420',
            'Golden1', 'glitchy', extra_nicks=['pomni', 'mike-420'],
        )
        self.assertEqual(fixed, 'power tags Pomni and Mike-420')
        # 2026-12-03 19:47-19:52 #Cyberspace: underscores, possessives, digits.
        self.assertEqual(
            pw.restore_nick_casing(
                'fireball chars neo_nemesis into a smoking irc bot husk.',
                ['Neo_Nemesis'],
            ),
            'fireball chars Neo_Nemesis into a smoking irc bot husk.',
        )
        self.assertEqual(
            pw.restore_nick_casing(
                "anal sex slams golden1's mind shield into dripping overload.",
                ['Golden1'],
            ),
            "anal sex slams Golden1's mind shield into dripping overload.",
        )
        # Lowercased user-list keys still yield User.nick casing; message tokens help.
        self.bot.users = {'neo_nemesis': FakeUser('Neo_Nemesis'), 'end3r': FakeUser('End3r')}
        self.bot.channels = {'#cy': FakeChannel({
            'neo_nemesis': FakeUser('Neo_Nemesis'),
            'end3r': FakeUser('End3r'),
        })}
        fixed = pw.restore_nicks_in_reply(
            self.bot, trig('Neo_Nemesis'),
            'ACTION neo_nemesis blasts end3r with 1 Kamehameha',
            'glitchy: I hit End3r with kamehameha',
            'Neo_Nemesis', 'glitchy',
        )
        # ACTION starting with the caster would render as '* glitchy Neo_Nemesis ...'.
        self.assertEqual(
            fixed,
            'Neo_Nemesis blasts End3r with 1 Kamehameha',
        )
        # No roster at all: casing as typed in the user message is enough.
        self.bot.users = {}
        self.bot.channels = {}
        fixed = pw.restore_nicks_in_reply(
            self.bot, trig('End3r'),
            'fireball chars neo_nemesis into ash.',
            'glitchy I cast fireball at Neo_Nemesis',
            'End3r', 'glitchy',
        )
        self.assertEqual(fixed, 'fireball chars Neo_Nemesis into ash.')


class PowerCommandTests(unittest.TestCase):
    def setUp(self):
        pw.reset_for_tests()
        self.td = tempfile.TemporaryDirectory()
        self.homedir = self.td.name
        self.bot = FakeBot(self.homedir)
        pw.set_channel_enabled(self.bot, '#cy', True)

    def tearDown(self):
        pw.reset_for_tests()
        self.td.cleanup()

    def run_cmd(self, nick, arg='', account=None, admin=False, owner=False, sender='#cy'):
        self.bot.replies = []
        self.bot.said = []
        pw.cmd_power(self.bot, trig(nick, arg, account=account, admin=admin, owner=owner, sender=sender))
        return self.bot.replies

    def test_show_empty_then_add_and_show(self):
        msgs = self.run_cmd('End3r', '')
        self.assertTrue(msgs and '$power add' in msgs[0] and "don't have" in msgs[0].lower())
        msgs = self.run_cmd('End3r', 'add cast fireball')
        self.assertEqual(msgs, ['Added canon power 1/2: cast fireball'])
        msgs = self.run_cmd('End3r', 'add laser eyes')
        self.assertEqual(msgs, ['Added canon power 2/2: laser eyes'])
        msgs = self.run_cmd('End3r', '')
        self.assertTrue(msgs[0].startswith('Your canon powers:'))
        self.assertIn('1. cast fireball', msgs[0])
        self.assertIn('2. laser eyes', msgs[0])

    def test_third_add_explains_max_and_how_to_remove(self):
        self.run_cmd('End3r', 'add one')
        self.run_cmd('End3r', 'add two')
        msgs = self.run_cmd('End3r', 'add three')
        self.assertEqual(len(msgs), 1)
        self.assertIn('already have 2 powers', msgs[0])
        self.assertIn('$power remove <n|description>', msgs[0])
        self.assertIn('1. one', msgs[0])
        self.assertIn('2. two', msgs[0])
        # still only two stored
        self.assertEqual(pw.get_powers(self.bot, 'End3r'), ['one', 'two'])

    def test_add_bare_slot_number_is_usage_not_a_power(self):
        msgs = self.run_cmd('Neo_Nemesis', 'add 2')
        self.assertTrue(msgs and 'Usage:' in msgs[0] and '<1|2>' in msgs[0])
        self.assertEqual(pw.get_powers(self.bot, 'Neo_Nemesis'), [])
        msgs = self.run_cmd('Neo_Nemesis', 'add 1')
        self.assertTrue(msgs and 'Usage:' in msgs[0])
        self.assertEqual(pw.get_powers(self.bot, 'Neo_Nemesis'), [])

    def test_add_slot_sets_or_replaces_when_full(self):
        msgs = self.run_cmd('Neo_Nemesis', 'add 1 Kamehameha')
        self.assertEqual(msgs, ['Added canon power 1/2: Kamehameha'])
        self.run_cmd('Neo_Nemesis', 'add filler')
        self.assertEqual(pw.get_powers(self.bot, 'Neo_Nemesis'), ['Kamehameha', 'filler'])
        msgs = self.run_cmd('Neo_Nemesis', 'add 1 Super Kamehameha')
        self.assertEqual(msgs, ['Set canon power 1/2: Super Kamehameha'])
        self.assertEqual(pw.get_powers(self.bot, 'Neo_Nemesis'), ['Super Kamehameha', 'filler'])
        msgs = self.run_cmd('Neo_Nemesis', 'add 2 Kikoho')
        self.assertEqual(msgs, ['Set canon power 2/2: Kikoho'])
        self.assertEqual(pw.get_powers(self.bot, 'Neo_Nemesis'), ['Super Kamehameha', 'Kikoho'])

    def test_show_other_and_single_token_is_lookup(self):
        self.run_cmd('Golden1', 'add laser eyes')
        msgs = self.run_cmd('End3r', 'Golden1')
        self.assertIn("Golden1's canon power", msgs[0])
        self.assertIn('laser eyes', msgs[0])
        msgs = self.run_cmd('End3r', 'show Golden1')
        self.assertIn('laser eyes', msgs[0])
        msgs = self.run_cmd('End3r', 'Nobody')
        self.assertIn('No one named Nobody has powers', msgs[0])
        self.assertIn('$power add Nobody', msgs[0])

    def test_multiword_without_verb_hints_add(self):
        msgs = self.run_cmd('End3r', 'cast fireball at will')
        self.assertIn('$power add <description>', msgs[0])
        self.assertEqual(pw.get_powers(self.bot, 'End3r'), [])

    def test_remove_and_clear(self):
        self.run_cmd('End3r', 'add cast fireball')
        self.run_cmd('End3r', 'add laser eyes')
        msgs = self.run_cmd('End3r', 'remove 2')
        self.assertIn('Removed canon power: laser eyes', msgs[0])
        msgs = self.run_cmd('End3r', 'clear')
        self.assertEqual(msgs, ['Cleared your canon powers.'])
        self.assertEqual(pw.get_powers(self.bot, 'End3r'), [])

    def test_rejects_long_and_strips_codes(self):
        msgs = self.run_cmd('End3r', 'add ' + ('x' * 61))
        self.assertIn('at most 60 characters', msgs[0])
        msgs = self.run_cmd('End3r', 'add \x02cast\x0f fireball')
        self.assertEqual(msgs, ['Added canon power 1/2: cast fireball'])

    def test_admin_addfor_and_clear_other(self):
        msgs = self.run_cmd('End3r', 'addfor Golden1 laser eyes', admin=True, owner=True)
        self.assertEqual(msgs, ['Added canon power 1/2 for Golden1: laser eyes'])
        msgs = self.run_cmd('Peon', 'addfor Golden1 more', admin=False)
        self.assertIn('Only admins', msgs[0])
        self.assertEqual(pw.get_powers(self.bot, 'Golden1'), ['laser eyes'])
        msgs = self.run_cmd('Peon', 'clear Golden1', admin=False)
        self.assertIn('Only admins', msgs[0])
        msgs = self.run_cmd('End3r', 'clear Golden1', admin=True, owner=True)
        self.assertEqual(msgs, ["Cleared Golden1's canon powers."])
        self.assertEqual(pw.get_powers(self.bot, 'Golden1'), [])

    def test_admin_removefor(self):
        pw.add_power(self.bot, 'Golden1', 'laser eyes')
        pw.add_power(self.bot, 'Golden1', 'ice wall')
        msgs = self.run_cmd('End3r', 'removefor Golden1 1', admin=True, owner=True)
        self.assertIn('Removed a canon power from Golden1: laser eyes', msgs[0])
        self.assertEqual(pw.get_powers(self.bot, 'Golden1'), ['ice wall'])

    def test_help_replies_in_channel_with_guide(self):
        replies = self.run_cmd('SoulCareer', 'help')
        self.assertEqual(replies, [])
        self.assertEqual(self.bot.said, [
            ('SoulCareer: $power commands and guide: https://github.com/lord3nd3r/ibot-plugins/blob/main/docs/power.md', '#cy'),
        ])
        self.assertNotIn('addfor', self.bot.said[0][0])
        self.assertNotIn('OFF', self.bot.said[0][0])

    def test_help_aliases_and_not_nick_lookup(self):
        pw.add_power(self.bot, 'help', 'time stop')
        for arg in ('help', '?', 'commands', 'help please'):
            self.run_cmd('End3r', arg)
            self.assertEqual(self.bot.replies, [])
            self.assertEqual(len(self.bot.said), 1, arg)
            text, dest = self.bot.said[0]
            self.assertEqual(dest, '#cy')
            self.assertEqual(text, 'End3r: $power commands and guide: https://github.com/lord3nd3r/ibot-plugins/blob/main/docs/power.md')
            self.assertNotIn('time stop', text)
            self.assertNotIn('canon power', text.lower())

    def test_help_in_pm_is_one_line_with_guide(self):
        self.run_cmd('End3r', 'help', sender='End3r')
        self.assertEqual(self.bot.replies, [])
        self.assertEqual(self.bot.said, [
            ('End3r: $power commands and guide: https://github.com/lord3nd3r/ibot-plugins/blob/main/docs/power.md', 'End3r'),
        ])
        self.assertNotIn('OFF', self.bot.said[0][0])

    def test_help_notes_when_channel_off(self):
        pw.set_channel_enabled(self.bot, '#cy', False)
        try:
            self.run_cmd('SoulCareer', 'help')
            self.assertEqual(self.bot.replies, [])
            self.assertEqual(self.bot.said, [
                ('SoulCareer: $power commands and guide: https://github.com/lord3nd3r/ibot-plugins/blob/main/docs/power.md (powers are OFF in #cy)', '#cy'),
            ])
        finally:
            pw.set_channel_enabled(self.bot, '#cy', True)

    def test_default_off_refuses_management_in_channel(self):
        other = FakeBot(self.homedir)
        # new bot, same store after load — actually same JSON but in-process cache is shared.
        # Disable #cy for this test, then restore.
        pw.set_channel_enabled(self.bot, '#cy', False)
        try:
            self.assertFalse(pw.channel_enabled(self.bot, '#cy'))
            msgs = self.run_cmd('End3r', 'add cast fireball')
            self.assertEqual(len(msgs), 1)
            self.assertIn('Powers are off in #cy', msgs[0])
            self.assertIn('$power on', msgs[0])
            self.assertEqual(pw.get_powers(self.bot, 'End3r'), [])
            msgs = self.run_cmd('End3r', '')
            self.assertIn('Powers are off in #cy', msgs[0])
            msgs = self.run_cmd('End3r', 'Golden1')
            self.assertIn('Powers are off in #cy', msgs[0])
            msgs = self.run_cmd('End3r', 'list')
            self.assertIn('Powers are off in #cy', msgs[0])
        finally:
            pw.set_channel_enabled(self.bot, '#cy', True)

    def test_management_still_works_in_pm_when_channels_off(self):
        pw.set_channel_enabled(self.bot, '#cy', False)
        try:
            msgs = self.run_cmd('End3r', 'add cast fireball', sender='End3r')
            self.assertEqual(msgs, ['Added canon power 1/2: cast fireball'])
        finally:
            pw.set_channel_enabled(self.bot, '#cy', True)

    def test_on_off_requires_op_or_admin_and_persists(self):
        pw.set_channel_enabled(self.bot, '#cy', False)
        msgs = self.run_cmd('Peon', 'on')
        self.assertIn('Only channel operators or bot admins', msgs[0])
        self.assertFalse(pw.channel_enabled(self.bot, '#cy'))

        # bot admin can toggle without channel op
        self.run_cmd('End3r', 'on', admin=True, owner=True)
        self.assertEqual(self.bot.said, [('Powers are ON for #cy.', None)])
        self.assertTrue(pw.channel_enabled(self.bot, '#cy'))

        # channel op (not bot admin) can turn it off
        self.bot.channels['#cy'] = SimpleNamespace(
            is_op=lambda n: n.lower() == 'chanop',
            privileges={'ChanOp': 4},
        )
        self.run_cmd('ChanOp', 'off')
        self.assertEqual(self.bot.said, [('Powers are OFF for #cy.', None)])
        self.assertFalse(pw.channel_enabled(self.bot, '#cy'))

        # survives reload from JSON
        pw.reset_for_tests()
        fresh = FakeBot(self.homedir)
        pw.load(fresh)
        self.assertFalse(pw.channel_enabled(fresh, '#cy'))
        # #other never enabled
        self.assertFalse(pw.channel_enabled(fresh, '#other'))

    def test_on_off_reserved_and_pm_refuses_toggle(self):
        pw.add_power(self.bot, 'on', 'laser eyes')
        # reserved: does not look up nick "on" even if powers are on
        self.run_cmd('Peon', 'on')
        self.assertTrue(self.bot.replies and 'Only channel operators' in self.bot.replies[0])
        self.assertFalse(any('laser eyes' in t for t in self.bot.replies))
        self.run_cmd('End3r', 'on', sender='End3r', admin=True, owner=True)
        self.assertEqual(self.bot.said, [('Powers can only be turned on or off in a channel.', None)])

    def test_unknown_single_word_suggests_add(self):
        msgs = self.run_cmd('Golden1', 'fart')
        self.assertEqual(msgs, ['No one named fart has powers. To add it as yours: $power add fart'])
        msgs = self.run_cmd('End3r', 'show fart')
        self.assertEqual(msgs, ['No one named fart has powers. To add it as yours: $power add fart'])
        # A nick present in the channel with no power keeps the old wording.
        self.bot.channels['#cy'] = SimpleNamespace(users={'Jay': object()})
        msgs = self.run_cmd('End3r', 'Jay')
        self.assertEqual(msgs, ['No canon powers are set for Jay.'])

    def test_list_prefers_channel_nicks_and_empty_message(self):
        msgs = self.run_cmd('End3r', 'list')
        self.assertEqual(msgs, ['Nobody here has a canon power yet. Add one with $power add <description>.'])
        self.run_cmd('End3r', 'add fire breath')
        self.run_cmd('Golden1', 'add ice shield')
        pw.add_power(self.bot, 'Weasel', 'time stop')
        self.bot.channels['#cy'] = SimpleNamespace(users={
            'End3r': object(), 'Golden1': object(),
        })
        msgs = self.run_cmd('End3r', 'list')
        self.assertEqual(len(msgs), 1)
        # Present nicks first, then people not in the channel.
        self.assertTrue(msgs[0].startswith('End3r: fire breath | Golden1: ice shield'))
        self.assertIn('Weasel: time stop', msgs[0])
        self.assertLess(msgs[0].index('Golden1'), msgs[0].index('Weasel'))

    def test_list_in_pm_lists_all_and_list_is_reserved(self):
        pw.add_power(self.bot, 'list', 'time stop')
        self.run_cmd('End3r', 'add fire breath')
        # reserved: does not look up a nick named "list"
        msgs = self.run_cmd('End3r', 'list', sender='End3r')
        self.assertTrue(msgs)
        # PM lists everyone, including a stored nick "list" — but as a roster row, not a lookup.
        self.assertIn('End3r: fire breath', msgs[0])
        self.assertIn('list: time stop', msgs[0])
        self.assertNotIn("list's canon", msgs[0])
        self.assertNotIn('No one named list', msgs[0])
        self.assertNotIn('No canon powers are set for list', msgs[0])

    def test_list_reserved_in_channel(self):
        pw.add_power(self.bot, 'list', 'time stop')
        msgs = self.run_cmd('Peon', 'list')
        # empty channel roster except stored "list" user, not present
        self.assertTrue(msgs)
        self.assertIn('time stop', msgs[0])  # all holders after present (none)
        self.assertNotIn("list's canon power", msgs[0])
        self.assertNotIn('No one named list', msgs[0])


class RosterFormatTests(unittest.TestCase):
    def test_format_roster_fits_two_lines_then_truncates(self):
        entries = [
            ('Alice', ['one']), ('Bob', ['two']), ('Carol', ['three']),
            ('Dave', ['four']), ('Eve', ['five']),
        ]
        # Line 1 holds Alice+Bob (21). Carol+Dave is 26, so line 2 is Carol plus leftover.
        lines = pw.format_roster(entries, max_len=24, max_lines=2)
        self.assertEqual(lines[0], 'Alice: one | Bob: two')
        self.assertEqual(lines[1], 'Carol: three …and 2 more')
        self.assertEqual(len(lines), 2)

    def test_format_roster_empty(self):
        self.assertEqual(pw.format_roster([]), [])
