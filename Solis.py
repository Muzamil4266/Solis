"""Solis desktop interface. Native audio processing with a sampled waveform for display."""
import os
import re
import struct
import time

import shutil
import subprocess as sp
import tempfile
import threading
import queue
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

HOME = Path(__file__).resolve().parent
WIN = os.name == 'nt'
ENGINE = HOME / ('Solis.exe' if WIN else 'Solis')
FLAGS = sp.CREATE_NO_WINDOW if WIN else 0
if WIN:
    import winsound


AUDIO = ' '.join('*.'+ext for ext in (
    'wav wave bwf rf64 w64 mp3 mp2 m4a m4b aac aif aiff aifc flac ogg oga opus '
    'amr awb wma asf caf weba mka ac3 eac3 dts au snd ape alac wv tta spx '
    'mpc dsf dff 3ga m4r ra aacp voc gsm mpga'
).split())
VIDEO = '*.mp4 *.mov *.mkv *.webm *.3gp *.3g2 *.avi *.m4v *.mpeg *.mpg *.ts *.mts *.m2ts *.wmv *.flv'


def decoder():
    if (HOME / 'ffmpeg.exe').exists():
        return str(HOME / 'ffmpeg.exe')
    if shutil.which('ffmpeg'):
        return shutil.which('ffmpeg')
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def waveform(path):
    # Read a bounded number of samples for an overview, even on long recordings.
    samples=path.stat().st_size//4
    bins=min(1200,samples)
    peaks=[]
    with path.open('rb') as stream:
        for i in range(bins):
            left=i*samples//bins
            right=(i+1)*samples//bins
            n=min(192,right-left)
            stream.seek(4*((left+right-n)//2))
            peaks.append(max(map(abs,struct.unpack('<%df'%n,stream.read(4*n)))))
    return samples/48000,peaks


def clock(seconds):
    m,s=divmod(int(seconds),60)
    h,m=divmod(m,60)
    return (f'{h}:' if h else '')+f'{m:02d}:{s:02d}'


def render(source, dest, events, cancel, *, smooth_start=None, mode="multiple", preview=True):
    with tempfile.TemporaryDirectory(prefix='Solis-', dir=dest.parent) as folder:
        work = Path(folder)
        def overview():
            try:
                events.put(('wave',waveform(work/'output.raw')))
            except (OSError,struct.error):
                pass  # A missing visual preview must never prevent a WAV export.

        def run(args, native=False, phase=None):
            if phase:
                args=args[:1]+['-nostats','-progress','pipe:1']+args[1:]
                args[args.index('-v')+1]='info'
            duration=None
            last=-1
            with (work/'log.txt').open('wb') as log:
                with sp.Popen(args, cwd=work, stdout=sp.PIPE if native or phase else sp.DEVNULL,
                              stderr=sp.STDOUT if phase else log, creationflags=FLAGS, stdin=sp.DEVNULL) as proc:
                    def watch():
                        while proc.poll() is None:
                            if cancel.wait(.1):
                                if proc.poll() is None:
                                    proc.kill()
                                break
                    guard = threading.Thread(target=watch, daemon=True)
                    guard.start()
                    stats = None
                    if native:
                        for line in proc.stdout:
                            if line.startswith(b'STATS'):
                                stats = list(map(float, line.split()[1:]))
                            elif line.strip().isdigit():
                                events.put(('progress', int(line)))
                    elif phase:
                        for line in proc.stdout:
                            match=re.search(rb'Duration: (\d+):(\d+):([0-9.]+)',line)
                            if match:
                                h,m,sec=map(float,match.groups())
                                duration=h*3600+m*60+sec
                            if line.startswith(b'out_time_us=') and duration:
                                try:
                                    seconds=int(line.split(b'=')[1])/1e6
                                except ValueError:
                                    continue
                                begin,end=phase
                                pct=begin+int((end-begin)*min(1,max(0,seconds/duration)))
                                if pct>last:
                                    events.put(('progress',pct))
                                    last=pct
                            elif b'error' in line.lower() or b'invalid' in line.lower() or b'does not contain' in line.lower():
                                log.write(line)
                    code = proc.wait()
                    guard.join()
            if cancel.is_set():
                raise InterruptedError
            if code or (native and not stats):
                err = (work/'log.txt').read_text(errors='replace').strip()
                if phase==(0,12):
                    raise ValueError('Solis could not read this file. Check that it contains a playable, unprotected audio track.\n'+err[-350:])
                raise RuntimeError(err[-700:] or f'Process exited with code {code}')
            if phase and last<phase[1]:
                events.put(("progress",phase[1]))
            return stats

        ff = [decoder(), '-nostdin', '-v', 'error', '-xerror', '-protocol_whitelist', 'file']
        if smooth_start is not None:
            # Source is the cached mono master. Never go through RNNoise here.
            events.put(('status','Measuring the cleaned voice…'))
            if shutil.disk_usage(work).free < source.stat().st_size*5.1+4000000:
                raise ValueError('Free some temporary space to enable smoothing.')
            run(ff+['-i',str(source),'-f','f32le','voice.raw'],phase=(0,4))
            stats=run([str(ENGINE),'--smooth'],True)
            if not stats[0]:
                return stats
            if (work/'output.raw').stat().st_size!=(work/'voice.raw').stat().st_size:
                raise RuntimeError('Smoothed audio length check failed.')
            raw=['-f','f32le','-ar','48000','-ac','1']
            if preview:
                run(ff+raw+['-ss',f'{smooth_start/100:.2f}','-i','output.raw','-t','15',
                            '-c:a','pcm_s16le','After.wav'])
            run(ff+raw+['-i','output.raw','-c:a','pcm_s24le','result.wav'],phase=(94,99))
            if cancel.is_set():
                raise InterruptedError
            if preview:
                overview()
                os.replace(work/'After.wav',dest.parent/'After.wav')
            os.replace(work/'result.wav',dest)
            return stats
        events.put(('status','Reading your recording…'))
        run(ff+['-i',str(source),'-map','0:a:0','-vn','-ar','48000','-ac','2',
                '-f','f32le','stereo.raw'],phase=(0,12))
        size=(work/'stereo.raw').stat().st_size//2
        if not size:
            raise ValueError('The recording contains no audio.')
        if size>5_184_000_000:
            raise ValueError('Split recordings longer than 7.5 hours.')
        if shutil.disk_usage(work).free<size*3.9+4000000:
            raise ValueError('Free up space on the temporary drive and try again.')
        events.put(('status','Analyzing channels and sound levels…'))
        events.put(('progress',13))
        if mode not in ("single","multiple"):
            raise ValueError("Choose a cleanup mode.")
        if mode=="single":
            try:
                os.link(HOME/'speaker.onnx',work/'speaker.onnx')
            except OSError:
                shutil.copyfile(HOME/'speaker.onnx',work/'speaker.onnx')
        stats=run([str(ENGINE),'--'+mode],True)
        if (work/'output.raw').stat().st_size!=size:
            raise RuntimeError('Audio length check failed.')
        events.put(('status','Preparing your recording…'))
        events.put(('progress',94))
        raw=['-f','f32le','-ar','48000','-ac']
        if preview:
            start=f'{stats[5]/100:.2f}'
            for title,channels,name in [('Before','2','stereo.raw'),('After','1','output.raw')]:
                mix=['-af','pan=mono|c0=0.5*c0-0.5*c1'] if channels=='2' and stats[6]==2 else []
                run(ff+raw+[channels,'-ss',start,'-i',name,'-t','15']+mix+
                    ['-ac','1','-c:a','pcm_s16le',title+'.wav'])
                os.replace(work/(title+'.wav'),dest.parent/(title+'.wav'))
        run(ff+raw+['1','-i','output.raw','-c:a','pcm_s24le','result.wav'],phase=(95,99))
        if cancel.is_set():
            raise InterruptedError
        if preview:
            overview()
        os.replace(work/'result.wav',dest)
        return stats


def save_copy(source, target):
    # Stage on the destination drive so interrupted saves never leave partial WAVs.
    with tempfile.TemporaryDirectory(prefix='Solis-',dir=target.parent) as d:
        staged=Path(d)/'ready.wav'
        shutil.copyfile(source,staged)
        if WIN:
            os.rename(staged,target)
        else:
            os.link(staged,target)


class BatchProgress:
    """Combine each recording's progress into one equally weighted bar."""
    def __init__(self, events, count):
        self.events, self.count = events, count
        self.index = 0
        self.last = -1

    def put(self, event):
        kind, value = event
        if kind == 'progress':
            pct = (100*self.index + value)//self.count
            if pct > self.last:
                self.last = pct
                self.events.put(('batch_progress',pct))

    def start(self, index, action, path):
        self.index = index
        self.events.put(('batch_file',(index+1,self.count,action,path.name)))
        self.put(('progress',0))


def batch_render(inputs, folder, mode, events, cancel, cleaned=None):
    # Each file gets its own native process, profile and working directory.
    smooth = cleaned is not None
    results, errors, unchanged = [], [], []
    meter = BatchProgress(events,len(inputs))
    for i,source in enumerate(inputs):
        if cancel.is_set():
            raise InterruptedError
        meter.start(i,'Smoothing' if smooth else 'Cleaning',source)
        out = folder/f'{i:06d}.wav'
        try:
            folder.mkdir(parents=True,exist_ok=True)
            stats = render(cleaned[i] if smooth else source,out,meter,cancel,
                           smooth_start=0 if smooth else None,mode=mode,preview=False)
            if smooth and not stats[0]:
                unchanged.append(source.name)
                out = cleaned[i]
            results.append((source,out))
        except InterruptedError:
            raise
        except (OSError,RuntimeError,ValueError) as exc:
            errors.append(f'{source.name} — {str(exc)[:160]}')
        meter.put(('progress',100))
    if cancel.is_set():
        raise InterruptedError
    return results, errors, unchanged


def batch_save(items, folder, smooth, events):
    suffix = ' - Solis Smooth' if smooth else ' - Solis'
    meter = BatchProgress(events,len(items))
    errors = []
    for i,(source,wav) in enumerate(items):
        meter.start(i,'Saving',source)
        # Never replace an input, a previous run or another same-stem export.
        base = source.stem[:180] + suffix
        number = 1
        try:
            while True:
                tag = '' if number == 1 else f' ({number})'
                target = folder/(base+tag+'.wav')
                if not target.exists():
                    try:
                        save_copy(wav,target)
                        break
                    except FileExistsError:
                        if not target.exists():
                            raise
                number += 1
        except OSError as exc:
            errors.append(f'{source.name} — {str(exc)[:160]}')
        meter.put(('progress',100))
    return len(items)-len(errors),errors,folder


def choose_mode(root):
    root.title('Solis 1.7.1')
    root.configure(bg='#101922')
    sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
    root.geometry(f'{min(sw,850)}x{min(sh-60,560)}')
    try:
        root.state('zoomed')
    except tk.TclError:
        pass
    panel=tk.Frame(root,bg='#101922')
    panel.pack(expand=True,fill='x',padx=24)
    def enter(mode):
        panel.destroy()
        root.workspace=Solis(root,mode)
    tk.Label(panel,text='Solis',font=('Segoe UI',32,'bold'),bg='#101922',fg='#ffc776').pack()
    tk.Label(panel,text='Choose one mode for all selected recordings',font=('Segoe UI',14),
             bg='#101922',fg='#edf4f7').pack(pady=(0,16))
    for mode,desc in [('single','For solo narration and videos. Favors the person who speaks the most. Other voices may remain during overlap.'),
                      ('multiple','For podcasts, interviews and conversations. Keeps all voices, including quieter speakers. Both modes reduce background noise.')]:
        b=tk.Button(panel,text=mode.title()+' Speaker Cleanup',command=lambda m=mode:enter(m),
                    bg='#263c4b',activebackground='#ffc776',activeforeground='#101922',
                    fg='#edf4f7',font=('Segoe UI',14,'bold'),width=30,pady=10,
                    relief='flat',cursor='hand2',highlightcolor='#ffc776')
        b.pack(pady=(10,5))
        b.bind('<Return>',lambda event,w=b:w.invoke())
        tk.Label(panel,text=desc,wraplength=min(540,sw-80),justify='center',
                 bg='#101922',fg='#bfd2dd',font=('Segoe UI',11)).pack(pady=(0,10))


class Solis:
    def __init__(self,root,mode):
        self.mode=mode
        self.root=root
        root.title('Solis 1.7.1')
        bg,fg,gold='#101922','#edf4f7','#ffc776'
        root.configure(bg=bg,padx=22,pady=12)
        root.resizable(True,True)
        sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
        root.geometry(f'{min(1060,int(sw*.88))}x{min(700,int(sh*.81))}')
        root.minsize(min(720,sw),min(475,sh-60))
        try:
            root.state('zoomed')
        except tk.TclError:
            root.geometry(f'{sw}x{max(420,sh-60)}+0+0')
        self.source=None
        self.clearing=False
        self.views={}
        self.play_started=None
        self.empty='Open a recording to start automatic cleanup.' 
        self.temp=tempfile.TemporaryDirectory(prefix='Solis-')
        self.result=Path(self.temp.name)/'Solis.wav'
        self.clean=self.result
        self.batch_dir=self.clean.parent/'batch'
        self.batch=()
        self.batch_smoothed=False
        self.clean_items=[]
        self.smooth_items=[]
        self.batch_line=''
        self.polished=self.clean.parent/'smooth'/'Solis.wav'
        self.polished.parent.mkdir()
        self.can_smooth=False
        self.start_frame=0
        self.events=queue.Queue()
        self.cancel=threading.Event()
        self.busy=self.closing=self.ready=False
        self.player=None
        self.percent=tk.StringVar(value='0%')
        self.name=tk.StringVar(value='Choose a recording to clean automatically.')
        self.status=tk.StringVar(value='Processing stays on this computer.')
        self.name.set(self.empty)
        panel='#172632'
        muted='#a7bdcc'
        def row(parent=root,color=bg):
            f=tk.Frame(parent,bg=color)
            f.pack(fill='x',pady=5)
            return f
        def label(f,text,size=11,color=fg,side='left',**extra):
            w=tk.Label(f,text=text,bg=f.cget('bg'),fg=color,font=('Segoe UI',size),
                       anchor='w',justify='left',**extra)
            w.pack(side=side)
            return w
        def button(f,name,command,primary=False,side='left'):
            w=tk.Button(f,text=name,command=command,bg=gold if primary else '#293f50',
                        fg=bg if primary else fg,activebackground='#ffda99',activeforeground=bg,
                        disabledforeground='#8496a2',relief='flat',borderwidth=0,
                        padx=14,pady=9,font=('Segoe UI',10,'bold'),cursor='hand2')
            w.pack(side=side,padx=(0,8))
            return w
        f=row()
        label(f,'Solis',24,gold)
        label(f,'     '+mode.title()+' Speaker',10,muted)
        self.clear_button=button(f,'Clear Workspace',self.clear_workspace,side='right')
        self.open=button(f,'Open recordings',self.choose,True,side='right')
        card=tk.Frame(root,bg=panel,padx=18,pady=10)
        card.pack(fill='both',expand=True,pady=8)
        f=row(card,panel)
        self.file_label=label(f,'',13,textvariable=self.name)
        self.track=label(f,'',10,muted,side='right')
        self.canvas=tk.Canvas(card,height=80,bg=panel,highlightthickness=0,borderwidth=0)
        self.canvas.pack(fill='both',expand=True,pady=6)
        self.canvas.bind('<Configure>',self.draw)
        f=row(card,panel)
        self.bar=ttk.Progressbar(f,length=100,maximum=100)
        self.bar.pack(side='left',fill='x',expand=True,padx=(0,12))
        label(f,'',11,gold,textvariable=self.percent,width=5)
        f=row(card,panel)
        self.abort=button(f,'Cancel',self.cancel.set,side='right')
        self.info=label(f,'',10,'#c1d4df',textvariable=self.status)
        self.actions=row()
        self.full=button(self.actions,'Play audio',lambda:self.play('Full'),True)
        self.stop=button(self.actions,'Stop',self.play)
        self.save=button(self.actions,'Save WAV',self.export,True,side='right')
        self.compare=row()
        label(self.compare,'Quick comparison    ',10,muted)
        self.players=[button(self.compare,n,lambda title=n:self.play(title)) for n in ('Before','After')]
        self.toggle=button(self.compare,'Voice Smoothing   •   OFF',self.switch,side='right')
        self.batch_actions=row()
        self.batch_save_button=button(self.batch_actions,'Save All Recordings',self.save_all,True,side='right')
        self.batch_toggle=button(self.batch_actions,'Voice Smoothing',self.smooth_all)
        self.batch_actions.pack_forget()
        self.footer=f=row()
        label(f,'48 kHz   /   24-bit mono WAV',10,muted)
        label(f,'F11   Full screen      •      Esc   Exit full screen',10,muted,side='right')
        self.update()
        root.bind('<F11>',self.fullscreen)
        root.bind('<Escape>',lambda event:root.attributes('-fullscreen',False))
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(60,self.poll)
        root.after(180,self.choose)

    def fullscreen(self,event=None):
        self.root.attributes('-fullscreen',not self.root.attributes('-fullscreen'))

    def update(self):
        self.open.config(state='disabled' if self.busy else 'normal')
        self.abort.config(state='normal' if self.busy in ('clean','smooth','batch_clean','batch_smooth') and not self.clearing else 'disabled')
        if self.batch:
            state='normal' if self.ready and not self.busy else 'disabled'
            self.batch_save_button.config(state=state)
            self.batch_toggle.config(state=state,text='Voice Smoothing   •   '+('ON' if self.batch_smoothed else 'OFF'),
                                     bg='#236965' if self.batch_smoothed else '#243646')
            self.track.config(text=('SMOOTHED' if self.batch_smoothed else 'CLEANED') if self.ready else '')
            self.draw()
            return
        enabled=self.result==self.polished
        self.toggle.config(text=('Voice Smoothing   •   Working…' if self.busy=='smooth' else
                                 'Voice Smoothing   •   ON' if enabled else 'Voice Smoothing   •   OFF'),
                           bg='#236965' if enabled else '#243646',
                           state='normal' if self.ready and self.can_smooth and not self.busy else 'disabled')
        self.clear_button.config(state='normal' if self.source and not self.clearing
                                 and self.busy not in ('save','batch_save') else 'disabled')
        self.track.config(text=('SMOOTHED' if enabled else 'CLEANED') if self.ready else '')
        self.draw()
        for w in [self.save,self.full,self.stop]+self.players:
            w.config(state='normal' if self.ready and not self.busy else 'disabled')

    def draw(self,event=None):
        c=self.canvas
        w,h=c.winfo_width(),c.winfo_height()
        if w<10 or h<10:
            return
        c.delete('all')
        self.file_label.config(wraplength=max(140,w-155))
        self.info.config(wraplength=max(140,w-120))
        if self.batch:
            if self.busy:
                line=self.batch_line or 'Preparing batch…'
            elif self.ready:
                line=f'{len(self.clean_items)} recordings   •   '+('Smoothed' if self.batch_smoothed else 'Cleaned')
            else:
                line='No batch ready'
            c.create_text(w/2,h/2,text=line,fill='#61cec2',font=('Segoe UI',16,'bold'),width=w-8,justify='center')
            return
        duration,peaks=self.views.get(self.result,(0,[]))
        if not self.ready or not peaks:
            text=('Clearing workspace…' if self.clearing else 'Processing recording…' if self.busy
                  else 'Audio ready' if self.ready else 'No recording loaded')
            c.create_text(w/2,h/2,text=text,fill='#9cb3c3',font=('Segoe UI',13))
            return
        mid=max(1,(h-26)/2)
        bars=min(len(peaks),max(1,(w-16)//4))
        tint='#ffc776' if self.result==self.polished else '#61cec2'
        for i in range(bars):
            x=8+(w-16)*(i+.5)/bars
            value=max(peaks[i*len(peaks)//bars:(i+1)*len(peaks)//bars])
            height=max(1,min(1,value)**.65*mid*.91)
            c.create_line(x,mid-height,x,mid+height,width=2,fill=tint)
        for i in range(5):
            c.create_text(8+(w-16)*i/4,h-11,text=clock(duration*i/4),
                          anchor='w' if not i else 'e' if i==4 else 'center',
                          fill='#a7bdcc',font=('Segoe UI',9))
        self.cursor()

    def cursor(self):
        c=self.canvas
        c.delete('cursor')
        duration=self.views.get(self.result,(0,[]))[0]
        if self.play_started is not None and duration>0:
            x=8+(c.winfo_width()-16)*min(1,(time.monotonic()-self.play_started)/duration)
            c.create_line(x,0,x,c.winfo_height()-24,fill='#ffffff',width=2,tags='cursor')

    def clear_workspace(self):
        if self.busy in ('save','batch_save') or self.clearing:
            return
        self.play()
        if self.busy:
            self.clearing=True
            self.cancel.set()
            self.status.set('Stopping processing…')
            self.update()
            return
        self.reset()

    def reset(self):
        # Only app-owned temporary files are touched. The selected input and
        # all exports are outside this list, even if the user renames a file.
        self.clearing=False
        try:
            if self.batch_dir.exists():
                shutil.rmtree(self.batch_dir)
            for item in (self.clean,self.polished,self.clean.parent/'Before.wav',
                         self.clean.parent/'After.wav',self.polished.parent/'After.wav'):
                item.unlink(missing_ok=True)
        except OSError as exc:
            self.ready=False
            self.status.set('Close any player using the temporary recording and retry Clear Workspace.')
            self.update()
            messagebox.showerror('Solis',str(exc))
            return False
        self.source=None
        if self.batch:
            self.batch_layout(False)
        self.batch=()
        self.smooth_items=[]
        self.clean_items=[]
        self.batch_smoothed=False
        self.batch_line=''
        self.ready=self.can_smooth=False
        self.start_frame=0
        self.result=self.clean
        self.views.clear()
        self.name.set(self.empty)
        self.progress(0)
        self.status.set('Workspace cleared. Open another recording to continue.')
        self.update()
        return True

    def switch(self):
        if self.busy or not self.ready or not self.can_smooth:
            return
        self.play()
        if self.result==self.polished:
            self.result=self.clean
            self.status.set('Original cleanup selected. Play and Save use this version.')
        elif self.polished.exists():
            self.result=self.polished
            self.status.set('Smoothed voice selected. Play and Save use this version.')
        else:
            self.progress(0)
            self.launch('smooth',lambda:render(self.clean,self.polished,self.events,self.cancel,
                                              smooth_start=self.start_frame))
        self.update()

    def progress(self,value):
        self.bar['value']=value
        self.percent.set(f'{value}%')

    def play(self,title='Stop'):
        self.play_started=None
        self.cursor()
        if self.player is not None:
            if self.player.poll() is None:
                self.player.terminate()
                self.player.wait()
            self.player=None
            self.status.set('Playback stopped.')
        if WIN:
            winsound.PlaySound(None,0)
        try:
            if title=='Full':
                self.player=sp.Popen([str(ENGINE),'--play'],cwd=self.result.parent,
                                     stdin=sp.DEVNULL,creationflags=FLAGS)
                self.play_started=time.monotonic()
                self.status.set('Playing the full cleaned recording…')
            elif title!='Stop' and WIN:
                folder=self.clean.parent if title=='Before' else self.result.parent
                winsound.PlaySound(str(folder/(title+'.wav')),
                                   winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
        except (OSError,RuntimeError) as exc:
            messagebox.showerror('Solis',str(exc))

    def launch(self,kind,func):
        self.busy=kind
        self.cancel.clear()
        self.update()
        def worker():
            try:
                self.events.put((kind,func()))
            except InterruptedError:
                self.events.put(('cancel',None))
            except Exception as exc:
                self.events.put(('error',str(exc)))
        threading.Thread(target=worker).start()

    def batch_layout(self, active):
        if active:
            self.actions.pack_forget()
            self.compare.pack_forget()
            self.batch_actions.pack(fill='x',pady=5,before=self.footer)
        else:
            self.batch_actions.pack_forget()
            self.actions.pack(fill='x',pady=5,before=self.footer)
            self.compare.pack(fill='x',pady=5,before=self.footer)

    def begin_batch(self, paths):
        self.batch = paths
        self.source = paths[0]
        self.batch_layout(True)
        self.name.set(f'{len(paths)} recordings   •   {self.mode.title()} Speaker Cleanup')
        self.status.set('Preparing recordings…')
        self.launch('batch_clean',lambda:batch_render(
            paths,self.batch_dir/'clean',self.mode,self.events,self.cancel))

    def smooth_all(self):
        if self.busy or not self.ready:
            return
        if self.batch_smoothed:
            self.batch_smoothed = False
        elif self.smooth_items:
            self.batch_smoothed = True
        else:
            sources,cleaned = zip(*self.clean_items)
            self.progress(0)
            self.launch('batch_smooth',lambda:batch_render(
                sources,self.batch_dir/'smooth',self.mode,self.events,self.cancel,cleaned))
            return
        self.status.set('Save All will export the selected set.')
        self.update()

    def save_all(self):
        if self.busy or not self.ready:
            return
        folder = filedialog.askdirectory(parent=self.root,title='Choose a folder for all WAV files',
                                         initialdir=self.source.parent,mustexist=True)
        if folder:
            items = self.smooth_items if self.batch_smoothed else self.clean_items
            self.progress(0)
            self.launch('batch_save',lambda:batch_save(items,Path(folder),self.batch_smoothed,self.events))

    def batch_done(self, kind, data):
        errors, unchanged = [], []
        if kind=='batch_save':
            count,errors,folder = data
            self.status.set(f'Saved {count} of {count+len(errors)} recordings in {folder}')
        elif kind in ('batch_clean','batch_smooth'):
            items,errors,unchanged = data
            if kind=='batch_clean':
                self.clean_items = items
                self.ready = bool(items)
            elif not errors:
                self.smooth_items = items
                self.batch_smoothed = True
            if kind=='batch_smooth' and errors:
                self.status.set('Smoothing incomplete. Cleaned set retained. Retry smoothing or save the cleaned set.')
            elif not items:
                self.status.set('No recordings processed. Check the files and try again.')
            else:
                self.status.set(f'{len(items)} of {len(self.batch)} recordings ready. Save All exports this set.')
        else:
            self.status.set('Batch cancelled.' if kind=='cancel' else 'Batch could not finish.')
            if kind=='error':
                messagebox.showerror('Solis',data)
            self.progress(100 if self.ready else 0)
            self.update()
            return
        self.progress(100)
        self.update()
        if errors or unchanged:
            lines = []
            if errors:
                lines.append(f'{len(errors)} failed')
                lines.extend(errors[:6])
            if unchanged:
                lines.append(f'{len(unchanged)} had too little speech for smoothing. Their cleaned audio was retained.')
                lines.extend(unchanged[:6])
            messagebox.showwarning('Solis batch report','\n'.join(lines),parent=self.root)

    def choose(self):
        if self.busy or self.closing:
            return
        self.play()
        paths=filedialog.askopenfilenames(parent=self.root,title='Solis  •  Select one or more recordings',
                filetypes=[('Recordings',AUDIO+' '+VIDEO),('Audio',AUDIO),('Video',VIDEO),('All files','*.*')])
        if not paths or not self.reset():
            return
        paths=tuple(Path(p).resolve() for p in paths)
        if len(paths)>1:
            return self.begin_batch(paths)
        self.source=paths[0]
        self.name.set(self.source.name)
        self.status.set('Opening recording…')
        self.launch('clean',lambda:render(self.source,self.result,self.events,self.cancel,mode=self.mode))

    def export(self):
        self.play()
        path=filedialog.asksaveasfilename(parent=self.root,title='Save cleaned WAV',initialdir=self.source.parent,
             initialfile=self.source.stem+(' - Solis Smooth.wav' if self.result==self.polished else ' - Solis.wav'),defaultextension='.wav',
             filetypes=[('Wave audio','*.wav')])
        if not path:
            return
        dest=Path(path).resolve()
        if dest.exists() or dest.suffix.lower()!='.wav':
            return messagebox.showerror('Solis','Choose a new WAV filename. Existing files are protected.')
        self.status.set('Saving WAV…')
        self.launch('save',lambda:save_copy(self.result,dest))

    def poll(self):
        if self.play_started is not None:
            self.cursor()
        if self.player is not None and self.player.poll() is not None:
            self.play_started=None
            self.cursor()
            code=self.player.returncode
            self.player=None
            self.status.set('Playback finished.' if not code else 'Could not play audio. Check the Windows output device.')
        while not self.events.empty():
            kind,data=self.events.get_nowait()
            if kind=='batch_file':
                if not self.clearing:
                    i,n,action,name=data
                    self.batch_line=f'{action}   {i} / {n}'
                    self.status.set(name if len(name)<=68 else name[:36]+'…'+name[-28:])
                    self.draw()
                continue
            if kind=='batch_progress':
                if not self.clearing:
                    self.progress(data)
                continue
            if self.clearing and kind in ('status','progress','wave'):
                continue
            if kind=='wave':
                self.views[self.polished if self.busy=='smooth' else self.clean]=data
            elif kind=='status':
                self.status.set(data)
            elif kind=='progress':
                self.progress(data)
                if self.busy=='smooth':
                    self.status.set('Analyzing voice tone…' if data<37 else
                                    'Smoothing voice…' if data<78 else
                                    'Checking loudness and peaks…' if data<94 else 'Preparing playback…')
                    continue
                self.status.set('Reading your recording…' if data<13 else
                                'Analyzing the full recording…' if data<33 else
                                'Analyzing speech and noise…' if data<57 or (self.mode=='multiple' and data<76) else
                                'Comparing voices across the recording…' if data<76 else
                                'Preparing cleanup…' if data<77 else
                                'Balancing voice levels…' if data<87 else
                                'Checking loudness and peaks…' if data<94 else
                                'Preparing WAV and playback…')
            else:
                self.busy=False
                if self.closing:
                    return self.close()
                if self.clearing:
                    self.reset()
                    continue
                if self.batch:
                    self.batch_line=''
                    self.batch_done(kind,data)
                    continue
                if kind=='clean':
                    self.start_frame=data[5]
                    self.can_smooth=data[4]>=10
                    self.ready=True
                    self.progress(100)
                    self.status.set('Ready. Play the full recording or save your WAV.'
                                    if data[4]>=10 else ('Speech uncertain. Used light filtering to preserve quiet sounds.'
                                    if data[10] else 'Little speech detected. Boost withheld. Listen before saving.'))
                    if self.mode=='single' and data[4]>=10:
                        turns=int(data[16])
                        if turns:
                            self.status.set(f'Ready. Reduced {turns} possible interruptions. Preview before saving.')
                        else:
                            self.status.set('Ready. No clear interruptions found. Check the result before saving.')
                elif kind=='smooth':
                    self.progress(100)
                    if data[0]:
                        self.result=self.polished
                        self.status.set('Smoothed voice selected. Play and Save use this version.')
                    else:
                        self.can_smooth=False
                        self.status.set('Too little clear speech for smoothing. Original cleanup selected.')
                elif kind=='save':
                    self.status.set('Saved. Your original recording is unchanged.')
                else:
                    self.progress(100 if self.ready else 0)
                    self.status.set('Cancelled.' if kind=='cancel' else 'Could not finish. Try again.')
                    if kind=='error':
                        messagebox.showerror('Solis',data)
                self.update()
        self.root.after(60,self.poll)

    def close(self):
        if self.busy:
            self.closing=True
            if self.busy in ('clean','smooth','batch_clean','batch_smooth'):
                self.cancel.set()
            return
        self.play()
        self.temp.cleanup()
        self.root.destroy()


if __name__=='__main__':
    if WIN:
        import ctypes
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError,OSError):
            pass
    root=tk.Tk()
    choose_mode(root)
    root.mainloop()
