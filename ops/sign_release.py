"""Create and verify a release descriptor using an operator-held SSH signing key."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ops import updates as u


def files():
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in tracked if name and name != u.MANIFEST
            and not name.startswith(("docs/", ".github/", "tests/"))
            and not name.endswith(".md") and "/test_" not in name}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--key", type=Path, help="sign only with the pinned release identity")
    args = p.parse_args()
    info = dict(project="BeeHiveTeam/monad-tools", format=1,
                version=(ROOT / "VERSION").read_text().strip(),
                sha256=files(), **json.loads((ROOT / "release-policy.json").read_text()))
    path = ROOT / u.MANIFEST
    if args.key:
        # SHA256SUMS order makes it easy to verify individual files with sha256sum.
        release = dict(info)
        release["checksums"] = [digest + "  " + name for name, digest in release.pop("sha256").items()]
        signature = subprocess.run(
            ["ssh-keygen", "-Y", "sign", "-n", "monad-tools-release",
             "-f", str(args.key)], input=u.canonical(release), check=True,
            stdout=subprocess.PIPE).stdout.decode()
        payload = json.dumps(dict(release=release, signature=signature), indent=2,
                             ensure_ascii=False, sort_keys=True) + "\n"
        u.verified(payload.encode())
        path.write_text(payload)
    u.require(u.verified(path.read_bytes()) == info, "release metadata is out of date")
    print("Verified", info["version"], len(info["sha256"]), "files")


if __name__ == "__main__":
    main()
