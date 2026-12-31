# Solis

**Offline voice cleanup for Windows** · Version 1.6.1 · Python interface · C++ audio engine

Solis cleans up speech recorded on a phone, laptop or standalone microphone. Open an audio or video file, listen to the result and save a 24-bit WAV. Solis handles noise reduction and volume levelling automatically. **Voice Smoothing** is optional and starts off.

Solis is designed for everyday recordings such as YouTube narration, voiceovers, lectures and spoken notes. It runs locally on the CPU and needs no GPU, account or language selection.

[Download Solis ZIP](https://github.com/Muzamil4266/Solis/archive/refs/heads/main.zip) · [Quick start](#quick-start) · [Troubleshooting](#troubleshooting) · [Build from source](#build-from-source)

## Quick start

1. Install [Python 3.10 or later for Windows](https://www.python.org/downloads/windows/) with **Tcl/Tk** and **pip**. The supplied audio engine requires 64-bit Windows.
2. Download the ZIP above and extract the entire folder to a writable location. Keep the files together.
3. Double-click **`Start Solis.bat`**. The file picker opens automatically.
4. Choose a recording. When the progress bar reaches 100%, click **Play audio** to hear the full result.
5. Click **Save WAV** and choose a folder and a new filename. Solis leaves your original file untouched.

> **First launch:** If FFmpeg is unavailable, the launcher installs `imageio-ffmpeg==0.6.0` with pip for your Windows account. This download requires internet access. For an offline setup, install Python beforehand and place a compatible `ffmpeg.exe` beside `Solis.py`, or make FFmpeg available on `PATH`.

To try Solis without recording anything, open the included `Solis quiet sample.wav`. Start at a low playback volume because the cleaned version may be considerably louder.

## Compare and save

| Control | What it does |
| --- | --- |
| **Open recording** | Selects a file and starts automatic cleanup. |
| **Before / After** | Plays the same passage of up to 15 seconds from the original and the selected output. |
| **Voice Smoothing** | Switches between the standard cleanup and a smoother version. |
| **Play audio / Stop** | Plays the full selected output or stops playback. |
| **Save WAV** | Exports the selected version to a new file. |
| **Cancel** | Stops active processing. Cancelling smoothing keeps the standard cleanup available. |
| **Clear Workspace** | Stops playback, cancels active processing and discards temporary results. Saved files stay intact. |

Solis opens maximized. Press **F11** for full screen and **Esc** to leave it. The waveform shows the selected output, and the playback cursor estimates your position.

**Save before clearing the workspace, opening another recording or closing Solis.** Unsaved versions are temporary.

### Voice Smoothing

With smoothing **off**, you hear the standard cleaned recording. Turn it **on** to soften sharp consonants and prominent resonances, control frequency peaks and add warmth where the voice sounds thin. Solis measures nine frequency regions across the recording. It does not shift pitch or synthesize a replacement voice.

The first time you enable smoothing, Solis processes the cached clean WAV. Later switches reuse both versions. Switching stops playback, so press **After** or **Play audio** again to listen. To keep both versions, save each under a different name.

The effect can be subtle. If Solis detects too little clear speech, smoothing may be unavailable. The setting resets to **off** with each new recording.

## Formats and storage

| Item | Details |
| --- | --- |
| Audio input | WAV, MP3, M4A, AAC, FLAC, OGG, Opus, WMA, AIFF and other formats supported by your FFmpeg build |
| Video input | MP4, MOV, MKV, WebM and other supported containers. Solis uses the first audio track and exports audio only. |
| Export | Uncompressed PCM WAV, 48 kHz, 24-bit, mono |
| Playback | 16-bit for compatibility. The saved WAV retains 24-bit output. |
| Maximum length | 7.5 hours per recording |
| Temporary storage | Allow about 4.5 GB per hour for cleanup. Smoothing needs about 3.3 GB per hour in addition to the clean WAV. |
| Saved WAV size | About 518 MB per hour |

**Privacy:** Solis processes audio on your computer. It does not upload recordings or send them to a transcription service. Temporary audio is stored on the local drive during processing.

## What to expect

Solis can reduce steady hiss, fans, low rumble and some wind, rubbing and handling sounds. It can also bring quiet speech closer in level to louder passages. It works from acoustic patterns, so you can switch languages mid-recording without changing settings.

For best results, keep the microphone close to the speaker, shield it from direct wind and avoid rubbing the phone while speaking. Listen to quiet words and sentence endings before exporting.

Solis cannot reliably isolate one person from overlapping conversations, remove loud music or recover speech lost to severe clipping. Whispers can be mistaken for noise. Exporting a compressed recording as WAV avoids another lossy encoding step, but cannot restore detail already lost.

## How it works

1. **Analyze the recording.** Solis scans the file in 10 ms frames and compares local sound levels with the background across the whole recording.
2. **Reduce noise.** The C++ engine combines [RNNoise](https://github.com/xiph/rnnoise) with speech detection, rumble filtering and checks for sudden impacts. It examines nearby frames to help preserve word beginnings and endings.
3. **Balance speech.** Solis adjusts gain and checks the finished mix. For detected speech, the targets are approximately −16 LUFS integrated loudness and −1.35 dBTP true peak. Very short or uncertain recordings may differ.
4. **Optionally smooth the voice.** A separate C++ pass adjusts tonal balance and checks the result against the loudness of the cleaned recording.

## Troubleshooting

| Problem | What to try |
| --- | --- |
| Double-clicking `Solis.exe` opens no window | Launch `Start Solis.bat`. The EXE is the internal audio worker. |
| Python or Tk is missing | Run `py -3 -m tkinter` in Command Prompt. If no test window appears, install or repair Python with Tcl/Tk enabled. |
| FFmpeg installation fails | Place `ffmpeg.exe` in the Solis folder, then restart the launcher. |
| RNNoise cannot load | Check that `rnnoise.dll` is beside `Solis.exe`. Install the [Microsoft Visual C++ x64 runtime](https://aka.ms/vs/17/release/vc_redist.x64.exe) if needed. |
| A recording is missing from the picker | Choose **All files**. The file must contain a readable, unprotected audio track. |
| Export fails | Choose a new filename in a writable folder and check free space on both the temporary drive and the destination. |

### Run the self-test

Double-click **`Check Solis.bat`**. It uses the bundled sample and synthetic handling sounds to check cleanup, quiet speech, loudness, preview length, smoothing, cache preservation and export protection. It does not require your personal recordings.

## Build from source

The Windows package includes the compiled worker. To work on the source, clone the repository and enter its folder.

```cmd
git clone https://github.com/Muzamil4266/Solis.git
cd Solis
```

Close Solis before rebuilding. Use either compiler below and keep all headers beside `Solis.cpp`.

**Visual Studio x64 Native Tools Command Prompt**

```cmd
cl /O2 /std:c++17 /EHsc Solis.cpp /Fe:Solis.exe winmm.lib
```

**Zig 0.13.0**

```cmd
zig cc -fno-exceptions -target x86_64-windows-gnu -O3 -s Solis.cpp -o Solis.exe -lwinmm
```

Run `Check Solis.bat` after rebuilding.

| Source | Responsibility |
| --- | --- |
| `Solis.py` | Tkinter workspace, file selection, progress, playback controls and export |
| `Solis.cpp` | Native processing pipeline and RNNoise integration |
| `Timeline.h`, `SpeechContext.h`, `Features.h` | Acoustic analysis, speech detection and handling noise control |
| `Stereo.h`, `Master.h`, `Playback.h` | Channel processing, loudness measurement, limiting and Windows playback |
| `VoicePolish.h` | Optional voice profiling, dynamic equalization and resonance control |
| `Solis_check.py` | Automated checks |

## License and credits

Solis is released under the All rights reserved(LICENSE). Copyright © 2026 Muzamil.

The bundled `rnnoise.dll` comes from [PyRNNoise 0.4.6](https://pypi.org/project/pyrnnoise/0.4.6/). See the [RNNoise notice](RNNoise-COPYING.txt) and [PyRNNoise license](PyRNNoise-LICENSE.txt). [FFmpeg](https://ffmpeg.org/) handles decoding and WAV encoding as an external dependency.
