# Xbox Series X|S → PC Translation Prototype

A modular starter kit for inspecting unencrypted Xbox Series X|S / GDK builds on Windows and scaffolding a **compatibility & GPU translation layer** from a `--game-path`.

> **Scope & Limitations**
> - Works only with **unencrypted / developer builds** (no DRM or retail package decryption).
> - Running a full Xbox Series X|S game requires implementing the specific Xbox OS (`kernelx` / `xgameruntime`), audio, and GPU (`d3d12_xs` / shader) APIs that the title imports. This project gives you the inspection pipeline, `--game-path` launcher, and C++ shim architecture to do that iteratively.

## Project Layout

- `tools/inspect_build.py` — Pure-Python PE32+ (x64) & `MicrosoftGame.config` analyzer. Scans a `--game-path`, lists every imported Xbox DLL and function, classifies graphics/runtime dependencies, and can auto-generate C++ stub/export `.def` skeletons for that specific game (`--generate-stubs`).
- `launcher/` — .NET 8 CLI runner (`XboxPcRunner.exe`) that reads `--game-path`, parses `MicrosoftGame.config`, prepares the virtual working environment and shim DLL search path, and launches the target executable with trace logging.
- `launcher_gui/` — .NET 8 Windows GUI Tweaker & Launcher (`XboxPcTweaker.exe`) for browsing/setting paths (`Game Path`, `Shim Dir`, `S:\` Save, `T:\` Temp), tweaking GPU/runtime settings (Device Spoof Mode, D3D12 Feature Level, Debug Layer, custom env vars), saving per-game profiles (`xbox_pc_profile.json`), inspecting builds, and launching.
- `shims/` — C++20 / CMake native x64 proxy/translation DLLs targeting Windows 10 SDK:
  - `shims/d3d12_xs/` — `d3d12_xs.dll` translation wrapper (`ID3D12DeviceX` / `ID3D12GraphicsCommandListX` → PC `d3d12.dll`, with hook points for UMA heaps, `XG` tiling, and shader lifting).
  - `shims/xgameruntime/` — `xgameruntime.dll` GDK runtime shim (`XGameRuntimeInitialize`, `XTaskQueue`, `XUser`, `XSystem`, `XGameSave` stubs).

## Quick Start

### 1. Inspect your unencrypted game build (works immediately with Python 3)
```powershell
python tools/inspect_build.py --game-path "D:\Path\To\YourXboxBuild" --generate-stubs .\generated_stubs
```

### 2. Run the .NET launcher (dry-run / inspect or launch)
```powershell
dotnet run --project launcher\XboxPcRunner.csproj -- --game-path "D:\Path\To\YourXboxBuild" --dry-run
```

### 3. Build native x64 C++ shims (requires Visual Studio Build Tools C++ & CMake)
```powershell
cmake -S shims -B shims\build -A x64
cmake --build shims\build --config Release
```
Copy the built `d3d12_xs.dll` and `xgameruntime.dll` into a shim folder and pass `--shim-dir <path>` to `XboxPcRunner`.
