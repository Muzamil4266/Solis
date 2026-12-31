Solis 1.2  |  Windows x64  |  Voice cleanup

GET STARTED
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

WORKFLOW
1. Choose your recording in the file picker that opens on launch. If you
   cancel, use Open recording to bring it back.
2. Watch the bar and percentage. Progress is estimated by processing stage
   and sample position. Files with unknown durations may pause during import.
3. At 100%, click Play audio to hear the whole cleaned recording. Stop ends
   playback. You can save without listening first.
4. Click Save WAV. The Windows Save As dialog lets you pick any writable
   folder and a new filename. Existing files are protected.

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

LANGUAGES
Solis uses acoustic speech detection. It does not transcribe, translate,
recognize words or require a language pack. You can use any language
or switch languages mid-recording. Performance can vary with the voice,
pronunciation, recording conditions and sounds represented during training.

HOW IT WORKS
Python manages Tk, files and subprocesses. Native FFmpeg handles decoding,
resampling and encoding. C++ performs automatic stereo analysis, a
95th-percentile short-frame RMS measurement, reverse high-pass filtering,
peak-aware input gain, RNNoise inference, delay compensation, speech-aware
attenuation with lookahead and hold, gain riding and sample peak limiting.
The 95th percentile includes noise and is not a LUFS reading. The leveling
reference is -19 dBFS for the 65th percentile of likely speech frames.
Solis estimates background levels from the spread of frame energies and
adjusts suppression using this estimate and the energy retained by RNNoise.
A stereo FFT mask is applied only for similar channel levels and moderate
positive correlation. This is a heuristic and can affect off-center voices.
Very weak speech detection withholds automatic boost. There is no GPU requirement.

LIMITS
Solis cannot identify a specific speaker. Other voices, singing, music,
clipping, severe wind, echoes and compression damage may remain. Whispered
syllables may be classified as noise. If speech is buried, compare Before and After
before saving. A centered backing track is hard to separate.
Moving the mic closer and shielding it from wind still help.

TEST NOTES
The bundled 8.465-second test uses Flite speech with white noise and
60 Hz hum. The self-test checks the cleaned output, preview durations,
full-length sample decoding,
save operation and protection against overwriting an existing file.
No physical microphone comparison or multilingual benchmark was performed.
Testing used Linux builds of the same C++ source and RNNoise package.
The Windows worker was cross-compiled and its imports inspected. Windows
GUI, playback and performance on a Core i3 still need device testing.

REBUILD
From an x64 Visual Studio developer prompt in this folder, run
cl /O2 /std:c++17 /EHsc Solis.cpp /Fe:Solis.exe winmm.lib
The supplied worker was built with Zig 0.13.0 using
zig cc -target x86_64-windows-gnu -O3 -s Solis.cpp -o Solis.exe -lwinmm

THIRD-PARTY MATERIAL
rnnoise.dll is from the PyRNNoise 0.4.6 win_amd64 wheel, by Zhendong Peng.
https://pypi.org/project/pyrnnoise/0.4.6/
https://github.com/xiph/rnnoise
See RNNoise-COPYING.txt and PyRNNoise-LICENSE.txt. No Python inference
framework is required. FFmpeg is an external runtime dependency.
