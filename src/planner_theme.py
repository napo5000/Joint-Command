"""Mounted art and text styles used by the army overview."""
from campaign_layout import resource,style_color
from menu_material import artwork,popup_material,input_colors
from xml.etree import ElementTree

VIEW='layout/views/dynamiccampaignoverview.xml'


class PlannerTheme:
    def __init__(self,skin):
        self.skin=skin
        self.colors={}
        self.icons={}
        self.tabs='skin/game/button/stages'
        self.frame='skin/game/frame/window'
        self.top='skin/game/frame/window5'
        self.button=''
        self.mounted=False
        self.edge='#927552'
        self.fill='#181614'
        self.header=True
        files=skin.files
        if VIEW in files.files:
            try:
                raw=files.read(VIEW)
                if len(raw)<=2_000_000 and b'<!DOCTYPE' not in raw.upper():
                    self.layout(ElementTree.fromstring(raw))
            except (ElementTree.ParseError,LookupError,ValueError,OSError,KeyError):
                pass
        self.mounted=any(self.art(self.frame+'/'+part) is not None for part in ('client','header'))
        if self.mounted:
            self.fill,self.edge=input_colors(skin,self)
        for key in ('mp','rp','sp','ap','cp','stage_cp'):
            path=self.icons.get(key,'pages/main/resource_'+key.removeprefix('stage_'))
            self.icons[key]=self.art(path)

    def layout(self,root):
        for node in root.iter():
            node.tag=node.tag.split('}')[-1]
        for node in root.iter():
            if node.tag=='FramedTabPanel' and node.get('id')=='reinforcements_tabs':
                self.frame=resource(node) or self.frame
            if node.tag=='FrameView' and node.get('placement')=='top':
                self.top=resource(node) or self.top
            if node.tag=='Resource' and node.get('tileMode')=='single' and not self.button:
                self.button=node.get('value','').lower().removeprefix('/interface/')
            if node.tag=='Text' and node.get('key')=='main_menu2/dynamic_campaign/veterans':
                self.colors['veterans']=style_color(node.get('textFormat',''),None)
            if node.get('id')=='stage_container':
                header=node.find('ScrollableHeader')
                if header is not None and header.get('buttonResourcePath'):
                    self.tabs=header.get('buttonResourcePath').lower().removeprefix('/interface/')
            if node.tag!='Children':
                continue
            # Both CP counters have their own adjacent PictureDialog.
            for label,picture in zip(node,node[1:]):
                if not label.get('id','').startswith('available_') or picture.tag!='PictureDialog':
                    continue
                key=label.get('id')[10:]
                style=label.find('TextStyle')
                if style is not None:
                    self.colors[key]=style_color(style.get('value',''),None)
                if picture.get('resource'):
                    self.icons[key]=picture.get('resource').lower().removeprefix('/interface/')

    def art(self,stem):
        return artwork(self.skin,stem,mounted_only=True)

    def panel(self,a,x,y,w,h,*,header=True,top=False,frame=None):
        from types import SimpleNamespace
        if w<2 or h<2:
            return
        frame=SimpleNamespace(frame=frame or (self.top if top else self.frame),header=header)
        # Scale the game tiles along with the 3840x2160 builder canvas.
        image=popup_material(self.skin,frame,round(w/1.5),round(h/1.5))
        a.picture(image,x,y,w,h)
