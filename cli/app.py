from cli.menu import CliMenu


def main() -> int:
    app = CliMenu()
    try:
        app.run()
    except (EOFError, KeyboardInterrupt):
        print()
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
