/* MuZiqMD launcher: starts the bundled Python with the app (GUI) or the CLI.
   Built twice: GUI (no console window) and CLI (console, waits, passes the exit code). */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
#include <stdio.h>

static const wchar_t *skip_argv0(const wchar_t *c) {
    if (*c == L'"') { c++; while (*c && *c != L'"') c++; if (*c) c++; }
    else { while (*c && *c != L' ' && *c != L'\t') c++; }
    while (*c == L' ' || *c == L'\t') c++;
    return c;
}

static int run(int console) {
    wchar_t dir[MAX_PATH * 2];
    DWORD n = GetModuleFileNameW(NULL, dir, MAX_PATH * 2);
    if (!n) return 1;
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;
    static wchar_t cmd[32768];
    const wchar_t *args = skip_argv0(GetCommandLineW());
    /* the app runs as runtime\\MuZiqMD.exe (Python under MuZiqMD's name, see host.c); the terminal
       player uses the console python.exe */
    const wchar_t *exe = console ? L"python.exe" : L"MuZiqMD.exe";
    wchar_t probe[MAX_PATH * 2];
    _snwprintf(probe, MAX_PATH * 2, L"%ls\\runtime\\%ls", dir, exe);
    if (!console && GetFileAttributesW(probe) == INVALID_FILE_ATTRIBUTES) exe = L"pythonw.exe";
    _snwprintf(cmd, 32768, L"\"%ls\\runtime\\%ls\" -E -s -m muziqmd %ls%ls", dir, exe, console ? L"cli " : L"", args);
    STARTUPINFOW si; PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si); si.cb = sizeof si; ZeroMemory(&pi, sizeof pi);
    SetEnvironmentVariableW(L"PYTHONUTF8", L"1");
    SetEnvironmentVariableW(L"QT_ENABLE_HIGHDPI_SCALING", L"1");
    BOOL inherit = TRUE;
    if (!console) {
        /* The app has no console: give it none of ours. Handles handed down from whatever started
           this launcher (a terminal, another launcher) aren't valid in the app, and Python stops at
           start-up when it finds such handles ("can't initialize sys standard streams"). */
        si.dwFlags = STARTF_USESTDHANDLES;
        si.hStdInput = si.hStdOutput = si.hStdError = NULL;
        inherit = FALSE;
    }
    if (!CreateProcessW(NULL, cmd, NULL, NULL, inherit, 0, NULL, NULL, &si, &pi)) {
        wchar_t msg[600];
        _snwprintf(msg, 600, L"MuZiqMD could not start its Python runtime (error %lu).\nKeep the \"runtime\" folder next to this program.", GetLastError());
        MessageBoxW(NULL, msg, L"MuZiqMD", MB_ICONERROR);
        return 1;
    }
    DWORD code = 0;
    if (console) {
        WaitForSingleObject(pi.hProcess, INFINITE);
        GetExitCodeProcess(pi.hProcess, &code);
    } else if (WaitForSingleObject(pi.hProcess, 10000) == WAIT_OBJECT_0) {
        /* The app stopped within ten seconds: if that wasn't a normal close, say so (a crash this early
           can come before the app's own crash reports are running), note it in the log, and offer a
           start in safe mode. */
        GetExitCodeProcess(pi.hProcess, &code);
        if (code != 0) {
            wchar_t logdir[MAX_PATH * 2], logf[MAX_PATH * 2];
            DWORD m = GetEnvironmentVariableW(L"APPDATA", logdir, MAX_PATH * 2);
            if (m && m < MAX_PATH * 2) {
                wcscat(logdir, L"\\MuZiqMD");
                CreateDirectoryW(logdir, NULL);
                wcscat(logdir, L"\\logs");
                CreateDirectoryW(logdir, NULL);
                _snwprintf(logf, MAX_PATH * 2, L"%ls\\launcher.log", logdir);
                HANDLE f = CreateFileW(logf, FILE_APPEND_DATA, FILE_SHARE_READ, NULL, OPEN_ALWAYS, 0, NULL);
                if (f != INVALID_HANDLE_VALUE) {
                    SYSTEMTIME t; GetLocalTime(&t);
                    char line[256];
                    int len = _snprintf(line, sizeof line, "%04d-%02d-%02d %02d:%02d:%02d MuZiqMD stopped while starting, exit code 0x%08lX\r\n",
                                        t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond, (unsigned long)code);
                    DWORD w; if (len > 0) WriteFile(f, line, (DWORD)len, &w, NULL);
                    CloseHandle(f);
                }
            }
            wchar_t msg[900];
            _snwprintf(msg, 900, L"MuZiqMD stopped while starting (code 0x%08lX%ls).\n\n"
                       L"What happened is saved in %%APPDATA%%\\MuZiqMD\\logs and %%APPDATA%%\\MuZiqMD\\crash.\n\n"
                       L"Start it in safe mode? (The last song, automatic volume, media keys, the visualiser, sync and "
                       L"scanning stay off until you restart it.)",
                       (unsigned long)code, code == 0xC0000005 ? L", an access violation" : L"");
            if (MessageBoxW(NULL, msg, L"MuZiqMD", MB_ICONWARNING | MB_YESNO) == IDYES) {
                CloseHandle(pi.hProcess); CloseHandle(pi.hThread);
                _snwprintf(cmd, 32768, L"\"%ls\\runtime\\%ls\" -E -s -m muziqmd --safe-mode %ls", dir, exe, args);
                ZeroMemory(&pi, sizeof pi);
                if (!CreateProcessW(NULL, cmd, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi)) return 1;
            }
            code = 0;
        }
    }
    CloseHandle(pi.hProcess); CloseHandle(pi.hThread);
    return (int)code;
}

#ifdef MUZIQMD_CLI
int wmain(void) { return run(1); }
#else
int WINAPI wWinMain(HINSTANCE a, HINSTANCE b, PWSTR c, int d) { (void)a; (void)b; (void)c; (void)d; return run(0); }
#endif
