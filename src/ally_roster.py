"""Read-only stage lists inside the two commander cards."""
from io import BytesIO
import tkinter as tk
from PIL import Image, ImageTk
from army_builder import label
from capacity import shared_unit, display_points
from conquest_menu import ACCENT, EDGE, INK, PANEL
from peer_card import icons
from planner import STAGES


def deployment(save):
    return tuple((key,stage) for key,stage,_ in save.army.rows if stage) if save else ()


def unlocked(save):
    return unlocked_info(save.info) if save else ()


def unlocked_info(info):
    research=info.get('unlockedResearch','')
    return tuple(i for i in range(2,6) if '{"reinforcement_stage_%d"}'%i in research)


def local_preview(app):
    if app.planner and not app.planner.testing:
        draft=app.planner.model.draft
    elif app.role=='host':
        return app.local_stages,app.local_unlocks
    else:
        draft=app.local if not app.reset_digest else None
    return deployment(draft),unlocked(draft)


def decode_unlocks(value):
    if isinstance(value,(list,tuple)) and len(value)<=4:
        return tuple(i for i in value if type(i) is int and 2<=i<=5)
    return ()


def decode(rows):
    # Only accept catalog identifiers. Portraits and costs are resolved locally.
    if not isinstance(rows,(list,tuple)) or len(rows)>1024:
        return None
    result=[]
    for row in rows:
        if not isinstance(row,(list,tuple)) or len(row)!=2:
            return None
        key,stage=row
        if not (isinstance(key,str) and 0<len(key)<=160 and key.isprintable()
                and type(stage) is int and 1<=stage<=6):
            return None
        result.append((key,stage))
    return tuple(result)


def groups(rows,rules,faction,extra,unlocks=()):
    economy=rules['economy']
    units=rules['factions'].get(faction,{}).get('units',{})
    waves=[[] for _ in STAGES]
    for key,stage in rows:
        spec=units.get(key) or shared_unit(rules,key) or extra.get(key,{})
        waves[stage].append((key,spec))
    for stage,items in enumerate(waves[1:],1):
        # As in Builder.known(), a deployed squad also proves its stage
        # is available on older campaign saves without a research entry.
        if not items and stage!=1 and stage not in unlocks:
            continue
        cap=economy.get('special','?') if stage==6 else economy['caps'][stage-1]
        costs=[spec.get('cp') for _,spec in items if stage!=6 or 'sp' in spec]
        used=str(sum(cp for cp in costs if cp is not None))
        yield STAGES[stage],used+('+?' if None in costs else '')+'/'+display_points(cap),items


class Roster(tk.Frame):
    def __init__(self,parent,app,mine,preview=None):
        super().__init__(parent,bg=PANEL)
        self.mine=mine
        self.preview=preview
        self.drag=None
        self.app=app
        self.photos,self.names=app.__dict__.get('round_art',{}).get(mine,({},{})) if not app.resources else ({},{})
        self.shown=self.hovered=None
        u=app.u
        self.c=c=tk.Canvas(self,bg=PANEL,width=u(270),height=u(151),highlightthickness=0,
                           yscrollincrement=1)
        self.bar=tk.Canvas(self,width=u(7),height=1,highlightthickness=0,bg=PANEL,cursor='hand2')
        self.bar.bind('<Button-1>',self.start_drag)
        self.bar.bind('<B1-Motion>',self.drag_bar)
        self.bar.bind('<MouseWheel>',self.wheel)
        c.pack(side='left',fill='both',expand=True)
        c.bind('<Configure>',lambda e:self.paint())
        c.bind('<MouseWheel>',self.wheel)
        c.bind('<Motion>',self.hover)
        c.bind('<Leave>',self.hide)
        self.helmet=ImageTk.PhotoImage(icons()['cp'].resize((u(20),u(22)),Image.Resampling.LANCZOS),
                                       master=c) if 'cp' in icons() else None
        self.refresh()

    def refresh(self):
        app=self.app
        if self.preview:
            faction,stages,unlocks=self.preview()
        elif self.mine:
            faction=app.local.info['army'] if app.local else app.factions.get(app.faction.get())
            stages,unlocks=local_preview(app)
        else:
            faction=app.net.peer_faction or (app.other.info['army'] if app.other else None)
            stages,unlocks=app.remote_stages,app.remote_unlocks
        state=stages,unlocks,faction
        if self.shown==state:
            return
        self.shown=state
        self.tiles=[]
        u=app.u
        y=0
        self.headers=[]
        if stages is not None:
            for stage,count,items in groups(stages,app.rules,faction,(app.host_units or {}).get(faction,{}),unlocks):
                self.headers.append((y,stage,count))
                y+=u(29)
                for i,(key,spec) in enumerate(items):
                    self.tiles.append((u(3+51*(i%5)),y+u(61)*(i//5),key,spec))
                y+=u(61)*((len(items)+4)//5)
        height=max(u(90),min(y,u(151)))
        self.height=height
        self.total=max(height,y)
        if y>height:
            self.bar.pack(side='right',fill='y',before=self.c)
        else:
            self.bar.pack_forget()
        self.c.configure(height=height,scrollregion=(0,0,0,self.total))
        self.paint()

    def freeze(self):
        names=self.app.resources.names()
        self.names={key:names.get(key.lower()) or label(key) for _,_,key,_ in self.tiles}
        self.photos={key:self.portrait(key,spec) for _,_,key,spec in self.tiles}
        return self.photos,self.names

    def portrait(self,key,spec):
        if not self.app.resources:
            return self.photos.get(key)
        if key not in self.photos:
            files=self.app.resources
            photo=None
            try:
                art=spec.get('icon') or files.icon(key)
                if art:
                    with Image.open(BytesIO(files.read(art[0]))) as image:
                        photo=ImageTk.PhotoImage(image.convert('RGBA').resize(
                            (self.app.u(44),self.app.u(55)),Image.Resampling.LANCZOS),master=self.c)
            except (KeyError,ValueError,OSError):
                pass
            self.photos[key]=photo
        return self.photos[key]

    def paint(self):
        c,u,font=self.c,self.app.u,self.app.font
        self.hide()
        c.delete('all')
        top=c.canvasy(0)
        bottom=top+self.height
        width=c.winfo_width() if c.winfo_width()>1 else u(258)
        self.paint_bar(top)
        for y,stage,count in self.headers:
            if y>bottom or y+u(29)<top:
                continue
            c.create_rectangle(0,y,width,y+u(26),fill='#34291f',outline='')
            c.create_rectangle(u(4),y+u(4),u(35),y+u(22),fill='#ac7a36',outline='#d4a96b')
            c.create_text(u(20),y+u(13),text=stage,font=font(15),fill=INK)
            if self.helmet:
                c.create_image(width-u(14),y+u(13),image=self.helmet)
            else:
                count+=' CP'
            c.create_text(width-u(27),y+u(13),anchor='e',text=count,font=font(17,True),fill=INK)
        for x,y,key,spec in self.tiles:
            if y>bottom or y+u(55)<top:
                continue
            photo=self.portrait(key,spec)
            if photo:
                c.create_image(x,y,image=photo,anchor='nw')
            else:
                c.create_text(x+u(22),y+u(27),text=label(key)[:3],fill=INK,font=font(14,True))
            c.create_rectangle(x,y,x+u(44),y+u(55),outline=EDGE)

    def paint_bar(self,top):
        if self.total<=self.height:
            return
        u,bar=self.app.u,self.bar
        bar.delete('all')
        self.thumb=max(u(18),round(self.height*self.height/self.total))
        self.start=round(top*(self.height-self.thumb)/(self.total-self.height))
        bar.create_rectangle(u(3),0,u(5),self.height,fill='#534537',outline='')
        bar.create_rectangle(u(1),self.start,u(7),self.start+self.thumb,fill='#997549',outline='')
        for n in (-1,0,1):
            y=self.start+self.thumb//2+n*u(3)
            bar.create_line(u(2),y,u(6),y,fill='#604727')

    def start_drag(self,event):
        self.drag=event.y-self.start
        if not 0<=self.drag<=self.thumb:
            self.drag=self.thumb/2
            self.drag_bar(event)

    def drag_bar(self,event):
        if self.total>self.height and self.drag is not None:
            ratio=max(0,min(1,(event.y-self.drag)/(self.height-self.thumb)))
            self.scroll('moveto',ratio*(self.total-self.height)/self.total)

    def scroll(self,*args):
        self.c.yview(*args)
        self.paint()

    def wheel(self,event):
        self.scroll('scroll',-round(event.delta*self.app.u(45)/120),'units')
        return 'break'

    def hide(self,event=None):
        self.c.delete('tip')
        self.hovered=None

    def hover(self,event):
        c,u=self.c,self.app.u
        pos=c.canvasy(event.y)
        for x,y,key,_ in self.tiles:
            if x<=event.x<x+u(44) and y<=pos<y+u(55):
                if self.hovered==(x,y):
                    return
                self.hide()
                self.hovered=(x,y)
                name=self.names.get(key) or (self.app.resources and self.app.resources.names().get(key.lower())) or label(key)
                text=c.create_text(c.winfo_width()//2,0,text=name,width=c.winfo_width()-u(20),fill=INK,
                                   font=self.app.font(16,True),tags='tip',anchor='n')
                left,t,right,b=c.bbox(text)
                dy=y-u(9)-b if y-b>c.canvasy(0)+u(9) else y+u(60)
                dy=max(c.canvasy(0)+u(5),min(dy,c.canvasy(c.winfo_height())-b-u(5)))
                c.move(text,0,dy)
                box=c.create_rectangle(left-u(6),t+dy-u(4),right+u(6),b+dy+u(4),
                                       fill='#141210',outline=ACCENT,tags='tip')
                c.tag_lower(box,text)
                return
        if self.hovered:
            self.hide()
