#define PY_SSIZE_T_CLEAN
#define Py_LIMITED_API 0x03080000
#include <Python.h>
#include <windows.h>
#include <string>

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR, int) {
    std::wstring executable(32768, L'\0');
    const DWORD length = GetModuleFileNameW(nullptr, &executable[0],
                                            static_cast<DWORD>(executable.size()));
    if (!length || length >= executable.size()) {
        MessageBoxW(nullptr, L"Could not locate the Setup folder.",
                    L"MSFS Autosave Setup", MB_OK | MB_ICONERROR);
        return 1;
    }
    executable.resize(length);
    const auto folder = executable.substr(0, executable.find_last_of(L"\\/"));
    std::wstring script = folder + L"\\installer.py";
    const auto tcl = folder + L"\\runtime\\tcl\\tcl8.6";
    const auto tk = folder + L"\\runtime\\tcl\\tk8.6";
    SetEnvironmentVariableW(L"TCL_LIBRARY", tcl.c_str());
    SetEnvironmentVariableW(L"TK_LIBRARY", tk.c_str());

    // Use CPython's public entry point with an application-local module path.
    // The DLLs, source, and libraries remain ordinary files beside Setup.
    wchar_t isolated[] = L"-I", noSite[] = L"-S", noBytecode[] = L"-B";
    wchar_t* arguments[] = {&executable[0], isolated, noSite, noBytecode, &script[0]};
    const int result = Py_Main(5, arguments);
    if (result) {
        MessageBoxW(nullptr,
                    L"Setup could not run. Extract the complete ZIP into a folder and try again.",
                    L"MSFS Autosave Setup", MB_OK | MB_ICONERROR);
    }
    return result;
}
