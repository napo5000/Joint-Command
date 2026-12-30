"""Create and resume campaigns with the installed Conquest art and fonts."""
import tkinter as tk
from operation import active_mods,settings
from campaign_names import draw as draw_name
from PIL import ImageTk, Image
from goh_ui import menu_action,Skin, Surface, DC, GOLD, WHITE, ACTION, BODY
from catalog import Resources
from game_backdrop import soften
from menu_motion import tween
from conquest import Save
from save_browser import SaveBrowser, ROWS
from campaign_setup import create, TIERS

SIDES={'ger':'GERMANY','rus':'USSR','usa':'USA','eng':'COMMONWEALTH','fin':'FINLAND'}


def flag_background(skin,army,enemy):
    base=Image.new('RGBA',(1180,510),'#100f0e')
    for side in (enemy,army):
        flag=skin.asset(DC+'flag_'+side+'.tga')
        if flag:
            if side==army:
                flag=flag.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            base.alpha_composite(flag)
    return Image.blend(Image.new('RGB',base.size,'#0c0b0b'),soften(base.convert('RGB')),.50)


class CampaignDialog(SaveBrowser,tk.Frame):
    def __init__(self,app,home,out,root,resume):
        super().__init__(app,bg='#100e0d')
        self.app,self.home,self.out,self.resume=app,home,out,resume
        self.root_path=root
        self.fog=True
        self.commanders=2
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
        self.difficulty,self.tier='normal','standard'
        self.notice=''
        self.background={}
        if (self.army,self.enemy)==('ger','rus') and hasattr(self.skin,'initial_flags'):
            self.background[self.army]=self.skin.initial_flags
            del self.skin.initial_flags
        if resume:
            self.list_saves()
            self.canvas.bind('<MouseWheel>',self.scroll_saves)
            self.canvas.bind('<B1-Motion>',lambda e:self.drag_scroll(e) if self.dragging else None)
            self.canvas.bind('<Double-Button-1>',self.double_click)
            for key,step in [('Down',1),('Up',-1),('Next',ROWS),('Prior',-ROWS),('Home',-len(self.saves)),('End',len(self.saves))]:
                self.canvas.bind('<'+key+'>',lambda e,n=step:self.move_selection(n))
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
        self.factor=min(w/900,h/640)
        self.ox=(w-self.u(900 if self.resume else 1180))//2
        self.oy=(h-self.u(640))//2
        self.canvas.coords(self.image,self.ox,self.oy)
        if not self.resume:
            self.field.configure(font=('Consolas',-self.u(16)))
            self.field.place(x=self.ox+self.u(470),y=self.oy+self.u(126),width=self.u(418),height=self.u(21))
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
        mods=None if self.resume else active_mods(self.home,profile)
        from menu_warmup import take
        skin=None if self.resume else take(self.app,('New campaign',mods))
        files=skin.files if skin else Resources(self.root_path,mods,menu='load' if self.resume else 'create')
        try:
            skin=skin or Skin(files)
            if not self.resume:
                self.configure_rules(files)
        except Exception:
            files.close()
            raise
        if hasattr(self,'skin'):
            self.skin.close()
            self.files.close()
            self.background.clear()
        self.skin,self.files=skin,files

    def configure_rules(self,files):
        self.regions,self.sizes,_=files.__dict__.pop('initial_settings',None) or settings(files)
        pairs=[pair for region in self.regions.values() for pair in region]
        self.armies=list(dict.fromkeys(a for a,_ in pairs))
        self.sides={side:SIDES.get(side,'JAPAN' if side=='jap' else side.upper()) for pair in pairs for side in pair}
        # GOH defines a spare Unlimited layout outside the creation menu.
        if len(self.sizes)>1:
            self.sizes.pop('Unlimited',None)
        if self.size not in self.sizes:
            self.size=next(iter(self.sizes))
        if self.region not in self.regions:
            self.region=next(iter(self.regions))
        self.align('region')

    def align(self,changed):
        if changed=='region' and not any(a==self.army for a,_ in self.regions[self.region]):
            self.army=self.regions[self.region][0][0]
        matches=[(r,b) for r,pairs in self.regions.items() for a,b in pairs if a==self.army]
        self.available_regions=list(dict.fromkeys(r for r,_ in matches))
        if self.region not in self.available_regions:
            self.region=self.available_regions[0]
        self.enemies=[b for r,b in matches if r==self.region]
        if self.enemy not in self.enemies:
            self.enemy=self.enemies[0]

    def cycle(self,attr,choices,step):
        values=list(choices)
        value=values[(values.index(getattr(self,attr))+step)%len(values)]
        if attr=='profile' and not self.resume:
            try:
                self.load_profile(value)
            except Exception as exc:
                self.notice=str(exc)
                self.draw()
                return
        self.choose(attr,value)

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

    def draw(self):
        self.actions.clear()
        if self.resume:
            a=self.draw_browser()
            self.photo=ImageTk.PhotoImage(a.img,master=self)
            self.canvas.itemconfigure(self.image,image=self.photo)
            return
        a=Surface(self.skin,self.factor,1180,640)
        if self.army not in self.background:
            self.background[self.army]=flag_background(self.skin,self.army,self.enemy)
        a.picture(self.background[self.army],4,65,1172,510)
        a.rect(2,2,1175,635,None,'#856e4f',2)
        a.rect(5,5,1169,629,None,'#493925',1)
        for y in (11,54):
            a.rect(28,y,1124,0,'#836640')
        a.text(164,36,'CREATE CONQUEST',13,WHITE,BODY)
        def sprite(key,name,x,y,w,h,fn,selected=False,fallback=''):
            if fn:
                self.actions[key]=(x,y,w,h,fn)
            state=3 if not fn else 2 if selected else 1 if key==self.hover else 0
            path='skin/game/button/'+name+'_0'
            icon=self.skin.asset(path+str(state)+'.tga') or self.skin.asset(path+'0.tga')
            if icon:
                a.picture(icon,x,y,w,h)
            else:
                a.rect(x,y,w-2,h-2,None,GOLD if selected or self.hover==key else '#725b3a',1)
                a.text(x+w/2,y+h/2,fallback,12,WHITE,BODY,'c',w-6)
        self.actions['close']=(930,14,100,40,self.destroy)
        a.text(982,36,'BACK',13,GOLD if self.hover=='close' else WHITE,BODY,'c')
        def label(y,value):
            a.text(285,y,value,12,WHITE,BODY)
        def chooser(y,title,key,values,value,large=False):
            label(y,title)
            for x,step,direction in ((463,-1,'left'),(745 if large else 875,1,'right')):
                command=(lambda n=step:self.cycle(key,values,n)) if len(values)>1 else None
                sprite(key+direction,'flag_'+direction,x,y-23,18,48,command,fallback='<' if step<0 else '>')
            a.text(624 if large else 675,y,value,28 if large else 15,'#d6a260' if large else WHITE,
                   ACTION if large else BODY,'c',225 if large else 370)
        def segments(y,title,key,values):
            label(y,title)
            for i,(v,text) in enumerate(values.items()):
                x=463+i*108
                tag=(key,v)
                self.actions[tag]=(x,y-14,103,29,lambda t=v:self.choose(key,t))
                active=getattr(self,key)==v
                hover=self.hover==tag
                a.rect(x,y-14,102,28,'#382818' if hover else None,'#d4a160' if active or hover else '#795e40',1)
                if active:
                    a.rect(x,y-14,4,28,'#ffbd65')
                a.text(x+51,y,text,12,WHITE,BODY,'c',95)
        label(136,'NAME')
        a.rect(465,124,428,26,'#211b15','#95764c',1)
        chooser(188,'FACTION','army',self.armies,self.sides[self.army],True)
        label(253,'REGION')
        step=min(94,560/len(self.available_regions))
        for i,r in enumerate(self.available_regions):
            x=max(368,598-step*len(self.available_regions)/2)+i*step
            sprite(('region',r),'region_'+r,x,228,step,53,lambda t=r:self.choose('region',t),
                   self.region==r,r.replace('_',' ').title())
        chooser(317,'ENEMY NATION','enemy',self.enemies,self.sides[self.enemy],True)
        segments(371,'DIFFICULTY','difficulty',dict(easy='Easy',normal='Normal',hard='Hard',heroic='Hardcore'))
        segments(414,'ECONOMY','tier',dict(zip(TIERS,('Low','Medium','High','Very High'))))
        sizes={'Short':'Small','Normal':'Medium','Long':'Large','Very Long':'Very Large'}
        segments(458,'OPERATION SIZE','size',{k:sizes.get(k,k) for k in self.sizes})
        counts={2:'2 players'} if self.app.sandbox else {2:'2 players',3:'3 players',4:'4 players'}
        segments(500,'PLAYERS','commanders',counts)
        label(540,'ADVANCED')
        self.actions['fog']=(462,528,170,24,lambda:self.choose('fog',not self.fog))
        a.rect(463,531,18,18,'#282624',GOLD if self.hover=='fog' else WHITE,1)
        if self.fog:
            a.rect(467,535,10,10,'#ffcf73')
        a.text(490,540,'Enable Fog of war',12,WHITE,BODY)
        if len(self.app.profiles)>1:
            chooser(85,'PROFILE','profile',self.app.profiles,self.profile)
        if self.notice:
            a.text(590,572,self.notice,14,'#ffb47d',BODY,'c',840)
        elif isinstance(self.hover,tuple) and self.hover[0]=='region':
            a.text(598,283,dict(west='Western Europe',finest_hour='Western Europe (Finest Hour Maps)',
                                 west_fh='Western Europe (Combined Maps)').get(self.hover[1],self.hover[1].replace('_',' ').title()),12,GOLD,BODY,'c',420)
        self.actions['continue']=(805,520,108,40,self.submit)
        a.text(859,540,'CONTINUE',18,GOLD if self.hover=='continue' else WHITE,ACTION,'c')
        self.photo=ImageTk.PhotoImage(a.img,master=self)
        self.canvas.itemconfigure(self.image,image=self.photo)

    def choose(self,key,value):
        setattr(self,key,value)
        if key in ('army','enemy','region'):
            self.align(key)
            self.background.clear()
        if key=='profile' and self.resume:
            self.list_saves()
        self.notice=''
        self.draw()

    def submit(self):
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
