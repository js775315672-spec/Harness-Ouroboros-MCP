"""Repository-owned P0 cycle registry. Works standalone with or without a host .git directory."""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile
import time
import uuid

AGENT = "ouroboros"
REMOTE = "https://github.com/js775315672-spec/Harness-Ouroboros-MCP.git"
REF = "refs/heads/ofc-cycle-registry-v1"
REQUIRED_STATE_KEYS = (
    "schema",
    "agent",
    "cycle",
    "source",
    "phase",
    "generation",
    "checkpoint",
    "pending",
    "results",
    "owner",
    "expires",
)


class Blocked(Exception):
    pass


def git(*args, stdin=None, git_dir=None):
    cmd = ["git"]
    if git_dir:
        cmd.extend(["--git-dir", str(git_dir)])
    cmd.extend(["-c", "user.name=OFC registry", "-c", "user.email=ofc@users.noreply.github.com", *args])
    return subprocess.run(
        cmd,
        input=stdin,
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()


def verify_artifact_sha256(file_path, expected_sha256):
    path = pathlib.Path(file_path)
    if not path.is_file():
        raise Blocked(f"missing artifact: {file_path}")
    if not expected_sha256 or not isinstance(expected_sha256, str):
        raise Blocked("expected sha256 required")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected_sha256.lower():
        raise Blocked(f"artifact sha256 mismatch: expected {expected_sha256.lower()}, got {digest}")
    return digest


def _validate_state(state):
    if not state:
        return
    if not isinstance(state, dict):
        raise Blocked("corrupted registry state: expected object")
    missing = [k for k in REQUIRED_STATE_KEYS if k not in state]
    if missing:
        raise Blocked("incomplete registry state: missing " + ",".join(missing))
    if state.get("agent") != AGENT or state.get("schema") != 1:
        raise Blocked("unexpected registry identity or schema")
    if not isinstance(state.get("results"), dict):
        raise Blocked("corrupted registry results map")


def transition(state, command, owner, generation, source, value, now, ttl):
    _validate_state(state)
    if command == "inspect":
        return state, False
    if not owner or not source:
        raise Blocked("owner and pinned source required")
    if command == "acquire":
        if isinstance(ttl, bool) or not isinstance(ttl, int) or ttl < 1 or ttl > 3600:
            raise Blocked("lease duration outside 1..3600 seconds")
        if state and state["phase"] != "complete":
            if state["source"] != source or state["phase"] == "blocked":
                raise Blocked("source drift or suspended cycle")
            if state["expires"] > now:
                raise Blocked("active lease")
            if state["pending"]:
                raise Blocked("unresolved external operation: " + state["pending"])
        else:
            state = dict(
                schema=1,
                agent=AGENT,
                cycle=uuid.uuid4().hex,
                source=source,
                phase="open",
                generation=state.get("generation", 0) if state else 0,
                checkpoint=None,
                pending=None,
                results={},
            )
        state.update(owner=owner, expires=now + ttl, generation=state["generation"] + 1)
        return state, True
    if not state or (owner, generation, source) != (state["owner"], state["generation"], state["source"]):
        raise Blocked("stale lease or source")
    if state["phase"] != "open" or state["expires"] <= now:
        raise Blocked("inactive lease")
    if command == "stop":
        state["phase"] = "blocked"
    elif command == "record":
        if not state["pending"] or not value:
            raise Blocked("pending operation and evidence required")
        key, separator, evidence = value.partition("=")
        if not separator or key != state["pending"] or not evidence or not evidence.strip():
            raise Blocked("operation key or evidence mismatch")
        if key in state["results"]:
            raise Blocked("duplicate operation receipt")
        state["results"][key] = evidence
        state["pending"] = None
    elif state["pending"]:
        raise Blocked("external outcome unresolved")
    elif command == "reserve":
        if not value or "=" in value or not value.strip() or value in state["results"]:
            raise Blocked("invalid or previously executed operation")
        state["pending"] = value
    elif command == "checkpoint" and value and value.strip():
        state["checkpoint"] = value
    elif command == "release":
        state["expires"] = 0
    elif command == "complete":
        state["phase"] = "complete"
    else:
        raise Blocked("invalid transition")
    return state, True


def transact(remote, command, owner="", generation=0, source="", value="", ttl=600):
    # Use an isolated temporary bare git-dir so registry CAS works even outside a git checkout.
    with tempfile.TemporaryDirectory(prefix="ofc_reg_") as tmp_dir:
        scratch = pathlib.Path(tmp_dir) / "scratch.git"
        git("init", "--quiet", "--bare", str(scratch))
        refs = git("ls-remote", remote, REF, "refs/heads/main", git_dir=scratch)
        heads = dict(line.split()[::-1] for line in refs.splitlines())
        previous = heads.get(REF)
        state = {}
        if previous:
            git("fetch", "--no-write-fetch-head", "--quiet", "--no-tags", remote, previous, git_dir=scratch)
            try:
                state = json.loads(git("show", previous + ":state.json", git_dir=scratch))
            except json.JSONDecodeError as exc:
                raise Blocked(f"corrupted registry json: {exc}") from exc
        if command != "inspect" and heads.get("refs/heads/main") != source:
            raise Blocked("pinned main has changed")
        state, changed = transition(state, command, owner, generation, source, value, time.time(), ttl)
        if changed:
            blob = git("hash-object", "-w", "--stdin", stdin=json.dumps(state, sort_keys=True) + "\n", git_dir=scratch)
            tree = git("mktree", stdin=f"100644 blob {blob}\tstate.json\n", git_dir=scratch)
            parents = ["-p", previous] if previous else []
            commit = git("commit-tree", tree, *parents, "-m", f"{AGENT} {command} {uuid.uuid4().hex}", git_dir=scratch)
            git("push", "--porcelain", f"--force-with-lease={REF}:{previous or ''}", remote, commit + ":" + REF, git_dir=scratch)
        return state


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices="inspect acquire checkpoint reserve record release complete stop".split())
    parser.add_argument("--owner", default="")
    parser.add_argument("--generation", type=int, default=0)
    parser.add_argument("--source", default="")
    parser.add_argument("--value", default="")
    parser.add_argument("--ttl", type=int, default=600)
    try:
        print(json.dumps(transact(REMOTE, **vars(parser.parse_args())), sort_keys=True))
    except (Blocked, subprocess.CalledProcessError) as error:
        print("BLOCKED", error, file=sys.stderr)
        sys.exit(2)
