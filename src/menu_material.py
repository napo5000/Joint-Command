"""Mounted image resolution and sliced GoH window frames."""
from PIL import Image


def artwork(skin,stem,*,mounted_only=False):
    # Prefer the highest mounted layer even if it changes the image format.
    paths=[stem] if stem.endswith(('.tga','.dds','.png')) else [stem+ext for ext in ('.tga','.dds','.png')]
    indexed=skin.files.files
    for path in sorted(paths,key=lambda key:indexed[key][0] if key in indexed else -1,reverse=True):
        if mounted_only and (path not in indexed or not indexed[path][0]):
            continue
        image=skin.asset(path)
        if image is not None:
            return image


def tiled(piece,w,h):
    # Grow tiny pattern tiles by doubling, including single-pixel strips.
    strip=Image.new('RGBA',(w,h))
    strip.paste(piece,(0,0))
    dx,dy=piece.width,piece.height
    while dx<w:
        strip.paste(strip.crop((0,0,min(dx,w-dx),min(h,dy))),(dx,0))
        dx*=2
    while dy<h:
        strip.paste(strip.crop((0,0,w,min(dy,h-dy))),(0,dy))
        dy*=2
    return strip


def popup_material(skin,popup,width,height):
    """Assemble the game's tiled client, header and border slices once per size."""
    frame=Image.new('RGB',(width,height),'#0b0a09')
    def get(name):
        return artwork(skin,popup.frame+'/'+name)
    header=get('header') if popup.header else None
    top=min(height,140,header.height) if header else 0
    def tile(piece,x,y,w,h):
        if not piece or w<=0 or h<=0:
            return
        strip=tiled(piece,w,h)
        frame.paste(strip,(x,y),strip)
    client=get('client')
    tile(client,0,top,width,height-top)
    for key in ('top','bottom','left','right'):
        part=get(key)
        if part is None:
            continue
        x=width-part.width if key=='right' else 0
        y=height-part.height if key=='bottom' else 0
        if key in ('top','bottom'):
            tile(part,x,y,width,part.height)
        else:
            tile(part,x,y,part.width,height)
    for v in ('top','bottom'):
        for h in ('left','right'):
            part=get(v+'_'+h)
            if part:
                frame.paste(part,(0 if h=='left' else width-part.width,
                                  0 if v=='top' else height-part.height),part)
    if header:
        strip=header.resize((width,top),Image.Resampling.BILINEAR)
        frame.paste(strip,(0,0),strip)
    return frame


def input_colors(skin,popup):
    # Use the mounted surface and edge colors when the skin supplies them.
    body=artwork(skin,popup.frame+'/client',mounted_only=True)
    edge=artwork(skin,popup.frame+'/left',mounted_only=True)
    if not body or not edge:
        return '#211b15','#95764c'
    def sample(image,x,k):
        return '#%02x%02x%02x'%tuple(round(c*k) for c in image.getpixel((x,image.height//2))[:3])
    return sample(body,body.width//2,.55),sample(edge,0,1)
