import sys


def main() -> int:
    if sys.argv[1:] == ["--ui-spike"]:
        from jarvis.ui.app import run

        return run()

    print("JARVIS bootstrap ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
