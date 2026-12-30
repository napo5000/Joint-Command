"""Create and resume campaigns with the installed Conquest art and fonts."""
import tkinter as tk
from operation import campaign_mods,settings,missions
from campaign_names import draw as draw_name
from campaign_layout import CreationView,Popup,choice_id,creation_boxes
from goh_controls import caption as control_caption, text_style, picture
from campaign_labels import faction_names,region_names,faction_choices,mounted_flag,faction_order
from map_preview import region_previews
from PIL import ImageTk, Image
from goh_ui import menu_action,Skin, Surface, DC, GOLD, WHITE, ACTION, BODY
from catalog import Resources
from menu_motion import tween
from menu_material import artwork,popup_material,input_colors
from conquest import Save
from save_browser import SaveBrowser
from campaign_setup import create, TIERS

SIDES={'ger':'GERMANY','rus':'USSR','usa':'USA','eng':'COMMONWEALTH','fin':'FINLAND','jap':'JAPAN'}


def flag_background(skin,army,enemy,view):
    # The two selected_army pictures have their own alpha masks and overlap
    # slightly at native size. The full-width flag_* files are used elsewhere.
    base=Image.new('RGBA',(view.width,view.height))
    for name,side,edge in (('selected_army',army,'left'),('selected_enemy_army',enemy,'right')):
        if not view.has(name):
            continue
        node=view.controls.get(name)
        if node is not None:
            edge=node.get('placement',edge)
        flag=artwork(skin,view.art.get(name,DC+'selected_army_'+side))
        if flag is not None:
            x=0 if edge=='left' else base.width-flag.width
            base.alpha_composite(flag,(x,(base.height-flag.height)//2))
    return base


class CampaignDialog(SaveBrowser,tk.Frame):
    def __init__(self,app,home,out,root,resume):
        super().__init__(app,bg='#100e0d')
        self.app,self.home,self.out,self.resume=app,home,out,resume
        self.root_path=root
        self.fog=True
        self.difficulty,self.tier='normal','standard'
        self.commanders=app.commanders.get() if app.sandbox else 2
        self.hover=None
        self.actions={}
        self.sides=SIDES
        self.factor=app.scale*0.73
        self.ox=self.oy=0
        self.dragging=False
        u=self.u
        self.canvas=tk.Canvas(self,highlightthickness=0,bg='#100e0d')
        self.canvas.pack(fill='both',expand=True)
        self.image=self.canvas.create_image(0,0,anchor='nw')
        self.profile=app.profile.get() or app.profiles[0]
        self.army,self.enemy='ger','rus'
        self.region,self.size='ostfront','Normal'
        try:
            self.load_profile(self.profile)
            if not resume:
                self.name=tk.StringVar(self,value=draw_name(home,out))
        except Exception:
            self.destroy()
            raise
        self.canvas.bind('<Button-1>',self.click)
        self.canvas.bind('<Motion>',self.motion)
        self.canvas.bind('<Leave>',lambda e:self.highlight(None))
        self.notice=''
        self.background={}
        if resume:
            self.list_saves()
            self.canvas.bind('<MouseWheel>',self.scroll_saves)
            self.canvas.bind('<B1-Motion>',lambda e:self.drag_scroll(e) if self.dragging else None)
            self.canvas.bind('<Double-Button-1>',self.double_click)
            for key,step in [('Down',1),('Up',-1)]:
                self.canvas.bind('<'+key+'>',lambda e,n=step:self.move_selection(n))
            self.canvas.bind('<Next>',lambda e:self.move_selection(self.rows))
            self.canvas.bind('<Prior>',lambda e:self.move_selection(-self.rows))
            self.canvas.bind('<Home>',lambda e:self.move_selection(-len(self.saves)))
            self.canvas.bind('<End>',lambda e:self.move_selection(len(self.saves)))
            self.canvas.bind('<Return>',lambda e:menu_action(self.root_path,self.submit)())
        else:
            self.field=tk.Entry(self,textvariable=self.name,bg='#211b15',fg=WHITE,
                                font=('Consolas',-u(14)),bd=0,insertbackground=WHITE,
                                selectbackground='#815c31',highlightthickness=0)
            self.field.selection_range(0,'end')
            self.field.bind('<Return>',lambda e:menu_action(self.root_path,self.submit)())
        target=self.canvas if resume else self.field
        target.bind('<Escape>',lambda e:menu_action(self.root_path,self.destroy)())
        self.canvas.bind('<Configure>',self.layout)
        self.place(x=0,y=0,relwidth=1,relheight=1)
        self.lift()
        self.layout()
        target.focus_set()
        self.bind('<Map>',lambda e:tween(self,lambda t:self.place_configure(x=round(self.u(28)*(1-t)))))

    def layout(self,event=None):
        w,h=(event.width,event.height) if event else (self.app.winfo_width(),self.app.winfo_height())
        if min(w,h)<300:
            w,h=self.app.u(660),self.app.u(470)
        if getattr(self,'layout_size',None)==(w,h):
            return
        self.layout_size=w,h
        width,height=(900,640) if self.resume else self.dimensions()
        self.factor=min(w/900,h/height)
        self.ox=(w-self.u(width))//2
        self.oy=(h-self.u(height))//2
        self.canvas.coords(self.image,self.ox,self.oy)
        self.draw()

    def double_click(self,event):
        key=self.hit(event)
        if isinstance(key,tuple) and key[0]=='save' and self.slot==key[1]:
            menu_action(self.root_path,self.submit)()
        else:
            self.click(event)

    def u(self,n):
        return round(n*self.factor)

    def destroy(self):
        if hasattr(self,'skin'):
            self.skin.close()
            self.files.close()
        super().destroy()
        if getattr(self.app,'campaign_page',None) is self:
            self.app.campaign_page=None
            if self.app.canvas.winfo_exists():
                self.app.focus_set()
                self.app.canvas.reveal()

    def load_profile(self,profile):
        mods=campaign_mods(self.home,profile,self.root_path)
        from menu_warmup import take
        skin=None if self.resume else take(self.app,('New campaign',mods))
        files=skin.files if skin else Resources(self.root_path,mods,menu='load' if self.resume else 'create')
        try:
            skin=skin or Skin(files)
            if self.resume:
                self.popup=Popup(files)
                self.configure_browser(files)
            else:
                self.configure_rules(files)
            self.material=None
        except Exception:
            if skin:
                skin.close()
            files.close()
            raise
        if hasattr(self,'skin'):
            self.skin.close()
            self.files.close()
            self.background.clear()
            self.layout_size=None
        self.skin,self.files=skin,files

    def configure_rules(self,files):
        regions,sizes,pools=files.__dict__.pop('initial_settings',None) or settings(files)
        self.map_previews=region_previews(files,pools)
        self.view=files.__dict__.pop('initial_view',None) or CreationView(files)
        self.popup=self.view.popup
        self.difficulties=self.view.choices('difficulty',dict(easy='Easy',normal='Normal',hard='Hard',heroic='Hardcore'))
        self.tiers=self.view.choices('resources',{k:v for k,v in zip(TIERS,('Low','Medium','High','Very High'))
                                               if 'set/dynamic_campaign/resources_'+k+'.set' in files.files})
        names={'Short':'Small','Normal':'Medium','Long':'Large','Very Long':'Very Large'}
        lengths=self.view.choices('duration',{k:names.get(k,k) for k in sizes})
        if self.difficulties and self.__dict__.get('difficulty') not in self.difficulties:
            self.difficulty='normal' if 'normal' in self.difficulties else next(iter(self.difficulties))
        if self.tiers and self.__dict__.get('tier') not in self.tiers:
            self.tier='standard' if 'standard' in self.tiers else next(iter(self.tiers))
        if not self.view.has('cb_fog_of_war'):
            self.fog=True
        # MapSelection schedules can exclude a complete theater at a given length.
        self.region_sizes={r:{s:sizes[s] for s in (lengths or sizes)
                              if not files.mods or missions(files,pools[r],s)} for r in regions}
        regions={r:pairs for r,pairs in regions.items() if self.region_sizes[r]}
        if not regions:
            raise ValueError('No installed Conquest missions for the active mods.')
        self.duration_labels=lengths
        labels=faction_names(files)
        self.region_labels=region_names(files)
        self.regions=regions
        pairs=[pair for region in regions.values() for pair in region]
        self.army_ids=faction_order(files,dict.fromkeys(side for pair in pairs for side in pair))
        self.armies=self.ordered(a for a,_ in pairs)
        choices=faction_choices((side for pair in pairs for side in pair),{**SIDES,**labels})
        self.sides={side:name.upper() for side,name in choices.items()}
        self.side_flags={}
        self.wide_factions=any(len(label)>13 for label in self.sides.values())
        # Base region buttons depict specific WWII opponents. Conversions
        # without those armies should show the mod's art or a text label.
        self.custom_regions=self.sides.keys().isdisjoint(('ger','rus','usa','eng','fin'))
        self.army=self.armies[0]
        self.enemy=None
        if self.region not in regions or not any(a==self.army for a,_ in regions[self.region]):
            self.region=next(r for r,pairs in regions.items() if any(a==self.army for a,_ in pairs))
        self.align('region')

    def ordered(self,codes):
        return sorted(dict.fromkeys(codes),key=lambda c:self.army_ids.get(c,10**9))

    def align(self,changed):
        if changed=='region' and not any(a==self.army for a,_ in self.regions[self.region]):
            self.army=self.ordered(a for a,_ in self.regions[self.region])[0]
        matches=[(r,b) for r,pairs in self.regions.items() for a,b in pairs if a==self.army]
        self.available_regions=list(dict.fromkeys(r for r,_ in matches))
        if self.region not in self.available_regions:
            self.region=self.available_regions[0]
        self.sizes=self.region_sizes[self.region]
        self.lengths={s:self.duration_labels[s] for s in self.sizes if s in self.duration_labels}
        if self.size not in self.sizes:
            self.size=next(iter(self.sizes))
        self.enemies=self.ordered(b for r,b in matches if r==self.region)
        if self.enemy not in self.enemies:
            self.enemy=self.enemies[0]

    def cycle(self,attr,choices,step):
        values=list(choices)
        value=values[(values.index(getattr(self,attr))+step)%len(values)]
        if attr=='profile':
            try:
                self.load_profile(value)
            except Exception as exc:
                self.notice=str(exc)
                self.draw()
                return
        self.choose(attr,value)

    def faction_menu(self,key,values):
        return self.choice_menu(key,sorted(values,key=self.sides.get),self.sides)

    def choice_menu(self,key,ordered,labels):
        menu=tk.Menu(self,tearoff=False)
        try:
            for i in range(0,len(ordered),14):
                group=ordered[i:i+14]
                target=menu
                if len(ordered)>14:
                    target=tk.Menu(menu,tearoff=False)
                    menu.add_cascade(label=labels[group[0]][:16]+' ... '+labels[group[-1]][:16],menu=target)
                for code in group:
                    target.add_command(label=labels[code],command=lambda c=code:self.choose(key,c))
            menu.tk_popup(*self.winfo_pointerxy())
        finally:
            menu.destroy()

    def hit(self,event):
        for key,(x,y,w,h,_) in self.actions.items():
            if self.u(x)<=event.x-self.ox<self.u(x+w) and self.u(y)<=event.y-self.oy<self.u(y+h):
                return key

    def highlight(self,key):
        if key!=self.hover:
            self.hover=key
            self.canvas.configure(cursor='hand2' if key else '')
            self.draw()

    def motion(self,event):
        self.highlight(self.hit(event))

    def click(self,event):
        key=self.hit(event)
        self.dragging=key=='scroll'
        if self.dragging:
            self.drag_scroll(event)
        elif key:
            menu_action(self.root_path,self.actions[key][-1])()

    def dimensions(self):
        margin=self.popup.margin
        header=artwork(self.skin,self.popup.frame+'/header') if self.popup.header else None
        self.header_height=min(140,header.height) if header else 0
        return self.view.width+2*margin,self.view.height+2*margin+self.header_height

    def surface(self,width,height):
        a=Surface(self.skin,self.factor,width,height)
        if self.__dict__.get('material') is None or self.material.size!=(width,height):
            self.material=popup_material(self.skin,self.popup,width,height)
            self.field_bg,self.edge=input_colors(self.skin,self.popup)
        a.picture(self.material,0,0,width,height)
        return a

    def draw(self):
        self.actions.clear()
        if self.resume:
            a=self.draw_browser()
            self.photo=ImageTk.PhotoImage(a.img,master=self)
            self.canvas.itemconfigure(self.image,image=self.photo)
            return
        width,height=self.dimensions()
        a=self.surface(width,height)
        view=self.view
        body=view.base_font if self.skin.load_font(view.base_font) else BODY
        pair=self.army,self.enemy
        if pair not in self.background:
            self.background={pair:flag_background(self.skin,*pair,view)}
        a.picture(self.background[pair],self.popup.margin,self.popup.margin+self.header_height,
                  view.width,view.height)
        left=max(20,round(-self.ox/self.factor)+18)
        head_y=(self.header_height or 60)/2+4
        if self.popup.header:
            a.text(width/2 if self.popup.centered else left,head_y,view.label('create_campaign','CREATE CONQUEST'),
                   11,WHITE,body,'c' if self.popup.centered else 'l',460)
        def sprite(key,name,x,y,w,h,fn,selected=False,fallback=''):
            if fn:
                self.actions[key]=(x,y,w,h,fn)
            state=3 if not fn else 2 if selected else 1 if key==self.hover else 0
            path=self.view.art.get(name,'skin/game/button/'+name)
            custom=self.custom_regions and name.startswith('region_')
            if path.endswith(('.tga','.dds','.png')):
                icon=artwork(self.skin,path,mounted_only=custom)
            else:
                icon=artwork(self.skin,path+'_0'+str(state),mounted_only=custom)
                if not icon and state:
                    icon=artwork(self.skin,path+'_00',mounted_only=custom)
            if icon:
                a.picture(icon,x,y,w,h)
            else:
                a.rect(x,y,max(0,w-2),max(0,h-2),None,GOLD if selected or self.hover==key else '#725b3a',1)
                lines=fallback.split(' ',1) if len(fallback)>9 else [fallback]
                for i,line in enumerate(lines):
                    a.text(x+w/2,y+h/2+(2*i+1-len(lines))*8,line,12,WHITE,BODY,'c',max(1,w-6))
        sprite('close','close',width-left-30,head_y-23,32,48,self.destroy,fallback='X')
        groups={'difficulty':('difficulty',self.difficulties),'tier':('resources',self.tiers),
                'size':('duration',self.lengths)}
        players={2:'2 players',3:'3 players',4:'4 players'}
        choices={choice_id(group,v):(key,v,text) for key,(group,values) in groups.items()
                 for v,text in values.items()}
        choices.update({'jc_'+str(v):('commanders',v,text) for v,text in players.items()})
        profiles=len(self.app.profiles)>1
        defaults={'choose_name':'Name','select_army':'Faction','select_enemy_army':'Enemy Nation',
                  'select_region':'Region','select_difficulty':'Difficulty','select_resources':'Economy',
                  'select_duration':'Operation Size','advanced':'Advanced','players':'Players','profile':'Profile'}
        captions={view.texts[k]:text for k,(_,_,text) in choices.items() if view.texts.get(k)}
        labels={**view.labels,**captions}
        def caption(node,default='',size=11,color=WHITE,font=body):
            text=node.find('Text') if node is not None else None
            if text is not None and not default:
                default=defaults.get(text.get('key','').lower().rsplit('/',1)[-1],'')
            return (control_caption(node,labels,default),
                    *text_style(node,self.skin,size,color,font,scale=.70,limit=34))
        def measure(node):
            if node.tag=='StaticText':
                text,size,color,font=caption(node)
                if text:
                    img=self.skin.face(text[:160],font,size,color,550)
                    return img.width+2,max(size+4,img.height)
            return 0,0
        def state_image(stem,n):
            if stem:
                return artwork(self.skin,stem if stem.endswith(('.tga','.png','.dds')) else stem+'_0'+str(n))
        sizes={'il_campaign_name':(280,28),'cb_fog_of_war':(210,24),'btn_create_campaign':(168,36),
               'txt_profile':(280,26),'btn_profile_prev':(50,30),'btn_profile_next':(50,30)}
        default_stem=next((p for k,p in view.art.items() if k.startswith('btn_difficulty_')),None)
        stems={}
        for key in choices:
            stems[key]=default_stem if key.startswith('jc_') else view.art.get(key)
            icon=state_image(stems[key],0)
            sizes[key]=(min(160,icon.width),min(52,icon.height)) if icon else (110,30)
        for group in ('army','enemy_army'):
            sizes['txt_selected_'+group]=(330 if self.wide_factions and not view.centered else 250,48)
            for direction in ('prev','next'):
                key='btn_'+group+'_'+direction
                icon=state_image(view.art.get(key),0)
                sizes[key]=(min(80,icon.width),min(72,icon.height)) if icon else (50,48)
        for region in self.available_regions:
            sizes['region_'+region]=(min(100,520/len(self.available_regions)),56)
        boxes=creation_boxes(view,groups,self.available_regions,profiles,sizes,measure,self.wide_factions)
        boxes={key:(x,y+self.header_height,w,h) for key,(x,y,w,h) in boxes.items()}
        for node,box in boxes.items():
            if (getattr(node,'tag',None)=='PictureDialog' and node.get('id') not in
                    ('selected_army','selected_enemy_army') and node.get('resource')):
                picture(a,node,box)
        field=self.__dict__.get('field')
        if 'il_campaign_name' in boxes:
            x,y,w,h=boxes['il_campaign_name']
            a.rect(x,y,w,h,self.field_bg,self.edge,1)
            if field is not None:
                field.configure(bg=self.field_bg,font=('Consolas',-self.u(15)),selectbackground=self.edge)
                field.place(x=self.ox+self.u(x+5),y=self.oy+self.u(y+3),
                            width=max(1,self.u(x+w-5)-self.u(x+5)),height=max(1,self.u(y+h-3)-self.u(y+3)))
        elif field is not None:
            field.place_forget()
        for key,group,values,value in [('profile','profile',self.app.profiles,self.profile),
                                       ('army','army',self.armies,self.army),
                                       ('enemy','enemy_army',self.enemies,self.enemy)]:
            large=key!='profile'
            text_id='txt_selected_'+group if large else 'txt_profile'
            if text_id not in boxes:
                continue
            x,y,w,h=boxes[text_id]
            if large:
                style=text_style(view.controls.get(text_id),self.skin,28,'#d6a260',ACTION,scale=.69,limit=34)
                a.text(x+w/2,y+h/2,self.sides[value],*style,'c',w,False)
                if len(values)>8:
                    self.actions[key]=(x,y,w,h,lambda k=key,v=values:self.faction_menu(k,v))
            else:
                a.text(x+w/2,y+h/2,value,14,WHITE,body,'c',w,False)
            for step,direction in ((-1,'left'),(1,'right')):
                control='btn_'+group+('_prev' if step<0 else '_next')
                if control not in boxes:
                    continue
                command=(lambda n=step,k=key,v=values:self.cycle(k,v,n)) if len(values)>1 else None
                name=control if control in view.art else 'flag_'+direction
                bx,by,bw,bh=boxes[control]
                icon=state_image(view.art.get(name,'skin/game/button/'+name),0)
                iw=min(bw,icon.width) if icon else bw
                sprite(key+direction,name,bx+(bw-iw)/2,by,iw,bh,command,fallback='<' if step<0 else '>')
                if command:
                    self.actions[key+direction]=(bx,by,bw,bh,command)
                if large and step<0 and not view.centered:
                    if value not in self.side_flags:
                        self.side_flags[value]=mounted_flag(self.skin,value)
                    flag=self.side_flags[value]
                    if flag:
                        scale=min(44/flag.width,24/flag.height)
                        fw,fh=flag.width*scale,flag.height*scale
                        a.picture(flag,bx-fw-6,by+(bh-fh)/2,fw,fh)
        overlays={node.find('Text').get('key','').lower():(node,rect)
                  for node,rect in boxes.items() if getattr(node,'tag',None)=='StaticText'
                  and node.find('Text') is not None}
        for control,(key,v,text) in choices.items():
            if control not in boxes:
                continue
            x,y,w,h=boxes[control]
            tag=(key,v)
            self.actions[tag]=(x,y,w,h,lambda k=key,t=v:self.choose(k,t))
            active=getattr(self,key)==v
            hover=self.hover==tag
            art=state_image(stems[control],2 if active else 1 if hover else 0)
            if art:
                a.picture(art,x,y,w,h)
            else:
                a.rect(x,y,w,h,'#382818' if hover else None,GOLD if active or hover else self.edge,1)
                if active:
                    a.rect(x,y,4,h,'#ffbd65')
            node,(tx,ty,tw,th)=overlays.get(view.texts.get(control),(view.controls.get(control),(x,y,w,h)))
            a.text(tx+tw/2,ty+th/2,*caption(node,text),'c',tw,False)
        for r in self.available_regions:
            control='region_'+r
            if control in boxes:
                sprite(('region',r),control,*boxes[control],lambda t=r:self.choose('region',t),
                       self.region==r,self.region_labels.get(r,r.replace('_',' ').title()))
        hovering=isinstance(self.hover,tuple) and self.hover[0]=='region'
        region=self.hover[1] if hovering else self.region
        for node,(x,y,w,h) in boxes.items():
            if getattr(node,'tag',None)!='StaticText' or node.find('Text') is None:
                continue
            path=node.find('Text').get('key','').lower()
            if path in captions or node.get('id','').startswith('txt_selected_'):
                continue
            if '/region_note_' in path and not path.endswith('/region_note_'+region):
                continue
            a.text(x+w/2,y+h/2,*caption(node),'c',w)
        if hovering and 'region_'+region in boxes:
            x,y,w,h=boxes['region_'+region]
            previews=self.map_previews(region,size=self.size)
            right=width-left
            pos=max((bx+bw for k,(bx,by,bw,bh) in boxes.items() if k in choices or
                     isinstance(k,str) and k.startswith('region_')),default=x+w)+10
            for i,image in enumerate(previews):
                if right-pos<66:
                    break
                cy=y+h/2+(i-(len(previews)-1)/2)*120
                pw=min(right-pos,200,112*image.width/image.height)
                ph=pw*image.height/image.width
                px=(right+pos-pw)/2
                a.picture(image,px,cy-ph/2,pw,ph)
                a.rect(px,cy-ph/2,pw,ph,None,GOLD,1)
            note='main_menu2/dynamic_campaign/region_note_'+region
            if (self.region_labels.get(region) and not (note in overlays and view.labels.get(note))
                    and artwork(self.skin,'skin/game/button/region_'+region+'_00',mounted_only=self.custom_regions)):
                a.text(x+w/2,y+h+5,self.region_labels[region],10,GOLD,body,'c',400)
        if 'cb_fog_of_war' in boxes:
            x,y,w,h=boxes['cb_fog_of_war']
            self.actions['fog']=(x,y,w,h,lambda:self.choose('fog',not self.fog))
            y+=h/2
            a.rect(x,y-9,18,18,self.field_bg,GOLD if self.hover=='fog' else WHITE,1)
            if self.fog:
                a.rect(x+4,y-5,10,10,'#ffcf73')
            a.text(x+28,y,*caption(view.controls.get('cb_fog_of_war'),'Enable Fog of war'),'l',max(1,w-28))
        notice=self.notice or self.files.mod_notice
        if notice:
            a.text(width/2,height-23,notice,13,'#ffb47d',body,'c',840)
        if 'btn_create_campaign' in boxes:
            x,y,w,h=boxes['btn_create_campaign']
            self.actions['continue']=(x,y,w,h,self.submit)
            path=view.art.get('btn_create_campaign')
            if path:
                a.picture(artwork(self.skin,path),x,y,w,h)
            text,size,color,font=caption(view.controls.get('btn_create_campaign'),'CONTINUE',18,WHITE,ACTION)
            a.text(x+w/2,y+h/2,text,size,GOLD if self.hover=='continue' else color,font,'c',max(1,w-10))
        self.photo=ImageTk.PhotoImage(a.img,master=self)
        self.canvas.itemconfigure(self.image,image=self.photo)

    def choose(self,key,value):
        setattr(self,key,value)
        if key in ('army','enemy','region'):
            self.align(key)
            self.background.clear()
        if key=='profile':
            if self.resume:
                self.list_saves()
            self.layout()
            return
        self.notice=''
        self.draw()

    def submit(self):
        if 'continue' not in self.actions:
            return
        try:
            if self.resume:
                if not self.info_rows or self.confirm_delete:
                    return
                save=Save(self.saves[self.slot])
                self.app.select_campaign(save)
            else:
                save=create(self.home,self.out,self.files,self.profile,self.name.get(),
                            self.army,self.enemy,self.tier,self.difficulty,region=self.region,size=self.size,fog=self.fog)
                self.app.select_campaign(save,commanders=self.commanders)
        except Exception as exc:
            self.notice=str(exc)
            self.draw()
            return
        self.destroy()
