"""Export pinned dependencies and local build metadata. Optional OSV lookup sends public Rust crate coordinates."""
import argparse
import csv
import json
import tomllib
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def osv_batch(packages):
    queries = [{"package": {"ecosystem": "crates.io", "name": row["name"]}, "version": row["version"]}
               for row in packages]
    request = urllib.request.Request("https://api.osv.dev/v1/querybatch",
                                     data=json.dumps({"queries": queries}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=35) as response:
        rows = json.load(response)["results"]
    if len(rows) != len(queries):
        raise ValueError("Unexpected OSV response count")
    return [{**query, "advisories": result.get("vulns", [])} for query, result in zip(queries, rows)
            if result.get("vulns")]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--osv", action="store_true")
    args = parser.parse_args()
    docs = ROOT / "docs"
    docs.mkdir(exist_ok=True)
    lock = tomllib.loads((ROOT / "upstream" / "Cargo.lock").read_text(encoding="utf-8"))["package"]
    manifest = json.loads((ROOT / ".runtime" / "cargo-metadata.json").read_text(encoding="utf-8-sig"))
    packages = {(row["name"], row["version"]): row for row in manifest["packages"]}
    inventory = []
    for package in lock:
        identity = package["name"], package["version"]
        found = packages.get(identity, {})
        inventory.append({"name": identity[0], "version": identity[1],
                          "source": package.get("source","workspace"), "checksum": package.get("checksum",""),
                          "in_windows_metadata": str(bool(found)).lower(), "declared_license": found.get("license") or "",
                          "license_file": found.get("license_file") or ""})
    with (docs / "fframes-dependencies.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream,fieldnames=list(inventory[0]))
        writer.writeheader()
        writer.writerows(inventory)
    print(f"{len(lock)} locked, {len(packages)} in Windows metadata")
    print(Counter(row["declared_license"] for row in inventory))
    if args.osv:
        registry = [package for package in lock if package.get("source", "").startswith("registry+")]
        hits = []
        for start in range(0,len(registry),50):
            hits.extend(osv_batch(registry[start:start+50]))
        data = {"endpoint":"https://api.osv.dev/v1/querybatch", "ecosystem":"crates.io",
                "checked":len(registry), "matches":hits}
        (docs / "fframes-osv.json").write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
        print(f"OSV: queried {len(registry)} public coordinates, {len(hits)} package versions with hits.")


if __name__ == "__main__":
    main()
