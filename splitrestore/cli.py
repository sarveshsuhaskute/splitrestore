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


def train(a):
    """Train the risk model on simulated runs, unless it already exists."""
    from . import model
    if model.PATH.exists() and not a.force:
        print("Risk model already trained")
        return
    for k, v in model.train()[1].items():
        print(f"{k}: {v:.3f}" if isinstance(v, float) else f"{k}: {v}")


def main():
    p = argparse.ArgumentParser(prog="splitrestore")
    sub = p.add_subparsers(required=True)
    s = sub.add_parser("prepare")
    s.add_argument("--deployments", nargs="+", default=["public", "private"])
    s.set_defaults(fn=prepare)
    s = sub.add_parser("train")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=train)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
