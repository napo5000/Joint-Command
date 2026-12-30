"""Read the effective Create Conquest view without executing any mod code."""
from copy import deepcopy
from xml.etree import ElementTree
import posixpath
import re

from goh_layout import Layout,flag

from campaign_labels import menu_labels

VIEW='layout/views/dynamiccampaigncreate.xml'


POPUP='layout/views/menupopupdialogview.xml'


def read_view(files,key):
    """Resolve XML components exclusively inside the mounted layout tree."""
    if key not in files.files:
        return None
    budget=2_000_000
    count=0
    def load(path,chain):
        nonlocal budget,count
        if path in chain or len(chain)>=12:
            raise ValueError('Circular or deeply nested GoH layout reference.')
        raw=files.read(path)
        budget-=len(raw)
        if budget<0 or b'<!DOCTYPE' in raw.replace(bytes(1),b'').upper():
            raise ValueError('Unsupported Conquest menu definition in the active game files.')
        try:
            root=ElementTree.fromstring(raw)
        except (ElementTree.ParseError,LookupError) as error:
            raise ValueError('Cannot read the mounted Conquest menu.') from error
        stack=[(root,0)]
        while stack:
            node,depth=stack.pop()
            count+=1
            if count>12000 or depth>96:
                raise ValueError('Too many nested controls in the mounted GoH layout.')
            node.tag=node.tag.rsplit('}',1)[-1]
            stack.extend((child,depth+1) for child in node)
            if node.tag!='DialogRef':
                continue
            ref=node.get('resource','').replace(chr(92),'/').lower()
            if not ref.endswith('.xml'):
                continue
            relative=ref.lstrip('/').removeprefix('interface/')
            target=posixpath.normpath(relative if relative.startswith('layout/') else
                                      posixpath.join(posixpath.dirname(path),relative))
            if target.startswith('layout/') and target in files.files:
                component=load(target,chain+(path,))
                content=component.find('Content')
                if content is not None:
                    node.append(content)
        return root
    return load(key,())


def number(node,attr,default,lo,hi):
    try:
        return max(lo,min(hi,int(node.get(attr))))
    except (AttributeError,ValueError,TypeError):
        return default


def resource(node):
    if node is None:
        return ''
    child=node.find('Resource')
    raw=child.get('value','') if child is not None else node.get('resource','')
    return raw.replace(chr(92),'/').lower().removeprefix('/interface/').strip('/')


def style_color(value,default):
    rgb=re.search(r'c\((\d{1,3})\s+(\d{1,3})\s+(\d{1,3})',value)
    if rgb:
        return '#'+''.join(f'{min(255,int(c)):02x}' for c in rgb.groups())
    hexa=re.search(r'c\(([0-9a-fA-F]{6})\)',value)
    return '#'+hexa[1] if hexa else default


class Popup:
    def __init__(self,files):
        root=read_view(files,POPUP)
        self.frame='skin/game/frame/window5'
        self.centered=False
        self.close='skin/game/button/close'
        self.header=True
        self.margin=40
        if root is None:
            return
        panel=root.find('.//FrameView[@id="popup_frame"]')
        if panel is None:
            return
        self.frame=resource(panel) or self.frame
        self.header=panel.get('header','true').lower() not in ('0','false')
        self.close=resource(panel.find('.//*[@id="btn_close"]')) or self.close
        self.margin=(number(panel.find('Insets'),'all',15,0,50)+
                     number(panel.find('.//*[@id="popup_content"]/Insets'),'all',25,0,50))
        for flow in panel.iter():
            if flow.get('halign')=='center' and (flow.get('id')=='popup_header' or
                                                flow.find('.//*[@id="popup_header"]') is not None):
                self.centered=True


class CreationView:
    def __init__(self,files):
        self.labels=menu_labels(files)
        self.popup=Popup(files)
        self.controls={}
        self.art={'close':self.popup.close}
        self.notes=[]
        self.centered=False
        self.styles={}
        self.texts={}
        self.gap=14
        self.width=1180
        self.height=540
        self.label_width=190
        self.skin='main_menu_dark_skin'
        self.base_font='anka_15'
        self.root=None
        self.mounted=VIEW in files.files
        if not self.mounted:
            return
        self.root=root=read_view(files,VIEW)
        self.skin=root.get('skin',self.skin).lower()
        registry='set/registry/'+self.skin+'.inc'
        if registry in files.files:
            data=files.read(registry)[:500000].decode('latin1')
            face=re.search(r'\{dialog\s.*?\{text_style\s+"[^"]*?f\(([\w-]+)\)',data,re.S)
            if face:
                self.base_font=face[1].lower()+'_15'
        pref=root.find('./Content/StackPanel/PreferredSize')
        self.width=number(pref,'x',1180,900,1800)
        self.height=number(pref,'y',540,500,900)
        content=root.find('.//FrameView/Content/DockPanel/Children/FlowPanel[@placement="center"]')
        if content is not None:
            self.gap=number(content,'gap',14,1,36)
            self.label_width=number(content.find('.//FlowPanel[@placement="left"]/PreferredSize'),'x',190,100,260)
        parents={child:parent for parent in root.iter() for child in parent}
        def visible(node):
            if not flag(node,'visible','visibility','enable','enabled','active'):
                return
            yield node
            for child in node:
                yield from visible(child)
        for node in visible(root):
            key=node.get('id','')
            if node.tag=='Text':
                text_key=node.get('key','').lower()
                self.styles[text_key.rsplit('/',1)[-1]]=node.get('textFormat','')
                if '/region_note_' in text_key:
                    self.notes.append(text_key)
            if not key:
                continue
            # Some layouts keep a stub with all the real content commented out.
            if node.tag=='PictureStateButton' and not len(node) and not node.get('resource'):
                continue
            self.controls[key]=node
            if resource(node):
                self.art[key]=resource(node)
            # Button captions often sit in a separate overlay next to the sprite.
            text=node.find('.//Text')
            siblings=parents.get(node)
            if text is None and siblings is not None and node.tag=='PictureStateButton':
                text=siblings.find('./FlowPanel//Text')
            if text is not None:
                self.texts[key]=text.get('key','').lower()
            if key=='army_area':
                inset=node.find('Insets')
                self.centered=inset is not None and inset.get('left')=='0'
        for group in root.iter('StackPanel'):
            if group.find('./Children/*[@id="btn_create_campaign"]') is not None:
                bg=group.find('./Children/PictureDialog')
                if bg is not None:
                    self.art['btn_create_campaign']=resource(bg)

    def has(self,key):
        return not self.mounted or key in self.controls

    def label(self,key,default):
        return self.labels.get('main_menu2/dynamic_campaign/'+key,default).upper()

    def choices(self,group,defaults):
        """Keep the order in the view, intersected with options supported by the save."""
        prefix='btn_'+group+'_'
        ids={prefix+k.lower().replace(' ','_'):k for k in defaults}
        ordered=self.controls if self.mounted else ids
        options={}
        for key in ordered:
            if key not in ids or not self.mounted and ids[key]=='Unlimited':
                continue
            path=self.texts.get(key)
            label=(path or group+'/'+key[len(prefix):]).lower()
            options[ids[key]]=self.labels.get(label,defaults[ids[key]])
        return options

    def faction_style(self,key='txt_selected_army'):
        node=self.controls.get(key)
        style=node.find('TextStyle') if node is not None else None
        value=style.get('value','') if style is not None else ''
        size=re.search(r's\((\d+)\)',value)
        return style_color(value,'#d6a260'),max(12,min(34,round(int(size[1])*.69))) if size else 28

    def inset(self,key):
        node=self.controls.get(key)
        return number(node.find('Insets'),'left',0,-300,300) if node is not None else 0

    def min_size(self,key,axis,default):
        node=self.controls.get(key)
        return number(node.find('MinSize'),axis,default,1,600) if node is not None else default

    def rows(self):
        groups={'il_campaign_name':'name','txt_selected_army':'army','fp_regions':'region',
                'txt_selected_enemy_army':'enemy','cb_fog_of_war':'fog'}
        rules={'difficulty':'difficulty','resources':'tier','duration':'size'}
        if not self.mounted:
            return ['name','army','region','enemy','difficulty','tier','size','fog']
        rows=[]
        for key in self.controls:
            row=groups.get(key)
            if key.startswith('btn_'):
                row=rules.get(key.split('_')[1],row)
            if row and row not in rows:
                rows.append(row)
        return rows


def choice_id(group,value):
    return 'btn_'+group+'_'+str(value).lower().replace(' ','_')


def _row(label,width,controls):
    row=ElementTree.Element('DockPanel')
    children=ElementTree.SubElement(row,'Children')
    left=ElementTree.SubElement(children,'FlowPanel',placement='left',valign='center')
    ElementTree.SubElement(left,'PreferredSize',x=str(width))
    text=ElementTree.SubElement(ElementTree.SubElement(left,'Children'),'StaticText')
    ElementTree.SubElement(text,'Text',key=label,textTransform='toUpper')
    controls.set('placement','center')
    children.append(controls)
    return row


def _bar(ids,align='stretch',gap=5):
    panel=ElementTree.Element('FlowPanel',direction='horizontal',halign=align,valign='center',gap=str(gap))
    children=ElementTree.SubElement(panel,'Children')
    for key in ids:
        ElementTree.SubElement(children,'StaticText' if key.startswith('txt_') else 'PictureButton',id=key)
    return panel


def _default_form(view,groups):
    """Minimal usable form for missing views and unsupported mod containers."""
    panel=ElementTree.Element('FlowPanel',halign='stretch',gap=str(view.gap))
    rows=ElementTree.SubElement(panel,'Children')
    for key in view.rows():
        if key in groups:
            group,values=groups[key]
            if not values:
                continue
            controls=_bar(choice_id(group,v) for v in values)
            label='select_'+group
        elif key in ('army','enemy'):
            group='army' if key=='army' else 'enemy_army'
            controls=_bar([id_ for id_ in ('btn_'+group+'_prev','txt_selected_'+group,
                          'btn_'+group+'_next') if view.has(id_)],'center',0)
            label='select_'+group
        elif key=='name':
            controls=ElementTree.Element('MenuInputBox',id='il_campaign_name')
            label='choose_name'
        elif key=='region':
            controls=_bar([],'center',0)
            controls.set('id','fp_regions')
            label='select_region'
        else:
            controls=ElementTree.Element('CheckBox',id='cb_fog_of_war')
            label='advanced'
        rows.append(_row('main_menu2/dynamic_campaign/'+label,view.label_width,controls))
    return panel


def creation_boxes(view,groups,regions,profiles,sizes,measure,wide_factions=False):
    """Arrange a private instance so changing theaters never mutates the mounted view."""
    allowed={choice_id(group,v) for group,values in groups.values() for v in values}
    prefixes=tuple('btn_'+group+'_' for group,_ in groups.values())
    show_continue=view.has('btn_create_campaign') or view.root.find('.//*[@id="btn_create_campaign"]') is None
    def arrange(root):
        fallback=root is None
        if not fallback:
            root=deepcopy(root)
            panel=root.find('.//FrameView/Content/DockPanel/Children/FlowPanel[@placement="center"]')
            if panel is None:
                # A custom view can place the entire form in a different container.
                panel=ElementTree.Element('FlowPanel',halign='stretch',gap='8')
                ElementTree.SubElement(panel,'Children').append(root)
                root=panel
            if wide_factions:
                # Long faction names need the label column clear for flags.
                for inset in root.findall('.//*[@id="army_area"]/Insets'):
                    if number(inset,'left',0,-300,300)<0:
                        inset.set('left','0')
            parents={c:p for p in root.iter() for c in p}
            # West 81 overlays its note directly on the dynamic region buttons.
            # Stack the two rows vertically so the localized text stays readable.
            for stack in root.iter('StackPanel'):
                if (stack.find('./Children/DockPanel/Children/*[@id="fp_regions"]') is not None
                        and any('/region_note_' in t.get('key','') for t in stack.iter('Text'))):
                    stack.tag='FlowPanel'
                    stack.set('halign','stretch')
            for node in list(root.iter()):
                key=node.get('id','')
                if key.startswith(prefixes) and key not in allowed:
                    # Remove the caption overlay and gap along with unavailable choices.
                    wrapper=parents.get(parents.get(node))
                    if wrapper is not None and wrapper.tag=='StackPanel' and len(list(wrapper.iter('PictureStateButton')))==1:
                        node=wrapper
                    if node in parents:
                        parents[node].remove(node)
        else:
            root=panel=_default_form(view,groups)
            if not show_continue:
                rows=panel.find('Children')
                rows.remove(rows[-1])
        rows=panel.find('Children')
        if rows is None:
            rows=panel
        if profiles:
            rows.insert(0,_row('jc/profile',view.label_width,
                               _bar(['btn_profile_prev','txt_profile','btn_profile_next'],'center')))
        players=_row('jc/players',view.label_width,_bar(['jc_2','jc_3','jc_4']))
        ElementTree.SubElement(players,'Insets',bottom='8')
        rows.append(players)
        if root.find('.//*[@id="btn_create_campaign"]') is None and show_continue:
            rows.append(_bar(['btn_create_campaign'],'right'))
        region=root.find('.//*[@id="fp_regions"]')
        if region is not None:
            children=region.find('Children')
            if children is None:
                children=ElementTree.SubElement(region,'Children')
            for r in regions:
                ElementTree.SubElement(children,'PictureButton',id='region_'+r)
        layout=Layout(root)
        args=dict(sizes=sizes,measure=measure)
        w,h=view.width,view.height
        if root is panel:
            pw,ph=layout.measure(**args)
            w,h=min(w,pw),min(h,ph)
        boxes=layout.arrange(w,h,**args)
        dx=view.popup.margin+(view.width-w)/2
        dy=view.popup.margin+(view.height-h)/2
        return {key:(x+dx,y+dy,bw,bh) for key,(x,y,bw,bh) in boxes.items()
                if key not in layout.disabled}
    if view.root is not None:
        try:
            boxes=arrange(view.root)
            required=allowed|{'jc_2','jc_3','jc_4'}
            if show_continue:
                required.add('btn_create_campaign')
            required.update(k for k in ('il_campaign_name','txt_selected_army','txt_selected_enemy_army',
                                         'cb_fog_of_war') if view.has(k))
            if view.has('fp_regions'):
                required.update('region_'+r for r in regions)
            # Unknown containers can stack all controls into a single rectangle.
            rects={boxes[k] for k in required if k in boxes and min(boxes[k][2:])>0}
            if len(rects)==len(required):
                return boxes
        except (ValueError,TypeError,OverflowError,RecursionError):
            pass
    return arrange(None)
