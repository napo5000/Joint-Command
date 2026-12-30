"""Research rules independent of the UI, with optional mounted Workshop grids."""
from decimal import Decimal
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless

from army_builder import Builder
from catalog import DC, Resources, research_grid
from conquest import Army


class Grid:
    text = Resources.text

    def __init__(self, main, **includes):
        self.files = {DC+'unit_research_pair.set': main}
        self.files.update({DC+key: value for key, value in includes.items()})

    def read(self, key):
        return self.files[key].encode()


def builder(tech, rp='10', saved=''):
    local = SimpleNamespace(info=dict(army='pair', rp=rp, unlockedResearch=saved), army=Army())
    units = {k: {} for k, v in tech.items() if not v.get('upgrade')}
    faction = dict(tech=tech, units=units, skipped=[])
    return Builder(local, dict(economy={}, ammo={}, factions={'pair': faction}))


class ResearchRulesTests(TestCase):
    def test_nested_coalition_and_forwarded_offsets(self):
        grid = Grid(r'''
            (include "trees\index.inc")
            (define "wing" ("research_brit" row((+ %offset 1)) column(-2) id(%name)))
            ("wing" name(left) offset(10))
            ("wing" offset(20) name(right))
            {positions {"root" -1 .5} {"left" 0 0}}
            ; (include "missing.inc")
        ''', **{
            'trees/index.inc': '(include "../unit_research_uk.inc")(include "../unit_research_old.inc")',
            'unit_research_uk.inc': '''(define "research_brit"
                {"%id" position (+ 1 %column) (+ 2.5 %row) costs (* 2 .75) requires "ROOT root"})''',
            'unit_research_old.inc': '(define "unused" {"wrong" 1 1})',
        })
        members, tech = research_grid(grid, 'pair')
        self.assertEqual(members, ['uk'])
        self.assertEqual(set(tech), {'root', 'left', 'right'})
        self.assertEqual(tech['left']['pos'], [-1, 13.5])
        self.assertEqual(tech['right']['pos'], [-1, 23.5])
        self.assertEqual(tech['left']['requires'], ['root'])
        self.assertEqual(builder(tech).path('left'), (['left'], Decimal('1.5')))

    def test_saved_progress_free_closure_and_joint_purchase(self):
        _, tech = research_grid(Grid('''
            {tech "reinforcement_stage_1" requires "" costs 0 position 0 0}
            {tech "reinforcement_stage_2" requires "reinforcement_stage_1" costs 0 position 1 0}
            {tech "Doctrine" requires "" costs 5 position 2 0}
            {"end" requires "other first" costs 0 position 5 5}
            {"other" requires "first" costs 0 position 3 4}
            {"first" requires "Doctrine" costs 0 position 3 3}
            {"base" requires "end reinforcement_stage_2" costs 1.25 position 6 5}
            {"a" requires "base" costs 2 position 7 5}
            {"b" requires "base" costs 3 position 7 6}
        '''), 'pair')
        b = builder(tech, saved='{ "doctrine" } {"legacy"}')
        self.assertTrue({'legacy', 'Doctrine', 'end', 'reinforcement_stage_1'} <= b.known())
        self.assertNotIn('reinforcement_stage_2', b.known())
        self.assertEqual(b.research_plan(['a', 'b', 'a']),
                         (['reinforcement_stage_2', 'base', 'a', 'b'], Decimal('6.25')))
        b.research(['a', 'b'])
        self.assertEqual(b.info['rp'], '3.75')
        self.assertEqual(b.info['unlockedResearch'].count('{"base"}'), 1)
        b.undo()
        self.assertEqual(b.info['unlockedResearch'], '{ "doctrine" } {"legacy"}')

    def test_missing_cycle_and_budget_fail_before_checkpoint(self):
        _, tech = research_grid(Grid('''
            {"a" requires "b" costs 0 position 0 1}
            {"b" requires "a" costs 0 position 0 2}
            {"broken" requires "gone" costs 1 position 1 0}
            {"ok" requires "" costs 2 position 1 1}
            {"expensive" requires "ok" costs 10 position 1 2}
        '''), 'pair')
        b = builder(tech)
        for key, error in [('a', 'Circular'), ('broken', 'gone'), ('expensive', 'Not enough')]:
            with self.assertRaisesRegex(ValueError, error):
                b.research(['ok', key])
            self.assertEqual((b.info['rp'], b.version, b.info['unlockedResearch']), ('10', 0, ''))

    def test_deep_graph(self):
        tech = {str(i): dict(rp='1', requires=[str(i-1)] if i else []) for i in range(1500)}
        path, cost = builder(tech).path('1499')
        self.assertEqual((path, cost), (list(tech), 1500))

    def test_invalid_templates_and_costs(self):
        for rule in ['(define "a" ("a")) ("a")', '("missing")',
                     '(define "a" {"x" requires "" costs %rp position 1 1}) ("a")',
                     '{"x" costs -1 position 1 1}', '{"x" requires "locked" position 1 1}',
                     '(include "unit_research_pair.set")']:
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                research_grid(Grid(rule), 'pair')

    @skipUnless(os.getenv('JC_PARSER_GAME_ROOT'), 'requires installed Workshop examples')
    def test_mounted_research(self):
        root = Path(os.environ['JC_PARSER_GAME_ROOT'])
        for mod, side, node, pos in [
                ('2537987794', 'allies', 'squad_scott_late(uk)', [3, 60]),
                ('2905667604', 'jap', 'dummy_build_3', [6, 8]),
                ('3171392243', 'ger', 'emplacement_mg34_vehicle', [0, 89]),
                ('3665969499', 'sov', 'sov_guards_1960', [1.8, 5.7])]:
            with self.subTest(mod=mod):
                vfs = Resources(root, f'"mod_{mod}"', menu='create')
                try:
                    members, tech = research_grid(vfs, side)
                finally:
                    vfs.close()
                self.assertEqual(tech[node]['pos'], pos)
                self.assertEqual(members, ['rus', 'uk', 'usaf'] if side == 'allies' else [side])
                self.assertFalse({r for v in tech.values() for r in v['requires']} - tech.keys())
                if side == 'sov':
                    b = builder(tech)
                    self.assertEqual(b.path(node), (['squad_rifle_con(sov)', node], 5))
                    self.assertEqual(b.path('reinforcement_stage_2'), (['reinforcement_stage_2'], 1))
