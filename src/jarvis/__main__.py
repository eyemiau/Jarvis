import sys
from pathlib import Path


def main() -> int:
    if sys.argv[1:2] == ["--privacy-demo"]:
        if len(sys.argv) != 3 or not Path(sys.argv[2]).is_absolute():
            print("Укажи абсолютный путь к тестовому профилю.", file=sys.stderr)
            return 2
        from jarvis.ui.privacy import run

        return run(Path(sys.argv[2]))

    if sys.argv[1:] == ["--ui-spike"]:
        from jarvis.ui.app import run

        return run()

    print("JARVIS bootstrap ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
