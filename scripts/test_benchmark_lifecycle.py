"""Lifecycle checks with no real Docker operations."""

import json
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, call

import benchmark_cleanup as gc
import benchmark_run as bench
import pytest

PROJECT = "iqbench-1234567890"
CID = "a" * 64


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "ROOT", tmp_path)
    monkeypatch.setattr(bench, "cleanup", Mock(return_value=True))
    args = SimpleNamespace(
        pack=tmp_path,
        count=20,
        network="true",
        model=None,
        volume=None,
        keep=False,
        sandbox="",
        infra="",
        probe=False,
        lookup_only=False,
        bedrock=False,
    )
    instance = bench.Run(args)
    instance.compose = Mock()
    instance.started = True
    instance.process = Mock()
    return instance


def test_success(run):
    def remove(project, execute):
        assert execute and project == run.project
        assert (
            json.loads((run.directory / "run-metadata.json").read_bytes())["status"]
            == "verified"
        )
        run.compose.assert_called_once_with("stop")
        return True

    bench.cleanup.side_effect = remove
    assert run.run() == 0
    bench.cleanup.assert_called_once()


@pytest.mark.parametrize("stop_error", [False, True])
def test_original_failure_and_sanitization(run, stop_error):
    run.process.side_effect = subprocess.CalledProcessError(
        37, "secret", stderr="secret"
    )
    if stop_error:
        run.compose.side_effect = subprocess.CalledProcessError(5, "stop")
    assert run.run() == 37
    run.compose.assert_called_once_with("stop")
    bench.cleanup.assert_not_called()
    assert all("secret" not in p.read_text() for p in run.directory.iterdir())


def test_interruption(run):
    run.process.side_effect = KeyboardInterrupt()
    assert run.run() == 130
    run.compose.assert_called_once_with("stop")
    bench.cleanup.assert_not_called()


def test_keep(run):
    run.args.keep = True
    assert run.run() == 0
    run.compose.assert_called_once_with("stop")
    bench.cleanup.assert_not_called()


def test_cleanup_failure(run):
    bench.cleanup.return_value = False
    assert run.run() != 0


def test_missing_csv_retains_run(run):
    def partial():
        (run.directory / "summary.json").write_text('{"ready_valid":20,"failed":0}')
        bench.verify(run.directory, 20)

    run.process.side_effect = partial
    assert run.run() != 0
    bench.cleanup.assert_not_called()


def test_metadata_write_failure(run):
    run.persist = Mock(side_effect=OSError)
    assert run.run() != 0
    bench.cleanup.assert_not_called()


def test_build_failure_never_starts_stale_images(run, monkeypatch):
    monkeypatch.setattr(bench, "command", Mock(return_value=b""))
    monkeypatch.setattr(bench, "inventory", Mock(return_value=[]))
    monkeypatch.setattr(bench.os, "environ", {})
    (run.args.pack / "claims").mkdir()
    run.compose.side_effect = [None, subprocess.CalledProcessError(9, "build"), None]
    del run.process
    assert run.run() == 9
    assert run.compose.call_args_list == [
        call("config", "--quiet"),
        call("build"),
        call("stop"),
    ]
    overlay = (gc.ROOT / "compose.benchmark.yaml").read_text()
    assert overlay.count("image: claimiq-benchmark/") == 12


@pytest.fixture
def inventory(monkeypatch):
    labels = {gc.PREFIX + "project": PROJECT}
    container = {
        **labels,
        gc.PREFIX + "service": "postgres",
        gc.PREFIX + "project.config_files": str(gc.ROOT / "compose.benchmark.yaml"),
    }
    objects = {
        "container": {CID: (container, "exited")},
        "network": {
            "b" * 64: (
                {**labels, gc.PREFIX + "network": "backend"},
                PROJECT + "_backend",
            )
        },
        "volume": {
            name: ({**labels, gc.PREFIX + "volume": role}, name)
            for name, role in [
                (PROJECT + "_postgres_data", "postgres_data"),
                (PROJECT + "_rabbitmq_data", "rabbitmq_data"),
                ("pilot_models", "ollama_models"),
                ("external", "postgres_data"),
            ]
        },
    }

    def fake(kind, action, *args):
        if action == "ls":
            return "\n".join(objects[kind])
        if action == "inspect":
            meta, state = objects[kind][args[-1]]
            return json.dumps(meta) + " " + state
        assert action == "rm" and len(args) == 1
        del objects[kind][args[0]]

    monkeypatch.setattr(gc, "docker", fake)
    return objects


def test_dry_run_and_explicit_removal(inventory):
    assert gc.cleanup(PROJECT)
    assert len(inventory["volume"]) == 4
    assert gc.cleanup(PROJECT, execute=True)
    assert not inventory["container"] and not inventory["network"]
    assert set(inventory["volume"]) == {"pilot_models", "external"}


@pytest.mark.parametrize("unsafe", ["running", "foreign", "wrong_file", "orphan"])
def test_skip_unverified_or_running(inventory, unsafe):
    labels, _ = inventory["container"][CID]
    if unsafe == "running":
        inventory["container"][CID] = (labels, "running")
    elif unsafe == "foreign":
        labels[gc.PREFIX + "project"] = "claimiq-pilot"
    elif unsafe == "wrong_file":
        labels[gc.PREFIX + "project.config_files"] = "compose.yaml"
    else:
        inventory["container"].clear()
    assert not gc.cleanup(PROJECT, execute=True)
    assert len(inventory["volume"]) == 4


def test_unrelated_project(monkeypatch):
    monkeypatch.setattr(gc, "docker", Mock())
    with pytest.raises(ValueError):
        gc.cleanup("claimiq-pilot", execute=True)
    gc.docker.assert_not_called()


@pytest.mark.parametrize("shared", [True, False])
def test_legacy_tags_require_exclusive_ownership(shared, monkeypatch):
    tag = PROJECT + "-claims:latest"
    aliases = [tag, "pilot:latest"] if shared else [tag]
    labels = {gc.PREFIX + "project": PROJECT, gc.PREFIX + "service": "claims"}
    fake = Mock(
        side_effect=[
            tag,
            json.dumps(labels) + " " + json.dumps(aliases, separators=(",", ":")),
        ]
    )
    monkeypatch.setattr(gc, "docker", fake)
    assert gc.legacy_tags(PROJECT) == ([] if shared else [("image", tag)])


def test_full_run_orders_build_validation_and_cleanup(run, monkeypatch):
    del run.process
    monkeypatch.setattr(bench, "inventory", Mock(return_value=[]))
    monkeypatch.setattr(bench.os, "environ", {})
    monkeypatch.setattr(bench, "ready", Mock())
    (run.args.pack / "claims").mkdir()
    monkeypatch.setattr(run, "check_lookup", lambda: events.append("lookup"))
    events = []

    def fake(*args, script=None):
        if args[0] == "git":
            return b""
        if args[0] == "uv":
            events.append("evaluation")
            (run.directory / "summary.json").write_text('{"ready_valid":20,"failed":0}')
            (run.directory / "claim-level-results.csv").write_text(
                "ordinal,failure,decision\n"
                + "".join(f"{i},,query\n" for i in range(1, 21))
            )
        return b""

    def compose(*args, script=None):
        events.append(args[0])
        if script == "deploy/audit_run.py":
            return b'{"workflow_revisions":["fixture"]}\n'

    monkeypatch.setattr(bench, "command", fake)
    run.compose.side_effect = compose
    assert run.run() == 0
    assert events == ["config", "build", "up", "lookup", "evaluation", "exec", "stop"]
    bench.cleanup.assert_called_once_with(run.project, execute=True)
    assert run.metadata["workflow_revisions"] == ["fixture"]
    assert run.metadata["environment"] == "removed"


def test_lookup_failure_stops_before_evaluation(run, monkeypatch):
    del run.process
    monkeypatch.setattr(bench, "inventory", Mock(return_value=[]))
    monkeypatch.setattr(bench.os, "environ", {})
    (run.args.pack / "claims").mkdir()
    (run.args.pack / "claims_index.json").write_text(
        '[{"policy_number":"private-number"}]'
    )
    (run.args.pack / "deploy").mkdir()
    (run.args.pack / "deploy/lookup_probe.py").write_text("pass")
    diagnostic = (
        b"policy_lookup_failed operation=Login code=BAD_XML http=403 transport=NONE"
    )
    run.compose.side_effect = lambda *args: (
        b"private-data\n" + diagnostic if args[0] == "logs" else b""
    )

    def fake(*args, **kwargs):
        if args[0] == "git":
            return b""
        assert args[0] == "docker" and "assessor" in args
        assert kwargs["payload"] == b"private-number"
        assert "private-number" not in args
        return b"LOOKUP_HTTP_503"

    monkeypatch.setattr(bench, "command", fake)
    assert run.run() == 1
    assert run.metadata["lookup_diagnostic"] == diagnostic.decode()
    assert run.metadata["lookup_preflight"] == "LOOKUP_HTTP_503"
    assert all("private-" not in file.read_text() for file in run.directory.iterdir())
    assert run.compose.call_args_list[-1] == call("stop")
    bench.cleanup.assert_not_called()
