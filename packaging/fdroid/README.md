# MuZiqMD on F-Droid

What's here and in the repository for F-Droid:

| File | What it is |
|---|---|
| `packaging/fdroid/app.muziqmd.yml` | The build recipe. It goes into F-Droid's [fdroiddata](https://gitlab.com/fdroid/fdroiddata) repository as `metadata/app.muziqmd.yml`, by merge request. |
| `fastlane/metadata/android/en-US/` | The store page: name, summary, description, icon, banner, phone screenshots and a short "what's new" per version (`changelogs/<versionCode>.txt`). F-Droid reads it from this repository at each release tag, so changes here show up with the next release. |
| `tools/set_version.py` | Sets the version everywhere, the Android manifest included (F-Droid reads the version from there). |
| `tools/android/release.sh` | Builds the release APK in the same setup as F-Droid's build server (Debian trixie, OpenJDK 21, Android build-tools 34.0.0), in podman or docker, and checks it the way F-Droid will. |
| `.github/workflows/fdroid-check.yml` | The same check on GitHub, each time a release is published. |
| `tools/fdroid_graphics.py` | Draws `icon.png` and `featureGraphic.png`. |

## How releases reach F-Droid

F-Droid builds the APK itself from the tagged source and compares it with the APK on the GitHub release
(reproducible builds). When they match byte for byte (apart from the signature), F-Droid publishes **your**
APK, signed with your key. So:

- the same APK works from GitHub and from F-Droid, and people can switch between them without reinstalling;
- the release APK must be built with the pinned tools (`tools/android/release.sh`), from exactly the
  tagged commit, and signed with the same key as always (`android/muziqmd-release.p12`).

F-Droid checks the repository every day for new tags `vX.Y.Z`, reads the version from
`android/AndroidManifest.xml` at that tag, and adds the build by itself (`AutoUpdateMode: Version`).
The new version usually appears in F-Droid a few days after the release.

## Release checklist

1. `python3 tools/set_version.py 2.8.0` and write the CHANGELOG.md entry first, so it can draft
   `fastlane/metadata/android/en-US/changelogs/20800.txt` (500 characters at most; edit it to read well).
2. Commit and push.
3. `tools/android/release.sh` (the other packages: `./build.sh linux windows source`).
4. Tag that commit `v2.8.0` and publish the GitHub release with `MuZiqMD-2.8.0.apk` and the other files.
5. The "F-Droid reproducibility check" on GitHub turns green within a few minutes.

## If the check fails

The APK still works for everyone downloading it from GitHub; F-Droid just won't publish that version.
Usually the APK was built some other way (not with `tools/android/release.sh`), or from a different commit
than the tag. Build it again with the script from the tagged commit, replace the APK on the release, and
re-run the check (Actions, F-Droid reproducibility check, Run workflow, with the tag). If it still differs,
`diffoscope` shows where: `diffoscope MuZiqMD-2.8.0.apk dist/MuZiqMD-2.8.0-unsigned.apk`.

Never sign a release with a different key: phones refuse an update signed with another key, and
F-Droid only accepts the key in `AllowedAPKSigningKeys`.
