"""Privacy classification rules and provider routing (no network)."""

from __future__ import annotations

import pytest

from airag import privacy
from airag.providers.base import ProviderConfig
from airag.providers.registry import RoutingError, RoutingPolicy


def _sim(pid: str, locality: str, approved: list[str], **cfg: object) -> ProviderConfig:
    return ProviderConfig(id=pid, kind="simulated", display_name=pid, locality=locality,
                          approved_classifications=approved, config=dict(cfg))


def test_most_restrictive_ordering() -> None:
    assert privacy.most_restrictive(["public", "private"]) == "private"
    assert privacy.most_restrictive(["sensitive", "private", None]) == "sensitive"
    assert privacy.most_restrictive(["local_only", "public"]) == "local_only"
    assert privacy.most_restrictive([]) == "public"


def test_local_only_requires_local_locality() -> None:
    with pytest.raises(privacy.ClassificationError):
        privacy.validate_approvals(["local_only"], "cloud")
    assert privacy.validate_approvals(["local_only", "public"], "local") == ["public", "local_only"]
    assert not privacy.provider_allows(["local_only"], "worker_pool", "local_only")


def test_approvals_are_explicit_not_hierarchical() -> None:
    # Approval for "sensitive" does not implicitly approve anything else.
    assert privacy.provider_allows(["sensitive"], "cloud", "sensitive")
    assert not privacy.provider_allows(["sensitive"], "cloud", "public")


def test_invalid_classification_rejected() -> None:
    with pytest.raises(privacy.ClassificationError):
        privacy.validate_classification("secret")


def test_route_never_uses_unapproved_fallback(ctx) -> None:
    reg = ctx.providers
    reg.upsert(_sim("cloud-a", "cloud", ["public"]))
    reg.upsert(_sim("local-a", "local", ["public", "private", "sensitive", "local_only"]))
    # Selected local provider with a cloud fallback: for private data, the cloud fallback is skipped.
    cands = reg.route("private", RoutingPolicy(provider_id="local-a", fallbacks=["cloud-a"]))
    assert [c.provider.id for c in cands] == ["local-a"]
    # Public data may use both, in the stated order.
    cands = reg.route("public", RoutingPolicy(provider_id="local-a", fallbacks=["cloud-a"]))
    assert [c.provider.id for c in cands] == ["local-a", "cloud-a"]


def test_route_errors_with_reasons_when_nothing_eligible(ctx) -> None:
    reg = ctx.providers
    reg.upsert(_sim("cloud-a", "cloud", ["public"]))
    with pytest.raises(RoutingError) as ei:
        reg.route("sensitive", RoutingPolicy(provider_id="cloud-a"))
    assert "not approved" in ei.value.reasons["cloud-a"]


def test_no_implicit_auto_routing(ctx) -> None:
    # Without an explicit provider, fallbacks or allow_auto, nothing is chosen silently.
    with pytest.raises(RoutingError):
        ctx.providers.route("public", RoutingPolicy())


def test_local_only_policy_excludes_remote(ctx) -> None:
    reg = ctx.providers
    reg.upsert(_sim("cloud-a", "cloud", ["public"]))
    with pytest.raises(RoutingError) as ei:
        reg.route("public", RoutingPolicy(provider_id="cloud-a", local_only=True))
    assert "local-only" in ei.value.reasons["cloud-a"]


def test_disabled_provider_not_routed(ctx) -> None:
    cfg = _sim("x", "local", ["public"])
    cfg.enabled = False
    ctx.providers.upsert(cfg)
    with pytest.raises(RoutingError):
        ctx.providers.route("public", RoutingPolicy(provider_id="x"))


def test_capability_requirement(ctx) -> None:
    ctx.providers.upsert(_sim("x", "local", ["public"]))
    with pytest.raises(RoutingError) as ei:
        ctx.providers.route("public", RoutingPolicy(provider_id="x", require=["nonexistent_capability"]))
    assert "capability" in ei.value.reasons["x"]


def test_daily_limit_blocks_routing(ctx) -> None:
    ctx.providers.upsert(_sim("x", "local", ["public"], daily_request_limit=1))
    ctx.providers.record_result("x", True)
    with pytest.raises(RoutingError) as ei:
        ctx.providers.route("public", RoutingPolicy(provider_id="x"))
    assert "daily" in ei.value.reasons["x"]


def test_circuit_breaker_opens_after_failures(ctx) -> None:
    from airag.providers.base import ErrorCode, ProviderError

    ctx.providers.upsert(_sim("x", "local", ["public"]))
    for _ in range(3):
        ctx.providers.record_result("x", False, error=ProviderError(ErrorCode.UNAVAILABLE, "down"))
    with pytest.raises(RoutingError) as ei:
        ctx.providers.route("public", RoutingPolicy(provider_id="x"))
    assert "temporarily unavailable" in ei.value.reasons["x"]
