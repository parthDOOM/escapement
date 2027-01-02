"""The command's entry: a damaged installation is reported like any other problem, before anything else is imported."""
import sys


def main(argv=None):
    try:
        from .problems import Problem, exit_status
    except ImportError as e:
        print(f"install.damaged: {e}", file=sys.stderr)
        return 4
    try:
        from .cli import run
    except Problem as e:
        print(f"{e.code}: {e}", file=sys.stderr)
        return exit_status(e)
    return run(argv)
