"""Lucy reaching Anthropic through Render's managed OIDC instead of a long-lived key.

Only fakes: a made-up identity token in a temporary file and made-up ids. No exchange runs.
"""

from __future__ import annotations

import pytest

from selecta import flags
from selecta.ai import federation

IDS = {
    "ANTHROPIC_FEDERATION_RULE_ID": "fdrl_test",
    "ANTHROPIC_ORGANIZATION_ID": "00000000-0000-0000-0000-000000000000",
    "ANTHROPIC_SERVICE_ACCOUNT_ID": "svac_test",
}


@pytest.fixture
def federated(monkeypatch, tmp_path):
    token = tmp_path / "token"
    token.write_text("not-a-real-jwt", encoding="utf-8")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_WORKSPACE_ID", raising=False)
    for name, value in IDS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ANTHROPIC_IDENTITY_TOKEN_FILE", str(token))
    flags.use(None)
    yield token
    flags.use(None)


def test_federation_needs_every_id_and_a_token():
    assert federation.ready({**IDS, "ANTHROPIC_IDENTITY_TOKEN_FILE": "/run/token"})
    assert federation.ready({**IDS, "ANTHROPIC_IDENTITY_TOKEN": "jwt"})
    assert not federation.ready(IDS)
    for name in IDS:
        partial = {k: v for k, v in IDS.items() if k != name}
        assert not federation.ready({**partial, "ANTHROPIC_IDENTITY_TOKEN_FILE": "/run/token"})


def test_the_flag_switches_federation_off(federated):
    assert federation.ready()
    flags.use("-lucy.oidc")
    assert not federation.ready()
    assert federation.secret(federation.KEY_REF, lambda ref: None) is None


def test_a_set_key_still_wins(federated):
    assert federation.secret(federation.KEY_REF, lambda ref: "test-key-not-real") == \
        "test-key-not-real"
    assert federation.secret(federation.KEY_REF, lambda ref: None) == federation.FEDERATED
    # another provider's reference never federates with Anthropic
    assert federation.secret("env:OPENAI_API_KEY", lambda ref: None) is None
    assert federation.secret(None, lambda ref: None) is None


def test_no_key_and_no_federation_is_still_missing(monkeypatch):
    for name in (*IDS, "ANTHROPIC_IDENTITY_TOKEN_FILE", "ANTHROPIC_IDENTITY_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert federation.secret(federation.KEY_REF, lambda ref: None) is None


def test_a_federated_provider_builds_a_client_with_no_key(federated, monkeypatch):
    from selecta.lucy.providers import AnthropicProvider

    monkeypatch.setenv("ANTHROPIC_WORKSPACE_ID", "wrkspc_test")
    provider = AnthropicProvider(federation.FEDERATED, "claude-haiku-5-5", None, 256)
    assert provider.client.api_key is None
    assert "anthropic-workspace-id" not in provider.client.default_headers
    assert federation.FEDERATED not in str(provider.client.auth_headers)
    keyed = AnthropicProvider("test-key-not-real", "claude-haiku-5-5", None, 256)
    assert keyed.client.api_key == "test-key-not-real"
    assert keyed.client.default_headers.get("anthropic-workspace-id") == "wrkspc_test"


def test_the_gateway_hands_lucy_the_federated_stand_in(federated):
    from selecta.ai import eval_subject
    from selecta.ai.registry import DEFAULT_DEPLOYMENTS

    deployment = next(d for d in DEFAULT_DEPLOYMENTS
                      if d.secret_ref == federation.KEY_REF)
    provider = eval_subject.provider_for(deployment, lambda ref: None)
    assert provider.client.api_key is None


def test_the_system_page_counts_federation_as_the_key(federated, monkeypatch):
    from selecta.admin import console_reads

    assert console_reads._setting_present("ANTHROPIC_API_KEY")
    flags.use("-lucy.oidc")
    assert not console_reads._setting_present("ANTHROPIC_API_KEY")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    assert console_reads._setting_present("ANTHROPIC_API_KEY")
