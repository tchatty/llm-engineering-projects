from unittest.mock import patch

from src.sustainability_rag.impact import (
    extract_impacts,
    extract_value,
    impacts_from_response,
    initialize_ecologits,
    generation_metadata,
    impact_status,
)

from types import SimpleNamespace


def test_extract_value_preserves_range():
    value = extract_value(
        {
            "value": {
                "min": 0.1,
                "max": 0.3,
                "mean": 0.2,
            },
            "unit": "kWh",
        }
    )

    assert value == {
        "unit": "kWh",
        "scalar": None,
        "min": 0.1,
        "max": 0.3,
        "mean": 0.2,
    }


def test_extract_value_preserves_scalar():
    value = extract_value(
        {
            "value": 0.25,
            "unit": "kWh",
        }
    )

    assert value == {
        "unit": "kWh",
        "scalar": 0.25,
        "min": None,
        "max": None,
        "mean": None,
    }


def test_extract_value_does_not_convert_missing_to_zero():
    assert extract_value(None) is None
    assert extract_value({}) is None
    assert extract_value({"value": None, "unit": "kWh"}) is None


def test_extract_value_rejects_boolean_as_number():
    assert extract_value({"value": False, "unit": "kWh"}) is None


def test_extract_impacts_preserves_phases_and_warnings():
    raw = {
        "energy": {
            "value": {"min": 0.1, "max": 0.2},
            "unit": "kWh",
        },
        "usage": {
            "energy": {
                "value": {"min": 0.08, "max": 0.16},
                "unit": "kWh",
            }
        },
        "embodied": {
            "energy": {
                "value": {"min": 0.02, "max": 0.04},
                "unit": "kWh",
            }
        },
        "warnings": [
            {
                "code": "model-architecture",
                "message": "Architecture information is estimated.",
            }
        ],
        "errors": [],
    }

    impacts = extract_impacts(raw)

    assert impacts["criteria"]["energy"]["total"]["min"] == 0.1
    assert impacts["criteria"]["energy"]["usage"]["min"] == 0.08
    assert impacts["criteria"]["energy"]["embodied"]["min"] == 0.02
    assert impacts["criteria"]["gwp"]["total"] is None
    assert impacts["phases_present"] == ["usage", "embodied"]
    assert impacts["warnings"][0]["code"] == "model-architecture"
    assert impacts["errors"] == []


def test_impacts_from_response_returns_none_when_unsupported():
    class Response:
        pass

    assert impacts_from_response(Response()) is None


def test_impacts_from_response_accepts_model_dump_object():
    class RawImpacts:
        def model_dump(self):
            return {
                "gwp": {
                    "value": {"min": 1.0, "max": 2.0},
                    "unit": "gCO2eq",
                }
            }

    class Response:
        impacts = RawImpacts()

    impacts = impacts_from_response(Response())

    assert impacts["criteria"]["gwp"]["total"]["min"] == 1.0
    assert impacts["criteria"]["gwp"]["total"]["max"] == 2.0


def test_initialize_ecologits_runs_only_once():
    initialize_ecologits.cache_clear()

    with (
        patch("ecologits.EcoLogits.init") as mock_init,
        patch(
            "src.sustainability_rag.impact.version",
            return_value="0.11.3",
        ),
    ):
        first = initialize_ecologits()
        second = initialize_ecologits()

    assert first == "0.11.3"
    assert second == "0.11.3"
    mock_init.assert_called_once_with(
        providers=["google_genai", "openai"]
    )

    initialize_ecologits.cache_clear()

def test_impact_status_distinguishes_supported_results():
    assert impact_status(None) == "unsupported"

    assert impact_status(
        {
            "errors": [],
        }
    ) == "complete"

    assert impact_status(
        {
            "errors": [
                {
                    "code": "missing-data",
                    "message": "Some impact data is unavailable.",
                }
            ],
        }
    ) == "partial"


def test_generation_metadata_normalizes_gemini_response():
    response = SimpleNamespace(
        model_version="gemini-3.5-flash-lite",
        usage_metadata=SimpleNamespace(
            prompt_token_count=200,
            cached_content_token_count=20,
            candidates_token_count=100,
            thoughts_token_count=10,
        ),
        impacts=None,
    )

    metadata = generation_metadata(
        response=response,
        provider="gemini",
        latency_seconds=1.25,
        ecologits_version="0.11.3",
    )

    assert metadata["provider"] == "gemini"
    assert metadata["model"] == "gemini-3.5-flash-lite"
    assert metadata["input_tokens"] == 200
    assert metadata["cached_input_tokens"] == 20
    assert metadata["output_tokens"] == 100
    assert metadata["thinking_tokens"] == 10
    assert metadata["latency_seconds"] == 1.25
    assert metadata["impact_status"] == "unsupported"
    assert metadata["ecologits_version"] == "0.11.3"


def test_generation_metadata_normalizes_openai_response():
    response = SimpleNamespace(
        model="gpt-4o-mini-2024-07-18",
        usage=SimpleNamespace(
            prompt_tokens=300,
            completion_tokens=120,
            prompt_tokens_details=SimpleNamespace(
                cached_tokens=50,
            ),
        ),
        impacts=None,
    )

    metadata = generation_metadata(
        response=response,
        provider="openai",
        latency_seconds=2.5,
        ecologits_version="0.11.3",
    )

    assert metadata["provider"] == "openai"
    assert metadata["model"] == "gpt-4o-mini-2024-07-18"
    assert metadata["input_tokens"] == 300
    assert metadata["cached_input_tokens"] == 50
    assert metadata["output_tokens"] == 120
    assert metadata["thinking_tokens"] is None
    assert metadata["latency_seconds"] == 2.5
    assert metadata["impact_status"] == "unsupported"


def test_generation_metadata_handles_missing_usage():
    response = SimpleNamespace(
        model="gpt-4o-mini",
        usage=None,
        impacts=None,
    )

    metadata = generation_metadata(
        response=response,
        provider="openai",
        latency_seconds=1.0,
        ecologits_version=None,
    )

    assert metadata["model"] == "gpt-4o-mini"
    assert metadata["input_tokens"] is None
    assert metadata["output_tokens"] is None
    assert metadata["impact_status"] == "unsupported"