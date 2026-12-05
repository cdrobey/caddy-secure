#!/usr/bin/env python3
"""Compare CVEs and attack surface across container images.

Usage:
  scripts/compare-images.py LABEL=REF [LABEL=REF ...] [--out DIR] [--platform P]

REF is anything grype/syft accept, e.g.
  registry:docker.io/library/alpine:3.25.0   (pull directly, no Docker needed)
  docker:caddy-alpine:ci                     (image in the local Docker daemon)

Prints a Markdown table. CVEs are counted by unique vulnerability ID, because
grype reports one match per affected package and Alpine splits busybox into
several packages (busybox, busybox-binsh, ssl_client), which triples the raw
count. Findings are split by origin: OS packages (what the base image
controls) and the application binary (identical in every variant).

Needs: grype and syft on PATH.
"""

import argparse
import collections
import json
import os
import subprocess
import sys

OS_TYPES = {"apk", "deb", "rpm"}
SEVERITIES = ["Critical", "High", "Medium", "Low"]
SEV_RANK = {s: i for i, s in enumerate(SEVERITIES + ["Negligible", "Unknown"])}


def run_json(cmd):
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        sys.exit(f"command failed: {' '.join(cmd)}\n{res.stderr}")
    return json.loads(res.stdout)


def analyse(ref, platform, out_dir, label):
    plat = ["--platform", platform] if platform else []
    sbom = run_json(["syft", ref, *plat, "-q", "-o", "json"])
    scan = run_json(["grype", ref, *plat, "-q", "-o", "json"])
    if out_dir:
        for kind, data in (("sbom", sbom), ("grype", scan)):
            with open(os.path.join(out_dir, f"{label}.{kind}.json"), "w") as f:
                json.dump(data, f)

    pkgs = sbom["artifacts"]
    names = {p["name"] for p in pkgs}

    # Unique vulnerabilities; keep the worst severity and note origin/fixability.
    vulns = {}
    for m in scan["matches"]:
        v, a = m["vulnerability"], m["artifact"]
        origin = "os" if a["type"] in OS_TYPES else "app"
        sev = v.get("severity", "Unknown")
        entry = vulns.setdefault(v["id"], {"sev": sev, "origins": set(), "fixed": False, "pkgs": set()})
        if SEV_RANK.get(sev, 99) < SEV_RANK.get(entry["sev"], 99):
            entry["sev"] = sev
        entry["origins"].add(origin)
        entry["fixed"] |= v.get("fix", {}).get("state") == "fixed"
        entry["pkgs"].add(a["name"])

    sev = collections.Counter(e["sev"] for e in vulns.values())
    return {
        "distro": f'{scan["distro"].get("name") or "-"} {scan["distro"].get("version") or ""}'.strip(),
        "packages": len(pkgs),
        "os_packages": sum(1 for p in pkgs if p["type"] in OS_TYPES),
        "shell": "yes" if names & {"busybox", "busybox-binsh", "bash", "dash"} else "no",
        "pkg_manager": "yes" if names & {"apk-tools", "apt", "dpkg", "rpm"} else "no",
        "raw_matches": len(scan["matches"]),
        "unique": len(vulns),
        "sev": sev,
        "os_cves": sum(1 for e in vulns.values() if "os" in e["origins"]),
        "app_cves": sum(1 for e in vulns.values() if "app" in e["origins"]),
        "fixable": sum(1 for e in vulns.values() if e["fixed"]),
        "vulns": vulns,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("images", nargs="+", metavar="LABEL=REF")
    ap.add_argument("--out", help="directory to write raw SBOM/grype JSON")
    ap.add_argument("--platform", default="linux/amd64")
    args = ap.parse_args()
    if args.out:
        os.makedirs(args.out, exist_ok=True)

    results = {}
    for item in args.images:
        label, sep, ref = item.partition("=")
        if not sep:
            sys.exit(f"expected LABEL=REF, got {item!r}")
        print(f"scanning {label} ({ref}) ...", file=sys.stderr)
        results[label] = analyse(ref, args.platform, args.out, label)

    labels = list(results)
    rows = [
        ("Distro", lambda r: r["distro"]),
        ("Packages (total / OS)", lambda r: f'{r["packages"]} / {r["os_packages"]}'),
        ("Shell present", lambda r: r["shell"]),
        ("Package manager present", lambda r: r["pkg_manager"]),
        ("**Unique CVEs**", lambda r: f'**{r["unique"]}**'),
        *[(f"  {s}", (lambda s: lambda r: r["sev"].get(s, 0))(s)) for s in SEVERITIES],
        ("  in OS packages (base image)", lambda r: r["os_cves"]),
        ("  in Caddy binary (Go modules)", lambda r: r["app_cves"]),
        ("  with a fix available", lambda r: r["fixable"]),
        ("Raw grype matches", lambda r: r["raw_matches"]),
    ]
    print("| | " + " | ".join(labels) + " |")
    print("|---|" + "---|" * len(labels))
    for name, fn in rows:
        print(f"| {name} | " + " | ".join(str(fn(results[l])) for l in labels) + " |")

    print("\n<details><summary>CVE detail</summary>\n")
    for label in labels:
        vulns = results[label]["vulns"]
        print(f"\n**{label}** ({len(vulns)})\n")
        for vid, e in sorted(vulns.items(), key=lambda kv: (SEV_RANK.get(kv[1]["sev"], 99), kv[0])):
            fix = "fix available" if e["fixed"] else "no fix"
            print(f'- `{vid}` {e["sev"]}, {"/".join(sorted(e["origins"]))}, {fix}: {", ".join(sorted(e["pkgs"]))}')
    print("\n</details>")


if __name__ == "__main__":
    main()
