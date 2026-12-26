"""Inspect stopped ClaimIQ benchmarks. No Compose config or secrets required."""

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = re.compile(r"iqbench-[0-9a-f]{10}")
PREFIX = "com.docker.compose."
OWNED = {
    "network": {"backend", "inference"},
    "volume": {"postgres_data", "rabbitmq_data"},
}
SERVICES = {
    "postgres",
    "redis",
    "rabbitmq",
    "bootstrap",
    "claims",
    "assessor",
    "dispatcher",
    "receiver",
    "document",
    "policy",
    "adjudication",
    "integration",
    "identity",
    "reconciler",
    "fixture",
    "portal",
    "ollama",
    "model-check",
}


def docker(*args):
    return subprocess.run(
        ["docker", *args],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    ).stdout.strip()


def projects():
    # List names only. Inspect labels solely within candidate benchmark projects.
    names = set()
    for kind in ("container", "network", "volume"):
        opts = ["-a"] if kind == "container" else []
        template = "{{.Names}}" if kind == "container" else "{{.Name}}"
        rows = docker(
            kind,
            "ls",
            *opts,
            "--format",
            template,
            "--filter",
            f"label={PREFIX}project",
            "--filter",
            "name=iqbench-",
        )
        for name in rows.splitlines():
            match = re.match(r"^(iqbench-[0-9a-f]{10})[-_]", name)
            if match:
                names.add(match[1])
    return sorted(names)


def inventory(project):
    if not PROJECT.fullmatch(project):
        raise ValueError("Invalid benchmark name")
    plan = []
    for kind in ("container", "network", "volume"):
        opts = ["-a"] if kind == "container" else []
        if kind != "volume":
            opts.append("--no-trunc")
        keys = docker(
            kind, "ls", *opts, "-q", "--filter", f"label={PREFIX}project={project}"
        )
        for key in sorted(keys.splitlines()):
            template = (
                "{{json .Config.Labels}} {{.State.Status}}"
                if kind == "container"
                else "{{json .Labels}} {{.Name}}"
            )
            raw, value = docker(kind, "inspect", "--format", template, key).rsplit(
                " ", 1
            )
            labels = json.loads(raw) or {}
            if labels.get(PREFIX + "project") != project:
                return None
            if kind == "container":
                files = labels.get(PREFIX + "project.config_files", "").split(",")
                if (
                    value not in {"created", "exited", "dead"}
                    or labels.get(PREFIX + "service") not in SERVICES
                    or ROOT / "compose.benchmark.yaml" not in {Path(f) for f in files}
                    or not re.fullmatch("[a-f0-9]{64}", key)
                ):
                    return None
            else:
                role = labels.get(PREFIX + kind)
                if role not in OWNED[kind] or value != f"{project}_{role}":
                    continue  # Includes all Ollama volumes and custom resources.
                # Pre-marker runs require a stopped container from this checkout.
                if labels.get("io.claimiq.benchmark") != "1" and not any(
                    item[0] == "container" for item in plan
                ):
                    return None
                if kind == "volume" and key != value:
                    return None
            plan.append((kind, key))
    return plan


def legacy_tags(project):
    # Only the old, project-specific default build tags. Never target an image ID.
    tags = docker(
        "image",
        "ls",
        "--filter",
        f"reference={project}-*:latest",
        "--format",
        "{{.Repository}}:{{.Tag}}",
    )
    result = []
    for tag in sorted(set(tags.splitlines())):
        service = tag.removeprefix(project + "-").removesuffix(":latest")
        if service not in SERVICES or tag != f"{project}-{service}:latest":
            continue
        data = docker(
            "image",
            "inspect",
            "--format",
            "{{json .Config.Labels}} {{json .RepoTags}}",
            tag,
        )
        raw, aliases = data.rsplit(" ", 1)
        labels = json.loads(raw) or {}
        if (
            labels.get(PREFIX + "project") == project
            and labels.get(PREFIX + "service") == service
            and json.loads(aliases) == [tag]
        ):
            result.append(("image", tag))
    return result


def cleanup(project, execute=False, legacy=False):
    plan = inventory(project)
    if plan is None:
        print(f"{project}: skipped (active or unverified ownership)")
        return False
    images = (
        legacy_tags(project)
        if legacy and any(k == "container" for k, _ in plan)
        else []
    )
    for kind, key in plan + images:
        print(f"{project}: {'remove' if execute else 'would remove'} {kind} {key}")
    if execute and plan:
        if inventory(project) != plan:
            raise RuntimeError("Inventory changed")
        for kind, key in plan:
            docker(kind, "rm", key)
        if images:
            if legacy_tags(project) != images:
                raise RuntimeError("Image ownership changed")
            for _, tag in images:
                if docker("container", "ls", "-aq", "--filter", f"ancestor={tag}"):
                    print(f"Skipping image in use: {tag}")
                    continue
                docker("image", "rm", "--no-prune", tag)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--legacy-image-tags", action="store_true")
    args = parser.parse_args()
    failed = False
    for project in [args.project] if args.project else projects():
        try:
            if (
                not cleanup(project, args.execute, args.legacy_image_tags)
                and args.project
            ):
                failed = True
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError):
            print(
                "Cleanup failed. Check ownership, Docker availability and resource usage."
            )
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
