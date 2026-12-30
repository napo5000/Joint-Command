"""Load Conquest list and game details, rendered inside the manager."""
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile
import re
from PIL import Image
from conquest import Save,blocks
from slots import resolve_campaign
from goh_ui import Surface,WHITE,GOLD,BODY
from menu_material import artwork
from game_backdrop import backdrop
from campaign_layout import read_view
from campaign_labels import menu_labels
from goh_layout import Layout

LOAD_VIEW='layout/views/menuloadgameview.xml'
ROW_HEIGHT=28

# Minimal shell for installations without the menu pack.
_DEFAULT_LOAD="""<PercentPanel direction="horizontal" gap="10"><Children>
<FrameView percent="0.38"><Insets all="15"/><Content><ListBox id="lb_saves"/></Content></FrameView>
<DockPanel percent="0.62"><Children>
<FrameView placement="center"><HeaderContent><StaticText/></HeaderContent>
<Content><StackPanel id="pnl_info"/></Content></FrameView>
<DockPanel placement="bottom"><Children><MenuTextButton id="btn_delete" placement="left"/>
<MenuTextButton id="btn_load" placement="right"/></Children></DockPanel>
</Children></DockPanel></Children></PercentPanel>"""


def mission(info):
    for point in blocks('{points '+info['mapPoints']+'}','points'):
        name=re.search(r'\{name\s+"?([^"}\s]+)',point)
        if name and name[1]==info.get('selectedMapPoint'):
            level=re.search(r'\{map\s+"?([^":}]+)',point)
            if level:
                return Path(level[1]).name.removeprefix('dcg_').replace('_',' ').title()
    return info.get('region','').replace('_',' ').title()


def details(info):
    army=info['army']
    names={'ger':'Germany','usa':'USA','fin':'Finland','eng':'Commonwealth','rus':'USSR','jap':'Japan'}
    stamp=info.get('timestamp')
    return [('Time',datetime.fromtimestamp(int(stamp)).strftime('%Y, %b %d, %H:%M:%S') if stamp else '-'),
            ('Campaign',info.get('name','').strip('"')),('Mission',mission(info)),
            ('Difficulty',info.get('difficulty','').title().replace('Heroic','Hardcore')),
            ('Fog of War',info.get('fogofwar','').removeprefix('fog_').title()),
            ('Version',info['gameVersion'].strip('"')),
            ('Mods',', '.join(re.findall(r'"([^"]+)"',info.get('mods',''))) or 'None'),
            ('Army',names.get(army,army.upper())),('Day of conflict',str(1+int(info['playedGames'])))]


class SaveBrowser:
    rows=17

    def configure_browser(self,files):
        root=read_view(files,LOAD_VIEW)
        if root is None:
            root=ElementTree.fromstring(_DEFAULT_LOAD)
        layout=Layout(root)
        boxes=layout.arrange(848,528,{'btn_delete':(100,40),'btn_load':(100,40)},
                             measure=lambda n:(190,42) if n.tag=='StaticText' else None)
        labels=menu_labels(files)
        captions={}
        frames=[]
        for node in root.iter():
            if node not in boxes:
                continue
            if node.tag=='FrameView':
                frames.append(node)
            key=node.get('id')
            if key in ('btn_delete','btn_load') or node.tag=='StaticText':
                text=node.find('Text')
                if text is not None:
                    value=text.get('value') or labels.get(text.get('key','').lower())
                    if value:
                        captions[node if node.tag=='StaticText' else key]=value.upper()
        self.boxes={k:(x+26,y+72,w,h) for k,(x,y,w,h) in boxes.items() if w>0 and h>0}
        self.frames=frames
        self.captions=captions
        self.disabled=layout.disabled
        self.rows=max(1,self.boxes.get('lb_saves',(0,0,0,0))[3]//ROW_HEIGHT)

    def list_saves(self):
        folder=self.out/'Campaigns'/self.profile
        self.saves=sorted(folder.glob('*.sav'),key=lambda p:p.stat().st_mtime_ns,reverse=True)
        self.first=0
        self.select_save(0)

    def select_save(self,index):
        self.slot=max(0,min(len(self.saves)-1,index))
        self.first=max(self.slot-self.rows+1,min(self.slot,self.first))
        self.notice=''
        self.info_rows=[]
        self.confirm_delete=False
        if not self.saves:
            return
        path=self.saves[self.slot]
        try:
            live=self.home/'profiles'/self.profile/'campaign'/path.name
            current,_=resolve_campaign(Save(path),live,self.out)
            self.info_rows=details(current.info)
        except (OSError,ValueError,KeyError,OverflowError,BadZipFile,RuntimeError) as error:
            self.notice='Cannot read campaign. '+str(error)

    def move_selection(self,step):
        if step and ('lb_saves' not in self.boxes or 'lb_saves' in self.disabled):
            return 'break'
        self.select_save(self.slot+step)
        self.draw()
        return 'break'

    def scroll_saves(self,event):
        if 'scroll' not in self.actions:
            return 'break'
        self.first=max(0,min(len(self.saves)-self.rows,self.first+(-3 if event.delta>0 else 3)))
        self.draw()
        return 'break'

    def drag_scroll(self,event):
        if 'scroll' not in self.actions:
            return
        _,top,_,height,_=self.actions['scroll']
        y=(event.y-self.oy)/self.factor
        fraction=(y-top-self.thumb/2)/(height-self.thumb)
        self.first=round(max(0,min(1,fraction))*(len(self.saves)-self.rows))
        self.draw()

    def archive(self):
        if not self.confirm_delete:
            self.confirm_delete=True
            self.notice='Remove from this list? Select Confirm to archive the Joint Command copy.'
        else:
            path=self.saves[self.slot]
            try:
                folder=path.parent/'Archived'
                folder.mkdir(exist_ok=True)
                path.rename(folder/(datetime.now().strftime('%Y%m%d-%H%M%S-%f ')+path.name))
                self.list_saves()
            except OSError as exc:
                self.notice=str(exc)
        self.draw()

    def draw_browser(self):
        themed=artwork(self.skin,self.popup.frame+'/client',mounted_only=True) is not None
        if themed:
            a=self.surface(900,640)
        else:
            a=Surface(self.skin,self.factor,900,640)
            a.picture(backdrop(self.root_path,'saves',a.img.width,a.img.height),0,0,900,640)
        def panel(x,y,w,h,color,opacity):
            if themed:
                color=self.field_bg
            box=tuple(map(self.u,(x,y,x+w,y+h)))
            crop=a.img.crop(box)
            a.img.paste(Image.blend(crop,Image.new('RGB',crop.size,color),opacity),box)
            a.rect(x,y,w,h,None,self.edge if themed else '#997347',1)
        def label(x,y,text,width,color=WHITE,anchor='l'):
            a.text(x,y,text,12,color,BODY,anchor,width)
        def action(key,x,y,text,fn,width=90):
            self.actions[key]=(x,y-18,width,36,fn)
            label(x+width/2,y,text,width,GOLD if key==self.hover else WHITE,'c')
        if not themed:
            panel(26,13,848,34,'#37291c',.45)
        label(40,30,'JOINT COMMAND  /  Conquest (Dynamic Campaign)  /  Load Conquest',552)
        if len(self.app.profiles)>1 and not self.confirm_delete:
            action('profile',609,30,self.profile+'  >',lambda:self.cycle('profile',self.app.profiles,1),162)
        action('close',794,30,'BACK',self.destroy,70)
        for frame in self.frames:
            if frame in self.boxes:
                panel(*self.boxes[frame],'#120f0e',.65)
            for header in frame.findall('./HeaderContent/*'):
                if header not in self.boxes:
                    continue
                x,y,w,h=self.boxes[header]
                if w>16 and h>10:
                    panel(x+8,y+5,w-16,h-10,'#604221',.48)
                for node in header.iter('StaticText'):
                    if node in self.boxes:
                        x,y,w,h=self.boxes[node]
                        label(x+w/2,y+h/2,self.captions.get(node,'GAME INFO'),w,WHITE,'c')
        if 'lb_saves' in self.boxes:
            self.draw_saves(a,label)
        if 'pnl_info' in self.boxes:
            x,y,w,h=self.boxes['pnl_info']
            step=min(38,(h-16)/max(1,len(self.info_rows)))
            split=min(179,w*.42)
            for i,(key,value) in enumerate(self.info_rows):
                if step<14 or w<72:
                    break
                cy=y+8+(i+.5)*step
                label(x+12,cy,key,split-16,'#c7bfb3')
                label(x+split,cy,value,w-split-12)
                for dx in range(12,w-10,6):
                    a.rect(x+dx,cy+step/2,2,0,'#4c4033')
        if self.notice:
            label(450,616,self.notice,840,'#ffbf77','c')
        def button(control,key,text,fn):
            if control not in self.boxes:
                return
            x,y,w,h=self.boxes[control]
            color='#928c84'
            if control not in self.disabled or key=='cancel':
                self.actions[key]=(x,y,w,h,fn)
                color=GOLD if key==self.hover else WHITE
            label(x+w/2,y+h/2,text,w,color,'c')
        if self.saves and 'lb_saves' in self.boxes:
            button('btn_delete','delete','CONFIRM' if self.confirm_delete else
                   self.captions.get('btn_delete','DELETE'),self.archive)
            if self.confirm_delete:
                if 'btn_load' in self.boxes:
                    button('btn_load','cancel','CANCEL',lambda:self.move_selection(0))
                else:
                    action('cancel',690,30,'CANCEL',lambda:self.move_selection(0))
            elif self.info_rows:
                button('btn_load','continue',self.captions.get('btn_load','LOAD'),self.submit)
        return a

    def draw_saves(self,a,label):
        x,y,w,h=self.boxes['lb_saves']
        enabled='lb_saves' not in self.disabled
        count=len(self.saves)
        scrolling=count>self.rows and w>36 and h>28
        width=w-20 if scrolling else w
        row_height=min(h,ROW_HEIGHT)
        if not count:
            label(x,y+row_height/2,'No saved campaigns',width)
        for row,path in enumerate(self.saves[self.first:self.first+self.rows]):
            i=self.first+row
            top=y+row*row_height
            key=('save',i)
            if enabled:
                self.actions[key]=(x,top,width,row_height,lambda n=i:self.move_selection(n-self.slot))
            if i==self.slot or key==self.hover:
                a.rect(x,top,width-1,row_height-1,'#171514' if i==self.slot else '#3a2b1c')
            label(x+5,top+row_height/2,path.stem,max(1,width-10),GOLD if i==self.slot else '#d3c4ac')
        if scrolling:
            self.thumb=max(28,h*self.rows/count)
            top=y+(h-self.thumb)*self.first/(count-self.rows)
            a.rect(x+w-11,y,4,h,'#453f39')
            a.rect(x+w-15,top,12,self.thumb,'#b28857')
            for dy in (-4,0,4):
                a.rect(x+w-13,top+self.thumb/2+dy,8,0,'#57432b')
            if enabled:
                self.actions['scroll']=(x+w-18,y,18,h,lambda:None)
