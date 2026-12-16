/* MuZiqMD.exe and MuZiqMD-TUI.exe.

   Each is Python itself under MuZiqMD's name: like python.exe (which is nothing but a call to Py_Main in
   python3XX.dll), it is linked to the python3XX.dll next to it in the ordinary way and hands Py_Main the
   command line, with "-m muziqmd" in front. It starts no other program, loads nothing by hand and
   unpacks nothing: the app runs in this one process, from the plain files in this folder.

   Built twice: MuZiqMD.exe (no console window) and, with -DMUZIQMD_CLI, MuZiqMD-TUI.exe (the terminal
   player, in a console). */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>
#include <io.h>
#include <fcntl.h>

__declspec(dllimport) int Py_Main(int argc, wchar_t **argv);

#ifdef MUZIQMD_CLI
#define CONSOLE 1
#else
#define CONSOLE 0
#endif

#if !CONSOLE
/* The app has no console. Standard handles handed down from whatever started it (a terminal, a file it
   was redirected to) are no use to it, and Python can stop at start-up over one it can't use ("can't
   initialize sys standard streams"). So all three point at NUL before Python starts, and the app sets
   them aside (MUZIQMD_GUI_HOST, see muziqmd/__main__.py): it writes its own log instead. */
static void no_console_handles(void) {
    static const DWORD which[3] = {STD_INPUT_HANDLE, STD_OUTPUT_HANDLE, STD_ERROR_HANDLE};
    for (int fd = 0; fd < 3; fd++) {
        int nul = _wopen(L"NUL", fd ? _O_WRONLY : _O_RDONLY);
        if (nul < 0) continue;
        if (nul != fd) { _dup2(nul, fd); _close(nul); }
        SetStdHandle(which[fd], (HANDLE)_get_osfhandle(fd));
    }
    SetEnvironmentVariableW(L"MUZIQMD_GUI_HOST", L"1");
}
#endif

static int start(void) {
#if !CONSOLE
    no_console_handles();
#endif
    int n = 0;
    wchar_t **given = CommandLineToArgvW(GetCommandLineW(), &n);
    if (!given || n < 1) return 1;
    /* -I: Python's isolated mode. It ignores PYTHON* settings and packages from a Python you may have
       installed yourself, and never imports anything from the folder you start MuZiqMD in.
       -X utf8: file names and text in UTF-8, whatever the Windows code page. */
    static const wchar_t *front[] = {L"-I", L"-X", L"utf8", L"-m", L"muziqmd", L"cli"};
    int nfront = CONSOLE ? 6 : 5;
    wchar_t **argv = (wchar_t **)HeapAlloc(GetProcessHeap(), 0, sizeof(wchar_t *) * (size_t)(n + nfront + 1));
    if (!argv) return 1;
    int k = 0;
    argv[k++] = given[0];
    for (int i = 0; i < nfront; i++) argv[k++] = (wchar_t *)front[i];
    for (int i = 1; i < n; i++) argv[k++] = given[i];
    argv[k] = NULL;
    int code = Py_Main(k, argv);
#if !CONSOLE
    /* Python couldn't get as far as the app (the app sets MUZIQMD_STARTED as soon as it runs): with no
       console there's nowhere for Python's own message to go, so say something. */
    if (code != 0 && GetEnvironmentVariableW(L"MUZIQMD_STARTED", NULL, 0) == 0)
        MessageBoxW(NULL, L"MuZiqMD could not start.\n\nKeep every file of the MuZiqMD folder together "
                    L"(the Lib and DLLs folders and the .dll files next to MuZiqMD.exe), or unzip the download again.",
                    L"MuZiqMD", MB_ICONERROR);
#endif
    return code;
}

#if CONSOLE
int wmain(void) { return start(); }
#else
int WINAPI wWinMain(HINSTANCE a, HINSTANCE b, PWSTR c, int d) { (void)a; (void)b; (void)c; (void)d; return start(); }
#endif
