"""Prepare the exact pixel regions used by the packaged army and lobby views."""
from pathlib import Path
import sys
from PIL import Image
from app_paths import SCREENSHOTS
from goh_ui import UNIT_VIEW, RESOURCE_STRIP


def prepare(target):
    target.mkdir(parents=True,exist_ok=True)
    for name in ('Army_Preparation (1)','Army_Preparation (2)','Army_Preparation (3)',
                 'Stages_and_Catalog (2)','Support_Mortar_Staged'):
        path=next(SCREENSHOTS.glob('*/'+name+'.png'))
        with Image.open(path) as source:
            if source.size!=(3840,2160):
                raise ValueError('Unexpected reference dimensions: '+name)
            if name=='Army_Preparation (2)':
                # The builder uses the full-width panels. Retain their original coordinates.
                (target/path.name).write_bytes(path.read_bytes())
                source.crop(RESOURCE_STRIP).save(target/'resource-strip.png')
            else:
                source.crop(UNIT_VIEW).convert('RGB').save(target/path.name)


if __name__=='__main__':
    prepare(Path(sys.argv[1]))
