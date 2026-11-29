"""Generate original code-drawn application icon, plus bundled dependency notices."""
from pathlib import Path
import importlib.metadata
import json
import struct
import zlib
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "desktop/assets"
ASSETS.mkdir(exist_ok=True)


def png(size):
    def chunk(kind, payload):
        return struct.pack('>I', len(payload)) + kind + payload + struct.pack('>I', zlib.crc32(kind + payload))
    data = bytearray()
    for y in range(size):
        data.append(0)
        for x in range(size):
            nx, ny = (x+.5)/size, (y+.5)/size
            dx, dy = max(.18-nx, 0, nx-.82), max(.18-ny, 0, ny-.82)
            inside = dx*dx + dy*dy < .18**2
            cross = (.43 < nx < .57 and .26 < ny < .74) or (.26 < nx < .74 and .43 < ny < .57)
            data.extend((255,255,255,255) if inside and cross else (24,105,84,255) if inside else (0,0,0,0))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB',size,size,8,6,0,0,0)) + chunk(b'IDAT',zlib.compress(bytes(data))) + chunk(b'IEND',b'')


sizes = [16,32,48,64,128,256]
images = [png(n) for n in sizes]
offset = 6 + 16*len(sizes)
entries = []
for size, raw in zip(sizes, images):
    entries.append(struct.pack('<BBBBHHII',size%256,size%256,0,0,1,32,len(raw),offset))
    offset += len(raw)
(ASSETS/'icon.ico').write_bytes(struct.pack('<HHH',0,1,len(sizes)) + b''.join(entries+images))
(ASSETS/'icon.png').write_bytes(images[-1])
leaflet = ROOT/'desktop/node_modules/leaflet'
vendor = ROOT/'app/static/vendor'
for name in ['leaflet.js', 'leaflet.css']:
    shutil.copyfile(leaflet/'dist'/name, vendor/name)
shutil.copyfile(leaflet/'LICENSE', vendor/'LICENSE')
shutil.copytree(leaflet/'dist/images', vendor/'images', dirs_exist_ok=True)
guide = ROOT/'docs/windows'
guide.mkdir(parents=True, exist_ok=True)
notices = ['RuralDoc third-party notices\n\nElectron/Chromium licenses are also included beside RuralDoc.exe.\nOpenStreetMap data: © OpenStreetMap contributors, ODbL 1.0, https://www.openstreetmap.org/copyright\nLeaflet 1.9.4: BSD-2-Clause; license in backend/_internal/app/static/vendor/LICENSE\n']
python_license = Path(sys.base_prefix)/'LICENSE.txt'
if python_license.exists(): notices.append(python_license.read_text(encoding='utf-8'))
for dist in sorted(importlib.metadata.distributions(), key=lambda d: d.metadata['Name'].lower()):
    name = dist.metadata['Name']
    notices.append(f'\n=== {name} {dist.version} ===\n')
    for file in dist.files or []:
        if file.name.lower().startswith(('license','copying','notice')) and '.dist-info/' in str(file).replace('\\','/'):
            try: notices.append(dist.locate_file(file).read_text(encoding='utf-8'))
            except (OSError, UnicodeError): pass
(guide/'THIRD-PARTY-NOTICES.txt').write_text('\n'.join(notices), encoding='utf-8')
print('Created application icon and third-party notices.')
