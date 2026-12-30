import json
import tkinter as tk
import unittest
from types import SimpleNamespace

from ally_roster import CaptureList, decode, decode_unlocks, deployment, groups, unlocked
from capacity import online_rules


class AllyRosterTests(unittest.TestCase):
    def test_modded_stages_and_shared_squads(self):
        rules=online_rules(dict(economy=dict(caps=[41,64,78,90,110],total=420),
                                factions={'a':{'units':{'scout':{'cp':3}}},
                                          'b':{'units':{'truck':{'cp':5}}}}))
        army=SimpleNamespace(rows=[('scout',1,'a'),('truck',3,'b'),('truck',3,'c'),
                                   ('scout',0,'reserve'),('captured',4,'d')])
        data=deployment(SimpleNamespace(army=army))
        rows=decode(json.loads(json.dumps(data)))
        self.assertEqual(rows,data)
        self.assertEqual([s[0] for s in groups(rows,rules,'a',{})],['I','III','IV','Reserve'])
        save=SimpleNamespace(info={'unlockedResearch':'{"reinforcement_stage_2"} {"reinforcement_stage_5"}'})
        visible=decode_unlocks(json.loads(json.dumps(unlocked(save))))
        self.assertEqual(visible,(2,5))
        self.assertEqual(decode_unlocks([True,0,6,'3']),())
        stages=list(groups(rows,rules,'a',{},visible))
        self.assertEqual([s[1] for s in stages],['3/20.5','0/32','10/39','0+?/45','0/55','1 unit'])
        self.assertEqual(len(stages[2][2]),2)
        self.assertEqual(stages[-1][2],[('scout',{'cp':3})])
        self.assertEqual(decode([]),())

    def test_reserve_captures_without_catalog_entries(self):
        rules={'economy':{'caps':[30]},'factions':{}}
        army=SimpleNamespace(rows=[('captured_gun',0,str(i)) for i in range(21)])
        rows=decode(json.loads(json.dumps(deployment(SimpleNamespace(army=army)))))
        stage,reserve=groups(rows,rules,'a',{})
        self.assertEqual(stage,('I','0/30',[]))
        self.assertEqual(reserve,('Reserve','21 units',[('captured_gun',{})]*21))

    def test_invalid_preview_ignored(self):
        for rows in (None,{},['ab'],[[{},2]],[['x',True]],[['x',-1]],[['x',7]],
                     [['x',1]]*1025,[['x'*161,1]]):
            self.assertIsNone(decode(rows))


class CaptureListTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.root.geometry('620x220')
        self.root.update_idletasks()
        self.names={f'gun_{i}':f'Field gun Mk {i}' for i in range(27)}
        files=SimpleNamespace(names=lambda:self.names,icon=lambda key:(key,),
                              read=lambda path:b'P6\n1 1\n255\nabc')
        self.app=SimpleNamespace(u=int,font=lambda *args:'TkDefaultFont',resources=files,
                                 rules={'factions':{}},host_units={})

    def captures(self,items):
        grid=CaptureList(self.root,self.app,items)
        grid.pack(fill='x')
        self.root.update_idletasks()
        # Force child layout while the test window stays withdrawn.
        grid.c.pack_configure(fill='both',expand=True)
        self.root.update_idletasks()
        return grid

    def check_hover(self,grid,index):
        c=grid.c
        x,y,key,_=grid.tiles[index]
        position=int(y+20-c.canvasy(0))
        self.assertTrue(0<=position<c.winfo_height())
        self.assertIsNotNone(grid.photos[key])
        grid.hover(SimpleNamespace(x=x+20,y=position))
        tips=[c.itemcget(item,'text') for item in c.find_withtag('tip') if c.type(item)=='text']
        self.assertEqual(tips,[self.names[key]])

    def test_scroll_to_last_capture_and_hover_after_scroll(self):
        grid=self.captures([(key,1) for key in self.names])
        self.assertEqual([tile[2] for tile in grid.tiles],list(self.names))
        self.assertGreater(grid.total,grid.height)
        self.assertTrue(grid.bar.winfo_manager())
        self.check_hover(grid,0)
        for _ in range(len(grid.tiles)):
            if grid.c.yview()[1]>=1:
                break
            grid.wheel(SimpleNamespace(delta=-120))
        self.assertGreater(grid.c.canvasy(0),0)
        self.assertEqual(grid.c.yview()[1],1)
        self.assertFalse(grid.c.find_withtag('tip'))
        self.check_hover(grid,-1)

    def test_leave_clears_hover_and_allows_same_capture_again(self):
        grid=self.captures([('gun_1',2)])
        self.assertFalse(grid.bar.winfo_manager())
        self.assertEqual(len(grid.tiles),1)
        badge,=grid.c.find_withtag('quantity')
        self.assertEqual(grid.c.itemcget(badge,'text'),'×2')
        self.check_hover(grid,0)
        self.assertTrue(grid.c.bind('<Leave>'))
        grid.hide()
        self.assertFalse(grid.c.find_withtag('tip'))
        self.assertIsNone(grid.hovered)
        self.check_hover(grid,0)
