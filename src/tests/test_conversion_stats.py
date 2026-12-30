from types import SimpleNamespace
from unittest import TestCase

from equipment import Equipment
from specifications import SoldierStats


def resources(entries,names=None):
    return SimpleNamespace(files={key:(1,) for key in entries},read=entries.__getitem__,
                           names=lambda:names or {})


class ConversionStatsTests(TestCase):
    def test_included_perks_and_ability_multipliers_are_scoped(self):
        stats=SoldierStats(resources({
            'set/breed/presets/perks/base.inc':b'(define "body" {"health" "100%"})',
            'set/breed/custom/unit.inc':b'''
                (include "rank.inc")
                (define "body" {"health" "%hp"} {"stamina" "%st"} {"speed" %speed})
                (define "skills" {"archery" lvl_%a} {"melee" lvl_%m})
            ''',
            'set/breed/custom/rank.inc':b'''
                (include "unit.inc")
                (define "recruit" ("vet_mp" args 0 4 12))
            ''',
            'set/ability/stamina.set':b'''
                ; (include "unused.inc")
                (include "scale.inc") ("scale")
            ''',
            'set/ability/scale.inc':b'(define "scale" {level "100%" 0.35})',
            'set/ability/skill_archery.set':b'{level "lvl_3" {stand {accuracy 0.84}}}',
        }))
        data=r'''(include "\set\breed\custom\unit.inc")
            {perks ("body" hp(125%) st(100%) speed(0.85)) ("skills" a(3) m(2))}
            {veterancy ("recruit")}'''
        rows=stats.rows(data,data,set())
        self.assertIn(('  HP','250','—'),rows)
        self.assertIn(('  Stamina','35','—'),rows)
        self.assertIn(('  Speed','0.85',''),rows)
        self.assertIn(('  Archery','3','0.84'),rows)
        self.assertIn(('  Melee','2','—'),rows)
        self.assertIn(('Veterancy','1 (0.0 / 4.0 XP)',''),rows)
        self.assertEqual(stats.values('("body")')['health'],'100%')

    def test_localized_unloaded_weapon_and_filled_supply(self):
        files=resources({
            'set/stuff/arms/variant':b'{from "blade"}',
            'set/stuff/arms/blade.pattern':b'{tag "weapon melee"} {entity "short_blade"}',
            'set/stuff/tools/kit':b'{item {filling "drug" 50}}'
        },{'variant':'Short sword','bolt':'Bolts','kit':'Medical kit'})
        data='{item "variant weapon"} {item "bolt ammo" 20} {item "kit" 3 filled}'
        rows=SoldierStats(files).rows(data,data,set())
        self.assertIn(('Weapon','Short sword',''),rows)
        self.assertIn(('  Ammo','Bolts × 20',''),rows)
        self.assertIn(('  Item','Medical kit × 3',''),rows)
        equipment=Equipment(files,files.names())
        self.assertEqual(equipment.entity('variant weapon'),'short_blade')
        self.assertIn(('Contents','drug × 50',''),equipment.rows('kit',set()))

    def test_nested_accuracy_and_multiplayer_overrides(self):
        files=resources({
            'set/stuff/arms/.presets':br'''
                (include "\set\custom\accuracy.inc")
                (define "load" {speed (* 0.5 %s)} {rechargeTime 12} {range 85 85})
            ''',
            'set/custom/accuracy.inc':b'''
                (define "curve" {radiusTable {0 0} {100 (* 2 %spread)}})
                (define "precise" ("curve" spread(1.5)))
            ''',
            'set/stuff/arms/base.pattern':b'{radiusTable {0 0} {100 10}}',
            'set/stuff/arms/carbine':b'''
                {from "pattern base" {filling "ball ammo" 1}
                 {healthDamage 210} (mod not "mp" ("load" s(10)) {healthDamage 100})
                 ("load" s(220)) ("precise")}
            '''
        })
        rows=Equipment(files,{'ball':'Round ball'}).rows('carbine',set())
        self.assertIn(('Calibre','Round ball',''),rows)
        self.assertIn(('Health Damage','210.0 HP',''),rows)
        self.assertIn(('Muzzle Speed','110 m/s',''),rows)
        self.assertIn(('Maximum Range','85 m',''),rows)
        self.assertIn(('Reload Time','12 s',''),rows)
        self.assertIn(('  Spread',('0.75 m','1.50 m','3.00 m'),''),rows)

    def test_melee_proxy_does_not_advertise_dummy_ammo(self):
        files=resources({
            'set/stuff/arms/sword':b'{from "blade" {mass 2}}',
            'set/stuff/arms/blade.pattern':b'''
                {tag "weapon melee_type"} {filling "dummy ammo" 999}
                {range 1} {speed 25} {radiusTable {0 0} {100 3}}
            '''
        })
        self.assertEqual(Equipment(files,{}).rows('sword',set()),
                         [('Maximum Range','1 m',''),('Weight','2 kg','')])
