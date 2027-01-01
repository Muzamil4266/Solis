import subprocess
from Solis import ENGINE, HOME, render, save_copy
import tempfile, queue, threading, wave
from pathlib import Path

with tempfile.TemporaryDirectory() as folder:
    out=Path(folder)/'Solis.wav'
    stats=render(HOME/'Solis quiet sample.wav',out,queue.Queue(),threading.Event())
    assert stats[14:]==[0,0,0], "Multiple mode must skip speaker analysis"
    focus=render(HOME/"Solis quiet sample.wav",out.parent/"single.wav",queue.Queue(),threading.Event(),mode="single")
    assert focus[14]>0 and focus[16]==0, "Check speaker model and solo fallback"
    print("Both cleanup modes passed. Analyzed voice segments",int(focus[14]))
    assert int(subprocess.check_output([str(ENGINE),'--check-wav'],cwd=folder))==406320
    print('Final LUFS',stats[11],'Estimated dBTP',stats[12],'Detected frames',stats[4])
    if not (406320*3<=out.stat().st_size<406320*3+4096 and -10<stats[3]<=-1 and stats[4]>200 and abs(stats[11]+16)<1 and stats[12]<=-1):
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

# Synthetic handling test. It needs no private recording or extra packages.
from array import array
from random import Random
import math

def rms_db(samples):
    return 10*math.log10(max(1e-14,sum(x*x for x in samples)/(len(samples)*32768**2)))

with tempfile.TemporaryDirectory() as folder:
    root=Path(folder)
    rate=48000
    rng=Random(14)
    with wave.open(str(HOME/'Solis quiet sample.wav')) as f:
        assert f.getparams()[:3]==(1,2,rate)
        phrase=array('h',f.readframes(f.getnframes()))[rate:rate*4]
    # Rub and impact are isolated from the voice. The next phrase is 20 dB softer.
    gap=array('h',(rng.randrange(-20,21) for _ in range(rate*2)))
    low=0.
    for i in range(9600):
        low=.81*low+.19*rng.uniform(-1,1)
        gap[rate//2+i]=int(low*12000*math.sin(math.pi*i/9600)**2)
    for i in range(3400):
        gap[rate+i]=int(21000*math.exp(-i/530)*math.cos(2*math.pi*220*i/rate))
    data=phrase+gap+array('h',(round(x*.1) for x in phrase))
    with wave.open(str(root/'mix.wav'),'wb') as f:
        f.setparams((1,2,rate,0,'NONE',''))
        f.writeframes(data.tobytes())
    render(root/'mix.wav',root/'Solis.wav',queue.Queue(),threading.Event())
    with wave.open(str(root/'After.wav')) as f:
        cleaned=array('h',f.readframes(f.getnframes()))
    assert len(cleaned)==len(data)
    normal=rms_db(cleaned[:3*rate])
    quiet=rms_db(cleaned[5*rate:])
    disturbance=rms_db(cleaned[int(3.45*rate):int(4.15*rate)])
    print('RMS dBFS for speech, handling and quiet speech',round(normal,1),round(disturbance,1),round(quiet,1))
    if quiet<normal-25 or normal<-35 or disturbance>quiet-15:
        raise RuntimeError('Check handling suppression and soft speech retention.')
    print('Solis passed the handling and quiet speech test.')

# Test optional smoothing in its own playback directory. The default
# recording must survive smoothing and saving untouched.
    original=root/'Solis.wav'
    original_bytes=original.read_bytes()
    polished=root/'smooth'/'Solis.wav'
    polished.parent.mkdir()
    result=render(original,polished,queue.Queue(),threading.Event(),smooth_start=0)
    assert result[0]>0 and abs(result[1]-result[2])<=1 and result[3]<=-1
    assert int(subprocess.check_output([str(ENGINE),'--check-wav'],cwd=polished.parent))==len(data)
    assert original.read_bytes()==original_bytes and polished.read_bytes()!=original_bytes
    save_copy(polished,root/'polished-export.wav')
    assert (root/'polished-export.wav').read_bytes()==polished.read_bytes()
print('Solis passed Voice Smoothing, loudness, duration and cache tests.')

# The isolated, louder speaker starts around 14.5 s. Compare the same
# acoustic interval in both exports, independent of preview selection.
from Solis import decoder
with tempfile.TemporaryDirectory() as folder:
    root=Path(folder)
    levels={}
    for mode in ('multiple','single'):
        out=root/(mode+'.wav')
        stats=render(HOME/'Solis interruption sample.wav',out,queue.Queue(),threading.Event(),mode=mode)
        assert bool(stats[16])==(mode=='single')
        pcm=subprocess.check_output([decoder(),'-v','error','-i',str(out),'-ar','16000','-f','s16le','-'])
        samples=array('h',pcm)
        levels[mode]=rms_db(samples[232000:272000])-rms_db(samples[:216000])
    reduction=levels['multiple']-levels['single']
    print('Interruption reduction relative to narration (dB)',round(reduction,1))
    if reduction<12:
        raise RuntimeError('Check the two speaker modes and model version.')
print('Solis passed the isolated interruption test.')
