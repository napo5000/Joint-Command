"""Army-only editor. The strategic game and lobby stay with the host."""
from decimal import Decimal
from collections import OrderedDict
from reinforcements import Reinforcements
from threading import Thread
import re
import time
import tkinter as tk
from tkinter import messagebox, simpledialog
from PIL import Image, ImageTk, ImageEnhance
from game_backdrop import soften
from menu_motion import DURATION
from army_builder import Builder, label, amount
from capacity import display_points
from conquest import HEX, DEAD
from specifications import SoldierStats, WEAPONS
import math
from goh_ui import ui_sound,Skin, Surface, DC, WHITE, GOLD, GRAY, EDGE, RED, ACTION, CARD, BODY

STAGES=['Reserve','I','II','III','IV','V','★']
PANELS={'store':(50,1453,7),'army':(1520,1453,7),'stage':(2990,800,4)}
VIEWS={('single_officer(ger)',None):'Army_Preparation (3)',
       ('single_officer(ger)',0):'Army_Preparation (3)',
       ('squad_sicherung_con(ger)',None):'Army_Preparation (1)',
       ('squad_sicherung_con(ger)',0):'Stages_and_Catalog (2)',
       ('80mm_sgrw34_mortar_barrage',None):'Support_Mortar_Staged',
       ('80mm_sgrw34_mortar_barrage',0):'Support_Mortar_Staged'}
SPRITES={'mp':(1312,300,1335,326),'rp':(1468,300,1488,326),
         'sp':(1383,300,1407,326),'cp':(2938,300,2959,326),'ap':(2815,300,2835,326)}


def warm_builder(root):
    # No Tk or GL work here. Imports and the first WAV decode can run while
    # the editor prepares its static background.
    from goh_ui import sound_samples
    sound_samples(root,'ui_click')
    import equipment
    import preview3d


def unit_members(files,unit,ids,parts,member):
    lines=list(unit['crew'])
    for pos,vehicle in unit['vehicles']:
        lines.insert(pos,vehicle)
    for i,name in enumerate(lines):
        breed='set/breed/'+name+'.set'
        data=files.read(breed).decode('latin1') if breed in files.files else ''
        def field(tag,default):
            match=re.search(r'\{'+tag+r'\s+"([^"]+)"',data)
            return match[1] if match else default
        role=field('icon','car' if not name.startswith('mp/') else 'rifle')
        dead=i<len(ids) and ids[i]==DEAD
        subject=None
        if not dead and (not unit['vehicle'] or member==i or member is None and not name.startswith('mp/')):
            hat=re.search(r'\{head\s+"?([\w.-]+)',data)
            inventory=data
            if i<len(ids):
                inventory=next((part for part in parts if part.startswith('{Inventory '+ids[i]+' ')),data)
            gear=re.findall(r'\{item "([^"]+)"([^}]*)\}',inventory)
            weapon=next((item.lower() for item,attrs in gear if 'filled' in attrs),'')
            if not weapon and inventory!=data:
                defaults=re.findall(r'\{item "([^"]+)" filled',data)
                weapon=next((item.lower() for item,_ in gear if item in defaults),'')
            hands=re.search(r'\{in_hands\s+(\d+)',inventory)
            stowed=bool(hands and int(hands[1])<len(gear) and gear[int(hands[1])][0]=='binocular')
            clip=('idle/empty/idle_empty_02' if stowed or not weapon else
                  'stand_fire_rifle' if role in ('rifle','autorifle','rifleman') else
                  'stand_fire_gun' if role in ('smg','smg2','smgunner') else 'stand_idle_gun_01')
            subject=((True,field('skin','').lower(),hat[1].lower() if hat else '',weapon,clip,stowed)
                            if name.startswith('mp/') else (False,name.lower()))
        yield i,name,role,field('portrait','default'),data,dead,subject


def focus_item(subjects,slot,part):
    if slot is not None and subjects[slot][0]:
        return subjects[slot][part+1]
    return ''


class Planner(tk.Toplevel):
    def __init__(self,owner,local,rules,files,testing=False):
        from menu_warmup import take
        prepared=take(owner,('Build Army',id(files)))
        if prepared:
            files._names=prepared.files.names()
            prepared.files.close()
            prepared.files=files
        else:
            Thread(target=warm_builder,args=(files.layers[0],),daemon=True).start()
        self.testing=testing
        self.saved_version=0
        self.save_job=None
        self.model=Builder(local,rules,testing)
        self.names={key.lower():value for key,value in files.names().items()}
        self.skin=prepared or Skin(files)
        self.soldier_stats=SoldierStats(files)
        self.equipment=None
        self.spec_rows=[]
        self.collapsed=set()
        self.transition=None
        self.focus_slot=None
        self.warm_key=self.warm_job=self.warm_expiry=None
        self.viewer=None
        self.frame_key=self.model_image=self.picks=None
        self.drag_photo=None
        self.store=Reinforcements()
        self.card_tops={}
        self.tooltip_size=max(18,round(owner.base_scale*17))
        self.hover_until=0
        self.subjects=None
        self.reset_camera()
        self.animate_job=None
        self.preview_visible=False
        self.preview_error=''
        self.files=files
        self.owner=owner
        self.share_panel=None
        self.rules_id=owner.rules_id
        super().__init__(owner,bg='black')
        self.withdraw()
        self.title('Joint Command   ·   Build Army')
        from goh_window import army_geometry
        width,height,x,y=army_geometry(owner)
        self.initial_size=width,height
        self.last_size=self.initial_size
        self.min_units=min(width//16,56)
        self.minsize(self.min_units*16,self.min_units*9)
        self.aspect(16,9,16,9)
        self.resizable(True,True)
        self.geometry(f'{width}x{height}+{x}+{y}')
        self.area=tk.Canvas(self,bg='black',highlightthickness=0)
        self.area.place(x=0,y=0,relwidth=1,relheight=1)
        self.images=OrderedDict()
        self.base=None
        self.stage=1
        self.support=False
        self.selected=(None,None)
        self.member=None
        self.focus_part=self.hover_id=0
        self.query=''
        self.offset=dict.fromkeys([*PANELS,'members','tree','horizontal'],0)
        self.pending=None
        self.drag=None
        self.notice=''
        self.jobs=None
        self.sizing=False
        self.resize_preview=self.reveal_job=None
        self.reflow=None
        self.tree_canvas=None
        self.nodes={}
        self.node_job=None
        self.patches={}
        self.scroll_job=None
        self.scroll_until=0
        self.dirty=set()
        self.hits=[]
        self.protocol('WM_DELETE_WINDOW',self.cancel)
        self.bind('<Escape>',lambda e:self.cancel())
        self.bind('<Control-z>',lambda e:self.safe(self.undo) if self.pending is None and self.share_panel is None else None)
        self.bind('<Control-f>',lambda e:self.search() if self.pending is None and self.share_panel is None else None)
        self.area.bind('<Configure>',self.resize)
        self.area.bind('<Button-1>',self.press)
        self.area.bind('<Double-Button-1>',lambda e:self.press(e,True))
        self.area.bind('<ButtonRelease-1>',self.drop)
        self.area.bind('<Motion>',self.hover)
        self.area.bind('<Leave>',lambda e:self.stop_hover())
        self.area.bind('<B1-Motion>',self.dragging)
        self.area.bind('<MouseWheel>',self.wheel)
        self.area.bind('<Button-3>',self.start_pan)
        self.area.bind('<B3-Motion>',self.dragging)
        self.area.bind('<ButtonRelease-3>',self.drop)
        self.update_idletasks()
        self.refresh()
        self.deiconify()
        self.update_idletasks()
        from army_window import constrain
        self.remove_constraint=constrain(self)
        if getattr(owner,'sandbox',False):
            owner.attributes('-disabled',True)
        else:
            self.grab_set()
        self.focus_set()

    def destroy(self):
        self.store.stop(self)
        self.store=None
        if getattr(self,'remove_constraint',None):
            self.remove_constraint()
            self.remove_constraint=None
        if getattr(self.owner,'sandbox',False):
            self.owner.attributes('-disabled',False)
        if self.jobs:
            self.after_cancel(self.jobs)
        for job in (self.warm_job,self.warm_expiry,self.save_job,self.reflow,self.reveal_job,self.animate_job,self.scroll_job,self.node_job):
            if job:
                self.after_cancel(job)
        self.skin.close()
        if self.viewer:
            self.viewer.close()
        super().destroy()
        # Hit actions and the model can otherwise keep full-size frames alive
        # until Python collects the last callback cycle.
        self.hits.clear()
        self.nodes.clear()
        self.patches.clear()
        self.images.clear()
        self.base=self.a=self.frame=self.interim=self.rotation=self.loading_tile=None
        self.model_image=self.picks=self.drag_photo=self.viewer=None

    def resize(self,event):
        # Keyboard snapping and explicit geometry changes can bypass WM_SIZING.
        w,h=event.width,event.height
        if min(w,h)>1 and w*9!=h*16 and self.state()=='normal':
            from goh_window import fit_army
            if h==self.last_size[1]:
                h=round(w*9/16)
            elif w==self.last_size[0]:
                w=round(h*16/9)
            w,h=fit_army(w,h)
            self.geometry(f'{w}x{h}')
            return
        self.last_size=w,h
        if self.resize_preview and self.resize_preview.overlay:
            if not self.sizing:
                self.finish_resize()
            return
        if hasattr(self,'frame') and self.frame.width()==event.width and self.frame.height()==event.height:
            return
        if self.jobs:
            self.after_cancel(self.jobs)
        if hasattr(self,'frame') and not self.reflow:
            self.reflow=self.after(12,self.resize_frame)
        self.jobs=self.after(180,self.finish_resize)

    def finish_resize(self):
        if self.jobs:
            self.after_cancel(self.jobs)
        self.jobs=self.after_idle(self.apply_size)

    def apply_size(self):
        self.jobs=None
        if self.sizing:
            return
        try:
            if (self.frame.width(),self.frame.height())!=(self.area.winfo_width(),self.area.winfo_height()):
                self.refresh()
        finally:
            if self.resize_preview and self.resize_preview.overlay and not self.reveal_job:
                self.reveal_job=self.after_idle(self.reveal_size)

    def reveal_size(self):
        self.reveal_job=None
        if self.sizing:
            return
        # Keep the old frame covering placeholders until visible tiles are ready.
        if self.node_job or (self.store.job and any(item for _,item in self.store.pending)):
            self.reveal_job=self.after(8,self.reveal_size)
        else:
            self.resize_preview.close()

    def resize_frame(self):
        self.reflow=None
        w,h=self.area.winfo_width(),self.area.winfo_height()
        scale=min(w/3840,h/2160)
        if scale==self.scale or scale<=0:
            return
        size=round(scale*3840),round(scale*2160)
        fast=self.a.img.resize(size,Image.Resampling.NEAREST)
        if self.pending is None:
            self.store.resize_preview(self,fast,scale)
        self.interim=ImageTk.PhotoImage(fast,master=self)
        self.area.delete('resize')
        self.area.create_image(w//2,h//2,image=self.interim,tags='resize')
        if self.tree_canvas:
            self.tree_canvas.place_configure(x=(w-size[0])//2+round(305*scale),y=(h-size[1])//2+round(179*scale),
                width=round(3195*scale),height=round(1858*scale))

    def safe(self,fn):
        self.notice=''
        try:
            fn()
        except (ValueError,OSError) as exc:
            self.notice=str(exc)
            self.refresh()

    def title_for(self,key):
        if key.startswith('reinforcement_stage_'):
            return 'Call-in Stage '+key.split('_')[-1]
        if key.startswith('defense_level_') and key[-1] in '123':
            return ['Small','Medium','Large'][int(key[-1])-1]+' Defenses'
        return self.names.get(key.lower()) or label(key)

    def backdrop(self):
        a=Surface(self.skin,self.scale)
        # The blurred scenery only shows through the gutters. Filter it at
        # reduced resolution, leaving text and panel textures at native size.
        scene=self.skin.asset('pages/main/1video_bkg.dds')
        if scene:
            size=(min(a.img.width,1280),min(a.img.height,720))
            scene=scene.convert('RGB').resize(size,Image.Resampling.BILINEAR)
            a.picture(ImageEnhance.Brightness(soften(scene)).enhance(.43),0,0,3840,2160)
        ref=self.skin.capture('Army_Preparation (2)')
        if ref:
            a.picture(ref.crop((0,1278,3840,2045)),0,1278,3840,767)
            # Cover the captured cursor using the adjacent empty material.
            a.picture(ref.crop((2375,1390,2415,1440)),2335,1390,40,50)
            a.picture(ref.crop((0,263,3840,1217)),0,263,3840,954)
            for x,w,_ in PANELS.values():
                a.picture(ref.crop((1780,292,2300,339)),x+17,292,w-34,47)
            a.picture(ref.crop((1525,347,2968,1209)),55,347,1443,862)
            for x in (55,1525,2995):
                width=788 if x==2995 else 1443
                src=1525 if x==55 else x
                a.picture(ref.crop((src,795,src+width,875)),x,697,width,80)
            for x,w in ((50,1453),(1520,1453),(2990,800)):
                a.picture(ref.crop((2880,380,2910,1209)),x+w-35,350,30,858)
        # All dynamic text and controls are painted after the material layers.
        b=a
        for x,w in ((50,1453),(1520,1453),(2990,800)):
            if not ref:
                b.rect(x,267,w,947,'#181613',EDGE)
            b.rect(x,267,w,947,None,EDGE)
        if not ref:
            for x,w in ((50,643),(710,2263),(2990,800)):
                b.rect(x,1284,w,755,'#181613',EDGE)
            b.text(3390,1330,'Specifications',21,WHITE,BODY,'c')
        b.rect(46,22,3748,222,'#171615',EDGE)
        info=self.model.info
        b.text(92,109,'OPERATION DAY: '+str(int(info.get('playedGames',0))+1),31,GOLD,ACTION)
        b.text(92,165,info['army'].upper(),21)
        b.rect(363,99,3180,68,'#631917',EDGE)
        b.rect(363,99,577,68,'#435365',EDGE)
        for x,k in ((437,'army'),(3470,'enemyArmy')):
            side=info.get(k,'')
            icon=self.skin.asset(DC+'icon_'+side+'.tga')
            if icon:
                b.picture(icon,x-30,104,60,58)
            else:
                b.text(x,133,side.upper(),23,WHITE,BODY,'c')
        b.text(3655,134,'CLIENT',23,GRAY,BODY,'c')
        self.base=b.img

    def hit(self,x,y,w,h,name,fn,tip='',data=None):
        self.hits.append((x,y,w,h,name,fn,tip,data))

    def locate(self,e):
        return (e.x-self.left)/self.scale,(e.y-self.top)/self.scale

    def find(self,e):
        x,y=self.locate(e)
        return next((h for h in reversed(self.hits) if h[0]<=x<h[0]+h[2] and h[1]<=y<h[1]+h[3]),None)

    def action(self,x,y,w,name,fn,active=True,caption=None):
        a=self.a
        if active:
            a.rect(x,y,w,53,None,'#80603c')
            self.hit(x,y,w,53,name,fn)
        if isinstance(caption,tuple):
            price,currency=caption
            label=name.upper()+' ('+price
            width=self.skin.face(label,ACTION,max(8,a.u(26)),GOLD,a.u(w-51)).width
            left=x+(w-44-width/a.s)/2
            a.text(left,y+26,label,26,GOLD,ACTION,'l',w-51)
            self.icon(a,currency,left+width/a.s+4,y+26,25)
            a.text(left+width/a.s+33,y+26,')',26,GOLD,ACTION)
        else:
            a.text(x+w/2,y+26,(caption or name).upper(),26,GOLD if active else '#898583',ACTION,'c',w-8)

    def diamond(self,a,x,y):
        a.pen.polygon([(a.u(x+i),a.u(y+j)) for i,j in ((-8,0),(0,8),(8,0),(0,-8))],fill='#948e84')

    def icon(self,a,key,x,y,size=23):
        ref=self.skin.capture('Army_Preparation (2)')
        if ref:
            a.picture(ref.crop(SPRITES[key]),x,y-size/2,size,size)
        else:
            a.text(x,y,key.upper(),14)

    def research_over_budget(self,key):
        if self.pending is None:
            return Decimal(self.model.tech[key]['rp'])>Decimal(self.model.info['rp'])
        # The footer has already deducted every selected card.
        if key in self.pending:
            return self.remaining<0
        return Decimal(self.model.tech[key]['rp'])>self.remaining

    def card(self,key,locked,lit,kind,index):
        b=self.model
        spec=b.units.get(key,{})
        row=b.army.rows[index] if kind in ('army','stage') else None
        over_budget=kind=='tech' and self.research_over_budget(key)
        cache=(key,locked,lit,kind,row,over_budget,key in self.known)
        if cache in self.images:
            self.images.move_to_end(cache)
            return self.images[cache]
        art=spec.get('icon') or self.files.icon(key)
        path=art[0] if art else ''
        a=Surface(self.skin,self.scale,171,213,'#211f1e')
        pic=self.skin.asset(path) if path else None
        if pic:
            a.picture(pic,0,0,171,213)
        if kind=='army' and row[1]:
            a.img=ImageEnhance.Brightness(a.img.convert('L').convert('RGB')).enhance(.55)
        if locked or kind=='tech' and not lit and key not in self.known:
            muted=ImageEnhance.Color(a.img).enhance(.14)
            a.img.paste(Image.blend(muted,Image.new('RGB',a.img.size,'#272523'),.54))
        if locked:
            a.picture(self.skin.asset('scene/portrait_squad/locked.png'),0,0,171,213)
        if lit:
            a.rect(1,1,168,210,None,'#e4be79',4)
        a.text(85,19,self.title_for(key),17,WHITE,CARD,'c',149)
        if not pic:
            a.text(85,103,label(key),16,GRAY,BODY,'c',155)
        if kind=='tech':
            rp=b.tech[key]['rp']
            if key not in self.known and Decimal(rp):
                a.text(133,190,rp,20,RED if over_budget else WHITE,CARD,'r')
                self.icon(a,'rp',137,190)
        elif not locked:
            a.text(14,190,str(spec.get('cp','?')),19)
            self.icon(a,'cp',15+16*len(str(spec.get('cp','?'))),190,21)
            if row:
                ids=HEX.findall(row[2])
                a.text(155,190,f'{len(ids)-ids.count(DEAD)}/{len(ids)}',17,WHITE,BODY,'r')
                if row[1]:
                    a.rect(5,147,46,24,'#70542e',GOLD)
                    a.text(28,159,STAGES[row[1]],16,WHITE,BODY,'c')
            else:
                currency='sp' if 'sp' in spec else 'mp'
                a.text(129,190,spec[currency],19,WHITE,BODY,'r')
                self.icon(a,currency,133,190)
        # Pillow stores RGB pixels in four bytes. Evict a single stale tile
        # instead of flushing all visible cards when a large mod fills it.
        limit=max(36,min(180,(16<<20)//(4*a.img.width*a.img.height)))
        if len(self.images)>=limit:
            self.images.popitem(last=False)
        self.images[cache]=a.img
        return a.img

    def bar(self,kind,x,y,length,maximum,horizontal=False):
        self.limits[kind]=maximum
        if not maximum:
            return
        pos=(length-45)*self.offset[kind]/maximum
        a=self.a
        if horizontal:
            a.rect(x,y,length,5,'#534537')
            a.rect(x+pos,y-6,45,18,'#997549',EDGE)
            self.hit(x,y-14,length,35,'scroll',None,data=(kind,x,length,True))
        else:
            a.rect(x,y,5,length,'#534537')
            a.rect(x-7,y+pos,20,45,'#967344',EDGE)
            for n in range(4):
                a.rect(x-6,y+pos+9+8*n,17,2,'#604727')
            self.hit(x-18,y,40,length,'scroll',None,data=(kind,y,length,False))

    def grid(self,kind,scrolling=False):
        b=self.model
        x,w,cols=PANELS[kind]
        if kind=='store':
            self.store.layout(self,x,w,cols,scrolling)
            return
        entries=[(i,k) for i,(k,s,_) in enumerate(b.army.rows) if kind=='army' or s==self.stage]
        maximum=max(0,((len(entries)+cols-1)//cols)*237-860)
        off=self.offset[kind]=min(maximum,self.offset[kind])
        self.bar(kind,x+w-20,367,826,maximum)
        for j,(index,key) in enumerate(entries):
            cx=x+10+j%cols*195
            cy=368+j//cols*237-off
            start,end=max(cy,357),min(cy+213,1206)
            if start>=end:
                continue
            img=self.card(key,False,False,kind,index)
            if start!=cy or end!=cy+213:
                img=img.crop((0,self.a.u(start-cy),img.width,self.a.u(end-cy)))
            self.a.picture(img,cx,start,171,end-start)
            tip=self.title_for(key)
            self.card_tops[kind,index]=cy
            self.hit(cx,start,171,end-start,'card',None,tip,(kind,index))
        if not entries:
            lines={'army':['Place units here to recruit them as','a reserve'],
                   'stage':['Place recruited units in this stage','to call them in during combat']}[kind]
            for i,line in enumerate(lines):
                self.a.text(x+w/2,726+i*29,line,20,WHITE,BODY,'c',w-60)

    def header(self):
        a,b=self.a,self.model
        a.text(70,314,'Reinforcements',17,GRAY if self.support else WHITE,BODY,'l',226)
        self.diamond(a,315,314)
        a.text(350,314,'Support',17,WHITE if self.support else GRAY,BODY,'l',145)
        self.hit(60,285,245,60,'Reinforcements',lambda:self.tab(False))
        self.hit(335,285,175,60,'Support',lambda:self.tab(True))
        a.text(1537,314,'Veterans')
        for x in (1242,1372,2770):
            self.diamond(a,x,313)
        for x,key in ((1184,'mp'),(1314,'sp'),(1444,'rp'),(2712,'ap')):
            a.text(x-7,313,display_points(b.info[key]),28,WHITE,ACTION,'r',130 if key in ('mp','ap') else 53)
            self.icon(a,key,x,313,37)
        for x,stage in ((2918,None),(3735,self.stage)):
            cap=b.economy['total'] if stage is None else b.economy['special'] if stage==6 else b.economy['caps'][stage-1]
            used=str(b.used(stage))
            if any(k not in b.units and s!=6 and stage in (None,s) for k,s,_ in b.army.rows):
                used+='+?'
            a.text(x-7,313,used+'/'+display_points(cap),26,WHITE,ACTION,'r',124)
            self.icon(a,'cp',x,313,37)
        ref=self.skin.capture('Army_Preparation (2)')
        for i in range(1,7):
            x=3016+(i-1)*82
            locked=1<i<6 and 'reinforcement_stage_'+str(i) not in self.known
            if ref and (locked or i==6 and self.stage!=6):
                a.picture(ref.crop((3097,298,3151,331) if locked else (3427,298,3481,331)),x,298,54,33)
            else:
                a.rect(x,299,51,29,'#ac7a36' if self.stage==i else '#4e402f',GOLD if self.stage==i else EDGE)
                a.text(x+25,313,('*' if i==6 else STAGES[i]) if not locked else '-',20,WHITE,BODY,'c')
            self.hit(x-8,290,70,50,'Stage '+str(i),self.tree if locked else lambda s=i:self.target(s),
                     'Research this stage first' if locked else 'Support' if i==6 else 'Stage '+STAGES[i])


    def describe(self,key,kind,index):
        a,b=self.a,self.model
        unit=b.units.get(key)
        a.text(370,1330,self.title_for(key),20,WHITE,BODY,'c',590)
        if not unit:
            a.text(3030,1400,'Outside the current catalog')
            if b.army.rows[index][1]!=6:
                a.text(3030,1450,'Keep in reserve or release for no refund.')
                a.text(3030,1500,'Unknown CP is excluded from the total.')
            return
        count=len(unit['crew'])+len(unit['vehicles'])
        ids=HEX.findall(b.army.rows[index][2]) if kind!='store' else []
        self.spec_rows=[]
        members=[]
        subjects=[]
        self.positions=[]
        off=self.offset['members']=min(max(0,count-16),self.offset['members'])
        self.bar('members',670,1375,632,max(0,count-16))
        for i,name,role,portrait_name,data,dead,subject in unit_members(self.files,unit,ids,b.army.parts,self.member):
            if subject:
                self.positions.append(i)
                subjects.append(subject)
            art=self.skin.asset(DC+'icon_'+role+'.tga')
            portrait=self.skin.asset('scene/portrait/'+portrait_name+'.tga') if data else None
            title=self.names.get(name.lower(),label(name.split('/')[-1]))
            members.append((title,portrait,data,dead))
            if not off<=i<off+16:
                continue
            y=1378+(i-off)*40
            if self.member==i:
                a.rect(60,y,624,39,'#342e28')
            a.picture(art,68,y,54,38)
            a.text(132,y+19,title+('   Missing' if dead else ''),19,RED if dead else WHITE,BODY,'l',505)
            self.hit(66,y,586,39,'Member '+str(i),lambda pos=i:self.choose_member(pos))
        self.hit(64,1302,600,53,'Squad',lambda:self.choose_member(None))
        view=VIEWS.get((key,self.member))
        if subjects and (self.member is None or self.member in self.positions) and self.preview(tuple(subjects)):
            self.caption=members[self.member or 0][0].upper() if self.member is not None or len(members)==1 else ''
            if self.focus_part and (item:=focus_item(self.subjects,self.focus_slot,self.focus_part)):
                self.caption=WEAPONS.get(item,self.names.get(item,item.replace('_',' '))).upper()
            if self.frame_key:
                a.text(754,1955,self.caption,34,GOLD,ACTION,'l',1300)
            self.preview_visible=True
            self.hit(714,1289,2255,746,'preview',None,'Click to focus · Drag to orbit · Right-drag to pan · Wheel to zoom')
        elif view and len(self.files.layers)==1 and DEAD not in ids and (picture:=self.skin.capture(view)):
            a.picture(picture,714,1289,2255,746)
        else:
            art=unit.get('icon')
            default=self.skin.asset(art[0]) if art else None
            shown=members if self.member is None and not unit['vehicle'] else [members[self.member or 0]]
            step=min(455,2150/max(1,len(shown)))
            for i,(title,portrait,_,dead) in enumerate(shown):
                x=1840+step*(i-(len(shown)-1)/2)
                img=portrait or default
                if img:
                    w=min(step-10,475*img.width/img.height)
                    h=w*img.height/img.width
                    a.picture(img,x-w/2,1640-h/2,w,h)
                a.text(x,1930,title,18,RED if dead else GRAY,BODY,'c',step-10)
        if self.member is None and len(members)>1 and not unit['vehicle']:
            return
        pos=self.member or 0
        title,_,data,dead=members[pos]
        if data:
            inventory=data
            if pos<len(ids):
                inventory=next((part for part in b.army.parts if part.startswith('{Inventory '+ids[pos]+' ')),data)
            stats=self.soldier_stats.rows(data,inventory,self.collapsed,dead)
        else:
            cost='sp' if 'sp' in unit else 'mp'
            stats=[('Unit',title,''),('Recruitment',unit[cost]+' '+cost.upper(),''),
                   ('Command',str(unit['cp'])+' CP',''),('Crew',str(len(unit['crew'])),'')]
        if self.focus_part and self.preview_visible and (item:=focus_item(self.subjects,self.focus_slot,self.focus_part)):
            if self.equipment is None:
                from equipment import Equipment
                self.equipment=Equipment(self.files,self.names)
            stats=self.equipment.rows(item,self.collapsed)
        self.spec_rows=stats
        self.draw_specs()

    def draw_specs(self):
        from equipment import GROUPS
        a=self.a
        limit=max(0,len(self.spec_rows)-13)
        start=self.offset['specs']=min(limit,self.offset.get('specs',0))
        self.bar('specs',3760,1382,620,limit)
        for y in range(1380,2026,7):
            a.rect(3298,y,1,1,'#504437')
        for i,(name,value,extra) in enumerate(self.spec_rows[start:start+13]):
            y=1403+i*50
            if name=='Appearance':
                a.rect(3005,y-20,742,40,'#242220')
            group=name in ('Stats','Weapon Skills','Perks','Equipment')+GROUPS
            if group:
                x=3015
                points=[(x-6,y-7),(x+6,y),(x-6,y+7)] if name in self.collapsed else [(x-7,y-5),(x+7,y-5),(x,y+6)]
                a.pen.polygon([(a.u(px),a.u(py)) for px,py in points],fill='#958878')
                self.hit(3002,y-23,742,46,'spec-group',lambda n=name:self.toggle_group(n))
            a.text(3030 if group or name.startswith(' ') else 3008,y,name.strip(),17,'#bda788',BODY,'l',260)
            if isinstance(value,tuple):
                step=470//len(value)
                for j,cell in enumerate(value):
                    a.text(3305+step*j,y,cell,17,'#d3b993',BODY,'l',step-8)
            else:
                a.text(3305,y,value,17,'#d3b993',BODY,'l',136 if extra else 440)
            a.text(3455,y,extra,17,'#c5ad8d',BODY,'l',270)
            for x in range(3008,3740,7):
                a.rect(x,y+24,1,1,'#43382d')

    def toggle_group(self,name):
        self.collapsed.symmetric_difference_update({name})
        self.refresh()

    def camera_view(self):
        from preview3d import lineup
        target=lineup(len(self.subjects),self.focus_slot)
        if self.transition is None:
            return target
        start,previous=self.transition
        f=min(1,(time.monotonic()-start)/DURATION)
        if f>=1:
            self.transition=None
            return target
        # Interpolate camera distance, not the projected width of each soldier.
        return (previous[0]+(target[0]-previous[0])*f,1/((1-f)/previous[1]+f/target[1]))

    def preview(self,subjects):
        focus=self.positions.index(self.member) if self.member in self.positions else None
        if self.subjects!=subjects:
            self.focus_part=self.hover_id=0
            self.transition=None
            self.focus_slot=focus
            self.reset_camera()
            self.subjects=subjects
            self.preview_error=''
        elif focus!=self.focus_slot:
            previous=self.camera_view()
            if not self.focus_part:
                self.reset_camera()
            self.transition=time.monotonic(),previous
            self.focus_slot=focus
        if self.preview_error:
            return False
        if not self.viewer:
            from preview_worker import PreviewWorker
            self.viewer=PreviewWorker(self.files)
        size=self.a.u(2255),self.a.u(746)
        if self.frame_key and self.frame_key[:2]==(subjects,size):
            self.a.picture(self.model_image,714,1289,2255,746)
        else:
            self.frame_key=self.picks=self.model_image=None
            self.a.text(1840,1650,'Loading preview...',21,GRAY,BODY,'c')
        return True

    def render_model(self):
        size=(self.a.u(2255),self.a.u(746))
        key=(self.subjects,size,self.angle,self.tilt,self.zoom,self.pan,self.camera_view(),
             self.focus_part if not self.transition else 0,self.hover_id)
        frame=self.viewer.poll(key,self.frame_key)
        if frame:
            self.frame_key,self.model_image,self.picks=frame
            return self.model_image

    def reset_camera(self):
        self.angle=self.tilt=0
        self.zoom=1.
        self.pan=(0.,0.,0.)

    def begin_camera(self,event,panning):
        self.rotation_start=self.last_cursor=(event.x,event.y)
        self.panning=panning
        self.click_candidate=not panning

    def camera_drag(self,event):
        x,y=self.rotation_start
        if (event.x-x)**2+(event.y-y)**2>9:
            self.click_candidate=False
        dx,dy=event.x-self.last_cursor[0],event.y-self.last_cursor[1]
        self.last_cursor=event.x,event.y
        if self.panning:
            from preview3d import basis
            right,up,_=basis(self.angle,self.tilt)
            self.pan=tuple(self.pan+(-dx*right/self.a.u(2255)+dy*up/self.a.u(746))*.5/self.zoom)
        else:
            rate=min(1.,1/self.zoom)/max(300,self.a.u(500))
            self.angle=(self.angle-dx*rate)%math.tau
            self.tilt=max(-1.5,min(1.5,self.tilt+dy*rate))

    def start_pan(self,event):
        h=self.find(event)
        if h and h[4]=='preview':
            self.drag=h
            self.begin_camera(event,True)

    def paint_preview(self):
        if not self.preview_visible or self.sizing or self.jobs or self.pending is not None:
            return
        try:
            img=self.render_model()
        except Exception as exc:
            self.preview_error=repr(exc)
            self.refresh()
            return
        if img is None:
            return
        x0,y0=self.a.u(714),self.a.u(1289)
        region=self.base.crop((x0,y0,x0+img.width,y0+img.height))
        region.paste(img,(0,0),img)
        if self.caption:
            caption=self.skin.face(self.caption,ACTION,max(8,self.a.u(34)),GOLD,self.a.u(1300))
            region.paste(caption,(self.a.u(40),self.a.u(666)-caption.height//2),caption)
        self.rotation=ImageTk.PhotoImage(region,master=self)
        if self.area.find_withtag('spin'):
            self.area.itemconfigure('spin',image=self.rotation)
        else:
            self.area.create_image(self.left+x0,self.top+y0,image=self.rotation,anchor='nw',tags='spin')

    def tick(self):
        self.animate_job=None
        if self.preview_visible and self.subjects:
            if (not self.drag or self.drag[4]=='preview') and self.winfo_viewable() and not self.jobs and time.monotonic()>max(self.scroll_until,self.hover_until):
                self.paint_preview()
            if self.preview_visible:
                self.animate_job=self.after(16,self.tick)

    def controls(self):
        b=self.model
        kind,index=self.selected
        key=index if kind=='store' else b.army.rows[index][0] if kind else None
        if key:
            self.describe(key,kind,index)
        unit=b.units.get(key,{})
        currency='sp' if 'sp' in unit else 'mp'
        buy=kind=='store' and key in self.known
        owned=kind in ('stage','army')
        refund=None
        if owned:
            try:
                refund=amount(b.refund(index))
            except ValueError:
                pass
        self.action(46,1220,194,'Research tree',self.tree)
        self.action(1235,1220,265,'Recruit',self.recruit,buy,
                    (unit[currency],currency) if buy else None)
        self.action(1520,1220,197,'Resupply all',lambda:self.resupply(True),bool(b.army.rows))
        if not self.testing:
            from squad_share import shareable
            share_label='Share unit' if owned and (not unit or unit.get('vehicles')) else 'Share squad'
            self.action(2040,1220,285,'Retry share' if b.sharing else share_label,
                        lambda:self.owner.share_squad(self,index),b.sharing or (owned and shareable(b,index)))
        self.action(2520,1220,155,'Resupply',lambda:self.resupply(False),owned)
        if owned and b.releasable(index):
            self.action(2690,1220,279,'Release',self.release)
        else:
            self.action(2690,1220,279,'Dismiss',self.dismiss,refund is not None,
                        (refund,currency) if refund else None)
        if owned and unit and DEAD in HEX.findall(b.army.rows[index][2]):
            self.action(1730,1220,210,'Reinforce',self.reinforce)
        if kind=='army':
            self.action(2990,1220,161,'Deploy',lambda:self.move(self.stage),bool(unit))
        self.action(3590,1220,200,'Undeploy',lambda:self.move(0),owned and b.army.rows[index][1]!=0)
        self.action(45,2055,295,'Exit',self.cancel)
        self.action(3545,2055,240,'Ready',lambda:self.owner.finish_planning(self,True))
        self.action(3300,2055,220,'Undo',self.undo,bool(b.history))
        if self.notice:
            self.a.text(385,2083,self.notice,22,GOLD,BODY,'l',2860)

    def autosave(self):
        self.save_job=None
        try:
            self.owner.save_draft(self)
        except (ValueError,OSError) as exc:
            self.notice='Autosave failed. '+str(exc)
            self.refresh()

    def refresh(self):
        self.store.stop(self)
        self.stop_hover()
        if self.saved_version!=self.model.version and not self.save_job and not self.notice.startswith('Autosave failed'):
            self.save_job=self.after(400,self.autosave)
        if self.scroll_job:
            self.after_cancel(self.scroll_job)
            self.scroll_job=None
        self.dirty.clear()
        if self.pending is None or not self.tree_canvas:
            self.patches.clear()
        self.interim=self.rotation=None
        if self.jobs:
            self.after_cancel(self.jobs)
            self.jobs=None
        w,h=self.area.winfo_width(),self.area.winfo_height()
        if w<10:
            w,h=self.initial_size
        scale=min(w/3840,h/2160)
        if self.base is None or scale!=self.scale:
            self.scale=scale
            self.images.clear()
            self.loading_tile=None
            self.backdrop()
        self.left,self.top=(w-round(3840*scale))//2,(h-round(2160*scale))//2
        self.preview_visible=False
        if self.animate_job:
            self.after_cancel(self.animate_job)
            self.animate_job=None
        self.known=self.model.known()
        self.hits=[]
        self.limits={}
        if self.node_job:
            self.after_cancel(self.node_job)
            self.node_job=None
        if self.pending is not None and hasattr(self,'a') and self.a.s==scale:
            self.draw_tree_overlay()
            return
        self.a=Surface(self.skin,scale)
        self.a.img.paste(self.base)
        if self.pending is None:
            self.header()
            for kind in PANELS:
                self.grid(kind)
            self.controls()
        else:
            self.research_screen()
        if self.tree_canvas:
            self.tree_canvas.destroy()
            self.tree_canvas=None
            self.nodes.clear()
        self.hide_tip(self.area)
        self.area.delete('all')
        self.frame=ImageTk.PhotoImage(self.a.img,master=self)
        self.area.create_image(self.left,self.top,image=self.frame,anchor='nw')
        if self.pending is None:
            self.store.mount(self)
        self.draw_selection()
        if self.pending is not None:
            self.mount_tree()
        elif self.preview_visible:
            self.animate_job=self.after(35,self.tick)

    def queue_scroll(self,kind):
        if kind=='store':
            self.store.stop(self)
        self.stop_hover()
        self.scroll_until=time.monotonic()+.15
        self.dirty.add(kind)
        if not self.scroll_job:
            self.scroll_job=self.after(1,self.flush_scroll)

    def flush_scroll(self):
        self.scroll_job=None
        dirty,self.dirty=self.dirty,set()
        if self.tree_canvas:
            self.scroll_tree()
            return
        if dirty=={'specs'}:
            box=tuple(map(self.a.u,(2995,1370,3785,2033)))
            self.hits=[h for h in self.hits if h[4]!='spec-group' and not (h[4]=='scroll' and h[7][0]=='specs')]
            self.a.img.paste(self.base.crop(box),box)
            self.draw_specs()
            self.patches['specs']=ImageTk.PhotoImage(self.a.img.crop(box),master=self)
            self.area.delete('specs')
            self.area.create_image(self.left+box[0],self.top+box[1],image=self.patches['specs'],anchor='nw',tags='specs')
            return
        if not dirty.issubset(PANELS):
            self.refresh()
            return
        for kind in dirty:
            x,w,_=PANELS[kind]
            self.hits=[h for h in self.hits if not (h[4] in ('scroll','card') and h[7][0]==kind)]
            u=self.a.u
            box=(u(x+w-34 if kind=='store' else x+4),u(351),u(x+w-3),u(1209))
            self.a.img.paste(self.base.crop(box),box)
            self.grid(kind,scrolling=True)
            if kind=='store':
                self.store.mount(self)
            self.patches[kind]=ImageTk.PhotoImage(self.a.img.crop(box),master=self)
            if self.area.find_withtag(kind):
                self.area.itemconfigure(kind,image=self.patches[kind])
            else:
                self.area.create_image(self.left+box[0],self.top+box[1],image=self.patches[kind],anchor='nw',tags=kind)

        self.draw_selection()

    def draw_selection(self):
        self.area.delete('selection')
        for x,y,w,h,name,_,_,data in self.hits:
            if name=='card' and data==self.selected:
                u=self.a.u
                self.area.create_rectangle(self.left+u(x+1),self.top+u(y+1),
                                           self.left+u(x+w-1),self.top+u(y+h-1),
                                           outline='#e4be79',width=max(1,u(4)),tags='selection')
                break

    def tree(self):
        self.pending=[]
        self.notice=''
        self.refresh()

    def draw_tree_overlay(self):
        # Keep the existing army frame. The scrolling canvas covers the middle,
        # so only upload the narrow bands of controls above and below it.
        self.hide_tip(self.area)
        self.area.delete('tree-frame')
        u=self.a.u
        self.area.create_rectangle(self.left+u(199),self.top+u(7),self.left+u(3641),
                                   self.top+u(2152),fill='#100f0e',outline=EDGE,tags='tree-frame')
        self.area.create_rectangle(self.left+u(300),self.top+u(154),self.left+u(3540),
                                   self.top+u(2045),fill='#1b1816',outline=EDGE,tags='tree-frame')
        self.research_screen(overlay=True)
        for name,y,bottom in [('tree-head',7,179),('tree-foot',2037,2153)]:
            box=tuple(map(u,(199,y,3642,bottom)))
            self.patches[name]=ImageTk.PhotoImage(self.a.img.crop(box),master=self)
            self.area.create_image(self.left+box[0],self.top+box[1],anchor='nw',
                                   image=self.patches[name],tags='tree-frame')
        if self.tree_canvas:
            for key in self.line_selection.symmetric_difference(self.pending):
                for line in self.links.get(key,()):
                    self.tree_canvas.itemconfigure(line,fill='#89704d' if key in self.pending else '#524c46')
            self.line_selection=set(self.pending)
            self.scroll_tree()
        else:
            self.mount_tree()

    def research_screen(self,overlay=False):
        a,b=self.a,self.model
        if overlay:
            # The central canvas obscures the body, paint only the exposed bands.
            a.rect(199,7,3442,174,'#100f0e',EDGE)
            a.rect(199,2034,3442,118,'#100f0e',EDGE)
        else:
            a.rect(199,7,3442,2145,'#100f0e',EDGE)
        a.text(245,61,'RESEARCH TREE',24)
        self.action(3555,26,63,'Close',self.cancel,True,'X')
        if overlay:
            a.rect(300,154,3240,28,'#1b1816',EDGE)
            a.rect(300,2034,3240,11,'#1b1816',EDGE)
        else:
            a.rect(300,154,3240,1891,'#1b1816',EDGE)
        order,cost=b.research_plan(self.pending)
        self.remaining=Decimal(b.info['rp'])-cost
        coords={key:(410+x*215,284+y*258) for key,t in b.tech.items() for x,y in [t['pos']]}
        for dim,kind,end in ((0,'horizontal',3390),(1,'tree',1900)):
            mx=max(0,max(p[dim] for p in coords.values())-end)
            self.offset[kind]=min(mx,self.offset[kind])
            self.limits[kind]=mx
        self.coords=coords
        self.available=self.known.union(order)
        self.hit(3494,194,40,1815,'scroll',None,data=('tree',194,1815,False))
        self.hit(323,151,3140,28,'scroll',None,data=('horizontal',323,3140,True))
        self.action(300,2050,242,'Unselect all',self.tree,bool(order))
        total='Cost: '+amount(cost)+'/'+display_points(b.info['rp'])
        color=RED if self.remaining<0 else WHITE
        span=self.skin.face(total,BODY,max(8,a.u(34)),color,0).width/a.s
        a.text(1894,2077,total,34,color,BODY,'c')
        self.icon(a,'rp',1906+span/2,2077,44)
        self.action(3170,2050,370,'Research selected',self.apply_research,bool(order) and self.remaining>=0)
        a.text(1920,119,self.notice,19,GOLD,BODY,'c',3000)

    def mount_tree(self):
        u=self.a.u
        c=self.tree_canvas=tk.Canvas(self.area,bg='#181614',highlightthickness=0)
        c.place(x=self.left+u(305),y=self.top+u(179),width=u(3195),height=u(1858))
        c.configure(scrollregion=(0,0,u(3195+self.limits['horizontal']),u(1858+self.limits['tree'])))
        c.bind('<MouseWheel>',self.wheel)
        c.bind('<Button-1>',self.node_click)
        c.bind('<Motion>',self.node_hover)
        c.bind('<Leave>',lambda e:self.hide_tip(c))
        self.links={}
        self.line_selection=set(self.pending)
        self.node_states={}
        for key,(x,y) in self.coords.items():
            for req in self.model.tech[key]['requires']:
                if req in self.coords:
                    px,py=self.coords[req]
                    line=c.create_line(u(px-305),u(py-179),u(x-305),u(y-179),
                                  fill='#89704d' if key in self.pending else '#524c46',width=max(1,u(3)))
                    self.links.setdefault(key,[]).append(line)
        self.scroll_tree()

    def scroll_tree(self):
        c=self.tree_canvas
        u=self.a.u
        ox,oy=self.offset['horizontal'],self.offset['tree']
        self.hide_tip(c)
        c.xview_moveto(ox/(3195+self.limits['horizontal']))
        c.yview_moveto(oy/(1858+self.limits['tree']))
        if self.node_job:
            self.after_cancel(self.node_job)
        visible={key:(x,y) for key,(x,y) in self.coords.items()
                 if ox+120<x<ox+3700 and oy-130<y<oy+2350}
        for key in self.nodes.keys()-visible.keys():
            item,_=self.nodes.pop(key)
            c.delete(item)
        changes=[]
        for key,(x,y) in visible.items():
            tech=self.model.tech[key]
            locked=key not in self.available and (key in self.model.unavailable or not set(tech['requires'])<=self.available)
            state=(locked,key in self.pending,self.research_over_budget(key))
            if key not in self.nodes or self.node_states.get(key)!=state:
                changes.append((key,x,y,state))
        self.visible_nodes=iter(changes)
        self.node_job=self.after(1,self.draw_nodes)
        self.area.delete('slider')
        for kind,x,y,w,h in [('tree',3504,194,20,45),('horizontal',323,155,45,18)]:
            limit=self.limits[kind]
            if not limit:
                continue
            if kind=='tree':
                y+=1770*oy/limit
            else:
                x+=3095*ox/limit
            self.area.create_rectangle(self.left+u(x),self.top+u(y),self.left+u(x+w),self.top+u(y+h),
                                       fill=EDGE,outline=GOLD,tags='slider')

    def draw_nodes(self):
        self.node_job=None
        c=self.tree_canvas
        u=self.a.u
        until=time.perf_counter()+.005
        for key,x,y,state in self.visible_nodes:
            tile=self.card(key,state[0],state[1],'tech',None)
            image=ImageTk.PhotoImage(tile.resize((u(162),u(204)),Image.Resampling.BILINEAR),master=self)
            if key in self.nodes:
                item=self.nodes[key][0]
                c.itemconfigure(item,image=image)
            else:
                item=c.create_image(u(x-305),u(y-179),image=image,tags=('node',key))
            self.nodes[key]=(item,image)
            self.node_states[key]=state
            if time.perf_counter()>=until:
                self.node_job=self.after(1,self.draw_nodes)
                break
        c.tag_raise('tip')

    def node_key(self):
        tags=self.tree_canvas.gettags('current')
        return tags[1] if tags and tags[0]=='node' else None

    def node_click(self,e):
        key=self.node_key()
        if key:
            ui_sound(self.files.layers[0])
            self.safe(lambda:self.toggle(key))

    def hide_tip(self,c):
        if getattr(c,'tip_key',None) is not None:
            c.delete('tip')
            c.tip_key=None

    def tooltip(self,c,key,event,text):
        if getattr(c,'tip_key',None)==key:
            return
        self.hide_tip(c)
        if not text:
            return
        self.hover_until=time.monotonic()+.1
        c.tip_key=key
        size=max(self.tooltip_size,self.a.u(25))
        pad=round(size*.5)
        width=min(c.winfo_width()-pad*4,size*26)
        item=c.create_text(0,0,text=text,fill='#fff3df',font=('Consolas',-size),
                           width=max(1,width),anchor='nw',tags='tip',state='disabled',
                           disabledfill='#fff3df')
        l,t,r,b=c.bbox(item)
        x=event.x+pad*2
        if x+r-l+pad>c.winfo_width():
            x=max(pad,event.x-(r-l)-pad*2)
        y=event.y+pad*2
        if y+b-t+pad>c.winfo_height():
            y=max(pad,event.y-(b-t)-pad*2)
        c.coords(item,c.canvasx(x),c.canvasy(y))
        l,t,r,b=c.bbox(item)
        box=c.create_rectangle(l-pad,t-pad,r+pad,b+pad,fill='#181512',outline=GOLD,
                               width=2,state='disabled',tags='tip')
        c.tag_lower(box,item)

    def node_hover(self,e):
        c=self.tree_canvas
        key=self.node_key()
        if getattr(c,'tip_key',None)==key:
            return
        c.configure(cursor='hand2' if key else '')
        msg=''
        if key:
            msg=self.title_for(key)
            if key in self.model.unavailable:
                msg+='\nUnavailable for recruitment with these rules'
            elif key not in self.available:
                msg+='\nResearch cost: '+str(self.model.tech[key]['rp'])+' RP'
                if not set(self.model.tech[key]['requires'])<=self.available:
                    msg+='\nResearch the previous unit first.'
        self.tooltip(c,key,e,msg)

    def toggle(self,key):
        if key in self.known:
            raise ValueError('Already researched.')
        if key in self.model.unavailable:
            raise ValueError('Unavailable for recruitment with these rules: '+self.title_for(key))
        if key in self.pending:
            self.pending.remove(key)
            valid=self.known.copy()
            for k in self.pending.copy():
                if set(self.model.tech[k]['requires'])<=valid:
                    valid.add(k)
                else:
                    self.pending.remove(k)
        elif set(self.model.tech[key]['requires'])<=self.known.union(self.pending):
            self.pending.append(key)
        else:
            raise ValueError('Research previous unit to unlock')
        self.refresh()

    def apply_research(self):
        self.model.research(self.pending)
        self.pending=None
        self.images.clear()
        self.refresh()


    def inspect_card(self):
        if self.jobs or self.scroll_job:
            self.refresh()
            return
        if self.animate_job:
            self.after_cancel(self.animate_job)
            self.animate_job=None
        for tag in ('spin','specs','inspection','member-view'):
            self.area.delete(tag)
            self.patches.pop(tag,None)
        self.rotation=None
        self.preview_visible=False
        self.hits=[h for h in self.hits if h[1]<1215]
        self.limits.pop('specs',None)
        # The empty loading pane is the same for each new selection. Reuse it
        # rather than copying millions of center pixels through Tk each time.
        u=self.a.u
        sides=[tuple(map(u,coords)) for coords in (
            (44,1215,3798,1289),(44,1289,714,2035),
            (2969,1289,3798,2035),(44,2035,3798,2110))]
        center=tuple(map(u,(714,1289,2969,2035)))
        for box in sides+[center]:
            self.a.img.paste(self.base.crop(box),box)
        self.controls()
        images=[]
        for box in sides+[center]:
            loading=box==center and self.preview_visible and self.frame_key is None
            if loading and self.loading_tile:
                photo=self.loading_tile
            else:
                photo=ImageTk.PhotoImage(self.a.img.crop(box),master=self)
                if loading:
                    self.loading_tile=photo
            images.append(photo)
            self.area.create_image(self.left+box[0],self.top+box[1],image=photo,anchor='nw',tags='inspection')
        self.patches['inspection']=images
        if self.preview_visible:
            self.animate_job=self.after(1,self.tick)

    def press(self,event,double=False):
        self.stop_hover()
        self.clear_drag()
        self.drag=None
        h=self.find(event)
        if not h:
            return
        if h[4] not in ('preview','scroll'):
            ui_sound(self.files.layers[0])
        if h[4]=='preview':
            self.drag=h
            self.begin_camera(event,False)
        elif h[4]=='scroll':
            self.drag=h
            self.dragging(event)
        elif h[4]=='card':
            self.drag=h
            self.focus_part=self.hover_id=0
            self.selected=h[7]
            self.member=None
            self.offset['members']=self.offset['specs']=0
            self.notice=''
            kind,index=self.selected
            self.drag_origin=(event.x,event.y)
            self.grip=(event.x-self.left-self.a.u(h[0]),event.y-self.top-self.a.u(self.card_tops[kind,index]))
            if double:
                self.drag=None
                if kind=='store':
                    self.safe(self.recruit if index in self.known else self.tree)
                else:
                    self.safe(lambda:self.move(self.stage if kind=='army' else 0))
            else:
                # A drag does not need an intermediate preview of the source.
                self.draw_selection()
        else:
            self.safe(h[5])

    def picked(self,event):
        x=event.x-self.left-self.a.u(714)
        y=event.y-self.top-self.a.u(1289)
        if self.picks is not None and 0<=x<self.picks.width and 0<=y<self.picks.height:
            return self.picks.getpixel((x,y))
        return 0

    def stop_hover(self):
        self.hide_tip(self.area)
        self.warm_key=None
        if self.warm_job:
            self.after_cancel(self.warm_job)
            self.warm_job=None

    def warm_hover(self,target):
        self.warm_job=None
        if self.pending is not None or self.drag or self.share_panel is not None:
            return
        if target=='tree':
            ox,oy=self.offset['horizontal'],self.offset['tree']
            tiles=iter(k for k,t in self.model.tech.items()
                       if ox+120<410+t['pos'][0]*215<ox+3700 and oy-130<284+t['pos'][1]*258<oy+2350)
            def prepare_tile():
                self.warm_job=None
                key=next(tiles,None)
                if key is not None:
                    locked=key not in self.known and (key in self.model.unavailable or
                           not set(self.model.tech[key]['requires'])<=self.known)
                    self.card(key,locked,False,'tech',None)
                    self.warm_job=self.after(5,prepare_tile)
            prepare_tile()
            return
        kind,index=target
        army=self.model.army
        key=index if kind=='store' else army.rows[index][0]
        unit=self.model.units.get(key)
        if not unit or 'sp' in unit:
            return
        if not self.viewer:
            from preview_worker import PreviewWorker
            self.viewer=PreviewWorker(self.files)
        ids=[] if kind=='store' else HEX.findall(army.rows[index][2])
        parts=tuple(army.parts) if ids else ()
        self.viewer.prefetch(lambda files:tuple(row[-1] for row in unit_members(files,unit,ids,parts,None) if row[-1]))
        if self.warm_expiry:
            self.after_cancel(self.warm_expiry)
        self.warm_expiry=self.after(6000,self.viewer.expire)

    def hover(self,event):
        h=self.find(event)
        target=None
        if h and self.pending is None:
            if h[4]=='card':
                target=h[7]
            elif h[5]==self.tree:
                target='tree'
        if target!=self.warm_key:
            self.stop_hover()
            self.warm_key=target
            if target:
                self.warm_job=self.after(100 if target=='tree' else 180,self.warm_hover,target)
        ident=self.picked(event) if h and h[4]=='preview' else 0
        self.hover_id=ident if ident and (ident-1)%3 else 0
        cursor='hand2' if h else ''
        if self.area['cursor']!=cursor:
            self.area.configure(cursor=cursor)
        text=h[6] if h and h[4]!='preview' else ''
        self.tooltip(self.area,h if text else None,event,text)

    def clear_drag(self):
        self.area.delete('drag-card')
        self.drag_photo=None
        self.hide_tip(self.area)

    def drag_card(self,event):
        if self.drag_photo is None:
            kind,index=self.drag[7]
            key=index if kind=='store' else self.model.army.rows[index][0]
            card=self.card(key,kind=='store' and key not in self.known,True,kind,index)
            ghost=card.convert('RGBA')
            ghost.putalpha(210)
            self.drag_photo=ImageTk.PhotoImage(ghost,master=self)
        x,y=event.x-self.grip[0],event.y-self.grip[1]
        if self.area.find_withtag('drag-card'):
            self.area.coords('drag-card',x,y)
            self.area.tag_raise('drag-card')
        else:
            self.area.create_image(x,y,image=self.drag_photo,anchor='nw',tags='drag-card')

    def dragging(self,event):
        if not self.drag:
            return
        if self.drag[4]=='preview':
            self.camera_drag(event)
            self.paint_preview()
        elif self.drag[4]=='scroll':
            kind,start,length,horizontal=self.drag[7]
            pos=self.locate(event)[0 if horizontal else 1]
            self.offset[kind]=round(self.limits[kind]*min(1,max(0,(pos-start-22)/(length-45))))
            self.queue_scroll(kind)
        elif self.drag[4]=='card':
            if self.drag_photo is not None or self.drag_distance_met(event):
                self.drag_card(event)

    def drag_distance_met(self,event):
        x,y=self.drag_origin
        return (event.x-x)**2+(event.y-y)**2>=max(6,self.a.u(12))**2

    def drop(self,event):
        h,self.drag=self.drag,None
        dragged=self.drag_photo is not None
        self.clear_drag()
        if h and h[4]=='preview':
            x,y=self.rotation_start
            if self.click_candidate and (event.x-x)**2+(event.y-y)**2<=9:
                pos,part=divmod(self.picked(event)-1,3)
                if 0<=pos<len(self.positions):
                    ui_sound(self.files.layers[0])
                    self.choose_member(self.positions[pos],part,True)
            return
        if not h or h[4]!='card':
            return
        x,y=self.locate(event)
        kind,index=h[7]
        target=next((panel for panel,(left,width,_) in PANELS.items()
                     if 267<=y<=1214 and left<=x<=left+width),None)
        if kind=='store' and target in ('army','stage') and (dragged or self.drag_distance_met(event)):
            self.safe(lambda:self.recruit(self.stage if target=='stage' else 0))
        elif kind=='stage' and target=='army':
            self.safe(lambda:self.move(0))
        elif kind=='army' and target=='stage':
            self.safe(lambda:self.move(self.stage))
        else:
            self.inspect_card()

    def wheel(self,event):
        x,y=self.locate(event)
        if self.pending is not None:
            kind='horizontal' if event.state&1 else 'tree'
        elif 714<x<2969 and 1289<y<2035 and self.preview_visible:
            self.zoom=1/max(.25,min(1/.45,1/self.zoom-event.delta/3000))
            self.paint_preview()
            return
        elif y>1280:
            kind='specs' if x>2990 else 'members'
        else:
            kind='store' if x<1510 else 'army' if x<2980 else 'stage'
        if self.limits.get(kind):
            step=2 if kind in ('members','specs') else 129 if kind=='tree' else 118
            self.offset[kind]=min(self.limits[kind],max(0,self.offset[kind]-round(step*event.delta/120)))
            self.queue_scroll(kind)

    def choose_member(self,i,part=0,direct=False):
        if part or self.focus_part or direct:
            self.pan=(0.,0.,0.)
            self.zoom=2.5 if part else 1.
        self.hover_id=0
        self.offset['specs']=0
        self.member=None if self.member==i and not (direct or self.focus_part) else i
        self.focus_part=part
        self.scroll_until=0
        if not self.preview_visible or self.jobs or self.scroll_job:
            self.refresh()
            return
        # Roster focus changes only the three inspection panes. Keep the card
        # grids and the loaded squad intact, even on a high-DPI screen.
        kind,index=self.selected
        key=index if kind=='store' else self.model.army.rows[index][0]
        self.hits=[h for h in self.hits if not 1280<=h[1]<2040]
        self.limits.pop('specs',None)
        box=tuple(map(self.a.u,(50,1284,3790,2040)))
        self.a.img.paste(self.base.crop(box),box)
        self.preview_visible=False
        self.describe(key,kind,index)
        for tag in ('spin','specs','member-view'):
            self.area.delete(tag)
        self.patches['member-view']=ImageTk.PhotoImage(self.a.img.crop(box),master=self)
        self.area.create_image(self.left+box[0],self.top+box[1],image=self.patches['member-view'],anchor='nw',tags='member-view')
        if self.animate_job:
            self.after_cancel(self.animate_job)
        self.animate_job=self.after(1,self.tick)

    def search(self):
        q=simpledialog.askstring('Search','Unit name or ID',initialvalue=self.query,parent=self)
        if q is not None:
            self.query=q.strip()
            self.offset['store']=0
            self.refresh()

    def tab(self,support):
        self.support=support
        self.selected=(None,None)
        self.member=None
        self.focus_part=self.hover_id=0
        self.offset['store']=0
        self.query=''
        if support and not self.testing:
            self.notice='Support is preview-only online. Joint battles do not yet transfer special call-ins.'
        self.refresh()

    def target(self,n):
        self.stage=n
        self.offset['stage']=0
        if self.selected[0]=='stage':
            self.selected='army',self.selected[1]
        self.refresh()

    def recruit(self,stage=0):
        kind,key=self.selected
        if kind!='store':
            raise ValueError('Select a reinforcement first.')
        self.model.recruit(key,stage)
        panel='stage' if stage else 'army'
        self.selected=panel,len(self.model.army.rows)-1
        self.offset[panel]=10**6
        self.refresh()

    def move(self,stage):
        kind,index=self.selected
        if kind not in ('army','stage'):
            raise ValueError('Select a veteran to deploy.')
        self.model.move(index,stage)
        self.selected=('stage' if stage else 'army'),index
        self.refresh()

    def release(self):
        index=self.selected[1]
        title=self.title_for(self.model.army.rows[index][0])
        prompt='Release '+title+' and its equipment for no refund?'
        if len(self.model.army.group(index))>1:
            prompt+='\nLinked units will remain in your army.'
        if messagebox.askyesno('Release unit',prompt,parent=self,default=messagebox.NO):
            self.model.release(index)
            self.clear_selection()

    def dismiss(self):
        index=self.selected[1]
        if len(self.model.army.group(index))>1:
            title=self.title_for(self.model.army.rows[index][0])
            prompt='Dismiss '+title+'?\nLinked units will be detached and stay in your army.'
            if not messagebox.askyesno('Dismiss linked unit',prompt,parent=self,default=messagebox.NO):
                return
        self.model.dismiss(index)
        self.clear_selection()

    def clear_selection(self):
        self.selected=(None,None)
        self.member=None
        self.focus_part=self.hover_id=0
        self.refresh()

    def reinforce(self):
        index=self.selected[1]
        cost=amount(self.model.reinforce(index))
        if messagebox.askyesno('Reinforce','Replace missing personnel for '+cost+' MP?',parent=self):
            self.model.reinforce(index,True)
            self.refresh()

    def resupply(self,all_units):
        indices=range(len(self.model.army.rows)) if all_units else [self.selected[1]]
        cost=amount(self.model.supplies(indices))
        if messagebox.askyesno('Resupply','Top up partial infantry ammo stacks for '+cost+' AP?',parent=self):
            self.model.supplies(indices,True)
            self.refresh()

    def undo(self):
        self.model.undo()
        self.selected=(None,None)
        self.member=None
        self.focus_part=self.hover_id=0
        if 1<self.stage<6 and 'reinforcement_stage_'+str(self.stage) not in self.model.known():
            self.stage=1
        self.images.clear()
        self.refresh()

    def cancel(self):
        if self.share_panel is not None:
            self.share_panel.destroy()
            return
        if self.drag and self.drag[4]=='card':
            self.clear_drag()
            self.drag=None
            self.inspect_card()
            return
        if self.pending is not None:
            self.pending=None
            self.notice=''
            self.refresh()
        else:
            self.safe(lambda:self.owner.finish_planning(self,False))
