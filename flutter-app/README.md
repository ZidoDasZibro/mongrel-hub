# Mongrel Hub desktop app

Flutter desktop client for the same Mongrel Hub backend and web UI. Start the hub first; the desktop app talks to it on this computer (default `http://127.0.0.1`).

## Linux

The Linux release archive already contains a prebuilt app in `flutter-linux/`. Start the hub, then run:

```bash
./mongrel-hub-app.sh
```

Software rendering is the default (`FLUTTER_LINUX_RENDERER=software` and `LIBGL_ALWAYS_SOFTWARE=1`). Use `./mongrel-hub-app.sh --gpu` only if you want hardware OpenGL.

To build from this source tree:

```bash
cd flutter-app
flutter pub get
flutter build linux --release
```

## Windows

This repository includes the Flutter source, not a prebuilt Windows executable. The GitHub Actions workflow **Build Windows Flutter** builds one on `windows-latest` when a release is published, or when you run the workflow manually.

To build it yourself on Windows, with Flutter and Visual Studio installed:

```powershell
cd flutter-app
flutter create --platforms=windows .
flutter pub get
flutter build windows --release
```

The executable is written under `build/windows/x64/runner/Release/`. Start the Mongrel Hub backend first with **Install Mongrel Hub.bat**, then launch the desktop app.
