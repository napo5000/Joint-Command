"""Shared GoH XML text, image and button painting for the Tk/Pillow views."""
import re

from campaign_layout import resource, style_color
from goh_ui import ACTION, BODY, GOLD, WHITE
from menu_material import artwork


def caption(node,labels,default=''):
    if node is None:
        return default
    text=node.find('Text')
    if text is None:
        return labels.get(node.get('titleKey','').lower(),default)
    label=labels.get(text.get('key','').lower(),text.get('value',default))
    transform=text.get('textTransform','').lower()
    return label.upper() if transform=='toupper' else label.lower() if transform=='tolower' else label


def text_style(node,skin,size,color,font,*,scale=1,limit=72):
    if node is None:
        return size,color,font
    text,style=node.find('Text'),node.find('TextStyle')
    fmt=style.get('value','') if style is not None else ''
    if text is not None:
        fmt+=text.get('textFormat','')
    face=re.search(r'f\(([\w-]+)\)',fmt)
    height=re.search(r's\((\d{1,3})\)',fmt)
    if height:
        size=max(8,min(limit,round(int(height[1])*scale)))
    if face:
        name=face[1].lower()
        suffix=(height[1] if height else '15')+('b' if 'b+' in fmt else '')
        for candidate in (name+'_'+suffix,ACTION if name=='pobeda' else name+'_15',name):
            if skin.load_font(candidate):
                font=candidate
                break
    return size,style_color(fmt,color),font


def picture(surface,node,box):
    path=resource(node)
    if not path:
        return
    image=artwork(surface.skin,path)
    if not image:
        return
    x,y,w,h=box
    if node.get('zoomMode')=='fit':
        scale=min(w/image.width,h/image.height)
        width,height=image.width*scale,image.height*scale
        x,y,w,h=x+(w-width)/2,y+(h-height)/2,width,height
    surface.picture(image,x,y,w,h)


def button(surface,node,box,label,active,*,stem='',edge=GOLD,scale=1,labels=None):
    """Draw the same rectangle that the caller binds to its local command."""
    x,y,w,h=box
    stem=resource(node) or stem
    state='_00' if active else '_03'
    art=stem and (artwork(surface.skin,stem+state) or artwork(surface.skin,stem+'_mid'+state)
                  or artwork(surface.skin,stem))
    if art:
        surface.picture(art,x,y,w,h)
    elif active:
        surface.rect(x,y,w,h,'#1c1916',edge)
    size,color,font=text_style(node,surface.skin,26,WHITE if art else GOLD,ACTION,scale=scale)
    size=min(size,h*.78)
    if label:
        title=caption(node,labels or {},label.upper())
        surface.text(x+w/2,y+h/2,title,size,color if active else '#898583',font,'c',max(1,w-8))
    return size,color,font


def decoration(surface,node,box,labels,default='',scale=1):
    if node.tag=='PictureDialog':
        picture(surface,node,box)
    elif node.tag=='StaticText':
        x,y,w,h=box
        style=text_style(node,surface.skin,20,WHITE,BODY,scale=scale)
        surface.text(x,y+h/2,caption(node,labels,default),*style,'l',max(1,w))
