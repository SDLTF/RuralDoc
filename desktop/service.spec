from pathlib import Path
root = Path(SPECPATH).parent
a = Analysis([str(root / 'desktop/service.py')], pathex=[str(root), str(root / 'src')],
    binaries=[], datas=[(str(root / 'app/static'), 'app/static'),
        (str(root / 'data/processed/knowledge'), 'data/processed/knowledge'),
        (str(root / 'data/referral/real'), 'data/referral/real')],
    hiddenimports=['uvicorn.logging', 'uvicorn.loops.auto', 'uvicorn.protocols.http.h11_impl',
                   'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan.on'],
    excludes=['tkinter','pandas','numpy','PIL','pytest','IPython'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='RuralDocService', console=True, strip=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='RuralDocService')
