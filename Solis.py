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


def render(source, dest, events, cancel, *, smooth_start=None):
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
            run(ff+raw+['-ss',f'{smooth_start/100:.2f}','-i','output.raw','-t','15',
                        '-c:a','pcm_s16le','After.wav'])
            run(ff+raw+['-i','output.raw','-c:a','pcm_s24le','result.wav'],phase=(94,99))
            if cancel.is_set():
                raise InterruptedError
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
        stats=run([str(ENGINE),'--auto'],True)
        if (work/'output.raw').stat().st_size!=size:
            raise RuntimeError('Audio length check failed.')
        events.put(('status','Preparing your recording…'))
        events.put(('progress',94))
        raw=['-f','f32le','-ar','48000','-ac']
        start=f'{stats[5]/100:.2f}'
        for title,channels,name in [('Before','2','stereo.raw'),('After','1','output.raw')]:
            mix=['-af','pan=mono|c0=0.5*c0-0.5*c1'] if channels=='2' and stats[6]==2 else []
            run(ff+raw+[channels,'-ss',start,'-i',name,'-t','15']+mix+
                ['-ac','1','-c:a','pcm_s16le',title+'.wav'])
            os.replace(work/(title+'.wav'),dest.parent/(title+'.wav'))
        run(ff+raw+['1','-i','output.raw','-c:a','pcm_s24le','result.wav'],phase=(95,99))
        if cancel.is_set():
            raise InterruptedError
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


class Solis:
    def __init__(self,root):
        self.root=root
        root.title('Solis 1.6.1')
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
        label(f,'     VOICE CLEANUP',10,muted)
        self.clear_button=button(f,'Clear Workspace',self.clear_workspace,side='right')
        self.open=button(f,'Open recording',self.choose,True,side='right')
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
        f=row()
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
        self.abort.config(state='normal' if self.busy in ('clean','smooth') and not self.clearing else 'disabled')
        enabled=self.result==self.polished
        self.toggle.config(text=('Voice Smoothing   •   Working…' if self.busy=='smooth' else
                                 'Voice Smoothing   •   ON' if enabled else 'Voice Smoothing   •   OFF'),
                           bg='#236965' if enabled else '#243646',
                           state='normal' if self.ready and self.can_smooth and not self.busy else 'disabled')
        self.clear_button.config(state='normal' if self.source and not self.clearing
                                 and self.busy!='save' else 'disabled')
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
        if self.busy=='save' or self.clearing:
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

    def choose(self):
        if self.busy or self.closing:
            return
        self.play()
        path=filedialog.askopenfilename(parent=self.root,title='Solis  •  Choose a recording',
                filetypes=[('Recordings',AUDIO+' '+VIDEO),('Audio',AUDIO),('Video',VIDEO),('All files','*.*')])
        if not path:
            return
        if not self.reset():
            return
        self.source=Path(path).resolve()
        self.name.set(self.source.name)
        self.status.set('Opening recording…')
        self.launch('clean',lambda:render(self.source,self.result,self.events,self.cancel))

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
                                'Cleaning speech…' if data<77 else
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
                if kind=='clean':
                    self.start_frame=data[5]
                    self.can_smooth=data[4]>=10
                    self.ready=True
                    self.progress(100)
                    self.status.set('Ready. Play the full recording or save your WAV.'
                                    if data[4]>=10 else ('Speech uncertain. Used light filtering to preserve quiet sounds.'
                                    if data[10] else 'Little speech detected. Boost withheld. Listen before saving.'))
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
            if self.busy in ('clean','smooth'):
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
    app=Solis(root)
    root.mainloop()
