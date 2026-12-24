"""Command line: python -m splitrestore.cli <command>"""
import argparse

from . import deployments


def prepare(a):
    """Give both deployments empty stores and a running app."""
    for name in a.deployments:
        d = deployments.get(name)
        d.reset()
        d.restart()
        d.settle()
        print(f"{name}: " + ", ".join(f"{s} {'ok' if h['ok'] else 'DOWN: ' + h['detail']}" for s, h in d.health().items()))


def main():
    p = argparse.ArgumentParser(prog="splitrestore")
    sub = p.add_subparsers(required=True)
    s = sub.add_parser("prepare")
    s.add_argument("--deployments", nargs="+", default=["public", "private"])
    s.set_defaults(fn=prepare)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
