from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("setup_cloud", ROOT / "setup_cloud.py")
assert SPEC and SPEC.loader
setup_cloud = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = setup_cloud
SPEC.loader.exec_module(setup_cloud)


def test_inventory_names_are_unique_and_cover_launch_credentials():
    names = [item.name for item in setup_cloud.SETTINGS]
    assert len(names) == len(set(names))
    assert {
        "ANTHROPIC_API_KEY",
        "SELECTA_DATABASE_URL",
        "SELECTA_WORKOS_API_KEY",
        "SELECTA_STRIPE_SECRET_KEY",
        "SELECTA_R2_SECRET_ACCESS_KEY",
        "SELECTA_WORKER_BOOTSTRAP_TOKEN",
        "VITE_SELECTA_API_ORIGIN",
        "RENDER_API_KEY",
    } <= set(names)


def test_vite_settings_are_never_marked_secret():
    assert all(not item.secret for item in setup_cloud.SETTINGS if item.name.startswith("VITE_"))


def test_vault_round_trip_with_isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SELECTA_SETUP_HOME", str(tmp_path))
    values = {"ANTHROPIC_API_KEY": "secret", "VITE_WORKOS_CLIENT_ID": "client_1"}
    setup_cloud.save_values("staging", values)
    assert setup_cloud.load_values("staging") == values
    if setup_cloud.os.name != "nt":
        assert setup_cloud.vault_path("staging").stat().st_mode & 0o777 == 0o600


def test_dotenv_quote_escapes_multiline_values():
    assert setup_cloud.dotenv_quote('a"b\\c\nd') == '"a\\"b\\\\c\\nd"'


def test_every_group_has_an_acquisition_guide():
    assert {item.group for item in setup_cloud.SETTINGS} == set(setup_cloud.SETUP_GUIDES)


def test_every_setting_has_field_level_instructions():
    names = {item.name for item in setup_cloud.SETTINGS}
    assert set(setup_cloud.FIELD_GUIDES) == names
    assert all(setup_cloud.FIELD_GUIDES[name] for name in names)


def test_workos_guide_explains_issuer_and_audience_source():
    guide = setup_cloud.SETUP_GUIDES["WorkOS"][1]
    # the issuer is WorkOS's per-client address, and a token is tied to the application by its
    # client_id claim (37bee97b); the guide used to send the reader to the discovery document
    assert "https://api.workos.com/user_management/<client_id>" in guide
    assert "client_id claim" in guide
    assert "client ID" in guide


def test_values_for_domain_uses_consistent_production_and_staging_hosts():
    production = setup_cloud.values_for_domain("selectadj.app", "production")
    staging = setup_cloud.values_for_domain("selectadj.app", "staging")
    assert production["SELECTA_ALLOWED_ORIGINS"] == "https://app.selectadj.app"
    assert production["VITE_SELECTA_API_ORIGIN"] == "https://api.selectadj.app"
    assert production["VITE_WORKOS_API_HOSTNAME"] == "auth.selectadj.app"
    assert staging["SELECTA_ALLOWED_ORIGINS"] == "https://app.staging.selectadj.app"
    assert staging["SELECTA_WORKER_GATEWAY_URL"] == "https://gateway.staging.selectadj.app"


def test_values_for_domain_rejects_urls():
    try:
        setup_cloud.values_for_domain("https://selectadj.app", "production")
    except ValueError:
        pass
    else:
        raise AssertionError("a URL must not be accepted as an apex domain")


def test_fill_known_values_preserves_existing_and_copies_workos_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SELECTA_SETUP_HOME", str(tmp_path))
    setup_cloud.save_values(
        "staging",
        {
            "SELECTA_WORKOS_CLIENT_ID": "client_staging",
            "SELECTA_ROOMS_PEPPER": "keep-me",
        },
    )
    setup_cloud.fill_known_values("resend", "SelectaDJ <mail@selectadj.app>")
    staging = setup_cloud.load_values("staging")
    production = setup_cloud.load_values("production")
    assert staging["SELECTA_ROOMS_PEPPER"] == "keep-me"
    assert staging["VITE_WORKOS_CLIENT_ID"] == "client_staging"
    assert staging["SELECTA_R2_BUCKET_ORIGINALS"] == "selecta-staging-originals"
    assert production["SELECTA_R2_BUCKET_ORIGINALS"] == "selecta-production-originals"
    assert production["SELECTA_EMAIL_PROVIDER"] == "resend"
    assert production["SELECTA_EMAIL_FROM"] == "SelectaDJ <mail@selectadj.app>"
    generated = {item.name for item in setup_cloud.SETTINGS if item.generated}
    assert generated <= staging.keys()
    assert generated <= production.keys()


def test_stripe_test_catalog_matches_the_accepted_adr_prices():
    assert setup_cloud.STRIPE_TEST_CATALOG["standard"]["prices"] == {
        "month": 699,
        "year": 5900,
    }
    assert setup_cloud.STRIPE_TEST_CATALOG["premium"]["prices"] == {
        "month": 1299,
        "year": 10900,
    }


def test_stripe_business_catalog_matches_the_accepted_adr_prices():
    assert setup_cloud.STRIPE_BUSINESS_TEST_CATALOG["business_venue"]["prices"] == {
        "month": 7900,
        "year": 79000,
    }
    assert setup_cloud.STRIPE_BUSINESS_TEST_CATALOG["business_extra_zone"]["prices"] == {
        "month": 2500,
        "year": 25000,
    }
    assert setup_cloud.STRIPE_BUSINESS_TEST_CATALOG["business_extra_seat"]["prices"] == {
        "month": 500,
        "year": 5000,
    }
    assert len(setup_cloud.STRIPE_REQUIRED_WEBHOOK_EVENTS) == 12


def test_checklist_hides_configured_names_by_default(capsys):
    setup_cloud.checklist("staging", {"ANTHROPIC_API_KEY": "never print me"})
    output = capsys.readouterr().out
    assert "ANTHROPIC_API_KEY" not in output
    assert "never print me" not in output
    assert "Get it from:" in output


def test_the_consent_version_guide_names_the_version_the_billing_chapter_registers():
    guide = " ".join(setup_cloud.FIELD_GUIDES["SELECTA_CHECKOUT_CONSENT_VERSION"])
    chapter = (ROOT / "docs" / "saas" / "08-billing.md").read_text(encoding="utf-8")
    assert "uk-consumer-checkout-2026-11-20-v1" in guide
    assert "uk-consumer-checkout-2026-11-20-v1" in chapter
    assert "consumer-terms-2026-11-v1" not in guide


def test_the_stripe_guide_says_which_two_things_only_the_dashboard_can_do():
    guide = setup_cloud.SETUP_GUIDES["Stripe"][1]
    assert "Send emails about upcoming renewals" in guide
    assert "Upcoming renewal events" in guide
    assert "monthly and yearly" in guide
    assert "--provision-stripe-portal-test" in guide
    portal = " ".join(setup_cloud.FIELD_GUIDES["SELECTA_STRIPE_PORTAL_CONFIGURATION"])
    assert "--provision-stripe-portal-test" in portal
    assert "SELECTA_STRIPE_PORTAL_PAUSE_MONTHS" in portal


def test_the_test_portal_is_made_from_the_same_code_as_the_cli_and_its_id_is_saved(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("SELECTA_SETUP_HOME", str(tmp_path))
    monkeypatch.delenv("SELECTA_STRIPE_PORTAL_PAUSE_MONTHS", raising=False)
    prices = {"price_b": {"plan": "premium"}, "price_a": {"plan": "standard"}}
    setup_cloud.save_values("staging", {
        "SELECTA_STRIPE_SECRET_KEY": "sk_test_wizard",
        "SELECTA_STRIPE_PRICES": setup_cloud.json.dumps(prices),
        "SELECTA_EMAIL_SITE_URL": "https://app.staging.selectadj.app",
    })
    calls = []

    def fake_request(key, method, path, fields=None, *, idempotency_key=None):
        calls.append((method, path, dict(fields or {}), idempotency_key))
        assert key == "sk_test_wizard"
        if path.startswith("/v1/prices/"):
            return {"product": "prod_" + path.rsplit("_", 1)[-1]}
        if method == "GET":
            return {"data": []}
        if any(name.startswith("features[subscription_pause]") for name in fields):
            # an account whose API version does not know the pause yet
            raise RuntimeError('Stripe API returned HTTP 400: {"error": {"param": "features"}}')
        return {"id": "bpc_test_1"}

    monkeypatch.setattr(setup_cloud, "stripe_request", fake_request)

    assert setup_cloud.provision_stripe_test_portal() == "bpc_test_1"

    saved = setup_cloud.load_values("staging")
    assert saved["SELECTA_STRIPE_PORTAL_CONFIGURATION"] == "bpc_test_1"
    posts = [call for call in calls if call[0] == "POST"]
    assert [path for _, path, _, _ in posts] == ["/v1/billing_portal/configurations"] * 2
    sent = posts[-1][2]
    assert sent["features[subscription_cancel][mode]"] == "at_period_end"
    assert sent["default_return_url"] == "https://app.staging.selectadj.app/account/billing"
    assert sent["features[subscription_update][products][0][prices][0]"] == "price_a"
    assert all(key for _, _, _, key in posts)
    output = capsys.readouterr().out
    assert "Stripe refused the setting for pause" in output
    assert "sk_test_wizard" not in output


def test_the_test_portal_refuses_a_live_key_and_a_vault_without_prices(tmp_path, monkeypatch):
    monkeypatch.setenv("SELECTA_SETUP_HOME", str(tmp_path))
    setup_cloud.save_values("staging", {"SELECTA_STRIPE_SECRET_KEY": "sk_live_never"})
    try:
        setup_cloud.provision_stripe_test_portal()
    except ValueError as problem:
        assert "live keys are refused" in str(problem)
    else:
        raise AssertionError("a live key was accepted")
    setup_cloud.save_values("staging", {"SELECTA_STRIPE_SECRET_KEY": "sk_test_wizard"})
    try:
        setup_cloud.provision_stripe_test_portal()
    except ValueError as problem:
        assert "--provision-stripe-test first" in str(problem)
    else:
        raise AssertionError("a vault without prices was accepted")


def _stripe_with(existing_prices, calls):
    """A fake `stripe_request` holding one product per plan and `existing_prices`."""

    def fake_request(key, method, path, fields=None, *, idempotency_key=None):
        calls.append((method, path, dict(fields or {}), idempotency_key))
        assert key == "sk_test_wizard"
        if method == "GET" and path == "/v1/products":
            return {"data": [
                {"id": f"prod_{plan}", "metadata": {"selecta_plan": plan, "plan_version": "1"}}
                for plan in ("standard", "premium")
            ]}
        if method == "GET" and path == "/v1/prices":
            return {"data": [dict(item) for item in existing_prices
                             if item["product"] == fields["product"]]}
        if method == "POST" and path == "/v1/prices":
            return {"id": f"price_new_{len(calls)}", **fields}
        if method == "POST" and path.startswith("/v1/prices/"):
            return {"id": path.rsplit("/", 1)[-1], **fields}
        raise AssertionError(f"unexpected Stripe call {method} {path}")

    return fake_request


def test_new_consumer_test_prices_are_created_saying_vat_is_included(tmp_path, monkeypatch):
    monkeypatch.setenv("SELECTA_SETUP_HOME", str(tmp_path))
    setup_cloud.save_values("staging", {"SELECTA_STRIPE_SECRET_KEY": "sk_test_wizard"})
    calls = []
    monkeypatch.setattr(setup_cloud, "stripe_request", _stripe_with([], calls))

    price_map = setup_cloud.provision_stripe_test_catalog()

    created = [call for call in calls if call[0] == "POST" and call[1] == "/v1/prices"]
    assert len(created) == len(price_map) == 4
    assert {fields["tax_behavior"] for _, _, fields, _ in created} == {"inclusive"}
    # not the key the earlier, tax-unspecified request used: Stripe refuses a key reused with
    # different fields
    assert all(key.endswith("-v1-inclusive") for _, _, _, key in created)
    # a price made inclusive needs no second call
    assert not [call for call in calls if call[1].startswith("/v1/prices/")]


def test_an_existing_test_price_is_set_to_vat_included_where_stripe_still_allows_it(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("SELECTA_SETUP_HOME", str(tmp_path))
    setup_cloud.save_values("staging", {"SELECTA_STRIPE_SECRET_KEY": "sk_test_wizard"})
    behaviours = {("standard", "month"): "unspecified", ("standard", "year"): "inclusive",
                  ("premium", "month"): "exclusive", ("premium", "year"): "unspecified"}
    existing = [
        {"id": f"price_{plan}_{interval}", "product": f"prod_{plan}", "currency": "gbp",
         "unit_amount": setup_cloud.STRIPE_TEST_CATALOG[plan]["prices"][interval],
         "recurring": {"interval": interval}, "tax_behavior": behaviour}
        for (plan, interval), behaviour in behaviours.items()
    ]
    calls = []
    monkeypatch.setattr(setup_cloud, "stripe_request", _stripe_with(existing, calls))

    price_map = setup_cloud.provision_stripe_test_catalog()

    assert set(price_map) == {item["id"] for item in existing}  # all four reused
    updates = [(path, fields) for method, path, fields, _ in calls
               if method == "POST" and path.startswith("/v1/prices/")]
    # only the two that still say unspecified: Stripe lets that be set once, and never changed
    assert sorted(updates) == [
        ("/v1/prices/price_premium_year", {"tax_behavior": "inclusive"}),
        ("/v1/prices/price_standard_month", {"tax_behavior": "inclusive"}),
    ]
    output = capsys.readouterr().out
    assert "premium month says tax is exclusive and Stripe does not let that change" in output
    assert "sk_test_wizard" not in output
