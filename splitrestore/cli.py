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


def disaster(a):
    """The live disaster without a browser."""
    from .incident import build, to_markdown
    from .config import ROOT
    from .explain import Explainer
    from .live import run_live
    from .sla import measure
    print(f"{a.deployment}: traffic, backups, wipe, restore and check. This takes about {30 / a.speed + 0.7:.0f} minutes.", flush=True)
    d = deployments.get(a.deployment)
    r = run_live(d, a.seed, "normal", a.speed, repair=a.repair)
    print("After the restore: " + ", ".join(f"{s} {'UP' if h['ok'] else 'DOWN'}" for s, h in d.health().items()))
    items = Explainer(r.log, r.engine.truth).explain_all(r.real)
    rep = build(r.log, r.real, items, measure(r.log, r.plan, r.times["recovery"]), f"{a.deployment} deployment", r.times)
    print(rep["summary"])
    broken = [x for x in items if not x["rule"].startswith("lost_")]
    for x in [x for c in ("torn", "external", "unfinished", "lost") for x in [y for y in broken if y["category"] == c][:3]]:
        print(f"  [{x['category']}] {x['customer']}: {x['what']} {x['why']}")
    out = ROOT / "var" / f"incident-{a.deployment}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(to_markdown(rep))
    print(f"Incident report: {out.relative_to(ROOT)}")


def main():
    p = argparse.ArgumentParser(prog="splitrestore")
    sub = p.add_subparsers(required=True)
    s = sub.add_parser("prepare")
    s.add_argument("--deployments", nargs="+", default=["public", "private"])
    s.set_defaults(fn=prepare)
    s = sub.add_parser("train")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=train)
    s = sub.add_parser("disaster")
    s.add_argument("--deployment", choices=["public", "private"], default="private")
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--speed", type=float, default=30)
    s.add_argument("--repair", action="store_true")
    s.set_defaults(fn=disaster)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
