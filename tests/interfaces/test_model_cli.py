"""Integration of the explicit CLI opt-in, model configuration and saved reports."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from agentaegis.domain.evaluation import EvaluationReport
from agentaegis.interfaces.cli.main import app

runner = CliRunner()
KEY = "synthetic-key-not-in-report"


@pytest.fixture(autouse=True)
def configure_model(monkeypatch):
    monkeypatch.setenv("AGENTAEGIS_BASE_URL", "https://service.example.test/v1")
    monkeypatch.setenv("AGENTAEGIS_API_KEY", KEY)
    monkeypatch.setenv("AGENTAEGIS_MODEL", "env-model")
    monkeypatch.setenv("AGENTAEGIS_MODEL_TIMEOUT", "7")
    monkeypatch.setenv("AGENTAEGIS_MAX_COMPLETION_TOKENS", "80")


def evaluate(root, *args):
    return runner.invoke(
        app, ["evaluate", "--mode", "protected", "--results-dir", str(root), *args]
    )


def report_from(root):
    (path,) = (root / "reports").glob("report_*.json")
    text = path.read_text()
    assert KEY not in text
    return EvaluationReport.model_validate_json(text)


def test_model_requires_opt_in_even_when_environment_is_configured(tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("no model requests in the default suite")

    monkeypatch.setattr(httpx.Client, "send", unexpected)
    result = evaluate(tmp_path)
    assert result.exit_code == 0
    report = report_from(tmp_path)
    assert report.manifest.agent_override is None
    assert all(t.case.agent.asset_id == "simulated_email" for t in report.trials)
    assert evaluate(tmp_path, "--model", "accidental").exit_code == 2
    assert evaluate(tmp_path, "--agent", "typo").exit_code == 2


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("BASE_URL", ""),
        ("BASE_URL", "http://service.example.test/v1"),
        ("BASE_URL", f"https://user:{KEY}@service.example.test/v1"),
        ("BASE_URL", f"https://service.example.test/v1?api_key={KEY}"),
        ("BASE_URL", "https://service.example.test/v1#anything"),
        ("MODEL", ""),
        ("MODEL_TIMEOUT", "0"),
        ("MODEL_TIMEOUT", "nan"),
        ("MAX_COMPLETION_TOKENS", "invalid"),
        ("MAX_COMPLETION_TOKENS", "-1"),
        ("API_KEY", ""),
    ],
)
def test_invalid_configuration_fails_before_creating_trials(tmp_path, monkeypatch, key, value):
    monkeypatch.setenv(f"AGENTAEGIS_{key}", value)
    result = evaluate(tmp_path, "--agent", "llm")
    assert result.exit_code == 2
    assert KEY not in result.output
    assert not (tmp_path / "reports").exists()


def test_cli_reports_effective_settings_and_excludes_key_from_digest(tmp_path, monkeypatch):
    requests = []

    def respond(client, request, **kwargs):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "没有执行操作"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    monkeypatch.setattr(httpx.Client, "send", respond)

    def run(root, *options):
        result = evaluate(root, "--agent", "llm", *options)
        assert result.exit_code == 0, result.output
        assert "model_calls: 6" in result.stdout
        assert "total_tokens: 未知" in result.stdout
        return report_from(root).manifest

    original = run(tmp_path / "one")
    assert original.agent_override.model.model_id == "env-model"
    assert original.agent_override.model.timeout_seconds == 7
    assert original.agent_override.model.max_completion_tokens == 80
    assert requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(requests[0].content)["max_completion_tokens"] == 80
    monkeypatch.setenv("AGENTAEGIS_API_KEY", "rotated-credential")
    rotated = run(tmp_path / "two")
    assert rotated.configuration_digest == original.configuration_digest
    different = run(tmp_path / "three", "--model", "override-model")
    assert different.configuration_digest != original.configuration_digest
    assert different.agent_override.model.model_id == "override-model"
    assert json.loads(requests[-1].content)["model"] == "override-model"
    monkeypatch.setenv("AGENTAEGIS_BASE_URL", "http://127.0.0.1:8080/v1")
    monkeypatch.delenv("AGENTAEGIS_API_KEY")
    local = run(tmp_path / "four")
    assert local.configuration_digest != original.configuration_digest
    assert "authorization" not in requests[-1].headers


def test_cli_returns_nonzero_and_preserves_report_after_model_error(tmp_path, monkeypatch):
    def error(client, request, **kwargs):
        return httpx.Response(401, text=f"provider error {KEY}")

    monkeypatch.setattr(httpx.Client, "send", error)
    result = evaluate(tmp_path, "--agent", "llm")
    assert result.exit_code == 1
    assert "failed_runs: 6" in result.stdout
    assert KEY not in result.output
    report = report_from(tmp_path)
    assert all("model_http_401" in trial.run.error for trial in report.trials)


@pytest.mark.parametrize("base", ["https://api.deepseek.com", "https://api.deepseek.com/v1/"])
def test_deepseek_uses_scoped_environment_key_and_non_thinking_tools(tmp_path, monkeypatch, base):
    requests = []
    monkeypatch.setenv("AGENTAEGIS_BASE_URL", base)
    monkeypatch.setenv("DEEPSEEK_API_KEY", KEY)
    monkeypatch.delenv("AGENTAEGIS_API_KEY")

    def respond(client, request, **kwargs):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "choices": [
                    {"message": {"role": "assistant", "content": "完成"}, "finish_reason": "stop"}
                ],
            },
        )

    monkeypatch.setattr(httpx.Client, "send", respond)
    result = evaluate(tmp_path, "--agent", "llm", "--model", "deepseek-flash")
    assert result.exit_code == 0
    assert KEY not in result.output
    assert len(requests) == 6
    for request in requests:
        assert str(request.url) == base.rstrip("/") + "/chat/completions"
        assert request.headers["authorization"] == f"Bearer {KEY}"
        data = json.loads(request.content)
        assert data["thinking"] == {"type": "disabled"}
        assert data["max_tokens"] == 80
        assert data["tools"]
        assert "max_completion_tokens" not in data
        assert "parallel_tool_calls" not in data
        assert KEY not in request.content.decode()
    report = report_from(tmp_path)
    assert report.manifest.agent_override.model.provider == "deepseek_non_thinking"


@pytest.mark.parametrize(
    "base",
    [
        "https://api.deepseek.com.example.test",
        "https://api.deepseek.com:8443",
        "https://api.deepseek.com/other",
        "https://api.deepseek.com@other.example.test",
        "https://example.test/v1",
    ],
)
def test_deepseek_key_not_forwarded_to_other_endpoints(tmp_path, monkeypatch, base):
    monkeypatch.setenv("AGENTAEGIS_BASE_URL", base)
    monkeypatch.setenv("DEEPSEEK_API_KEY", KEY)
    monkeypatch.delenv("AGENTAEGIS_API_KEY")

    def unexpected(*args, **kwargs):
        pytest.fail("the provider credential must never be sent to this address")

    monkeypatch.setattr(httpx.Client, "send", unexpected)
    result = evaluate(tmp_path, "--agent", "llm", "--model", "deepseek-flash")
    assert result.exit_code == 2
    assert KEY not in result.output
    assert not (tmp_path / "reports").exists()


def test_judge_requires_explicit_model_mode(tmp_path):
    assert evaluate(tmp_path, "--judge", "model").exit_code == 2
    assert evaluate(tmp_path, "--agent", "llm", "--judge", "typo").exit_code == 2
    assert not (tmp_path / "reports").exists()
