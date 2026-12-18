"""Command-line entrypoints: generate, poll, report."""

import argparse


def main(argv=None):
    parser = argparse.ArgumentParser(prog="asmr-agent")
    parser.add_argument("command", choices=["generate", "poll", "report"])
    args = parser.parse_args(argv)
    if args.command == "report":
        from . import store
        conn = store.connect()
        for name, n in store.metrics(conn).items():
            print(f"{name:16} {n}")
        return
    raise SystemExit(f"'{args.command}' is not implemented yet.")


if __name__ == "__main__":
    main()
