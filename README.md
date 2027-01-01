# Solis 1.7


## Install the entire folder
Extract into a new folder. Keep the old version separately. Do not mix
versions of the interface, worker, DLLs and headers.

## Choose a mode
Single Speaker Cleanup is for solo narration. An offline CAM++ model
compares voice characteristics across the recording. The engine favors
the voice with the most supported speech time across different parts of
the file, even when an interruption is louder. There is no enrollment or
owner detection. A frequent background voice can be mistaken for the lead.

The speaker filter needs at least 6.5 seconds of matching speech, at
least 70 percent of detected speaking time and matches across at least
three of six time regions. It can turn down clearly different isolated
turns of roughly 0.75 to 6.5 seconds by up to 22 dB. Ambiguous clips,
similar speakers, rapid exchanges and simultaneous speech can pass through.
A mixed turn may still be misclassified. Always preview before saving.
The temporary voice vectors live only in the worker's memory.

Multiple Speaker Cleanup is for podcasts, interviews and conversations.
It skips the speaker model and avoids stereo center masking. It looks
for quieter speech using local variation and periodicity, without labeling
speakers. It can preserve unwanted speech too. Both modes reduce background
noise. Neither can reliably separate voices talking over each other.

Choose a mode at startup. Clear Workspace keeps the selected mode.
Restart Solis to select another mode. There are no speaker controls to tune.

## What changed
The native engine scans the full timeline, estimates speech and noise with
a preliminary denoising pass and decides which frames to protect before
rendering. A limited speech-band mix from the original can restore weak
word endings and can also bring back some room noise. Fast high-frequency
impacts receive selective attenuation. Voice Smoothing reduces broad cuts
on short consonants and adapts to persistent upper-band energy.

## Get started
Extract the entire ZIP into a writable folder. Keep all files together.
Use Python 3.10 or later with Tk and pip. Double-click Start Solis.bat.
Solis.exe is the internal C++ worker. It cannot open the interface by itself.

If FFmpeg is missing, the launcher installs imageio-ffmpeg 0.6.0 using pip
for your Windows account. Only this first setup needs internet. Alternatively
put your own ffmpeg.exe alongside Solis.py before launch. No audio is uploaded.
If the DLL cannot load, check that rnnoise.dll is beside Solis.exe and install
the Microsoft Visual C++ 2015–2022 x64 redistributable if needed.
Run Check Solis.bat to verify the engine locally against the bundled sample.
The program is unsigned. Source code is included.

## Workspace
Solis starts maximized on Windows. Use the standard window controls to
restore or resize it. Press F11 for full screen and Esc to leave full screen.
The waveform samples the selected output for a quick overview. Its playback
cursor estimates elapsed time during full playback.

Clear Workspace stops playback, cancels any active cleanup or smoothing,
and discards unsaved results and temporary previews. Original files and
saved exports are preserved. Clearing is disabled while saving.
Click Open recording to start again. Voice Smoothing starts OFF.

## Workflow
1. Choose your recording in the file picker that opens after mode selection. If you
   cancel, use Open recording to bring it back.
2. Watch the bar and percentage. Progress is estimated by processing stage
   and sample position. Files with unknown durations may pause during import.
3. At 100%, Play audio plays the cleaned recording. Voice Smoothing is
   optional and starts OFF for every new recording. Switching stops playback.
   Press Play audio or After again to hear the selected version.
4. Click Save WAV. The Windows Save As dialog lets you pick any writable
   folder and a new filename. Existing files are protected.

## Voice Smoothing
OFF uses the selected 1.7 cleanup. ON runs an additional C++ processing
stage only on the first use for this recording. Solis analyzes the cached
clean WAV, then adjusts the tone based on the measured energy in nine
frequency regions. It can add body, soften strong resonances, reduce
sibilance and gently control peaks in individual bands. There is no pitch
shifting, resynthesis, gender setting or extra model. The effect varies
and may be subtle. It cannot remove all natural rasp or repair vocal damage.

The same speaker and timing are retained by design. The profile describes
the recording as a whole and does not distinguish multiple speakers.
The engine checks estimated loudness and peaks against the clean master.
With insufficient speech the toggle is unavailable or returns to OFF.
Cancel during smoothing preserves the clean result. The original input is
always unchanged. Switching again uses cached WAVs until you open another
file or close Solis. Before always plays the original excerpt. After, Play
audio and Save WAV follow the toggle. Use different filenames to keep both.
Allow roughly 3.3 GB free on the temporary drive per hour for smoothing,
in addition to the clean WAV. The temporary files are deleted at exit.

Optional listening
Before and After play the same automatically selected passage of up to
15 seconds. Start at low playback volume because After can be much louder.
Full playback streams the cleaned WAV in small blocks. Playback uses 16-bit
samples for compatibility. Saving always preserves the 24-bit output.
Save before opening another recording or closing Solis. Unsaved audio
is temporary. Cancel stops active cleanup.

Formats and storage
Use All files to try an extension missing from the picker. Solis accepts
unprotected recordings supported by your FFmpeg build. Damaged files, raw
audio without headers, and proprietary formats may not open.
Common inputs include WAV, M4A, AAC, MP3, OGG, Opus, FLAC, MP4 and MOV.
Solis uses the first audio track. The output is always mono PCM WAV,
48 kHz, 24 bit. Previews use 16 bit. Allow 4.5 GB per hour of free
space on the temporary drive, plus room for the saved WAV. The limit
is 7.5 hours per recording.

## Languages
Solis uses acoustic speech detection. It does not transcribe, translate,
recognize words or require a language pack. You can use any language
or switch languages mid-recording. Performance can vary with the voice,
pronunciation, recording conditions and sounds represented during training.

## Changes in 1.5
Before denoising, Solis analyzes the complete recording in 10 ms frames.
It estimates the background across the file and in a moving four-second
window. It tracks periodic sounds, changes in high-frequency energy and
the position of likely taps. A recurring pitch range can help protect
a quieter syllable. This does not identify the speaker.

Solis checks likely taps against the denoiser's decision and uses a short
gain dip around the peak. It also checks the provisional mix for residual
bursts away from speech. A final loudness and oversampled peak check allows
one corrective pass from the mix if needed. The checks estimate signal
quality and cannot verify every word or guarantee a silent background.

The original 21.408-second phone test and a longer narration were used for
development. Private recordings are excluded from this distribution.
The bundled self-test checks loudness, peaks, smoothing, playback file
length, exports and preservation of the clean version.

## Changes in 1.4
Solis scans the whole recording for sustained speech using pitch regularity,
neural speech probability and how much sound survived denoising. A short
burst of noise is less likely to trigger the full speech boost. When there
is enough evidence of speech, the engine checks both sides of each frame
and protects word beginnings, endings and short gaps. It reduces the amount
of unprocessed sound mixed back into the voice during sudden disturbances.
The background estimate affects suppression away from speech. When the
engine cannot find enough reliable speech, this additional pass stays off.
Check quieter words by ear. Overlapping taps and other speakers may remain,
and isolated, unvoiced or whispered sounds may be reduced.

## How it works
The C++ engine measures stereo width, level, periodicity, fast transients
and neural suppression in short windows. Likely rumble, handling noise and
breath sounds receive additional attenuation. A presence filter and a
de-esser act on selected frames. Speech confidence controls gain and the
transition into pauses. These decisions are estimates and can be wrong.
When very little speech is detected but the level varies substantially,
Solis keeps a lightly filtered signal instead of heavily denoising it.
This can leave background noise. With steady noise and little evidence
of speech, automatic speech normalization stays off.

The output target is -16 LUFS integrated for detected speech recordings.
A gated K-weighted meter analyzes the cleaned mono track before limiting.
A four-times oversampled peak estimate with lookahead targets -1.35 dBTP.
Gain limits, short clips and peak protection can affect final loudness.
The speaker model and native inference libraries are bundled. No GPU is required.

## Limits
Solis cannot verify your identity. Other voices, singing, music,
clipping, severe wind, echoes and compression damage may remain. Whispered
syllables may be classified as noise. If speech is buried, compare Before and After
before saving. A centered backing track is hard to separate.
Moving the mic closer and shielding it from wind still help.

## Test notes
The bundled 8.465-second test uses Flite speech with white noise and
60 Hz hum. The self-test checks the cleaned output, preview durations,
full-length sample decoding, save operation and protection against overwriting an existing file.
A second test generates a synthetic rub and tap between two phrases,
then verifies the quieter phrase and the reduction of the disturbance.
The 1.7 self-test also runs the speaker model. Linux testing covered the
eight supplied recordings and synthetic speech. These tests do not
establish exact speaker separation or equivalent accuracy across languages.
No physical microphone comparison or multilingual benchmark was performed.
Testing used Linux builds of the same C++ source and RNNoise package.
The Windows worker was cross-compiled and its imports inspected. Windows
GUI, playback and performance on a Core i3 still need device testing.

## Rebuild
From an x64 Visual Studio developer prompt in this folder, run
cl /O2 /std:c++17 /EHsc Solis.cpp /Fe:Solis.exe winmm.lib
The supplied worker was built with Zig 0.13.0 using
zig cc -fno-exceptions -target x86_64-windows-gnu -O3 -s Solis.cpp -o Solis.exe -lwinmm

## Third-party material
rnnoise.dll is from the PyRNNoise 0.4.6 win_amd64 wheel, by Zhendong Peng.
https://pypi.org/project/pyrnnoise/0.4.6/
https://github.com/xiph/rnnoise
See RNNoise-COPYING.txt and PyRNNoise-LICENSE.txt. No Python inference
framework is required. FFmpeg is an external runtime dependency.

speaker.onnx is the unchanged 3D-Speaker CAM++ advanced CN/EN model
3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx
SHA256 53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b
https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models
https://modelscope.cn/models/iic/speech_campplus_sv_zh_en_16k-common_advanced
sherpa-onnx-c-api.dll and sherpa-c-api.h are from sherpa-onnx-core 2.0.4.
https://pypi.org/project/sherpa-onnx-core/2.0.4/
See Apache-2.0.txt for the speaker model and sherpa-onnx.
onnxruntime.dll is bundled from the same wheel. See ONNXRuntime-LICENSE.txt
and ONNXRuntime-Notices.txt.
