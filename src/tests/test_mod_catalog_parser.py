"""Small rules fixtures and optional read-only checks against installed mods."""
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless

from army_builder import Builder
from conquest import Army
from catalog import DC, Resources, catalog, economy


RULES = """{GlobalMaxCP 99999}{StageCP 50 70 90 110 130}{SpecialCP 50}
{SellFactor 0.6 0 0 0}
{Resources {MP {StartVal 1000}}{AP {StartVal 500}}{RP {StartVal 10}}{SP {StartVal 5}}}
{ResupplyCost {Human {NewItem 1 AP}{Weight 0.5 AP}}{Vehicles {Weight 4 AP}}}"""


class RulesFixture:
    def __init__(self, side, grid, definitions):
        self.files={DC+'unit_research_'+side+'.set':grid,DC+'resources_standard.set':RULES}
        self.definitions=definitions

    def read(self,key):
        return self.files[key].encode()

    def text(self,key):
        return self.files[key]

    def merged(self,prefix):
        return '\n'.join(v for k,v in self.definitions.items() if k.startswith(prefix))

    def icon(self,name,*,crew=()):
        return None


class ModCatalogParserTests(TestCase):
    def test_starting_shop_uses_the_roster_not_just_research(self):
        vfs=RulesFixture('red','{"unlock" costs 1 position 0 1}',dict(
            settings='(define "unit" {button "inf1"} {content "mp/red/rifle"} {cost 9})',
            inf_red='{"mp/red/rifle" {cp 1} {cost 8}}',
            units_red='{"starter" ("unit" side(red))} {"unlock" ("unit" side(red))}'
                      '{"bot" ("unit" side(red)) {not_for_player_sale 1}}'
                      '{"private" ("unit" side(red)) {not_for_sale 1}}'))
        rules=catalog(vfs,dict(army='red',enemyArmy='blue'))
        b=Builder(SimpleNamespace(info={'army':'red'},army=Army()),rules)
        self.assertEqual(set(b.units),{'starter','unlock'})
        self.assertEqual(b.known() & b.units.keys(),{'starter'})

    def test_unregistered_crew_use_no_other_era_or_faction_price(self):
        from catalog import faction_rules
        from unit_pricing import UnitTable
        vfs=RulesFixture('red','',dict(
            settings='(define "crew" {cp 2}{cost %cost})'
                     '(define "vehicle" {content "* mp/%side/%period/%crew"} {squad_cost_factor 1})',
            inf_red='{"mp/red/year1/driver" ("crew" side(red) cost(8))}'
                    '{"mp/blue/year3/driver" ("crew" side(blue) cost(11))}',
            units_red='{"truck" ("vehicle" side(red) period(year3) cp(6) crew(driver:2)) {cost 70}}'))
        def units():
            return faction_rules(vfs,'red',UnitTable(vfs.merged('')))[0]
        self.assertNotIn('truck',units())
        vfs.files['set/breed/mp/red/year3/driver.set']='{breed {tags "crew"}}'
        truck=units()['truck']
        self.assertEqual((truck['mp'],truck['cp']),('70',6))
        self.assertEqual(truck['crew'],['mp/red/year3/driver']*2)
        self.assertEqual(truck['crew_cost'],['0','0'])
        vfs.definitions['inf_red']+='{"mp/red/year3/driver" ("crew" side(red) cost(15))}'
        self.assertEqual((units()['truck']['mp'],units()['truck']['cp']),('100',10))
        vfs.definitions['inf_red']+='{"mp/red/year3/driver" ("crew" side(red) cost(unsupported))}'
        self.assertNotIn('truck',units())

    def test_price_inheritance_override_and_single_final_rounding(self):
        from catalog import faction_rules
        from unit_pricing import UnitTable
        text='''
            (define "base" {squad_cost_factor %scale}{round_multiple %step})
            (define "team" ("base" scale(%rate) step(5)) {content "* mp/red/crew:2"})
            {"mp/red/crew" {cost 3.2} {cp 1.125}}
            {"up" ("team" side(red) rate(1) cp(1)) {cost 70}}
            {"override" ("team" side(red) rate(1.5) cp(1)) {cost 70} {round_multiple 7}}
            {"exact" ("team" side(red) rate(0) cp(1)) {cost 70}}
            {"fraction" ("team" side(red) rate(0.5) cp(1)) {cost 70} {round_multiple 0}}
            {"bad" ("team" side(red) rate(1)) {cost 70} {round_multiple %bad}}
        '''
        vfs=RulesFixture('red','',{})
        units=faction_rules(vfs,'red',UnitTable(text))[0]
        self.assertEqual({k:u['mp'] for k,u in units.items()},
                         dict(up='80',override='84',exact='70',fraction='73.2'))
        self.assertEqual(units['up']['cp'],3.25)
        self.assertEqual(units['fraction']['crew_cost'],['1.60','1.60'])

    def test_economy_keeps_human_rate_separate(self):
        result=economy(RULES)
        self.assertEqual((result['total'],result['caps'],result['ammo_rate']),
                         (99999,[50,70,90,110,130],'0.5'))
        self.assertIsNone(economy(RULES.replace('{Weight 0.5 AP}',''))['ammo_rate'])

    def test_conversion_prices_and_crewless_actions(self):
        vfs=RulesFixture('csa','''
            {tech "radio" requires "" costs 5 position 6.5 24.5}
            {"team(csa)" requires "" costs 1 position 2.6 2}
            {"smoke" requires "radio" costs 0 position 7.4 23.6}
            {"blank" requires "" costs 0 position 0 1}
            {"conquest_blank" requires "" costs 0 position 0 4}
            {"undeclared" requires "" costs 0 position 0 3}
            {"unknown(csa)" requires "" costs 1 position 1 2}
        ''',dict(settings='''
            (define "squad_weaponteam_conquest" {squad_cost_factor 1} {content "mp/%side/%period/%c1 mp/%side/%period/%c2"} {cost %cost})
            (define "offmap_support" {content "%vehicle ( mp/%side/%period/%crew )"})
        ''',inf_csa='''
            (define "gunner" {cp 1})
            {"mp/csa/era1960/m60" ("gunner" side(csa)) {cost 5.0}}
        ''',units_csa='''
            ("squad_weaponteam_conquest" side(csa) period(era1960) name(team) c1(m60:2) c2(m60:0) cost(75))
            ("squad_weaponteam_conquest" side(csa) period(era1960) name(unknown) c1(m60:1) c2(missing:1) cost(75))
            {"smoke" ("offmap_support" side(csa) cp(0) vehicle(howitzer) crew(gunner:0)) {cost 2}{action "airstrike:smoke"}}
            {"blank" ("offmap_support" side(csa) cp(0) vehicle(howitzer) crew(gunner:0)) {cost 2}}
        '''))
        result=catalog(vfs,dict(army='csa',enemyArmy='sov'))
        faction=result['factions']['csa']
        team=faction['units']['team(csa)']
        self.assertEqual((team['mp'],team['cp'],team['crew_cost']),('85',2,['5.0','5.0']))
        self.assertEqual(faction['units']['smoke']['mp'],'2')
        self.assertNotIn('smoke',result['captures'])
        draft=Builder(SimpleNamespace(info={'army':'csa'},army=Army()),result)
        self.assertNotIn('smoke',draft.units)
        self.assertIn('smoke',draft.unavailable)
        self.assertEqual(faction['skipped'],['blank','undeclared','unknown(csa)'])

    def test_coalition_side_and_offsets(self):
        vfs=RulesFixture('allies','''
            (include "unit_research_eng.inc")
            (define "research_brit"
                {"team(pol)" requires "" costs 2 position (+ 3 %column) (+ 8 %row)}
                {"carrier" requires "" costs 0 position (+ 1 %column) (+ 2 %row)}
            )
            ("research_brit" column(0) row(52))
        ''',dict(settings_inf='(define "soldier" {cp 1})',settings='''
            (define "squad2_team" {squad_cost_factor 1} {content "mp/%side2/%period/%c1"})
            (define "vehicle" {squad_cost_factor 1} {content "* ( mp/%side/%period/%crew )"})
        ''',inf_eng='''
            {"mp/pol/late/rifle" ("soldier" side(eng) cost(9))}
            {"mp/can/late/driver" ("soldier" side(eng) cost(5))}
        ''',units_eng='''
            ("squad2_team" side2(pol) tag(eng) period(late) name(team) c1(rifle:2))
            {"carrier" ("vehicle" side(can) coalition(enus eng) period(late) crew(driver:2) cp(4)) {cost 200}}
        '''))
        faction=catalog(vfs,dict(army='allies',enemyArmy='axis'))['factions']['allies']
        self.assertEqual(faction['tech']['team(pol)']['pos'],[3,60])
        self.assertEqual(faction['units']['team(pol)']['crew'],['mp/pol/late/rifle']*2)
        vehicle=faction['units']['carrier']
        self.assertEqual((vehicle['cp'],vehicle['mp']),(6,'210'))

    def test_mace_build_tech_officer_and_mixed_case_support(self):
        vfs=RulesFixture('jap','''
            {"build" requires "" costs 1 position 1 1}
            {"officer(jap)" requires "" costs 0 position 2 1}
            {"recon_ii" requires "build" costs 1 position 3 1}
        ''',dict(settings_inf='(define "officer" {cp -5})',
                 settings='(define "squad_one" {squad_cost_factor 1} {content "mp/%side/%period/%c1"})',
                 inf_jap='{"mp/jap/late/leader" ("officer" side(jap) cost(500.0))}',
                 units_jap='''
            ("squad_one" side(jap) period(late) name(officer) c1(leader))
            {"build" ("emplacement_buildable" side(jap) crew(worker:0) action(build)) {cost 350}}
            {"recon_II" ("squad_vehicle" side(jap) vehicle(plane_II) cp(8)) {cost_sp 1}}
        '''))
        cp={}
        faction=catalog(vfs,dict(army='jap',enemyArmy='usa'),cp)['factions']['jap']
        self.assertTrue(faction['tech']['build']['upgrade'])
        self.assertNotIn('build',faction['units'])
        self.assertEqual(cp['jap']['officer(jap)'],-5)
        self.assertEqual(faction['units']['recon_ii']['vehicle'],'plane_II')
        self.assertEqual(cp['jap']['recon_ii'],8)


@skipUnless(os.getenv('JC_PARSER_GAME_ROOT'),'requires local game and Workshop examples')
class InstalledModParserTests(TestCase):
    def test_vanilla_vehicle_prices(self):
        vfs=Resources(Path(os.environ['JC_PARSER_GAME_ROOT']),None,menu='create')
        self.addCleanup(vfs.close)
        all_units={}
        catalog(vfs,dict(army='ger',enemyArmy='rus'),host_units=all_units)
        for name,mp in [('bmw_r71','80'),('kfz15','90'),('kubelwagen','25'),('37mm_pak36','200')]:
            self.assertEqual(all_units['ger'][name]['mp'],mp,name)
        self.assertEqual(all_units['usa']['m18_hellcat_late']['mp'],'690')

    def load(self,mod,side):
        vfs=Resources(Path(os.environ['JC_PARSER_GAME_ROOT']),f'"mod_{mod}"',menu='create')
        try:
            return catalog(vfs,dict(army=side,enemyArmy='unused'))
        finally:
            vfs.close()

    def test_domino_effect(self):
        data=self.load('3665969499','csa')
        self.assertEqual(data['economy']['caps'],[50,70,90,110,130])
        self.assertTrue({'csa','sov','pol','prc'}<=data['factions'].keys())
        self.assertNotIn('frg',data['factions'])
        units=data['factions']['csa']['units']
        team=units['deploy_m60_con(csa)']
        self.assertEqual((team['mp'],team['cp']),('85',2))
        self.assertEqual((units['m192']['crew'],units['m192']['mp'],units['m192']['cp']),([],'600',8))
        self.assertIn('m192',data['captures'])

    def test_valour(self):
        factions=self.load('2537987794','enus')['factions']
        squad=factions['enus']['units']['squad_carrier_late_con(pol)']
        self.assertEqual((squad['mp'],squad['cp'],len(squad['vehicles'])),('406',24,3))
        self.assertEqual(factions['allies']['tech']['squad_scott_late(uk)']['pos'],[3,60])

    def test_mace(self):
        faction=self.load('2905667604','jap')['factions']['jap']
        self.assertEqual(faction['units']['single_officer(jap)']['cp'],-5)
        command=faction['units']['squad_officer_shi_ki_con']
        self.assertEqual((command['cp'],command['mp']),(16+3-39,'1700'))
        self.assertEqual(faction['units']['conquest_ki_46_ii']['sp'],'1')
        self.assertTrue(faction['tech']['dummy_build_3']['upgrade'])

    def test_hearts_of_conquest(self):
        # Its campaign manager owns the save. Test its loose settings directly
        # without mounting the mod as a Joint Command campaign.
        root=Path(os.environ['JC_PARSER_GAME_ROOT'])
        path=root.parents[1]/'workshop/content/400750/3864839687/resource'/DC/'resources_standard.set'
        text='\n'.join(line.partition(';')[0] for line in path.read_text('latin1').splitlines())
        rules=economy(text)
        self.assertEqual(rules['caps'],[99999]*5)
        self.assertEqual(rules['total'],99999)
        with self.assertRaisesRegex(ValueError,'separate campaign manager'):
            self.load('3864839687','ger')
