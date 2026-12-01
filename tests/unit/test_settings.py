"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, config]
owner: engine-team
status: active
--- /L9_META ---

Unit tests for engine/config/settings.py — Settings singleton.
Target Coverage: 85%+
"""

from __future__ import annotations

import secrets
from unittest.mock import patch

import pytest

from engine.config.settings import Settings

# ============================================================================
# TEST CLASSES
# ============================================================================


@pytest.mark.unit
class TestSettingsDefaults:
    """Test Settings default values."""

    def test_default_env_is_dev(self) -> None:
        """Default environment is dev."""
        s = Settings()
        assert s.l9_env == "dev"
        assert s.is_development is True
        assert s.is_production is False

    def test_default_neo4j_config(self, monkeypatch) -> None:
        """Neo4j config is set (from defaults or .env)."""
        s = Settings()
        # Accept either default or .env value (Docker uses neo4j, local uses localhost)
        assert s.neo4j_uri in ("bolt://localhost:7687", "bolt://neo4j:7687")
        assert s.neo4j_username == "neo4j"
        assert s.neo4j_pool_size in (50, 20)  # default or .env value

    def test_no_engine_wide_scoring_weights(self) -> None:
        """Scoring weights are the domain's (scoring.dimensions[*].defaultweight); the fixed four-dimension set is retired."""
        for retired in ("w_structural", "w_geo", "w_reinforcement", "w_freshness"):
            assert retired not in Settings.model_fields

    def test_default_temporal_decay(self) -> None:
        """Default causal-attribution half-life is set; industry-specific decays are gone (Stage 2 R10)."""
        s = Settings()
        assert s.decay_transaction_halflife == 180.0
        for removed in ("decay_facility_halflife", "decay_structural_halflife", "geo_decay_km", "community_cross_bias"):
            assert not hasattr(s, removed), removed

    def test_default_kge_config(self) -> None:
        """Default KGE config is disabled."""
        s = Settings()
        assert s.kge_enabled is False
        assert s.kge_embedding_dim == 256
        assert s.kge_confidence_threshold == 0.3

    def test_default_api_config(self) -> None:
        """API config is set (from defaults or .env)."""
        s = Settings()
        assert s.api_port == 8000
        assert s.api_workers == 4
        # cors_origins may be [] (default) or set via .env for local dev
        assert isinstance(s.cors_origins, list)

    def test_no_industry_specific_global_defaults(self) -> None:
        """Stage 2 R10: melt-flow-index / density tolerances and the EMA alpha had no caller and are gone.

        Per-domain tuning belongs in the domain spec (semantic_registry, feedbackloop), not in
        engine-wide settings that encode one vertical's vocabulary.
        """
        s = Settings()
        for removed in (
            "resolution_density_tolerance",
            "resolution_mfi_tolerance",
            "resolution_min_confidence",
            "outcome_ema_alpha",
        ):
            assert not hasattr(s, removed), removed


@pytest.mark.unit
class TestSettingsProductionValidation:
    """Test production secret validation."""

    def test_prod_default_neo4j_password_raises(self) -> None:
        """Production mode with default neo4j_password raises ValueError."""
        with pytest.raises(ValueError, match="neo4j_password must be changed"):
            Settings(
                l9_env="prod", neo4j_password=Settings.model_fields["neo4j_password"].default, api_secret_key="real-key"
            )

    def test_prod_default_api_secret_raises(self) -> None:
        """Production mode with default api_secret_key raises ValueError."""
        with pytest.raises(ValueError, match="api_secret_key must be changed"):
            Settings(l9_env="prod", neo4j_password=secrets.token_hex(16), api_secret_key="change-me-in-production")

    def test_prod_with_real_secrets_passes(self) -> None:
        """Production mode with real secrets passes validation."""
        s = Settings(l9_env="prod", neo4j_password=secrets.token_hex(16), api_secret_key="r3al-k3y!")
        assert s.is_production is True

    def test_dev_with_default_secrets_passes(self) -> None:
        """Dev mode with default secrets passes validation."""
        s = Settings(l9_env="dev")
        assert s.is_development is True


@pytest.mark.unit
class TestSettingsProperties:
    """Test computed properties."""

    def test_is_production_true(self) -> None:
        """is_production returns True for prod."""
        s = Settings(l9_env="prod", neo4j_password="real", api_secret_key="real")
        assert s.is_production is True

    def test_is_development_false_in_prod(self) -> None:
        """is_development returns False for prod."""
        s = Settings(l9_env="prod", neo4j_password="real", api_secret_key="real")
        assert s.is_development is False

    def test_is_development_true_in_dev(self) -> None:
        """is_development returns True for dev."""
        s = Settings(l9_env="dev")
        assert s.is_development is True

    def test_is_production_false_in_staging(self) -> None:
        """is_production returns False for staging."""
        s = Settings(l9_env="staging")
        assert s.is_production is False
        assert s.is_development is False


@pytest.mark.unit
class TestSettingsEnvOverride:
    """Test environment variable overrides."""

    def test_env_override_log_level(self) -> None:
        """LOG_LEVEL env var overrides default."""
        with patch.dict("os.environ", {"LOG_LEVEL": "DEBUG"}):
            s = Settings()
            assert s.log_level == "DEBUG"

    def test_env_override_neo4j_uri(self) -> None:
        """NEO4J_URI env var overrides default."""
        with patch.dict("os.environ", {"NEO4J_URI": "bolt://prod:7687"}):
            s = Settings()
            assert s.neo4j_uri == "bolt://prod:7687"

    def test_env_override_max_results(self) -> None:
        """MAX_RESULTS env var overrides default."""
        with patch.dict("os.environ", {"MAX_RESULTS": "50"}):
            s = Settings()
            assert s.max_results == 50
