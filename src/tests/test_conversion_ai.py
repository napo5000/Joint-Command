import os
from pathlib import Path
import re
from types import SimpleNamespace
from unittest import TestCase, skipUnless

from conversion_ai import generate_ai
from conversion import DC, MP, discover, _values


def row(name, tags='"Infantry", "Squad"', priority=1):
    return ('{priority = %s, type = {"Class3", %s,}, unit = "%s"},'
            % (priority, tags, name))


def module(side, rows):
    return ('Purchases["early.%s"] = {\r\r\n{Repeat = 0, -- infinite\n'
            'Units = {\n%s\n}}}' % (side, rows)).encode('utf-8-sig')


def files(data):
    return SimpleNamespace(files=data, read=data.__getitem__)


class ConversionAI(TestCase):
    def test_all_sides_use_registered_case_and_one_repeating_group(self):
        data, factions = {}, {}
        for side in ('East', 'West'):
            names = [f'{kind}({side})' for kind in ('Guard', 'Line', 'Riders', 'Gun')]
            factions[side] = {'units': {name: dict(mp=price, cp=12.25)
                                         for name, price in zip(names, ('120', '80', '45', '100'))}}
            rows = [row(names[0]), row(names[1].lower()), row(names[1]),
                    row(names[2], '"Tank", "Light"'), row(names[3], '"Cannon", "Artillery"')]
            data[f'script/multiplayer/units/{side}/early.{side}.lua'.lower()] = module(side, '\n'.join(rows))
        result = generate_ai(files(data), factions)
        self.assertEqual(len(result), 2)
        for side in factions:
            body = result[f'script/multiplayer/units/{side}/conquest.{side}.lua'].decode()
            self.assertTrue(body.startswith(f'Purchases["conquest.{side}"]'))
            self.assertEqual(body.count('Repeat = 0'), 1)
            self.assertEqual(body.count('unit = '), 4)
            self.assertIn(f'unit = "Line({side})"', body.splitlines()[2])
            self.assertIn('availability = "1.0"', body.splitlines()[2])
            self.assertIn('roles = {"Line"}', body)
            self.assertIn('base = {"Tank"}', body)
            self.assertIn('roles = {"Artillery"}', body)

    def test_only_active_registered_purchases(self):
        units = {name: dict(mp='10', cp=1) for name in
                 ('active(a)', 'hidden(a)', 'wrong(b)', 'zero(a)', 'unknown(a)', 'disabled(a)')}
        units['zero(a)']['mp'] = '0'
        rows = ['-- ' + row('hidden(a)'), '--[=[\n' + row('hidden(a)') + '\n]=]',
                '---[[', row('active(a)'), '--]]', row('wrong(b)'), row('zero(a)'),
                row('missing(a)'), row('unknown(a)', '"Other", "Class"'), row('disabled(a)', priority=0)]
        source = files({'script/multiplayer/units/a/early.a.lua': module('a', '\n'.join(rows))})
        body, = generate_ai(source, {'a': dict(units=units)}).values()
        self.assertEqual(body.count(b'unit = '), 1)
        self.assertIn(b'"active(a)"', body)

    def test_reject_unusable_tables_and_unsafe_sides(self):
        faction = dict(units={'line(a)': dict(mp='10', cp=2)})
        for data in (module('b', row('line(a)')), module('a', row('line(a)')) + b'\nrun()',
                     module('a', row('line(a)', '"Tank", "Light"')), module('a', '--[[\n'+row('line(a)'))):
            with self.assertRaisesRegex(ValueError, 'infantry'):
                generate_ai(files({'script/multiplayer/units/a/early.a.lua': data}), {'a': faction})
        with self.assertRaisesRegex(ValueError, 'side'):
            generate_ai(files({}), {'../a': faction})

    def test_existing_module_is_preserved(self):
        source = files({'script/multiplayer/units/a/conquest.a.lua': b'custom'})
        self.assertEqual(generate_ai(source, {'a': dict(units={})}), {})

    def test_extended_mp_lists_and_non_purchase_rows(self):
        rows = """{unit='rifle(a)',type={'Infantry','Team','AT','Class2'},priority=.5};
                  {unit='mg(a)',priority=1,type={'Vehicle','MG','Class3'}},
                  {priority=1,type={'Class1','Tank','Heavy'},unit='tank(a)'},
                  {priority=1,type={'Cannon','AA','AT'},unit='gun(a)'},
                  {priority=1,type={'Doctrine','Tier2','Cannon','AT'},unit='doctrine(a)'},
                  {priority=1,type={'Vehicle','MG'},unit='other'},
                  {priority=1,type={'Infantry','Squad'},unit='hidden(a)'}, """
        units={name+'(a)': dict(mp='10',cp=1) for name in
               ('rifle','mg','tank','gun','doctrine','hidden')}
        units['hidden(a)']['owned_only']=True
        source=files({'script/multiplayer/units/a/early.a.lua':module('a',rows)})
        body,=generate_ai(source,{'a':dict(units=units)}).values()
        self.assertEqual(body.count(b'unit = '),4)
        self.assertIn(b'roles = {"AntiTank"}, grade = "Grade2"',body)
        self.assertIn(b'base = {"Vehicle"}, class = {"Light"}, roles = {"MG"}',body)
        self.assertIn(b'class = {"Heavy"}, roles = {}, grade = "Grade3"',body)
        self.assertIn(b'roles = {"AntiTank", "AirDefense"}',body)

    def test_missing_module_is_distinct_from_disabled_or_scripted_purchases(self):
        units={name+'(a)':dict(mp='10',cp=1,crew=['mp/a']) for name in
               ('rifle','motor','air','sp')}
        units['motor(a)']['vehicle']='truck'
        units['air(a)']['offmap']=True
        units['sp(a)']['sp']='1'
        factions={'a':dict(units=units)}
        body,=generate_ai(files({}),factions).values()
        self.assertEqual(body.count(b'unit = '),1)
        self.assertIn(b'unit = "rifle(a)"',body)
        for extra in ('{priority=run(),type={},unit="rifle(a)"}',
                      '{priority=1,type={},unit="x",unit="rifle(a)"}',
                      '{priority=1,type={},unit="x--"} .. run()'):
            source=files({'script/multiplayer/units/a/early.a.lua':module('a',row('rifle(a)')+extra)})
            with self.assertRaisesRegex(ValueError,'infantry'):
                generate_ai(source,factions)


class ConversionDiscovery(TestCase):
    def mounted(self,pairs):
        data={
            MP+'common.set':'{units {"line(a)" {content "mp/a"}} {"line(b)" {content "mp/b"}}}',
            'set/multiplayer/armies/a.set':'{army}',
            'set/multiplayer/armies/b.set':'{army}',
            DC+'map_points.set':'{Regions {north {Maps {"multi/n:campaign_capture_the_flag"}}}'
                                ' {south {Maps {"multi/s:campaign_capture_the_flag"}}}}',
            DC+'values.set':'{Regions {north {AvailableMatchups '+pairs+'} {Rule 42}}}'
                            ' {GameModes "campaign_capture_the_flag" "other"} {Custom 7}',
        }
        return SimpleNamespace(files={k:(int(not k.startswith(DC)),) for k in data},
                               text=data.__getitem__,conquest_sets=[])

    def test_native_direction_and_regions_survive(self):
        mounted=self.mounted('"B a" "b a" "old a"')
        discover(mounted)
        self.assertEqual(mounted.conversion_matchups,{'north':[('b','a')]})
        self.assertEqual(mounted.conversion_enemies,{'a'})
        self.assertFalse(mounted.conversion_synthesize_matchups)

    def test_conversion_regions_use_the_mounted_modes(self):
        mounted=self.mounted('"a b"')
        raw=mounted.text
        mounted.text=lambda k:raw(k).replace(':campaign_capture_the_flag"', ' :other:2x4"')
        discover(mounted)
        self.assertEqual(mounted.conversion_matchups,{'north':[('a','b')]})

    def test_inherited_maps_and_unrelated_settings_survive(self):
        mounted=self.mounted('"ger rus"')
        discover(mounted)
        self.assertEqual(set(mounted.conversion_matchups),{'north','south'})
        data=_values(mounted)
        self.assertEqual(data.count(b'"a b"'),2)
        self.assertEqual(data.count(b'"b a"'),2)
        self.assertNotIn(b'ger rus',data)
        for text in (b'{Rule 42}',b'{Custom 7}',b'"other"'):
            self.assertIn(text,data)

    def test_native_campaign_and_partial_rosters_are_not_replaced(self):
        for key in (MP+'roster_conquest.set', DC+'unit_research_b.set',
                    'set/multiplayer/units/conquest/units_a.set'):
            mounted=self.mounted('"a b"')
            mounted.files[key]=(1,)
            mounted.conquest_sets=[key] if '/conquest/' in key else []
            discover(mounted)
            self.assertFalse(hasattr(mounted,'conversion_players'))

    @skipUnless(os.getenv('JC_PARSER_GAME_ROOT'), 'requires installed GoH and Aeternum')
    def test_no_synthetic_ai_for_multiplayer_only_roster(self):
        from catalog import Resources, catalog
        root=Path(os.environ['JC_PARSER_GAME_ROOT'])
        if not (root.parents[1]/'workshop/content/400750/3865760019/resource').is_dir():
            self.skipTest('requires Aeternum')
        mounted=Resources(root,'"mod_3865760019:0"',menu='create')
        self.addCleanup(mounted.close)
        self.assertTrue(mounted.multiplayer_only)
        with self.assertRaisesRegex(ValueError,'This mod doesn.t support Conquest'):
            catalog(mounted,dict(army='union',enemyArmy='confed'))
        self.assertFalse(hasattr(mounted,'conversion_pack'))
