"""Host-side benchmark coordinator. Child output is private by default."""

import argparse
import csv
import json
import os
import re
import subprocess
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

from benchmark_cleanup import ROOT, cleanup, inventory


def now():
    return datetime.now(UTC).isoformat()


def command(*args, script=None, payload=None):
    return subprocess.run(
        args,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        input=Path(script).read_bytes() if script else payload,
    ).stdout


def verify(directory, count):
    report = json.loads((directory / "summary.json").read_bytes())
    with (directory / "claim-level-results.csv").open(
        encoding="utf8", newline=""
    ) as stream:
        rows = list(csv.DictReader(stream))
    if (
        report["ready_valid"] != count
        or report["failed"]
        or len(rows) != count
        or any(
            r["failure"] or r["ordinal"] != str(i) or not r["decision"]
            for i, r in enumerate(rows, 1)
        )
    ):
        raise ValueError("Incomplete report")


def ready():
    client = build_opener(ProxyHandler({}))
    for _ in range(60):
        try:
            with client.open("http://127.0.0.1:18080/api/eval/claims", timeout=3):
                pass
        except HTTPError as exc:
            if exc.code == 405:
                return
        except OSError:
            pass
        time.sleep(2)
    raise TimeoutError


class Run:
    def __init__(self, args):
        self.args = args
        self.project = "iqbench-" + uuid.uuid4().hex[:10]
        self.directory = ROOT / ".local-results" / "benchmarks" / self.project
        self.started = False
        self.phase = "setup"
        self.metadata = {
            "run_id": self.project,
            "started_at": now(),
            "network": args.network == "true",
            "requested": 0 if args.probe or args.lookup_only else args.count,
            "lookup_mode": "none" if args.probe else "soap_get_policy",
            "model": args.model,
            "reuse": bool(args.volume),
            "keep_environment": args.keep,
            "status": "running",
        }
        self.flags = ["docker", "compose", "-p", self.project]
        for env in (args.sandbox, args.infra, ".env.pilot"):
            self.flags.extend(["--env-file", env])
        overlays = ["", ".pilot", ".benchmark"]
        if args.model:
            overlays.append(".llm")
        if args.volume:
            overlays.append(".benchmark.reuse")
        if args.bedrock:
            overlays.extend([".bedrock", ".bedrock.benchmark"])
        for overlay in overlays:
            self.flags.extend(["-f", f"compose{overlay}.yaml"])

    def log(self, phase):
        self.phase = phase
        line = f"{now()} {self.project} {phase}"
        print(line, flush=True)
        with (self.directory / "execution.log").open("a", encoding="utf8") as stream:
            stream.write(line + "\n")

    def persist(self):
        path = self.directory / "run-metadata.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.metadata, indent=2), encoding="utf8")
        temp.replace(path)
        if json.loads(path.read_bytes()) != self.metadata:
            raise OSError("Metadata verification failed")

    def compose(self, *args, script=None):
        return command(*self.flags, *args, script=script)

    def check_lookup(self):
        self.log("lookup-preflight")
        # Use only intake data. Never pass the number in argv, metadata or logs.
        index = json.loads(
            (self.args.pack / "claims_index.json").read_text(encoding="utf-8-sig")
        )
        number = index[0]["policy_number"]
        mode = (
            ("run", "--rm", "--no-deps", "-T")
            if self.args.lookup_only
            else ("exec", "-T")
        )
        output = command(
            *self.flags,
            *mode,
            "assessor",
            "/app/.venv/bin/python",
            "-c",
            (ROOT / "deploy/lookup_probe.py").read_text(encoding="utf8"),
            payload=number.encode("utf8"),
        ).strip()
        if output == b"OK":
            self.metadata["lookup_preflight"] = "ok"
            return
        reason = "PROBE_FAILED"
        if re.fullmatch(
            rb"LOOKUP_HTTP_[0-9]{3}|MISSING_NUMBER|INTEGRATION_NOT_READY|INTEGRATION_TRANSPORT|INVALID_RESPONSE|POLICY_MISMATCH",
            output,
        ):
            reason = output.decode("ascii")
        self.metadata["lookup_preflight"] = reason
        self.log("lookup-preflight " + reason)
        raise RuntimeError("Lookup preflight failed")

    def capture_lookup_failure(self):
        # Extract only the adapter's fixed diagnostics. Never persist service logs.
        logs = self.compose(
            "logs", "--no-color", "--no-log-prefix", "--tail", "200", "integration"
        )
        matches = re.findall(
            rb"policy_lookup_failed operation=(?:Login|GetPolicy) code=[A-Z_]{1,32} http=[0-9]{1,3} transport=[A-Z_]{1,32}\s*$",
            logs,
            re.MULTILINE,
        )
        if matches:
            diagnostic = matches[-1].strip().decode("ascii")
            self.metadata["lookup_diagnostic"] = diagnostic
            self.log(diagnostic)

    def process(self):
        a = self.args
        self.log("preflight")
        self.metadata.update(
            git_commit=command("git", "rev-parse", "HEAD").decode().strip(),
            dirty=bool(command("git", "status", "--porcelain")),
        )
        self.persist()
        os.environ.update(
            BENCH_CLAIMS=str((a.pack / "claims").resolve(strict=True)),
            PILOT_PORT="18002",
            CLAIMIQ_OLLAMA_MODEL=a.model or "",
            STARR_ENABLE_SUBMIT="false",
        )
        if a.volume:
            os.environ["BENCH_MODEL_VOLUME"] = a.volume
            command("docker", "volume", "inspect", a.volume, "--format", "{{.Name}}")
            if command("docker", "ps", "-q", "--filter", "volume=" + a.volume).strip():
                raise RuntimeError("Model volume busy")
        if inventory(self.project) != []:
            raise RuntimeError("Project collision")
        self.compose("config", "--quiet")
        if a.volume:
            self.log("local-model-probe")
            self.started = True
            self.compose("up", "-d", "--no-deps", "--pull", "never", "ollama")
            self.compose(
                "run",
                "--rm",
                "-T",
                "--no-deps",
                "--pull",
                "never",
                "model-check",
                script="scripts/benchmark_model.py",
            )
            if a.probe:
                return
        self.log("build")
        self.started = True
        # BuildKit validates source changes on every run. Never fall back to old tags.
        if a.lookup_only:
            self.compose("build", "integration", "assessor")
            self.compose(
                "up", "-d", "--no-build", "--no-deps", "--wait", "redis", "integration"
            )
            self.check_lookup()
            return
        self.compose("build")
        self.log("startup")
        self.compose("up", "-d", "--no-build")
        self.check_lookup()
        if a.model and not a.volume:
            self.log("model-setup")
            for _ in range(45):
                try:
                    self.compose("exec", "-T", "ollama", "ollama", "list")
                    break
                except subprocess.CalledProcessError:
                    time.sleep(2)
            else:
                raise TimeoutError
            for model in (a.model, "all-minilm:latest"):
                self.compose("exec", "-T", "ollama", "ollama", "pull", model)
        if a.model:
            self.log("index")
            self.compose(
                "exec",
                "-T",
                "policy",
                "/app/.venv/bin/python",
                "-m",
                "policy_service.search",
            )
        if a.model or a.bedrock:
            self.log("policy-probe")
            self.compose(
                "exec",
                "-T",
                "policy",
                "/app/.venv/bin/python",
                "-",
                script="deploy/policy_probe.py",
            )
        self.log("portal")
        ready()
        self.log("evaluation")
        command(
            "uv",
            "run",
            "--project",
            "services/document-service",
            "--locked",
            "python",
            "evaluations/benchmark.py",
            str(a.pack),
            "--count",
            str(a.count),
            "--network",
            a.network,
            "--output",
            str(self.directory),
        )
        self.log("audit")
        try:
            output = self.compose(
                "exec",
                "-T",
                "claims",
                "/app/.venv/bin/python",
                "-",
                str(a.count),
                "model" if a.model or a.bedrock else "baseline",
                "--metadata",
                script="deploy/audit_run.py",
            )
        except subprocess.CalledProcessError as exc:
            try:
                self.record_audit(exc.stdout or b"")
            except (ValueError, OSError, IndexError, TypeError):
                self.metadata["audit"] = {
                    "failed_conditions": ["audit_output_unavailable"]
                }
            raise
        self.record_audit(output)
        self.log("verify-reports")
        verify(self.directory, a.count)

    def record_audit(self, output):
        result = json.loads(output.splitlines()[0])
        self.metadata["audit"] = result
        for key in ("workflow_revisions", "ocr_revisions", "models", "policy_versions"):
            if key in result:
                self.metadata[key] = result[key]
        self.log("audit " + json.dumps(result, separators=(",", ":")))
        self.phase = "audit"
        self.persist()

    def run(self):
        code = 0
        created = False
        try:
            self.directory.mkdir(parents=True)
            created = True
            self.process()
            self.metadata.update(status="verified", completed_at=now())
            self.persist()
        except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - lifecycle boundary, never log private exceptions
            code = (
                exc.returncode
                if isinstance(exc, subprocess.CalledProcessError)
                else 130
                if isinstance(exc, KeyboardInterrupt)
                else 1
            )
            self.metadata.update(
                status="failed", failed_phase=self.phase, error=type(exc).__name__
            )
            print(
                f"{self.project} failed at {self.phase}: {type(exc).__name__} ({code})"
            )
        finally:
            if code and self.phase.startswith(
                ("lookup-preflight", "evaluation", "audit")
            ):
                try:
                    self.capture_lookup_failure()
                except (OSError, subprocess.CalledProcessError):
                    print("Could not read adapter diagnostics")
            disposition = "not-started"
            if self.started:
                disposition = "retained"
                try:
                    self.compose("stop")
                    if not code and not self.args.keep:
                        if not cleanup(self.project, execute=True):
                            raise RuntimeError("Ownership check failed")
                        disposition = "removed"
                except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - lifecycle boundary, never log private exceptions
                    print(
                        f"STOP/CLEANUP FAILED for {self.project}: {type(exc).__name__}"
                    )
                    disposition = "cleanup-failed"
                    code = code or getattr(exc, "returncode", 1)
                if disposition != "removed":
                    print(
                        f"Inspect stopped resources: ./scripts/cleanup-benchmarks.ps1 -Project {self.project}"
                    )
                    print("Add -Execute to remove verified stopped resources.")
            self.metadata.update(
                environment=disposition, exit_code=code, finished_at=now()
            )
            try:
                if not created:
                    raise OSError("No private run directory")
                self.log(
                    f"{self.metadata['status']} {self.metadata.get('failed_phase', '')} {disposition} exit={code}"
                )
                self.persist()
            except (OSError, ValueError):
                print("Could not persist final diagnostics")
                code = code or 1
        return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--count", type=int, choices=(20, 60), required=True)
    parser.add_argument("--network", choices=("true", "false"), required=True)
    parser.add_argument("--sandbox", required=True)
    parser.add_argument("--infra", required=True)
    parser.add_argument("--model")
    parser.add_argument("--volume")
    for flag in ("keep", "probe", "bedrock", "lookup-only"):
        parser.add_argument("--" + flag, action="store_true")
    raise SystemExit(Run(parser.parse_args()).run())
