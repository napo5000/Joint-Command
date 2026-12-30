"""Load Conquest list and game details, rendered inside the manager."""
from datetime import datetime
from pathlib import Path
from zipfile import BadZipFile
import re
from PIL import Image
from conquest import Save,blocks
from slots import resolve_campaign
from goh_ui import Surface,WHITE,GOLD,BODY
from game_backdrop import backdrop

ROWS=17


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
    def list_saves(self):
        folder=self.out/'Campaigns'/self.profile
        self.saves=sorted(folder.glob('*.sav'),key=lambda p:p.stat().st_mtime_ns,reverse=True)
        self.first=0
        self.select_save(0)

    def select_save(self,index):
        self.slot=max(0,min(len(self.saves)-1,index))
        self.first=max(self.slot-ROWS+1,min(self.slot,self.first))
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
        self.select_save(self.slot+step)
        self.draw()
        return 'break'

    def scroll_saves(self,event):
        self.first=max(0,min(len(self.saves)-ROWS,self.first+(-3 if event.delta>0 else 3)))
        self.draw()
        return 'break'

    def drag_scroll(self,event):
        y=(event.y-self.oy)/self.factor
        self.first=round(max(0,min(1,(y-84-self.thumb/2)/(476-self.thumb)))*(len(self.saves)-ROWS))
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
        a=Surface(self.skin,self.factor,900,640)
        a.picture(backdrop(self.root_path,'saves',a.img.width,a.img.height),0,0,900,640)
        def panel(x,y,w,h,color,opacity):
            box=tuple(map(self.u,(x,y,x+w,y+h)))
            crop=a.img.crop(box)
            a.img.paste(Image.blend(crop,Image.new('RGB',crop.size,color),opacity),box)
            a.rect(x,y,w,h,None,'#997347',1)
        def label(x,y,text,width,color=WHITE,anchor='l'):
            a.text(x,y,text,12,color,BODY,anchor,width)
        def action(key,x,y,text,fn,width=90):
            self.actions[key]=(x,y-18,width,36,fn)
            label(x+width/2,y,text,width,GOLD if key==self.hover else WHITE,'c')
        panel(26,13,848,34,'#37291c',.45)
        label(40,30,'JOINT COMMAND  /  Conquest (Dynamic Campaign)  /  Load Conquest',552)
        if len(self.app.profiles)>1:
            action('profile',609,30,self.profile+'  >',lambda:self.cycle('profile',self.app.profiles,1),162)
        action('close',794,30,'BACK',self.destroy,70)
        panel(26,72,312,500,'#120f0e',.66)
        panel(353,72,521,500,'#120f0e',.63)
        panel(361,83,505,33,'#604221',.48)
        label(613,100,'GAME INFO',480,WHITE,'c')
        if not self.saves:
            label(42,107,'No saved campaigns',274)
        for row,path in enumerate(self.saves[self.first:self.first+ROWS]):
            i=self.first+row
            y=84+row*28
            key=('save',i)
            self.actions[key]=(30,y,286,28,lambda n=i:self.move_selection(n-self.slot))
            if i==self.slot or key==self.hover:
                a.rect(30,y,286,27,'#171514' if i==self.slot else '#3a2b1c')
            label(36,y+14,path.stem,275,GOLD if i==self.slot else '#d3c4ac')
        if len(self.saves)>ROWS:
            self.thumb=max(28,476*ROWS/len(self.saves))
            top=84+(476-self.thumb)*self.first/(len(self.saves)-ROWS)
            a.rect(324,84,4,476,'#453f39')
            a.rect(320,top,12,self.thumb,'#b28857')
            for dy in (-4,0,4):
                a.rect(322,top+self.thumb/2+dy,8,0,'#57432b')
            self.actions['scroll']=(317,84,18,476,lambda:None)
        for i,(key,value) in enumerate(self.info_rows):
            y=141+i*38
            label(365,y,key,150,'#c7bfb3')
            label(530,y,value,330)
            for x in range(365,864,6):
                a.rect(x,y+19,2,0,'#4c4033')
        if self.notice:
            label(452,592,self.notice,840,'#ffbf77','c')
        if self.saves:
            action('delete',346,619,'CONFIRM' if self.confirm_delete else 'DELETE',self.archive)
            if self.confirm_delete:
                action('cancel',782,619,'CANCEL',lambda:self.move_selection(0))
            elif self.info_rows:
                action('continue',782,619,'LOAD',self.submit)
        return a
