"""Draw results/extras/cloudsim.png from the simulation output."""
import csv

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from splitrestore.config import ROOT

rows = list(csv.DictReader(open(ROOT / "results/extras/cloudsim.csv")))
x, y = [int(r["vms"]) for r in rows], [float(r["recovery_s"]) / 60 for r in rows]
for r in rows:
    assert abs(float(r["recovery_s"]) - float(r["formula_s"])) < 0.05 * float(r["formula_s"]), f"simulation and formula differ: {r}"
fig, ax = plt.subplots(figsize=(7.5, 4), dpi=150)
ax.plot(x, y, color="#257de0", marker="o", lw=2)
ax.set(title="Simulated recovery time (CloudSim Plus, assumed values)", xlabel="Restore VMs", ylabel="Minutes", ylim=0)
ax.grid(color="#e3e6ea")
ax.spines[["top", "right"]].set_visible(False)
for i in (0, x.index(10), len(x) - 1):
    ax.annotate(f"{y[i]:.1f} min", (x[i], y[i]), textcoords="offset points", xytext=(6, 8))
fig.tight_layout()
fig.savefig(ROOT / "results/extras/cloudsim.png", metadata={"Software": None})
print("Wrote results/extras/cloudsim.png")
