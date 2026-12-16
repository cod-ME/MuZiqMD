import sys


def main():
    import os
    os.environ["MUZIQMD_STARTED"] = "1"      # Python got this far (see tools/windows/host.c)
    tui = len(sys.argv) > 1 and sys.argv[1] in ("cli", "--cli", "tui", "--tui")
    if os.environ.pop("MUZIQMD_GUI_HOST", None) and not tui:
        # Windows, MuZiqMD.exe: no console (its standard handles point at NUL), like pythonw
        sys.stdin = sys.stdout = sys.stderr = None
    from .platform.procname import set_process_name
    set_process_name("MuZiqMD-TUI" if tui else "MuZiqMD")
    if tui:
        from .cli import main as cli_main
        sys.exit(cli_main(sys.argv[2:]))
    from .gui.app import main as gui_main
    sys.exit(gui_main(sys.argv))


if __name__ == "__main__":
    main()
