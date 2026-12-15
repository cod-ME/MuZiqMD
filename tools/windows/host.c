/* runtime\MuZiqMD.exe: the bundled Python, under MuZiqMD's own name and icon.
   It does exactly what pythonw.exe does (hand the command line to Py_Main), so Python finds its
   files the same way; but Task Manager, the taskbar and firewall prompts show "MuZiqMD" instead of
   "Python". The launcher next to the runtime folder starts it with "-m muziqmd". */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>

typedef int (*py_main_fn)(int, wchar_t **);

static int fail(const wchar_t *what, DWORD err) {
    wchar_t msg[700];
    _snwprintf(msg, 700, L"MuZiqMD could not start its Python runtime: %ls (error %lu).\n"
               L"Keep the \"runtime\" folder next to MuZiqMD.exe, complete.", what, err);
    MessageBoxW(NULL, msg, L"MuZiqMD", MB_ICONERROR);
    return 1;
}

int WINAPI wWinMain(HINSTANCE a, HINSTANCE b, PWSTR c, int d) {
    (void)a; (void)b; (void)c; (void)d;
    wchar_t dir[MAX_PATH * 2], pattern[MAX_PATH * 2], dll[MAX_PATH * 2];
    DWORD n = GetModuleFileNameW(NULL, dir, MAX_PATH * 2);
    if (!n) return fail(L"no program path", GetLastError());
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;
    /* python3XX.dll (not python3.dll, the stable-ABI forwarder) */
    _snwprintf(pattern, MAX_PATH * 2, L"%ls\\python3*.dll", dir);
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pattern, &fd);
    dll[0] = 0;
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (_wcsicmp(fd.cFileName, L"python3.dll") != 0) {
                _snwprintf(dll, MAX_PATH * 2, L"%ls\\%ls", dir, fd.cFileName);
                break;
            }
        } while (FindNextFileW(h, &fd));
        FindClose(h);
    }
    if (!dll[0]) return fail(L"python3XX.dll is missing", ERROR_FILE_NOT_FOUND);
    HMODULE py = LoadLibraryExW(dll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!py) return fail(L"python3XX.dll would not load", GetLastError());
    py_main_fn py_main = (py_main_fn)(void *)GetProcAddress(py, "Py_Main");
    if (!py_main) return fail(L"Py_Main not found", GetLastError());
    int argc = 0;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return fail(L"could not read the command line", GetLastError());
    return py_main(argc, argv);
}
