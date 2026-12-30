"""Local GOH menu scenes. Keep the application usable without texture packs."""
from functools import lru_cache
from io import BytesIO
from zipfile import ZipFile, BadZipFile
from PIL import Image, ImageOps, ImageTk, ImageFilter

SCENES=dict(help='video_bkg.dds',host='1video_bkg.dds',guest='video_bkg(ger).dds',waiting='video_bkg(rus).dds',
            lobby='dynamic_campaign/background_map.tga',results='dynamic_campaign/create_background.dds',
            saves='video_bkg.dds',admin='background_map.tga',assign='dynamic_campaign/create_background.tga')


def source(root,scene):
    try:
        with ZipFile(root/'resource/interface/pages.pak') as pak:
            data=pak.read('pages/main/'+SCENES[scene])
        with Image.open(BytesIO(data)) as im:
            return im.convert('RGB')
    except (BadZipFile,KeyError,ValueError,OSError):
        return None


_SHADE=Image.radial_gradient('L').point(lambda r:round(92*(max(0,r-60)/195)**1.6))


def soften(image):
    """Soften the scenery and darken its perimeter before drawing controls."""
    radius=max(.8,min(4,image.width/600))
    # Downsample only scenery. At high DPI the blur already suppresses detail
    # smaller than a few pixels, so avoid multiple full-screen intermediates.
    step=max(1,int(radius))
    small=image.reduce(step) if step>1 else image
    blurred=small.filter(ImageFilter.GaussianBlur(radius/step))
    shade=_SHADE.resize(small.size,Image.Resampling.BILINEAR)
    blurred.paste('black',(0,0,*small.size),shade)
    return blurred.resize(image.size,Image.Resampling.BILINEAR) if step>1 else blurred


# Keep only fitted images, never a second cache of the decoded source textures.
@lru_cache(maxsize=4)
def backdrop(root,scene,width,height):
    art=source(root,scene)
    if art is None:
        return Image.new('RGB',(width,height),'#100e0d')
    fitted=ImageOps.fit(art,(width,height),method=Image.Resampling.BILINEAR)
    art.close()
    opacity=dict(host=.98,guest=.62,waiting=.64,saves=.94,results=.9).get(scene,.58)
    result=soften(fitted)
    result.paste('#100e0d',(0,0,width,height),Image.new('L',result.size,round((1-opacity)*255)))
    return result


def decorate(widget,root,scene):
    import tkinter as tk
    layer=tk.Label(widget,bd=0,highlightthickness=0,bg='#100e0d')
    layer.place(x=0,y=0,relwidth=1,relheight=1)
    layer.lower()
    def layout(e):
        image=backdrop(root,scene,e.width,e.height)
        layer.photo=ImageTk.PhotoImage(image,master=widget)
        layer.configure(image=layer.photo)
    layer.bind('<Configure>',layout)
