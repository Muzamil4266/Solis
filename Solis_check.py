import subprocess
from Solis import ENGINE, HOME, render, save_copy
import tempfile, queue, threading, wave
from pathlib import Path

with tempfile.TemporaryDirectory() as folder:
    out=Path(folder)/'Solis.wav'
    stats=render(HOME/'Solis quiet sample.wav',out,queue.Queue(),threading.Event())
    assert int(subprocess.check_output([str(ENGINE),'--check-wav'],cwd=folder))==406320
    print('Output peak',stats[3],'Detected frames',stats[4])
    if not (406320*3<=out.stat().st_size<406320*3+4096 and -10<stats[3]<=-1 and stats[4]>200 and abs(stats[8]+stats[9]+16)<0.1):
        raise RuntimeError('Unexpected audio result. Check the engine, model and decoder.')
    for name in ('Before','After'):
        with wave.open(str(out.parent/(name+'.wav'))) as preview:
            assert preview.getnframes()==406320
    saved=out.parent/'saved.wav'
    save_copy(out,saved)
    assert saved.read_bytes()==out.read_bytes()
    try:
        save_copy(out,saved)
    except FileExistsError:
        pass
    else:
        raise RuntimeError('Overwrite protection failed.')
print('Solis passed automatic cleanup, preview and save tests.')
