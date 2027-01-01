# Solis 1.6.1 | Batch

This Windows x64 package combines the Solis 1.6.1 audio engine from
commit 5da87cfc5804ddbb858dd4a22063fcfebabb3e92 with the Solis 1.9 layout rebuilt in CustomTkinter.
Cleanup, smoothing, playback and the RNNoise library come from 1.6.1.

## Installation

Extract this entire folder to a new location. Keep your existing installation
separate. Run Check Solis.bat, then Start Solis.bat. Python 3.10 or newer with
Tk, CustomTkinter, Pillow and FFmpeg are required. The Windows launchers install missing Python UI dependencies for your account on first use. This step needs internet access. See README.txt for first-time setup.

## Batch processing

Select multiple files using Ctrl or Shift in the file picker. Solis queues
them in one job and processes them individually in selection order to limit
memory usage. Each file gets independent analysis. There are no per-file
controls in a batch.

1. Click Save All Recordings and choose a folder for the cleaned WAVs.
2. To also save smoothed copies, click Voice Smoothing and wait for ON.
3. Click Save All Recordings again. The smooth copies have a different suffix.
   Files that lack enough speech for smoothing retain their clean audio.

Duplicate filenames are numbered. If an input fails, Solis reports it and
keeps the successful results. Clear Workspace removes temporary results.
Save the current set before clearing, opening another selection or closing.
Allow about 520 MB per hour per cached set, plus space for the current job.

## Single recording

Choose one file to use the waveform, playback, Before and After comparison,
optional smoothing and Save WAV. Press F11 for full screen and Esc to exit.
The output format is mono 48 kHz 24-bit PCM WAV.
