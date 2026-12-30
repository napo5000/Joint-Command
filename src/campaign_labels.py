"""Campaign labels from the same ordered layers as the campaign rules."""
import re
from zipfile import ZipFile, is_zipfile


_LABEL = re.compile(
    r'msgctxt\s+"(mp/army/|mp/alliance/|main_menu2/dynamic_campaign/region_hint_)([\w-]+)"'
    r'\s*msgid\s+"((?:[^"\\]|\\.)+)"', re.I)


def _labels(files):
    if hasattr(files,'_campaign_labels'):
        return files._campaign_labels
    armies={}
    regions={}
    menu={}

    def parse(data):
        text=data.decode('utf-8-sig',errors='replace')
        for key,value in re.findall(r'msgctxt\s+"((?:main_menu2/|difficulty/|duration/|resources/|button/)[^"]+)"'
                                    r'\s*msgid\s+"((?:[^"\\]|\\.)+)"',text,re.I):
            label=re.sub(r'<[^>]+>','',value).replace(r'\"','"').strip()
            if label:
                menu[key.lower()]=label
        for prefix,code,value in _LABEL.findall(text):
            label=re.sub(r'<[^>]+>','',value).replace(r'\"','"').strip()
            if label:
                target=armies if prefix.lower().startswith('mp/') else regions
                target[code.lower()]=label

    # Valour embeds interface text in resource packs. MACE and Domino
    # use a separate localization archive, sometimes under text/desc/.
    embedded={}
    for key,record in files.files.items():
        if re.fullmatch(r'text/(?:desc/)?[^/]+\.pot',key):
            embedded.setdefault(record[0],[]).append(key)
    for index,folder in enumerate(files.layers[1:],1):
        for key in sorted(embedded.get(index,())):
            parse(files.read(key))
        loc=folder.parent/'localizations'
        archive=loc/'default.pak'
        if archive.is_file() and is_zipfile(archive):
            with ZipFile(archive) as pack:
                for key in pack.namelist():
                    if re.fullmatch(r'(?:default/)?interface/text/(?:desc/)?[^/]+\.pot',
                                    key.replace('\\','/'),re.I):
                        parse(pack.read(key))
        for pattern in ('*.pot','desc/*.pot'):
            for path in sorted((loc/'default/interface/text').glob(pattern)):
                parse(path.read_bytes())
    # Some conversions still localize the former multiplayer code only.
    if 'de_wger' in armies:
        armies.setdefault('frg',armies['de_wger'])
    if 'uk' in armies:
        armies.setdefault('eng','Commonwealth')
    files._campaign_labels=armies,regions,menu
    return files._campaign_labels


def menu_labels(files):
    return _labels(files)[2]


def faction_names(files):
    return _labels(files)[0]


def faction_order(files,codes):
    """GoH cycles army IDs. Preserve declaration order for missing/tied IDs."""
    ids={}
    for code in codes:
        key='set/multiplayer/armies/'+code+'.set'
        if key in files.files:
            text=re.sub(r';[^\r\n]*','',files.read(key).decode('latin1'))
            match=re.search(r'\{\s*id\s+(\d{1,9})\s*\}',text,re.I)
            if match:
                ids[code]=int(match[1])
    return ids


def faction_choices(codes,labels):
    """Preserve distinct save IDs even when several eras share a display name."""
    from collections import Counter
    names={code:labels.get(code,code.replace('_',' ').title()) for code in codes}
    counts=Counter(name.casefold() for name in names.values())
    return {code:name if counts[name.casefold()]==1 else f'{name} ({code.upper()})'
            for code,name in names.items()}


def flag_paths(files,code):
    """Army definitions may point to a different faction's icon."""
    key='set/multiplayer/armies/'+code+'.set'
    stems=[]
    if key in files.files and files.files[key][0]:
        icon=re.search(r'\{\s*icon\s+"[/\\]?(?:interface[/\\])?(pages[/\\]multi[/\\][\w-]+)(?:\.\w+)?"',
                       files.read(key).decode('latin1').lower())
        if icon:
            stems.append(icon[1].replace('\\','/'))
    stems.extend(prefix+code for prefix in ('pages/multi/flag_','pages/multi/load_flag_',
                 'pages/multi/result_flag_','pages/main/dynamic_campaign/progress_flag_',
                 'pages/main/dynamic_campaign/tooltip_flag_'))
    keys=[stem+ext for stem in dict.fromkeys(stems) for ext in ('.tga','.png','.dds')]
    return sorted(keys,key=lambda k:files.files.get(k,(-1,))[0],reverse=True)


def mounted_flag(skin,code):
    for path in flag_paths(skin.files,code):
        if path in skin.files.files and skin.files.files[path][0]:
            image=skin.asset(path)
            if image is not None and image.getbbox():
                return image.crop(image.getbbox())


def region_names(files):
    return _labels(files)[1]
