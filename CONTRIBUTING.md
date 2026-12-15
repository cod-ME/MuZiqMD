# Contributing to MuZiqMD

Thanks for helping! A few notes so things go smoothly.

## Reporting a bug

Open an [issue](https://github.com/cod-ME/MuZiqMD/issues/new/choose) and say:

- what you did, what you expected, and what happened instead;
- your system (Windows 11, Arch Linux, Android 14 on a Pixel 8…) and the MuZiqMD version (Settings → About);
- for a crash: the report from **Settings → About → Crash reports** (use *Copy report* and paste it in).

## Suggesting a feature

Open an issue with the *Feature request* template: what you'd like to do, and why.

## Changing the code

1. Fork the repository and make a branch.
2. Run the desktop app from the source: `cd desktop && python3 -m muziqmd`.
3. Keep the style of the code around you. Interface text is plain and friendly: say what happens, not how it works.
4. Run the tests that touch your change (see `desktop/tests`; `test/make_library.py` makes a sample library), and
   `./build.sh android` if you changed the phone app (`ui/` or `android/`).
5. Describe the change in your pull request. If users will notice it, add a line to `CHANGELOG.md`.

By contributing, you agree that your contribution is licensed under the GPL-3.0-or-later, like the rest of MuZiqMD.
