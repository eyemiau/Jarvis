import sys
from pathlib import Path


def main() -> int:
    if sys.argv[1:2] == ["--interval-demo"]:
        from jarvis.core.interval_demo import run

        options = set(sys.argv[2:])
        if options - {"--consent", "--start"}:
            print("Допустимые параметры: --consent --start", file=sys.stderr)
            return 2
        return run("--consent" in options, "--start" in options)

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
