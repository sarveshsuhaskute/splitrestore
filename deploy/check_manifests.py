"""Rules of this project that a schema check cannot know. Needs only Python and PyYAML."""
import sys

import yaml

docs = [d for d in yaml.safe_load_all(open(sys.argv[1])) if d]
errors, pods = [], {}


def pod_of(d):
    spec = d["spec"]["jobTemplate"]["spec"] if d["kind"] == "CronJob" else d["spec"]
    return spec["template"]


for d in docs:
    name = f"{d['kind']}/{d['metadata']['name']}"
    if d["kind"] == "Secret":
        errors.append(f"{name}: a Secret must never be in a file")
    if d["kind"] not in ("Deployment", "StatefulSet", "Job", "CronJob"):
        continue
    pod = pod_of(d)
    pods[name] = pod
    if d["kind"] == "StatefulSet" and not d["spec"].get("volumeClaimTemplates"):
        errors.append(f"{name}: a data store without a disk")
    for c in pod["spec"]["containers"]:
        res = c.get("resources", {})
        for part in ("requests", "limits"):
            if {"cpu", "memory"} - set(res.get(part, {})):
                errors.append(f"{name}/{c['name']}: {part} for CPU and memory are missing")
        if ":" not in c["image"] or c["image"].endswith(":latest"):
            errors.append(f"{name}/{c['name']}: the image {c['image']} has no fixed version")
        if d["kind"] in ("Deployment", "StatefulSet"):
            for p in ("startupProbe", "readinessProbe"):
                if p not in c:
                    errors.append(f"{name}/{c['name']}: {p} is missing")
            live = c.get("livenessProbe", {}).get("httpGet", {}).get("path")
            if live and live == c["readinessProbe"].get("httpGet", {}).get("path") and "medroute.service" in c.get("command", []):
                errors.append(f"{name}/{c['name']}: liveness must not use the readiness address, it would restart pods when a store is down")

for d in docs:
    if d["kind"] == "Service":
        want = d["spec"]["selector"].items()
        if not any(want <= p["metadata"]["labels"].items() for p in pods.values()):
            errors.append(f"Service/{d['metadata']['name']}: its selector matches no pod")

print("\n".join(errors) or f"{len(pods)} workloads follow the rules: fixed versions, limits, checks, disks, no Secret in a file")
sys.exit(bool(errors))
