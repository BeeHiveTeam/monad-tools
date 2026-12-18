"""Explicit signed checkout changes only. Never manages packages, daemons or node data."""
import fcntl
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

from ops import updates as u

ROOT = u.ROOT
UPSTREAM = "https://github.com/BeeHiveTeam/monad-tools.git"
PREVIOUS = "refs/monad-tools/previous"


def lock(exclusive=False):
    # Keep the descriptor open for the lifetime of the command, including GUI jobs.
    fd = os.open(ROOT, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(fd, mode | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise ValueError("Monad Tools is busy. Close the dashboard or finish the active command first.")
    return fd


def git(*args, network=False):
    env = dict(PATH="/usr/bin:/bin", LC_ALL="C", GIT_TERMINAL_PROMPT="0",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_NO_REPLACE_OBJECTS="1",
               GIT_ALLOW_PROTOCOL="https" if network else "file")
    p = subprocess.run(["/usr/bin/git", "-c", "core.hooksPath=/dev/null",
                        "-c", "core.fsmonitor=false", "-c", "http.followRedirects=false",
                        "-c", "http.sslVerify=true", "-c", "credential.helper=",
                        "-c", "submodule.recurse=false", *args], cwd=ROOT, env=env,
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=90)
    u.require(p.returncode == 0, "Git operation failed. Check the clone, release tag and connectivity.")
    return p.stdout


def clean():
    u.require(ROOT == Path(git("rev-parse", "--show-toplevel").decode().strip()),
              "use the root of a dedicated Git clone")
    u.require((ROOT / ".git").is_dir() and not (ROOT / ".git").is_symlink(),
              "a standalone Git clone is required")
    u.require(not any((ROOT / ".git" / p).exists() for p in (
        "MERGE_HEAD", "rebase-apply", "rebase-merge", "CHERRY_PICK_HEAD", "REVERT_HEAD",
        "BISECT_START", "index.lock")), "finish the pending Git operation first")
    u.require(not git("status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none"),
              "modified or untracked files found. Use a clean clone")
    u.require(all(entry.startswith(b"H ") for entry in git("ls-files", "-v", "-z").split(b"\0")
                  if entry), "hidden or sparse index entries")


def compatible(target):
    p = subprocess.run(["/usr/bin/dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", "monad"],
                       capture_output=True, text=True, timeout=5, env={"LC_ALL": "C"})
    if p.returncode == 1 and "no packages found matching monad" in p.stderr:
        return
    u.require(p.returncode == 0, "cannot determine installed Monad version")
    if p.stdout.startswith("config-files "):
        return
    package = p.stdout.removeprefix("installed ").split("-")[0].lstrip("v")
    u.require(package in target["monad"], "installed Monad version outside reviewed compatibility list")


def tag_target(ref, tag):
    signed = git("cat-file", "tag", ref)
    body, marker, sig = signed.partition(b"-----BEGIN SSH SIGNATURE-----")
    u.require(marker and len(body) < 65536, "expected a signed SSH tag")
    u.verify_signature(body, marker + sig, "git")
    sha = git("rev-parse", "--verify", ref + "^{commit}").decode().strip()
    u.require(body.startswith(f"object {sha}\ntype commit\ntag {tag}\n".encode()),
              "wrong release tag or commit")
    return sha


def checkout(commit):
    # Preserve branches, reflog, operator files and ignored data. Never reset or clean.
    git("switch", "--detach", "--no-overwrite-ignore", "--no-recurse-submodules", commit)


def apply(confirm, rollback=False, bundle=None):
    u.require(os.geteuid() != 0, "run self-update as the unprivileged owner of the checkout")
    u.require(ROOT.stat().st_uid == os.geteuid(), "checkout owner required")
    u.version(confirm)
    clean()
    current = git("rev-parse", "HEAD").decode().strip()
    local = u.verified(u.bounded(ROOT / u.MANIFEST))
    u.require(not u.inventory(ROOT, local)["changed"], "local integrity check failed")
    incoming = "refs/monad-tools/pending-" + secrets.token_hex(10)
    if rollback:
        u.require(not bundle, "rollback only uses the local recovery point")
        destination = git("rev-parse", "--verify", PREVIOUS + "^{commit}").decode().strip()
        u.require(u.version(confirm) < u.version(local["version"]), "no earlier release saved")
        git("merge-base", "--is-ancestor", destination, current)
        target = u.verified(git("show", destination + ":" + u.MANIFEST))
    else:
        u.require(u.version(confirm) > u.version(local["version"]), "a newer release is required")
        if bundle:
            u.require(bundle.is_file() and not bundle.is_symlink(), "invalid offline Git bundle")
            source = str(bundle.resolve())
            feed = None
        else:
            u.require(not u.offline(), "offline mode requires a signed Git bundle")
            feed, source, _ = u.latest(refresh=True)
            u.require(source == "network" and feed and feed["version"] == confirm, "latest release unavailable or changed")
            source = UPSTREAM
        tag = "v" + confirm
        git("fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
            "--no-auto-maintenance", source, "refs/tags/" + tag + ":" + incoming,
            network=not bundle)
        try:
            destination = tag_target(incoming, tag)
            git("merge-base", "--is-ancestor", current, destination)
            target = u.verified(git("show", destination + ":" + u.MANIFEST))
            u.require(not feed or target == feed, "signed feed and tag disagree")
        finally:
            git("update-ref", "-d", incoming)
    u.require(target["version"] == confirm, "release does not match confirmation")
    compatible(target)
    clean()
    u.require(git("rev-parse", "HEAD").decode().strip() == current, "checkout changed")
    # Keep the recovery point even if the process is interrupted during checkout.
    if not rollback:
        git("update-ref", PREVIOUS, current)
    checkout(destination)
    try:
        clean()
        u.require(not u.inventory(ROOT, target)["changed"], "updated file digest mismatch")
        u.require(u.verified(u.bounded(ROOT / u.MANIFEST)) == target, "unexpected manifest")
        p = subprocess.run([sys.executable, "-IB", str(ROOT / "monad-tools"), "--version"],
                           cwd=ROOT, capture_output=True, timeout=10,
                           env={"PATH": "/usr/bin:/bin", "MONAD_TOOLS_OFFLINE": "1"})
        u.require(p.returncode == 0 and p.stdout.strip() == ("Monad Tools " + confirm).encode(),
                  "version smoke check failed")
    except BaseException:
        checkout(current)
        raise
    return dict(installed=confirm, previous=local["version"], commit=destination,
                mode="detached", operation="rollback" if rollback else "apply")


def command(args):
    if args.apply or args.rollback:
        u.require(not args.refresh and args.confirm, "pass --confirm X.Y.Z after reviewing the release")
        return apply(args.confirm, args.rollback, args.bundle)
    u.require(not args.bundle and not args.confirm, "only use --bundle or --confirm for a change")
    result = u.report(refresh=args.refresh)
    if args.changelog and result["latest"]:
        result["release"] = ("https://github.com/BeeHiveTeam/monad-tools/releases/tag/v"
                             + result["latest"])
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 2 if result["status"] == "unknown" or result["integrity"] != "verified" else 0


def notice():
    result = u.report()
    if result["status"] in ("available", "recommended", "critical"):
        print("Monad Tools %s update %s. Review ./monad-tools self-update --changelog"
              % (result["status"].upper(), result["latest"]), file=sys.stderr)
    if result["integrity"] != "verified":
        print("WARNING: local tool integrity unverified. Review self-update --check.", file=sys.stderr)
