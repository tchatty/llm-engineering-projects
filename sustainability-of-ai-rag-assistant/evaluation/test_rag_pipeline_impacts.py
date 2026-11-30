from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.sustainability_rag import rag_pipeline

def test_generate_gemini_returns_text_and_metadata(monkeypatch):
    raw_response = SimpleNamespace(
        text="A grounded Gemini answer.",
        model_version="gemini-3.5-flash-lite",
        usage_metadata=SimpleNamespace(
            prompt_token_count=240,
            cached_content_token_count=20,
            candidates_token_count=90,
            thoughts_token_count=5,
        ),
        impacts=None,
    )

    generate_content = Mock(return_value=raw_response)
    fake_client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=generate_content,
        )
    )

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        "google.genai.Client",
        lambda api_key: fake_client,
    )

    result = rag_pipeline._generate_gemini(
        [
            {
                "role": "system",
                "content": "System instructions",
            },
            {
                "role": "user",
                "content": "Grounded question and context",
            },
        ],
        ecologits_version="0.11.3",
    )

    assert result["text"] == "A grounded Gemini answer."
    assert result["metadata"]["provider"] == "gemini"
    assert result["metadata"]["model"] == "gemini-3.5-flash-lite"
    assert result["metadata"]["input_tokens"] == 240
    assert result["metadata"]["cached_input_tokens"] == 20
    assert result["metadata"]["output_tokens"] == 90
    assert result["metadata"]["thinking_tokens"] == 5
    assert result["metadata"]["impact_status"] == "unsupported"
    assert result["metadata"]["ecologits_version"] == "0.11.3"
    assert result["metadata"]["latency_seconds"] >= 0

    generate_content.assert_called_once()

def test_generate_openai_returns_metadata_and_impacts(monkeypatch):
    raw_impacts = {
        "energy": {
            "value": {
                "min": 0.001,
                "max": 0.002,
            },
            "unit": "kWh",
        },
        "gwp": {
            "value": {
                "min": 0.4,
                "max": 0.8,
            },
            "unit": "gCO2eq",
        },
        "usage": {
            "energy": {
                "value": {
                    "min": 0.0008,
                    "max": 0.0016,
                },
                "unit": "kWh",
            },
        },
        "embodied": {
            "energy": {
                "value": {
                    "min": 0.0002,
                    "max": 0.0004,
                },
                "unit": "kWh",
            },
        },
        "warnings": [],
        "errors": [],
    }

    raw_response = SimpleNamespace(
        model="gpt-4o-mini-2024-07-18",
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content="A grounded OpenAI answer.",
                )
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=310,
            completion_tokens=110,
            prompt_tokens_details=SimpleNamespace(
                cached_tokens=40,
            ),
        ),
        impacts=raw_impacts,
    )

    create = Mock(return_value=raw_response)
    fake_client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=create,
            )
        )
    )

    monkeypatch.setitem(
        rag_pipeline.clients,
        "openai",
        fake_client,
    )

    result = rag_pipeline._generate_chat(
        "openai",
        [
            {
                "role": "system",
                "content": "System instructions",
            },
            {
                "role": "user",
                "content": "Grounded question and context",
            },
        ],
        ecologits_version="0.11.3",
    )

    assert result["text"] == "A grounded OpenAI answer."
    assert result["metadata"]["provider"] == "openai"
    assert result["metadata"]["model"] == "gpt-4o-mini-2024-07-18"
    assert result["metadata"]["input_tokens"] == 310
    assert result["metadata"]["cached_input_tokens"] == 40
    assert result["metadata"]["output_tokens"] == 110
    assert result["metadata"]["impact_status"] == "complete"

    impacts = result["metadata"]["impacts"]

    assert impacts["criteria"]["energy"]["total"]["min"] == 0.001
    assert impacts["criteria"]["energy"]["total"]["max"] == 0.002
    assert impacts["criteria"]["gwp"]["total"]["min"] == 0.4
    assert impacts["phases_present"] == [
        "usage",
        "embodied",
    ]

    create.assert_called_once()

def test_generate_text_continues_when_ecologits_initialization_fails(
    monkeypatch,
):
    monkeypatch.setattr(
        rag_pipeline,
        "_initialize_impact_estimation",
        lambda: None,
    )

    provider_generate = Mock(
        return_value={
            "text": "Grounded answer without an impact estimate.",
            "metadata": {
                "provider": "gemini",
                "model": "gemini-3.5-flash-lite",
                "input_tokens": 100,
                "cached_input_tokens": None,
                "output_tokens": 50,
                "thinking_tokens": None,
                "latency_seconds": 1.0,
                "impacts": None,
                "impact_status": "unsupported",
                "ecologits_version": None,
            },
        }
    )

    monkeypatch.setattr(
        rag_pipeline,
        "_generate_gemini",
        provider_generate,
    )

    result = rag_pipeline.generate_text(
        "gemini",
        [
            {
                "role": "system",
                "content": "System instructions",
            },
            {
                "role": "user",
                "content": "Question and context",
            },
        ],
    )

    assert result["text"] == (
        "Grounded answer without an impact estimate."
    )
    assert result["metadata"]["impacts"] is None
    assert result["metadata"]["impact_status"] == "unsupported"
    assert result["metadata"]["ecologits_version"] is None

    provider_generate.assert_called_once()

def test_answer_question_includes_generation_metadata(monkeypatch):
    retrieved_chunk = {
        "source_id": "S1",
        "source": "Example source",
        "section": "Energy use",
        "content": "AI inference consumes electricity.",
    }

    retrieved_results = [
        (
            retrieved_chunk,
            0.91,
        )
    ]

    monkeypatch.setattr(
        rag_pipeline,
        "retrieve_relevant_chunks",
        lambda **kwargs: retrieved_results,
    )

    monkeypatch.setattr(
        rag_pipeline,
        "build_context",
        lambda results: (
            "[S1] AI inference consumes electricity."
        ),
    )

    generation = {
        "text": "Inference impacts depend on electricity use [S1].",
        "metadata": {
            "provider": "gemini",
            "model": "gemini-3.5-flash-lite",
            "input_tokens": 220,
            "cached_input_tokens": 0,
            "output_tokens": 80,
            "thinking_tokens": None,
            "latency_seconds": 1.4,
            "impacts": {
                "criteria": {
                    "energy": {
                        "total": {
                            "unit": "kWh",
                            "scalar": None,
                            "min": 0.001,
                            "max": 0.002,
                            "mean": None,
                        },
                        "usage": None,
                        "embodied": None,
                    },
                },
                "phases_present": [],
                "warnings": [],
                "errors": [],
            },
            "impact_status": "complete",
            "ecologits_version": "0.11.3",
        },
    }

    generate = Mock(return_value=generation)

    monkeypatch.setattr(
        rag_pipeline,
        "generate_text",
        generate,
    )

    response = rag_pipeline.answer_question(
        question="What affects AI inference impacts?",
        content_chunks=[retrieved_chunk],
        embeddings=object(),
        provider="gemini",
    )

    assert response["answer"] == (
        "Inference impacts depend on electricity use [S1]."
    )
    assert response["provider"] == "gemini"
    assert response["model"] == "gemini-3.5-flash-lite"

    assert response["usage"] == {
        "input_tokens": 220,
        "cached_input_tokens": 0,
        "output_tokens": 80,
        "thinking_tokens": None,
    }

    assert response["latency_seconds"] == 1.4
    assert response["impact_status"] == "complete"
    assert response["ecologits_version"] == "0.11.3"
    assert response["impacts"] is generation["metadata"]["impacts"]

    assert response["source_map"]["S1"]["sections"] == [
        "Energy use",
    ]
    assert response["retrieved_chunks"] == retrieved_results

    generate.assert_called_once()