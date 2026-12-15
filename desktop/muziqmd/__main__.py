import sys


def main():
    from .platform.procname import set_process_name
    tui = len(sys.argv) > 1 and sys.argv[1] in ("cli", "--cli", "tui", "--tui")
    set_process_name("MuZiqMD-TUI" if tui else "MuZiqMD")
    if tui:
        from .cli import main as cli_main
        sys.exit(cli_main(sys.argv[2:]))
    from .gui.app import main as gui_main
    sys.exit(gui_main(sys.argv))


if __name__ == "__main__":
    main()
