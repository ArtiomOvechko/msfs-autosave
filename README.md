# MSFS Autosave

Autosave is an add-on for Microsoft Flight Simulator on Windows. 

It saves you basic aircraft state, like position and some simple engine/avionics state.

It can also save you current in-game time and weather, and restore them to continue your flight later.

It doesn't require any additional software to run – install the plugin once and use it from the flight toolbar (feather-like icon).

**Note:** It doesn't save your custom aircraft state (like those with advanced flight models controlled by add-ons), just basic configuration such as running engine, fuel level, avionics on, etc.

## How to run

1. Close MSFS. 
2. Download https://github.com/ArtiomOvechko/msfs-autosave/blob/main/dist/MSFSAutosaveSetup.zip, and run `MSFSAutosaveSetup.exe` inside it. 
3. Start MSFS, enter Free Flight, and open **Autosave** from the in-flght toolbar.

It's a one-time setup - once installed, it's always available in the game. If you need to update the plugin, download a fresh copy and run the installer again.

## In-flight controls

- **Enable autosave** is on by default. The interval can be set to 1–60 minutes. Keep in mind that paused time does not count.
- **Keep each save** makes a new timestamped file on each save in it's own directory. If off, it saves the game to the same file in the root save directory.
- **Save in-game time** save current in-game time. If off, live Zulu time is used.
- **Save in-game weather** (experimental) - save current in-game weather approximating different layers. If off, live weather is used.

To load an autosave, use the simulator's **Load/Save** menu and browse to its `.FLT` file. For MSFS 2020, you can find the saves in `%APPDATA%\Microsoft Flight Simulator\Packages\msfs-autosave\work`. For MSFS 24, you can find them in `%APPDATA%\Microsoft Flight Simulator 2024\WASM\MSFS2020\msfs-autosave\work`. 

## Uninstall
To uninstall, close MSFS, run Setup again, select the installation folder, and click **Uninstall**. 

## Build

To build Setup from the compiled WASM in dist, install x64 Python with Tkinter and the Python launcher, Visual C++ x64 build tools, and the Windows SDK on the build machine, then run:

    .\build-setup.ps1

To compile the WASM from source as well, install the MSFS 2020 SDK Core on the build machine and run:

    .\build.ps1 -SdkRoot 'C:\MSFS SDK'

Both commands create `dist\MSFSAutosaveSetup.zip` and an unpacked `dist\MSFSAutosaveSetup` folder containing Setup, its runtime, and the add-on package. Extract the complete ZIP before running Setup. Use -ModuleOnly with build.ps1 to compile only the WASM.

Setup uses a small Windows launcher linked to CPython's public API. Its Python runtime, readable installer source, and add-on payload are distributed as ordinary files. Python is bundled with Setup, so users can run it without installing Python separately.
