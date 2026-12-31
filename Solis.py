"""Solis desktop interface. Audio samples never enter Python."""
import os
import re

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


def render(source, dest, events, cancel):
    with tempfile.TemporaryDirectory(prefix='Solis-', dir=dest.parent) as folder:
        work = Path(folder)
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
        root.title('Solis 1.3')
        bg,fg,gold='#101922','#edf4f7','#ffc776'
        root.configure(bg=bg,padx=26,pady=22)
        root.resizable(False,False)
        self.temp=tempfile.TemporaryDirectory(prefix='Solis-')
        self.result=Path(self.temp.name)/'Solis.wav'
        self.events=queue.Queue()
        self.cancel=threading.Event()
        self.busy=self.closing=self.ready=False
        self.player=None
        self.percent=tk.StringVar(value='0%')
        self.name=tk.StringVar(value='Choose a recording to clean automatically.')
        self.status=tk.StringVar(value='Processing stays on this computer.')
        def row():
            f=tk.Frame(root,bg=bg)
            f.pack(fill='x',pady=6)
            return f
        def label(f,text,size=10,color=fg,**extra):
            tk.Label(f,text=text,bg=bg,fg=color,font=('Segoe UI',size),
                     anchor='w',justify='left',**extra).pack(side='left')
        def button(f,name,command,primary=False):
            w=tk.Button(f,text=name,command=command,bg=gold if primary else '#243646',
                        fg=bg if primary else fg,activebackground='#ffda99',
                        relief='flat',padx=15,pady=8,font=('Segoe UI',10,'bold'),cursor='hand2')
            w.pack(side='left',padx=(0,6))
            return w
        f=row()
        label(f,'Solis',25,gold)
        label(f,'    VOICE CLEANUP',10,'#a7bdcc')
        label(row(),'',11,textvariable=self.name,wraplength=450)
        f=row()
        self.open=button(f,'Open recording',self.choose,True)
        self.abort=button(f,'Cancel',self.cancel.set)
        f=row()
        self.bar=ttk.Progressbar(f,length=405,maximum=100)
        self.bar.pack(side='left',fill='x',expand=True,padx=(0,8))
        label(f,'',11,gold,textvariable=self.percent,width=5)
        label(row(),'',10,'#c1d4df',textvariable=self.status,wraplength=455,height=2)
        self.actions=tk.Frame(root,bg=bg)
        f=self.actions
        self.full=button(f,'Play audio',lambda:self.play('Full'),True)
        self.stop=button(f,'Stop',self.play)
        self.save=button(f,'Save WAV',self.export,True)
        self.compare=tk.Frame(root,bg=bg)
        label(self.compare,'Quick comparison    ',10,'#a7bdcc')
        self.players=[button(self.compare,n,lambda title=n:self.play(title)) for n in ('Before','After')]
        self.update()
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(60,self.poll)
        root.after(180,self.choose)

    def update(self):
        self.open.config(state='disabled' if self.busy else 'normal')
        self.abort.config(state='normal' if self.busy=='clean' else 'disabled')
        if self.ready:
            self.actions.pack(fill='x',pady=6)
            self.compare.pack(fill='x',pady=6)
        else:
            self.actions.pack_forget()
            self.compare.pack_forget()
        for w in [self.save,self.full,self.stop]+self.players:
            w.config(state='normal' if self.ready and not self.busy else 'disabled')

    def progress(self,value):
        self.bar['value']=value
        self.percent.set(f'{value}%')

    def play(self,title='Stop'):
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
                self.status.set('Playing the full cleaned recording…')
            elif title!='Stop' and WIN:
                winsound.PlaySound(str(self.result.parent/(title+'.wav')),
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
        self.play()
        path=filedialog.askopenfilename(parent=self.root,title='Solis  •  Choose a recording',
                filetypes=[('Recordings',AUDIO+' '+VIDEO),('Audio',AUDIO),('Video',VIDEO),('All files','*.*')])
        if not path:
            return
        self.source=Path(path).resolve()
        name=self.source.name
        self.name.set(name if len(name)<48 else '…'+name[-45:])
        self.ready=False
        self.result.unlink(missing_ok=True)
        self.progress(0)
        self.launch('clean',lambda:render(self.source,self.result,self.events,self.cancel))

    def export(self):
        self.play()
        path=filedialog.asksaveasfilename(parent=self.root,title='Save cleaned WAV',initialdir=self.source.parent,
             initialfile=self.source.stem+' - Solis.wav',defaultextension='.wav',
             filetypes=[('Wave audio','*.wav')])
        if not path:
            return
        dest=Path(path).resolve()
        if dest.exists() or dest.suffix.lower()!='.wav':
            return messagebox.showerror('Solis','Choose a new WAV filename. Existing files are protected.')
        self.status.set('Saving WAV…')
        self.launch('save',lambda:save_copy(self.result,dest))

    def poll(self):
        if self.player is not None and self.player.poll() is not None:
            code=self.player.returncode
            self.player=None
            self.status.set('Playback finished.' if not code else 'Could not play audio. Check the Windows output device.')
        while not self.events.empty():
            kind,data=self.events.get_nowait()
            if kind=='status':
                self.status.set(data)
            elif kind=='progress':
                self.progress(data)
                self.status.set('Reading your recording…' if data<13 else
                                'Analyzing channels and levels…' if data<30 else
                                'Cleaning speech…' if data<77 else
                                'Balancing voice levels…' if data<90 else
                                'Adjusting loudness and limiting peaks…' if data<94 else
                                'Preparing WAV and playback…')
            else:
                self.busy=False
                if self.closing:
                    return self.close()
                if kind=='clean':
                    self.ready=True
                    self.progress(100)
                    self.status.set('Ready. Play the full recording or save your WAV.'
                                    if data[4]>=10 else ('Speech uncertain. Used light filtering to preserve quiet sounds.'
                                    if data[10] else 'Little speech detected. Boost withheld. Listen before saving.'))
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
            if self.busy=='clean':
                self.cancel.set()
            return
        self.play()
        self.temp.cleanup()
        self.root.destroy()


if __name__=='__main__':
    root=tk.Tk()
    app=Solis(root)
    root.mainloop()
