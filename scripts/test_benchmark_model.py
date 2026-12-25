from unittest.mock import Mock, patch

import pytest
from benchmark_model import probe

MODEL = "example:small"
TAGS = {"models": [{"name": MODEL, "digest": "abc"}]}
OK = {"model": MODEL, "done": True, "eval_count": 1, "response": "OK"}


def test_probe_generates_only_with_requested_model():
    api = Mock(side_effect=[TAGS, OK])
    assert probe(MODEL, api) == (MODEL, "abc")
    assert [call.args[0] for call in api.call_args_list] == ["tags", "generate"]
    assert api.call_args.args[1]["model"] == MODEL


def test_missing_tag_never_pulls_or_falls_back():
    api = Mock(return_value=TAGS)
    with pytest.raises(SystemExit, match="Missing example:latest"):
        probe("example", api)
    api.assert_called_once_with("tags")


@pytest.mark.parametrize(
    "change",
    [{"model": "other"}, {"done": False}, {"eval_count": 0}, {"response": " "}],
)
def test_rejects_wrong_model_and_empty_generation(change):
    with pytest.raises(SystemExit, match="usable response"):
        probe(MODEL, Mock(side_effect=[TAGS, OK | change]))


def test_startup_retry_is_bounded():
    api = Mock(side_effect=TimeoutError)
    with (
        patch("benchmark_model.time.sleep"),
        pytest.raises(SystemExit, match="unavailable"),
    ):
        probe(MODEL, api)
    assert api.call_count == 30


def test_generation_timeout_fails_without_retry_or_pull():
    api = Mock(side_effect=[TAGS, TimeoutError])
    with pytest.raises(SystemExit, match="Inference failed"):
        probe(MODEL, api)
    assert api.call_count == 2
