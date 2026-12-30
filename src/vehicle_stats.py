"""Read declared chassis and mounted weapon specs from the active entity layers."""
import posixpath
import re
from collections import Counter
from functools import lru_cache
from zipfile import ZipFile, BadZipFile


class VehicleStats:
    def __init__(self,files,names):
        self.files=files
        self.names=names
        self.paths=None
        self.rows=lru_cache(128)(self.rows)

    def index(self):
        self.paths={}
        self.definitions={}
        # Share the catalog's archive lifetime. Do not open this large directory
        # when the player is only browsing infantry.
        if hasattr(self.files,'archives') and hasattr(self.files,'layers'):
            path=self.files.layers[0]/'entity/-vehicle.pak'
            if path.is_file():
                if path not in self.files.archives:
                    self.files.archives[path]=ZipFile(path)
                self.archive=self.files.archives[path]
                for key in self.archive.namelist():
                    if key.lower().endswith(('.def','.ext','.inc')):
                        self.paths[key.lower()]=(self.archive.read,key)
        for key in sorted((k for k in self.files.files if k.removeprefix('entity/').startswith('-vehicle/')
                           and k.endswith(('.def','.ext','.inc'))),key=lambda k:self.files.files[k][0]):
            path=key.removeprefix('entity/')
            self.paths.pop(path,None)
            self.paths[path]=(self.files.read,key)
        for path in self.paths:
            if path.endswith('.def'):
                self.definitions[posixpath.basename(path)[:-4]]=path

    def rows(self,name):
        try:
            if self.paths is None:
                self.index()
            seen=set()
            def visit(path):
                if path not in self.paths or path in seen or len(seen)>=24:
                    return ''
                seen.add(path)
                read,key=self.paths[path]
                text=re.sub(r';[^\r\n]*','',read(key).decode('latin1'))
                def include(match):
                    ref=match[1].lower().replace('\\','/')
                    target=posixpath.normpath(posixpath.join(posixpath.dirname(path),ref))
                    return visit(target.lstrip('/').removeprefix('entity/'))
                return re.sub(r'\(include\s+"([^"]+)"\s*\)',include,text,flags=re.I)
            data=visit(self.definitions.get(name.lower()))
        except (KeyError,OSError,BadZipFile):
            return []
        rows=[]
        if match:=re.search(r'\{targetclass\s+"([^"]+)"',data,re.I):
            rows.append(('Class',match[1].replace('_',' ').title(),''))
        if match:=re.search(r'\{mass\s+(\d+(?:\.\d+)?)\s*\}',data,re.I):
            rows.append(('Mass',match[1]+' kg',''))
        mobility=re.findall(r'\("mobility[^"]*"((?:[^()]|\([^()]*\))*)\)',data,re.I)
        if mobility:
            values=dict(re.findall(r'(\w+)\(\s*(\d+(?:\.\d+)?)\s*\)',mobility[-1].lower()))
            for key,label,unit in [('speed','Road speed','km/h'),('reverse','Reverse','km/h'),
                                   ('power','Engine','hp'),('fuel','Fuel capacity','L')]:
                if key in values:
                    rows.append((label,values[key]+' '+unit,''))
        for weapon,count in Counter(re.findall(r'\{weapon\s+"([^"]+)"',data,re.I)).items():
            label=self.names.get(weapon.lower(),weapon.replace('_',' '))
            rows.append(('Armament',label+(' × '+str(count) if count>1 else ''),''))
        return rows
