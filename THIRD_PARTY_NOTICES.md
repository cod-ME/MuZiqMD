# Third-party software

MuZiqMD itself is licensed under the GNU General Public License, version 3 or later (see [LICENSE](LICENSE)).
It uses, and in its release packages includes, the following software. Each keeps its own licence.

| Component | Used for | Licence | Included in |
|---|---|---|---|
| [Qt](https://www.qt.io/) via [PySide6](https://doc.qt.io/qtforpython/) | the desktop interface | LGPL-3.0 | Windows package (Linux uses your system's copy) |
| [FFmpeg](https://ffmpeg.org/) via [PyAV](https://github.com/PyAV-Org/PyAV) | decoding audio (and the sound of videos) | FFmpeg: LGPL-2.1-or-later as built in the PyAV wheels; PyAV: BSD-3-Clause | Windows package |
| [NumPy](https://numpy.org/) | audio processing, the visualiser, waveforms | BSD-3-Clause | Windows package |
| [Mutagen](https://github.com/quodlibet/mutagen) | reading tags and covers | GPL-2.0-or-later | Windows package |
| [pulsectl](https://github.com/mk-fg/python-pulse-control) (from pulsemixer) | automatic volume on Linux (PulseAudio / PipeWire) | MIT | all desktop packages (`desktop/muziqmd/_vendor/pulsectl`, with its licence) |
| [comtypes](https://github.com/enthought/comtypes) and [pycaw](https://github.com/AndreMiras/pycaw) | automatic volume on Windows | MIT | Windows package |
| [psutil](https://github.com/giampaolo/psutil) | telling apart other programs' sound on Windows | BSD-3-Clause | Windows package |
| [windows-curses](https://github.com/zephyrproject-rtos/windows-curses) | the terminal player on Windows | Python Software Foundation License (curses) / PDCurses: public domain | Windows package |
| [CPython](https://www.python.org/) (conda-forge build) | running the desktop app on Windows | PSF License | Windows package |
| [Fira Code](https://github.com/tonsky/FiraCode) | the font | SIL Open Font License 1.1 | all packages (`gui/fonts`, `ui/fonts`, with its licence) |

Services MuZiqMD can look things up in (nothing of theirs is included): iTunes Search and Deezer (covers, related
artists), LRCLIB, Musixmatch and AZLyrics (lyrics), MusicBrainz and Last.fm (moods), the iTunes podcast directory,
and GitHub (updates). Each has its own terms of use; the online look-ups can be switched off in Settings → Online.

The LGPL components in the Windows package are used as unmodified shared libraries; you can replace them with your
own builds of the same versions. Their source code is available from the projects linked above.
