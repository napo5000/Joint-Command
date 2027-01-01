"""Army-only editor. The strategic game and lobby stay with the host."""
from decimal import Decimal
from collections import OrderedDict
from reinforcements import Reinforcements
from unit_art import breed_portrait
from threading import Thread
import re
import time
import tkinter as tk
from tkinter import messagebox, simpledialog
from PIL import Image, ImageTk, ImageEnhance
from game_backdrop import soften
from menu_motion import DURATION
from army_builder import Builder, label, amount
from replacement_crew import crew_for_row
from campaign_labels import faction_names,mounted_flag
from planner_theme import PlannerTheme
from army_view import ArmyView, GRID, corners, contains, inset
from campaign_layout import resource
from menu_material import artwork
from goh_controls import button
from app_version import APP_TITLE
from capacity import display_cp, display_points
from conquest import HEX, DEAD
from specifications import SoldierStats, breed_source, WEAPONS, inventory_items, loaded
import math
from goh_ui import ui_sound,Skin, Surface, DC, WHITE, GOLD, GRAY, EDGE, RED, ACTION, CARD, BODY

STAGES=['Reserve','I','II','III','IV','V','★']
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
    lines=[(True,name) for name in unit['crew']]
    for pos,vehicle in unit['vehicles']:
        lines.insert(pos,(False,vehicle))
    for i,(human,name) in enumerate(lines):
        breed='set/breed/'+name.lower().replace('\\','/')+'.set'
        data=files.read(breed).decode('latin1') if human and breed in files.files else ''
        data=re.sub(r';[^\r\n]*','',data)
        if data:
            data=breed_source(data,breed)
        def field(tag,default):
            match=re.search(r'\{'+tag+r'\s+(?:"([^"]+)"|([^\s{}]+))',data,re.I)
            return (match[1] or match[2]).lower() if match else default
        role=field('icon','rifle' if human else 'car')
        dead=i<len(ids) and ids[i]==DEAD
        subject=None
        if not dead and (not unit['vehicle'] or member==i or member is None and not human):
            inventory=data
            if i<len(ids):
                inventory=next((part for part in parts if part.startswith('{Inventory '+ids[i]+' ')),data)
            gear=inventory_items(inventory)
            weapon=next((item.lower() for item,attrs in gear if loaded(attrs)),'')
            if not weapon and inventory!=data:
                defaults={item for item,attrs in inventory_items(data) if loaded(attrs)}
                weapon=next((item.lower() for item,_ in gear if item in defaults),'')
            hands=re.search(r'\{in_hands\s+(\d+)',inventory)
            stowed=bool(hands and int(hands[1])<len(gear) and gear[int(hands[1])][0]=='binocular')
            clip=('idle/empty/idle_empty_02' if stowed or not weapon else
                  'stand_fire_rifle' if role in ('rifle','autorifle','rifleman') else
                  'stand_fire_gun' if role in ('smg','smg2','smgunner') else 'stand_idle_gun_01')
            subject=((True,field('skin',''),field('head',''),weapon,clip,stowed)
                            if human else (False,name.lower()))
        yield i,name,role,breed_portrait(data) or 'default',data,dead,subject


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
        self.theme=PlannerTheme(self.skin)
        self.view=ArmyView(files,self.skin)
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
        self.title(f'{APP_TITLE}   ·   Build Army')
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
        self.support=not self.view.regular and self.view.support
        self.selected=(None,None)
        self.member=None
        self.focus_part=self.hover_id=0
        self.query=''
        self.offset=dict.fromkeys(['store','army','stage','members','tree','horizontal'],0)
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
        self.base=self.a=self.frame=self.interim=self.rotation=None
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
            x,y,tw,th=self.tree_view.viewport
            self.tree_canvas.place_configure(x=(w-size[0])//2+round(x*scale),y=(h-size[1])//2+round(y*scale),
                width=round(tw*scale),height=round(th*scale))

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
        v=self.view
        boxes=v.boxes
        for kind,rect in v.panels.items():
            self.theme.panel(a,*rect,frame=v.frames.get(kind))
        for kind in ('members','preview','specs'):
            if kind in boxes:
                self.theme.panel(a,*boxes[kind],header=kind!='preview',frame=v.frames.get(kind))
        if 'specs' in boxes:
            x,y,w,h=boxes['specs']
            a.text(x+w/2,y+45,'Specifications',21,WHITE,BODY,'c',w)
        if v.day:
            self.theme.panel(a,*v.day,header=False,top=True)
        info=self.model.info
        names=faction_names(self.skin.files) if self.skin.files.mods else {}
        victories=int(info.get('wonGames',0))
        defeats=max(0,int(info.get('playedGames',0))-victories)
        for key,text,size,color,face in (
            ('battles_played','OPERATION DAY: '+str(int(info.get('playedGames',0))+1),31,GOLD,ACTION),
            ('army_score',names.get(info['army'],info['army']).upper(),21,WHITE,BODY),
            ('battles_won','Battles Won: '+str(victories),17,WHITE,BODY),
            ('battles_lost','Battles Lost: '+str(defeats),17,WHITE,BODY)):
            if key in boxes:
                x,y,w,h=boxes[key]
                a.text(x,y+h/2,text,*v.style(self.skin,key,size,color,face),'l',w,False)
        if 'progress_bar' in boxes:
            x,y,w,h=boxes['progress_bar']
            owners=re.findall(r'\{ownerTeam\s+"?([ab])\b',info.get('mapPoints',''),re.I)
            share=sum(owner.lower()=='a' for owner in owners)/len(owners) if owners else .5
            for field,left,width,bg in (('army',x,w*share,'#435365'),('enemyArmy',x+w*share,w*(1-share),'#631917')):
                if width:
                    a.rect(left,y,width,h,bg,EDGE)
                    a.picture(artwork(self.skin,DC+'progress_'+info.get(field,'')),left,y,width,h)
        for key,field in (('own_flag','army'),('enemy_flag','enemyArmy'),
                          ('veterans_background','army'),('stage_background','army')):
            if key not in boxes:
                continue
            x,y,w,h=boxes[key]
            side=info.get(field,'')
            is_flag=key.endswith('flag')
            stem=resource(v.elements.get(key)) or DC+('progress_flag_' if is_flag else key+'_')+side
            icon=artwork(self.skin,stem)
            if not icon and is_flag:
                icon=artwork(self.skin,DC+'icon_'+side)
            if not icon and is_flag and self.skin.files.mods:
                icon=mounted_flag(self.skin,side)
            if icon and icon.getbbox():
                if is_flag:
                    icon=icon.crop(icon.getbbox())
                ratio=min(w/icon.width,h/icon.height,1.5)
                iw,ih=icon.width*ratio,icon.height*ratio
                a.picture(icon,x+(w-iw)/2,y+(h-ih)/2,iw,ih)
            elif is_flag:
                a.text(x+w/2,y+h/2,side.upper(),22,WHITE,BODY,'c',w)
        v.decorations(a)
        self.base=a.img

    def hit(self,x,y,w,h,name,fn,tip='',data=None):
        self.hits.append((x,y,w,h,name,fn,tip,data))

    def locate(self,e):
        return (e.x-self.left)/self.scale,(e.y-self.top)/self.scale

    def find(self,e):
        x,y=self.locate(e)
        return next((h for h in reversed(self.hits) if h[0]<=x<h[0]+h[2] and h[1]<=y<h[1]+h[3]),None)

    def command(self,name,fn,active=True,caption=None):
        key=self.view.actions[name]
        if key in self.view.boxes:
            x,y,w,h=self.view.boxes[key]
            self.action(x,y,w,name,fn,active and self.view.active(key),caption,h,key)

    def action(self,x,y,w,name,fn,active=True,caption=None,height=53,key=None):
        a=self.a
        if w<=12 or height<=0:
            return
        node=self.view.elements.get(key) if key else None
        cost=isinstance(caption,(tuple,list)) and w>75
        size,color,font=button(a,node,(x,y,w,height),None if cost else caption or name,active,
                               stem=self.theme.button,edge='#80603c',scale=1.06,
                               labels=self.view.labels if key else None)
        if active:
            self.hit(x,y,w,height,name,fn)
        mid=y+height/2
        if cost:
            prices=caption if isinstance(caption,list) else [caption]
            title=('SELL' if name=='Sell' else self.view.text(key,name).upper())+' ('
            # Fit the label around the MP and AP figures, even with wide mod prices.
            icon=min(25,w/(len(prices)*6))
            available=w-22-(icon+8)*len(prices)
            def width(text,limit):
                return self.skin.face(text,font,max(8,a.u(size)),color,a.u(limit),False).width/a.s
            digits=[width(price,available*.65/len(prices)) for price,_,_ in prices]
            prefix=width(title,available-sum(digits))
            left=x+4+(available-sum(digits)-prefix)/2
            a.text(left,mid,title,size,color,font,'l',prefix,ellipsis=False)
            left+=prefix+2
            for (price,currency,balance),length in zip(prices,digits):
                left+=length
                a.text(left,mid,price,size,RED if balance<0 else color,font,'r',length,ellipsis=False)
                self.icon(a,currency,left+3,mid,icon)
                left+=icon+8
            a.text(left,mid,')',size,color,font)

    def icon(self,a,key,x,y,size=23):
        art=self.theme.icons.get(key) or self.theme.icons.get(key.removeprefix('stage_'))
        if art:
            factor=size/max(art.size)
            w,h=art.width*factor,art.height*factor
            a.picture(art,x+(size-w)/2,y-h/2,w,h)
            return
        key=key.removeprefix('stage_')
        ref=self.skin.capture('Army_Preparation (2)')
        if ref and key in SPRITES:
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

    @staticmethod
    def card_art(a,pic,title):
        # Native cards already include their own full-height background.
        if pic is None or pic.width<pic.height:
            if pic is not None:
                a.picture(pic,0,0,171,213)
            return [title]
        # Multiplayer artwork is a landscape button or square emblem.
        factor=min(163/pic.width,105/pic.height)
        w,h=round(pic.width*factor),round(pic.height*factor)
        a.rect(1,1,169,211,'#302d28','#655846')
        a.rect(3,171,165,39,'#211f1e')
        a.picture(pic,(171-w)//2,111-h/2,w,h)
        if len(title)>16 and ' ' in title:
            split=min((i for i,c in enumerate(title) if c==' '),key=lambda i:abs(i-len(title)/2))
            return [title[:split],title[split+1:]]
        return [title]

    def card(self,key,locked,lit,kind,index):
        b=self.model
        spec=b.units.get(key,{})
        row=b.army.rows[index] if kind in ('army','stage') else None
        over_budget=(kind=='tech' and self.research_over_budget(key) or
                     kind=='store' and not locked and b.recruitment_cost(key)[2]<0)
        cache=(key,locked,lit,kind,row,over_budget,key in self.known)
        if cache in self.images:
            self.images.move_to_end(cache)
            return self.images[cache]
        art=spec.get('icon') or self.files.icon(key,crew=spec.get('crew',()))
        path=art[0] if art else ''
        a=Surface(self.skin,self.scale,171,213,'#211f1e')
        pic=self.skin.asset(path) if path else None
        lines=self.card_art(a,pic,self.title_for(key))
        if kind=='army' and row[1]:
            a.img=ImageEnhance.Brightness(a.img.convert('L').convert('RGB')).enhance(.55)
        if locked or kind=='tech' and not lit and key not in self.known:
            muted=ImageEnhance.Color(a.img).enhance(.14)
            a.img.paste(Image.blend(muted,Image.new('RGB',a.img.size,'#272523'),.54))
        if locked:
            a.picture(self.skin.asset('scene/portrait_squad/locked.png'),0,0,171,213)
        if lit:
            a.rect(1,1,168,210,None,'#e4be79',4)
        for line,text in enumerate(lines):
            a.text(85,19+line*20,text,17,WHITE,CARD,'c',149)
        if not pic:
            a.text(85,103,label(key),16,GRAY,BODY,'c',155)
        if kind=='tech':
            rp=b.tech[key]['rp']
            if key not in self.known and Decimal(rp):
                a.text(133,190,rp,20,RED if over_budget else WHITE,CARD,'r')
                self.icon(a,'rp',137,190)
        elif not locked:
            cp=display_cp(spec.get('cp','?'))
            width=min(47,14*len(cp))
            a.text(10,190,cp,18,limit=width,ellipsis=False)
            self.icon(a,'cp',11+width,190,19)
            if row:
                ids=HEX.findall(row[2])
                a.text(155,190,f'{len(ids)-ids.count(DEAD)}/{len(ids)}',17,WHITE,BODY,'r')
                if row[1]:
                    a.rect(5,147,46,24,'#70542e',GOLD)
                    a.text(28,159,STAGES[row[1]],16,WHITE,BODY,'c')
            else:
                currency='sp' if 'sp' in spec else 'mp'
                a.text(132,190,spec[currency],18,RED if over_budget else WHITE,BODY,'r',98-width,ellipsis=False)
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
        if not maximum or length<=45:
            return
        pos=(length-45)*self.offset[kind]/maximum
        a=self.a
        if horizontal:
            a.rect(x,y,length,5,'#534537')
            a.rect(x+pos,y-6,45,18,'#997549',EDGE)
            self.hit(x,y-14,length,35,'scroll',None,data=(kind,x,length,True))
        else:
            thumb=self.theme.art('skin/game/scrollbar/v_point_00')
            if thumb:
                a.rect(x,y,5,length,self.theme.fill)
                a.picture(thumb,x-7,y+pos,20,45)
            else:
                a.rect(x,y,5,length,'#534537')
                a.rect(x-7,y+pos,20,45,'#967344',EDGE)
                for n in range(4):
                    a.rect(x-6,y+pos+9+8*n,17,2,'#604727')
            self.hit(x-18,y,40,length,'scroll',None,data=(kind,y,length,False))

    def grid(self,kind,scrolling=False):
        b=self.model
        x,top,w,height,cols=self.view.cards[kind]
        if kind=='store':
            self.store.layout(self,x,w,cols,scrolling,top,height)
            return
        entries=[(i,k) for i,(k,s,_) in enumerate(b.army.rows) if kind=='army' or s==self.stage]
        maximum=max(0,((len(entries)+cols-1)//cols)*237-height-11)
        off=self.offset[kind]=min(maximum,self.offset[kind])
        self.bar(kind,x+w-20,top+10,height-23,maximum)
        for j,(index,key) in enumerate(entries):
            cx=x+10+j%cols*195
            cy=top+11+j//cols*237-off
            start,end=max(cy,top),min(cy+213,top+height)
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
                self.a.text(x+w/2,top+height/2-25+i*29,line,20,WHITE,BODY,'c',w-60)

    def header(self):
        a,b=self.a,self.model
        v=self.view
        if 'store' in v.cards:
            x,y,w,h=v.header('store')
            end=min((rect[0] for field,rect in v.counters.items() if field in ('mp','sp','rp')),default=x+w)
            width=min(245,max(0,(end-x-30)/2))
            for support,key,name in ((False,'tab_reinforcements','Reinforcements'),(True,'tab_airstrikes','Support')):
                if support and not v.support:
                    continue
                if support and key not in v.boxes:
                    key='tab_emplacements'
                if key in v.elements and key not in v.boxes:
                    continue
                title=v.text(key,name)
                a.text(x+12,y+h/2,title,19,WHITE if support==self.support else GRAY,BODY,'l',max(1,width-18))
                if key not in v.disabled and 'reinforcements_tabs' not in v.disabled:
                    self.hit(x,y,width,h,name,lambda value=support:self.tab(value))
                x+=width
        caps=b.economy['caps']
        for key,(x,y,w,h) in v.counters.items():
            if key in ('cp','stage_cp'):
                stage=self.stage if key=='stage_cp' else None
                cap=(b.economy['total'] if stage is None else b.economy['special'] if stage==6
                     else caps[stage-1] if stage<=len(caps) else None)
                used=display_cp(b.used(stage))
                if any(k not in b.units and s!=6 and stage in (None,s) for k,s,_ in b.army.rows):
                    used+='+?'
                text=used+'/'+(display_points(cap) if cap is not None else '-')
            elif key in b.info:
                text=display_points(b.info[key])
            else:
                continue
            icon=v.counter_icons.get(key)
            if icon in v.boxes:
                ix,iy,iw,ih=v.boxes[icon]
                if key=='stage_cp':
                    ix-=20
                    x-=20
                image=artwork(self.skin,resource(icon)) if resource(icon) else None
                if image:
                    a.picture(image,ix,iy,iw,ih)
                else:
                    self.icon(a,key,ix,iy+ih/2,min(iw,ih))
            elif key not in v.counter_icons and 'available_'+key not in v.elements:
                self.icon(a,key,x+w+6,y+h/2,32)
            style=v.style(self.skin,'available_'+key,26,WHITE,ACTION)
            a.text(x+w,y+h/2,text,*style,'r',w,ellipsis=False)
        if 'stage' not in v.cards:
            return
        x0,y,w,h=v.header('stage')
        mid=y+h/2
        stages=list(range(1,min(5,len(caps))+1))
        if v.support and any('sp' in unit for unit in b.units.values()):
            stages.append(6)
        extent=v.counters.get('stage_cp',(x0+w,))[0]-x0-44
        pitch=min(82,max(0,extent/max(1,len(stages))))
        for n,i in enumerate(stages):
            x=x0+14+n*pitch
            locked=1<i<6 and 'reinforcement_stage_'+str(i) not in self.known
            state='03' if locked else '02' if self.stage==i else '00'
            stem=f'stage{i}' if i<6 else 'airstrike'
            tab=artwork(self.skin,f'{self.theme.tabs}/{stem}_{state}')
            width=min(64,pitch*.9)
            if tab:
                a.picture(tab,x,mid-17,width,34)
            else:
                a.rect(x,mid-15,width,30,'#ac7a36' if self.stage==i else '#4e402f',GOLD if self.stage==i else EDGE)
                a.text(x+width/2,mid,('*' if i==6 else STAGES[i]) if not locked else '-',20,WHITE,BODY,'c')
            if 'stage_container' not in v.disabled:
                self.hit(x,mid-25,width,50,'Stage '+str(i),self.tree if locked else lambda s=i:self.target(s),
                         'Research this stage first' if locked else 'Support' if i==6 else 'Stage '+STAGES[i])

    def describe(self,key,kind,index):
        a,b=self.a,self.model
        unit=b.units.get(key)
        boxes=self.view.boxes
        mx,my,mw,mh=boxes.get('members',(0,0,0,0))
        px,py,pw,ph=self.view.preview
        if mw and mh:
            title=boxes.get('unit_title',(mx,my,mw,90))
            x,y,w,h=title
            a.text(x+w/2,y+h/2,self.title_for(key),*self.view.style(self.skin,'unit_title',20,WHITE,BODY),'c',w)
            self.hit(*title,'Squad',lambda:self.choose_member(None))
        if not unit:
            if 'specs' in boxes:
                x,y,w,h=boxes['specs']
                a.text(x+28,y+120,'Outside the current catalog',limit=w-40)
                if b.army.rows[index][1]!=6:
                    a.text(x+28,y+170,'Keep in reserve or sell for no refund.',limit=w-40)
                    a.text(x+28,y+220,'Unknown CP is excluded from the total.',limit=w-40)
            return
        if kind!='store' and unit['vehicles']:
            unit=dict(unit,crew=crew_for_row(b,index))
        count=len(unit['crew'])+len(unit['vehicles'])
        ids=HEX.findall(b.army.rows[index][2]) if kind!='store' else []
        self.spec_rows=[]
        members=[]
        subjects=[]
        self.positions=[]
        visible=max(0,(mh-100)//40) if mw>110 else 0
        off=self.offset['members']=min(max(0,count-visible),self.offset['members'])
        if visible:
            self.bar('members',mx+mw-22,my+98,mh-120,max(0,count-visible))
        for i,name,role,portrait_name,data,dead,subject in unit_members(self.files,unit,ids,b.army.parts,self.member):
            if subject:
                self.positions.append(i)
                subjects.append(subject)
            art=self.skin.asset(DC+'icon_'+role+'.tga')
            portrait=self.skin.asset('scene/portrait/'+portrait_name+'.tga') if data else None
            title=self.names.get(name.lower(),label(name.split('/')[-1]))
            members.append((title,portrait,data,dead))
            if not off<=i<off+visible:
                continue
            y=my+94+(i-off)*40
            if self.member==i:
                a.rect(mx+8,y,mw-43,39,'#342e28')
            a.picture(art,mx+16,y,54,38)
            a.text(mx+80,y+19,title+('   Missing' if dead else ''),19,RED if dead else WHITE,BODY,'l',mw-110)
            self.hit(mx+14,y,mw-55,39,'Member '+str(i),lambda pos=i:self.choose_member(pos))
        view=VIEWS.get((key,self.member))
        if pw>48 and ph>48 and subjects and (self.member is None or self.member in self.positions) and self.preview(tuple(subjects)):
            self.caption=members[self.member or 0][0].upper() if self.member is not None or len(members)==1 else ''
            if self.focus_part and (item:=focus_item(self.subjects,self.focus_slot,self.focus_part)):
                self.caption=WEAPONS.get(item,self.names.get(item,item.replace('_',' '))).upper()
            if self.frame_key:
                a.text(px+40,py+ph-80,self.caption,34,GOLD,ACTION,'l',max(1,pw-80))
            self.preview_visible=True
            self.hit(px,py,pw,ph,'preview',None,'Click to focus · Drag to orbit · Right-drag to pan · Wheel to zoom')
        elif pw and ph and view and len(self.files.layers)==1 and DEAD not in ids and (picture:=self.skin.capture(view)):
            a.picture(picture,px,py,pw,ph)
        elif pw>48 and ph>48:
            art=unit.get('icon')
            default=self.skin.asset(art[0]) if art else None
            shown=members if self.member is None and not unit['vehicle'] else [members[self.member or 0]]
            step=min(455,(pw-40)/max(1,len(shown)))
            for i,(title,portrait,_,dead) in enumerate(shown):
                x=px+pw/2+step*(i-(len(shown)-1)/2)
                img=portrait or default
                if img:
                    w=max(1,min(step-10,ph*.66*img.width/img.height))
                    h=w*img.height/img.width
                    a.picture(img,x-w/2,py+ph*.46-h/2,w,h)
                a.text(x,py+ph*.87,title,18,RED if dead else GRAY,BODY,'c',max(1,step-10))
        if self.member is None and len(members)>1 and not unit['vehicle']:
            return
        pos=self.member or 0
        title,_,data,dead=members[pos]
        if data:
            inventory=data
            saved=''
            if pos<len(ids) and not dead:
                inventory=next((part for part in b.army.parts if part.startswith('{Inventory '+ids[pos]+' ')),data)
                saved=next((part for part in b.army.parts if part.startswith('{Human ')
                            and HEX.search(part)[0]==ids[pos]),'')
            stats=self.soldier_stats.rows(data,inventory,self.collapsed,dead,saved)
        else:
            cost='sp' if 'sp' in unit else 'mp'
            price=unit[cost]+' '+cost.upper() if unit[cost] is not None else 'Unavailable'
            stats=[('Unit',title,''),('Recruitment',price,''),
                   ('Command',display_cp(unit['cp'])+' CP',''),('Crew',str(len(unit['crew'])),'')]
            for slot,vehicle_id in unit['vehicles']:
                if slot==pos:
                    stats.extend(self.soldier_stats.vehicle_rows(vehicle_id))
                    break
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
        if 'specs' not in self.view.boxes:
            return
        sx,sy,sw,sh=self.view.boxes['specs']
        count=max(0,(sh-95)//50)
        if sw<200 or not count:
            return
        limit=max(0,len(self.spec_rows)-count)
        start=self.offset['specs']=min(limit,self.offset.get('specs',0))
        self.bar('specs',sx+sw-30,sy+98,sh-130,limit)
        split=sx+round(sw*.39)
        room=sx+sw-split-58
        for y in range(sy+96,sy+sh-8,7):
            a.rect(split,y,1,1,'#504437')
        for i,(name,value,extra) in enumerate(self.spec_rows[start:start+count]):
            y=sy+119+i*50
            if name=='Appearance':
                a.rect(sx+15,y-20,sw-66,40,'#242220')
            group=name in ('Stats','Weapon Skills','Perks','Equipment')+GROUPS
            if group:
                x=sx+25
                points=[(x-6,y-7),(x+6,y),(x-6,y+7)] if name in self.collapsed else [(x-7,y-5),(x+7,y-5),(x,y+6)]
                a.pen.polygon([(a.u(px),a.u(py)) for px,py in points],fill='#958878')
                self.hit(sx+12,y-23,sw-64,46,'spec-group',lambda n=name:self.toggle_group(n))
            a.text(sx+(40 if group or name.startswith(' ') else 18),y,name.strip(),17,'#bda788',BODY,'l',split-sx-48)
            if isinstance(value,tuple):
                step=room//max(1,len(value))
                for j,cell in enumerate(value):
                    a.text(split+7+step*j,y,cell,17,'#d3b993',BODY,'l',max(1,step-8))
            else:
                a.text(split+7,y,value,17,'#d3b993',BODY,'l',room//3 if extra else room)
            a.text(split+14+room//3,y,extra,17,'#c5ad8d',BODY,'l',room*2//3-8)
            for x in range(sx+18,sx+sw-60,7):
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
        size=tuple(map(self.a.u,self.view.preview[2:]))
        if self.frame_key and self.frame_key[:2]==(subjects,size):
            self.a.picture(self.model_image,*self.view.preview)
        else:
            self.frame_key=self.picks=self.model_image=None
            x,y,w,h=self.view.preview
            self.a.text(x+w/2,y+h/2,'Loading preview...',21,GRAY,BODY,'c')
        return True

    def render_model(self):
        size=tuple(map(self.a.u,self.view.preview[2:]))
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
            width,height=self.view.preview[2:] if hasattr(self,'view') else (2255,746)
            self.pan=tuple(self.pan+(-dx*right/self.a.u(width)+dy*up/self.a.u(height))*.5/self.zoom)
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
        x0,y0=map(self.a.u,self.view.preview[:2])
        region=self.base.crop((x0,y0,x0+img.width,y0+img.height))
        region.paste(img,(0,0),img)
        if self.caption:
            x,y,w,h=self.view.boxes.get('entry_title',inset(self.view.preview,40,40))
            size,color,font=self.view.style(self.skin,'entry_title',34,GOLD,ACTION)
            caption=self.skin.face(self.caption,font,max(8,self.a.u(size)),color,self.a.u(w))
            region.paste(caption,(self.a.u(x)-x0,self.a.u(y+h/2)-y0-caption.height//2),caption)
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
        buy=kind=='store' and key in self.known
        owned=kind in ('stage','army')
        self.command('Research tree',self.tree)
        self.command('Recruit',self.recruit,buy,b.recruitment_cost(key) if buy else None)
        self.supply_button(True)
        if not self.testing:
            from squad_share import shareable
            self.command('Retry share' if b.sharing else 'Share unit',
                        lambda:self.owner.share_squad(self,index),b.sharing or (owned and shareable(b,index)))
        self.supply_button(False)
        self.sell_button(index if owned else None)
        if kind=='army':
            self.command('Deploy',lambda:self.move(self.stage),bool(unit))
        self.command('Undeploy',lambda:self.move(0),owned and b.army.rows[index][1]!=0)
        x,y,w,h=self.view.footer
        self.action(x,y,w,'Exit',self.cancel,height=h)
        self.action(3840-x-240,y,240,'Ready',lambda:self.owner.finish_planning(self,True),height=h)
        self.action(3840-x-485,y,220,'Undo',self.undo,bool(b.history),height=h)
        notice=self.notice or self.files.mod_notice
        if not notice:
            from conquest import RESOURCES
            notice='    '.join(k.upper()+' '+display_points(b.info[k]) for k in b.economy.get('start',{})
                               if k not in RESOURCES and k in b.info)
        if notice:
            self.a.text(x+w+40,y+h/2,notice,22,GOLD,BODY,'l',max(1,3840-2*x-w-600))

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
            for kind in self.view.cards:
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
        if dirty=={'specs'} and 'specs' in self.view.boxes:
            box=tuple(map(self.a.u,corners(self.view.boxes['specs'])))
            self.hits=[h for h in self.hits if h[4]!='spec-group' and not (h[4]=='scroll' and h[7][0]=='specs')]
            self.a.img.paste(self.base.crop(box),box)
            self.draw_specs()
            self.patches['specs']=ImageTk.PhotoImage(self.a.img.crop(box),master=self)
            self.area.delete('specs')
            self.area.create_image(self.left+box[0],self.top+box[1],image=self.patches['specs'],anchor='nw',tags='specs')
            return
        if not dirty.issubset(self.view.cards):
            self.refresh()
            return
        for kind in dirty:
            x,top,w,height,_=self.view.cards[kind]
            self.hits=[h for h in self.hits if not (h[4] in ('scroll','card') and h[7][0]==kind)]
            u=self.a.u
            box=(u(x+w-34 if kind=='store' else x+4),u(top),u(x+w-3),u(top+height))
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
        self.hide_tip(self.area)
        self.area.delete('tree-frame')
        self.research_screen(overlay=True)
        # Only upload the exposed bands. The Tk canvas owns the viewport.
        x,y,w,h=self.tree_view.viewport
        for name,rect in [('tree-head',(199,7,3642,y)),('tree-foot',(199,y+h,3642,2153)),
                          ('tree-left',(199,y,x,y+h)),('tree-right',(x+w,y,3642,y+h))]:
            box=tuple(map(self.a.u,rect))
            if box[2]<=box[0] or box[3]<=box[1]:
                continue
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
        from research_view import ResearchView
        a,b=self.a,self.model
        order,cost=b.research_plan(self.pending)
        self.remaining=Decimal(b.info['rp'])-cost
        total='Cost: '+amount(cost)+'/'+display_points(b.info['rp'])
        span=self.skin.face(total,BODY,max(8,a.u(34)),WHITE,0).width
        counter_width=min(600,math.ceil(span/(2*a.s))+2)
        fresh=not overlay or not self.tree_canvas
        if fresh or counter_width!=self.tree_view.counter_width:
            view=ResearchView(self.files,counter_width)
            if not fresh and view.viewport!=self.tree_view.viewport:
                self.tree_canvas.destroy()
                self.tree_canvas=None
                self.nodes.clear()
                fresh=True
            self.tree_view=view
        if fresh:
            a.rect(199,7,3442,2145,self.theme.fill,self.theme.edge)
            self.tree_view.background(a,self.theme)
            a.text(245,61,'RESEARCH TREE',24)
        else:
            for box,image in self.tree_clean:
                a.img.paste(image,box)
        # Restore the original pixels beneath translucent controls on selection changes.
        self.tree_clean=[]
        for key in ('btn_clear','btn_research','available_rp','icon'):
            if key in self.tree_view.boxes:
                x,y,w,h=self.tree_view.boxes[key]
                box=tuple(map(a.u,(x,y,x+w+1,y+h+1)))
                self.tree_clean.append((box,a.img.crop(box)))
        self.action(3555,26,63,'Close',self.cancel,True,'X')
        a.rect(320,95,3200,48,self.theme.fill)
        a.text(1920,119,self.notice,19,GOLD,BODY,'c',3000)
        self.available=self.known.union(order)
        self.coords,self.limits=self.tree_view.graph(b.tech)
        for kind,limit in self.limits.items():
            self.offset[kind]=min(limit,max(0,self.offset[kind]))
        for box,data in self.tree_view.tracks(self.limits):
            if self.limits[data[0]]:
                self.hit(*box,'scroll',None,data=data)
        self.tree_view.controls(self,total,bool(order))

    def mount_tree(self):
        u=self.a.u
        x,y,w,h=self.tree_view.viewport
        if not w or not h:
            return
        left,top,right,bottom=map(u,(x,y,x+w,y+h))
        c=self.tree_canvas=tk.Canvas(self.area,bg=self.theme.fill,highlightthickness=0)
        c.place(x=self.left+left,y=self.top+top,width=right-left,height=bottom-top)
        c.configure(scrollregion=(0,0,right-left+u(self.limits['horizontal']),bottom-top+u(self.limits['tree'])))
        c.bind('<MouseWheel>',self.wheel)
        if 'unitsContainer' not in self.tree_view.disabled and 'scrollPane' not in self.tree_view.disabled:
            c.bind('<Button-1>',self.node_click)
        c.bind('<Motion>',self.node_hover)
        c.bind('<Leave>',lambda e:self.hide_tip(c))
        # Reuse exactly the visible slice of the frame and banner at every scroll position.
        self.tree_tile=ImageTk.PhotoImage(self.a.img.crop((left,top,right,bottom)),master=self)
        self.tree_backdrop=c.create_image(0,0,anchor='nw',image=self.tree_tile)
        self.links={}
        self.line_selection=set(self.pending)
        self.node_states={}
        if 'linesContainer' not in self.tree_view.hidden:
            for key,(x,y) in self.coords.items():
                for req in self.model.tech[key]['requires']:
                    if req in self.coords:
                        px,py=self.coords[req]
                        line=c.create_line(u(px),u(py),u(x),u(y),
                                      fill='#89704d' if key in self.pending else '#524c46',width=max(1,u(3)))
                        self.links.setdefault(key,[]).append(line)
        self.scroll_tree()

    def scroll_tree(self):
        c=self.tree_canvas
        u=self.a.u
        ox,oy=self.offset['horizontal'],self.offset['tree']
        self.hide_tip(c)
        _,_,width,height=self.tree_view.viewport
        c.xview_moveto(ox/(width+self.limits['horizontal']))
        c.yview_moveto(oy/(height+self.limits['tree']))
        if self.tree_backdrop is not None:
            c.coords(self.tree_backdrop,c.canvasx(0),c.canvasy(0))
        if self.node_job:
            self.after_cancel(self.node_job)
        visible={key:(x,y) for key,(x,y) in self.coords.items()
                 if ox-180<x<ox+width+180 and oy-230<y<oy+height+230}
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
        for (x,y,w,h),(kind,start,length,horizontal) in self.tree_view.tracks(self.limits):
            delta=(length-45)*self.offset[kind]/max(1,self.limits[kind])
            if horizontal:
                x,y,w,h=start+delta,y+3,45,h-6
            else:
                x,y,w,h=x+4,start+delta,w-8,45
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
                item=c.create_image(u(x),u(y),image=image,tags=('node',key))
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
        self.hits=[h for h in self.hits if h[4]=='card' or h[4]=='scroll' and h[7][0] in self.view.cards
                   or h[4] in ('Reinforcements','Support') or h[4].startswith('Stage ')]
        self.limits.pop('specs',None)
        u=self.a.u
        # The buttons may be above or beside their lists in overridden views.
        rects=[self.view.boxes[k] for k in set(self.view.actions.values()) if k in self.view.boxes]
        rects.append((0,self.view.footer[1],3840,self.view.footer[3]))
        sides=[tuple(map(u,corners(box))) for box in rects]
        if all(self.view.inspector[2:]):
            sides.append(tuple(map(u,corners(self.view.inspector))))
        for box in sides:
            self.a.img.paste(self.base.crop(box),box)
        self.controls()
        images=[]
        for box in sides:
            photo=ImageTk.PhotoImage(self.a.img.crop(box),master=self)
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
            if GRID[h[7][0]] in self.view.disabled:
                return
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
                    action='Recruit' if index in self.known else 'Research tree'
                    if self.view.active(self.view.actions[action]):
                        self.safe(self.recruit if index in self.known else self.tree)
                else:
                    self.safe(lambda:self.move(self.stage if kind=='army' else 0))
            else:
                # A drag does not need an intermediate preview of the source.
                self.draw_selection()
        elif h[5]:
            self.safe(h[5])

    def picked(self,event):
        x=event.x-self.left-self.a.u(self.view.preview[0])
        y=event.y-self.top-self.a.u(self.view.preview[1])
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
        target=self.view.target(x,y)
        if (kind=='store' and target in ('army','stage') and self.view.active('btn_buy_reinforcements')
                and (dragged or self.drag_distance_met(event))):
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
        elif self.preview_visible and contains(self.view.preview,x,y):
            self.zoom=1/max(.25,min(1/.45,1/self.zoom-event.delta/3000))
            self.paint_preview()
            return
        else:
            kind=next((key for key in ('specs','members') if key in self.view.boxes and
                       contains(self.view.boxes[key],x,y)),self.view.target(x,y))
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
        self.hits=[h for h in self.hits if not contains(self.view.inspector,h[0],h[1])]
        self.limits.pop('specs',None)
        box=tuple(map(self.a.u,corners(self.view.inspector)))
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
        if n!=6 and not 1<=n<=len(self.model.economy['caps']):
            return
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

    def sell_button(self,index):
        b=self.model
        caption=None
        sell=self.dismiss
        if index is not None:
            key=b.army.rows[index][0]
            currency='sp' if 'sp' in b.units.get(key,{}) else 'mp'
            try:
                credit=b.refund(index)
                caption=('+'+amount(credit),currency,0)
                if not credit and b.releasable(index):
                    sell=self.release
            except ValueError:
                if b.releasable(index):
                    caption=('+0',currency,0)
                    sell=self.release
        self.command('Sell',sell,caption is not None and not b.sharing,caption)

    def release(self):
        index=self.selected[1]
        title=self.title_for(self.model.army.rows[index][0])
        prompt='Sell '+title+' and its equipment for no refund?'
        if len(self.model.army.group(index))>1:
            prompt+='\nLinked units will remain in your army.'
        if messagebox.askyesno('Sell unit',prompt,parent=self,default=messagebox.NO):
            self.model.release(index)
            self.clear_selection()

    def dismiss(self):
        index=self.selected[1]
        if len(self.model.army.group(index))>1:
            title=self.title_for(self.model.army.rows[index][0])
            prompt='Sell '+title+'?\nLinked units will be detached and stay in your army.'
            if not messagebox.askyesno('Sell linked unit',prompt,parent=self,default=messagebox.NO):
                return
        self.model.dismiss(index)
        self.clear_selection()

    def clear_selection(self):
        self.selected=(None,None)
        self.member=None
        self.focus_part=self.hover_id=0
        self.refresh()

    def supply_indices(self,all_units):
        if all_units:
            return tuple(range(len(self.model.army.rows)))
        kind,index=self.selected
        return (index,) if kind in ('army','stage') else ()

    def supply_button(self,all_units):
        indices=self.supply_indices(all_units)
        name='Resupply all' if all_units else 'Resupply'
        b=self.model
        # Redraws and selection changes reuse the same all-army quote.
        if self.__dict__.get('quote_version')!=b.version:
            self.quote_version=b.version
            self.supply_quotes={}
        try:
            if indices not in self.supply_quotes:
                issues=[]
                quote=b.resupply(indices,issues=issues) if indices else (0,0)
                self.supply_quotes[indices]=(quote,issues)
            quote,issues=self.supply_quotes[indices]
            prices=[(amount(cost),key,Decimal(b.info[key])-cost)
                    for key,cost in zip(('mp','ap'),quote) if cost]
            if issues and not prices:
                prices=None
        except ValueError:
            # A click on an unpriced modded item explains the missing data.
            prices=None
        self.command(name,lambda:self.resupply(all_units),not b.sharing and prices!=[],prices or None)

    def resupply(self,all_units):
        indices=self.supply_indices(all_units)
        issues=[]
        spent=self.model.resupply(indices,apply=True,issues=issues)
        if issues:
            self.notice=('Partially resupplied. ' if any(spent) else '')+issues[0]
        elif not any(spent):
            self.notice='Not enough MP or AP for the next replacement, repair or round.'
        elif any(self.model.resupply(indices,issues=[])):
            summary=' and '.join(amount(cost)+' '+key for key,cost in zip(('MP','AP'),spent) if cost)
            self.notice='Partially resupplied for '+summary+'.'
        self.images.clear()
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
