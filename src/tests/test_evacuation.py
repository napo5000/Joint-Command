"""A saved evacuee must be controllable when the next mission starts."""
from unittest import TestCase
from unittest.mock import patch

import test_conquest
from conquest import Army, Save, join, split
from evacuation import recover
import slots


DOWN = ('{xform zl 34.99 y 0.49 zw 90}{Knockdown 42811.2}{DisableObstacles}'
        '{Able "-select" "-minimap" "-other"}'
        '{Volume "head" {able {bullet 0}{contact 0}{blast 0}}}'
        '{Volume "ram" {able {visible 0}{bullet 0}{blast 0}}{disabled}}'
        '{Extender "vitality" {Health {current 50.4521}}{Veterancy 3}}{Score 0.5}')


def knock_down(army, tagged):
    for i, part in enumerate(army.parts):
        if part.startswith('{Human "scout"'):
            army.parts[i] = part[:-1] + DOWN + '}'
    if tagged:
        army.parts.append('{Tags "_user" "mir_evacuated" "player" 0x8033}')


class EvacuationTests(TestCase):
    def setUp(self):
        fixture = test_conquest.TestCommand()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.home = fixture.root
        self.host = fixture.host
        self.guest = fixture.guest

    def test_new_round_clears_only_evacuation_effects_on_both_sides(self):
        knock_down(self.host.army, True)
        knock_down(self.guest.army, False)
        before = [s.army.text() for s in (self.host, self.guest)]
        combined = Save(join(self.host, self.guest, self.home, native=True))
        scene = combined.army.text()
        for kept in ('{FsmState "stand_noaim"}', '{xform zl 34.99}', '{Able "-other"}',
                     '{Volume "ram"', '{current 50.4521}', '{Veterancy 3}', '{Score 0.5}',
                     '{Inventory ', '{Link ', '0xffffffff'):
            self.assertEqual(scene.count(kept), 2, kept)
        for removed in ('{Knockdown', 'mir_evacuated', '"-select"', '"-minimap"',
                        '{DisableObstacles}', '{Volume "head"'):
            self.assertNotIn(removed, scene)
        self.assertIn('"_user" "player" 0x8033', scene)
        self.assertEqual(before, [s.army.text() for s in (self.host, self.guest)])
        recover(combined.army)
        self.assertEqual(combined.army.text(), scene)

    def test_split_prepares_survivors_and_leaves_raw_result_intact(self):
        battle = Save(join(self.host, self.guest, self.home, native=True))
        battle.info['playedGames'] = '1'
        knock_down(battle.army, True)
        raw = battle.army.text()
        for save in map(Save, split(battle, battle.path.with_name('commanders.json'), self.home, [])):
            self.assertIn('{FsmState "stand_noaim"}', save.army.text())
            self.assertNotIn('{Knockdown ', save.army.text())
            self.assertIn('0xffffffff', save.army.text())
        self.assertEqual(raw, battle.army.text())

    def test_short_knockdown_dead_zero_hp_and_unrelated_effects_are_left_alone(self):
        for state in (DOWN.replace('42811.2', '5'), DOWN.replace('50.4521', '0'),
                      DOWN.replace('"-select"', ''), DOWN + '{FsmState "dead"}',
                      '{FsmState "dead"}', '{Knockdown 42811.2}'):
            army = Army()
            army.parts = ['{Human "x" 0x8001 {MID 3}' + state + '}', '{Entity "x" 0x8002 ' + DOWN + '}']
            before = army.parts.copy()
            recover(army)
            self.assertEqual(army.parts, before)

    def test_old_lobby_dead_animation_requires_matching_original_survivor(self):
        knock_down(self.host.army, True)
        self.host.info['name'] = '"usa"'
        with patch('evacuation.recover'):
            path = join(self.host, self.guest, self.home, native=True)
        state = path.with_name('commanders.json')
        battle = slots.prepare_slot(self.host, path)
        battle.info['playedGames'] = '1'
        # GoH can renumber both scouts. Only P1 had a saved evacuation.
        for i, part in enumerate(battle.army.parts):
            if part.startswith('{Human "scout"'):
                battle.army.parts[i] = (part.replace(DOWN, '').replace('{MID ', '{MID 31')[:-1]
                                        + '{FsmState "dead"}}')
        out = self.home/'result'
        out.mkdir()
        battle.write(out, 'usa', battle.info, battle.army).replace(battle.path)
        battle = Save(battle.path)
        host, guest = map(Save, split(battle, state, self.home, []))
        self.assertIn('stand_noaim', host.army.text())
        self.assertIn('FsmState "dead"', guest.army.text())
        # The older executable already processed the result before the update.
        with patch('evacuation.recover_legacy'):
            paths = split(battle, state, self.home, [])
        host = slots.complete_return(battle, state, paths)
        self.assertIn('FsmState "dead"', host.army.text())
        prepared = Save(join(host, Save(paths[1]), self.home, native=True))
        self.assertEqual(prepared.army.text().count('stand_noaim'), 1)
        self.assertEqual(prepared.army.text().count('FsmState "dead"'), 1)
