"""Resolve each Conquest mission's own artwork through the mounted resources."""
from functools import lru_cache
from io import BytesIO
import posixpath
import re
from zipfile import BadZipFile

from PIL import Image

from operation import map_assets,missions,read_asset


def _read(files,path):
    assets=map_assets(files)
    return read_asset(assets[path]) if path in assets else files.read(path)


def preview_paths(files,mission):
    assets=map_assets(files)
    folder='map/'+mission.split(':',1)[0]
    for kind in ('preview','minimap','header'):
        stem=folder+'/'+kind
        descriptor=stem+'.ebm'
        if descriptor in assets or descriptor in files.files:
            data=_read(files,descriptor)
            ref=re.search(rb'\{\s*(?:reference|frame)\s+"([^"]+)"',data,re.I)
            if ref:
                path=ref[1].decode('latin1').lower().replace('\\','/')
                stem=posixpath.normpath(posixpath.join(folder,path)).lstrip('/')
        paths=[stem+ext for ext in ('','.dds','.tga','.png')]
        yield from sorted((p for p in paths if p in assets or p in files.files),
                          key=lambda p:(assets.get(p) or files.files[p])[0],reverse=True)


def region_previews(files,pools):
    # Cache thumbnails only. Full mission images can be several megapixels.
    @lru_cache(maxsize=24)
    def thumbnail(path):
        with Image.open(BytesIO(_read(files,path))) as source:
            source.thumbnail((400,224))
            return source.convert('RGB')

    @lru_cache(maxsize=12)
    def previews(region,mission=None,size=None):
        result=[]
        pool=[m.path for m in missions(files,pools.get(region,()),size)]
        if mission is not None:
            pool=[mission] if mission in pool else []
        for mission in pool:
            try:
                for path in preview_paths(files,mission):
                    try:
                        result.append(thumbnail(path))
                        break
                    except (OSError,ValueError,KeyError,BadZipFile,NotImplementedError):
                        continue
            except (OSError,ValueError,KeyError,BadZipFile,NotImplementedError):
                continue   # Optional artwork must not prevent campaign creation.
            if len(result)==3:
                break
        return result
    return previews
