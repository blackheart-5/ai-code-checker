"""Command line: check one project, or compare two versions of it."""
import argparse
import json
import sys
from pathlib import Path

from runner.compare import run_and_compare, to_markdown
from runner.job import check, pack


def main():
    parser = argparse.ArgumentParser(prog="runner")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("check", help="run one project")
    one.add_argument("repo", type=Path)
    two = commands.add_parser("compare", help="show what a new version does differently")
    two.add_argument("base", type=Path)
    two.add_argument("pr", type=Path)
    two.add_argument("--base-runs", type=int, default=1,
                     help="run the base more than once to filter out behavior that varies")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if args.command == "check":
        report = check(pack(args.repo), show_logs=True)
        print(json.dumps(report, indent=2))
    else:
        report = run_and_compare(pack(args.base), pack(args.pr), args.base_runs)
        Path("report.md").write_text(to_markdown(report), encoding="utf-8")
        print(to_markdown(report))
    Path("report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
