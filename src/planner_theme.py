"""Mounted art and text styles used by the army overview."""
from contextlib import closing
from zipfile import BadZipFile
from campaign_layout import read_view,resource,style_color
from conquest import resource_keys
from menu_material import artwork,popup_material,input_colors

VIEW='layout/views/dynamiccampaignoverview.xml'


def overview(files):
    try:
        return read_view(files,VIEW)
    except (LookupError,ValueError,OSError,BadZipFile):
        return None


def resource_icons(skin,root,rules):
    # A mod may use different images for army CP and deployment stage CP.
    paths={}
    if root is not None:
        for group in root.iter('Children'):
            for label,picture in zip(group,group[1:]):
                key=label.get('id','')
                if key.startswith('available_') and picture.tag=='PictureDialog' and resource(picture):
                    paths[key[10:]]=resource(picture)
    paths.setdefault('stage_cp',paths.get('cp','pages/main/resource_cp'))
    return {key:artwork(skin,paths.get(key,'pages/main/resource_'+key))
            for key in (*resource_keys(rules),'cp','stage_cp')}


def lobby_icons(files,rules):
    """Keep just the decoded icons when the lobby closes its game archives."""
    from goh_ui import Skin
    try:
        with closing(Skin(files,preload_fonts=False)) as skin:
            return resource_icons(skin,overview(files),rules)
    except (OSError,BadZipFile):
        return {}


class PlannerTheme:
    def __init__(self,skin,rules=None):
        self.skin=skin
        self.colors={}
        self.tabs='skin/game/button/stages'
        self.frame='skin/game/frame/window'
        self.top='skin/game/frame/window5'
        self.button=''
        self.mounted=False
        self.edge='#927552'
        self.fill='#181614'
        self.header=True
        root=overview(skin.files)
        self.icons=resource_icons(skin,root,rules)
        if root is not None:
            self.layout(root)
        self.mounted=any(self.art(self.frame+'/'+part) is not None for part in ('client','header'))
        if self.mounted:
            self.fill,self.edge=input_colors(skin,self)

    def layout(self,root):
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
