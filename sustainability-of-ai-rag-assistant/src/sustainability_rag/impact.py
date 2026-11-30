"""EcoLogits initialization and impact-result normalization.

This module does not make provider requests. It initializes EcoLogits
instrumentation and converts impact data already attached to provider
responses into an application-owned structure.
"""

from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version


CRITERIA = ("energy", "gwp", "adpe", "pe", "wcf")
PHASES = ("usage", "embodied")

ECOLOGITS_PROVIDERS = {
    "gemini": "google_genai",
    "openai": "openai",
}


@lru_cache(maxsize=1)
def initialize_ecologits():
    """Initialize EcoLogits once for the supported live providers.

    Returns the installed EcoLogits version. Initialization failure should
    be handled by the caller so impact estimation never blocks generation.
    """
    from ecologits import EcoLogits

    EcoLogits.init(
        providers=[
            ECOLOGITS_PROVIDERS["gemini"],
            ECOLOGITS_PROVIDERS["openai"],
        ]
    )

    try:
        return version("ecologits")
    except PackageNotFoundError:
        return None


def extract_value(node):
    """Preserve an EcoLogits scalar or range and its unit.

    Missing or unsupported values remain None and are never converted to zero.
    """
    if not isinstance(node, dict):
        return None

    value = node.get("value")
    result = {
        "unit": node.get("unit"),
        "scalar": None,
        "min": None,
        "max": None,
        "mean": None,
    }

    if isinstance(value, dict) and ("min" in value or "max" in value):
        result.update(
            min=value.get("min"),
            max=value.get("max"),
            mean=value.get("mean"),
        )
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        result["scalar"] = value
    else:
        return None

    return result


def extract_impacts(impacts):
    """Normalize an EcoLogits model-dump dictionary."""
    if not isinstance(impacts, dict):
        return None

    usage = impacts.get("usage") or {}
    embodied = impacts.get("embodied") or {}

    criteria = {
        criterion: {
            "total": extract_value(impacts.get(criterion)),
            "usage": extract_value(usage.get(criterion)),
            "embodied": extract_value(embodied.get(criterion)),
        }
        for criterion in CRITERIA
    }

    return {
        "criteria": criteria,
        "phases_present": [
            phase
            for phase, data in (
                ("usage", usage),
                ("embodied", embodied),
            )
            if data
        ],
        "warnings": [
            {
                "code": warning.get("code"),
                "message": warning.get("message"),
            }
            for warning in impacts.get("warnings") or []
            if isinstance(warning, dict)
        ],
        "errors": [
            {
                "code": error.get("code"),
                "message": error.get("message"),
            }
            for error in impacts.get("errors") or []
            if isinstance(error, dict)
        ],
    }


def impacts_from_response(response):
    """Extract normalized impacts already attached to a provider response."""
    raw_impacts = getattr(response, "impacts", None)

    if raw_impacts is None:
        return None

    native = (
        raw_impacts.model_dump()
        if hasattr(raw_impacts, "model_dump")
        else raw_impacts
    )

    return extract_impacts(native)

def impact_status(impacts):
    """Classify the availability of normalized impact results"""
    if impacts is None:
        return "unsupported"
    if impacts["errors"]:
        return "partial"

    return "complete"

def generation_metadata(
    response,
    provider,
    latency_seconds,
    ecologits_version,
):
    """Normalize provider response metadata for application use."""
    metadata = {
        "provider": provider,
        "model": None,
        "input_tokens": None,
        "cached_input_tokens": None,
        "output_tokens": None,
        "thinking_tokens": None,
        "latency_seconds": latency_seconds,
        "impacts": impacts_from_response(response),
        "impact_status": None,
        "ecologits_version": ecologits_version,
    }

    if provider == "gemini":
        usage = getattr(response, "usage_metadata", None)

        metadata["model"] = getattr(
            response,
            "model_version",
            None,
        )

        if usage is not None:
            metadata["input_tokens"] = getattr(
                usage,
                "prompt_token_count",
                None,
            )
            metadata["cached_input_tokens"] = getattr(
                usage,
                "cached_content_token_count",
                None,
            )
            metadata["output_tokens"] = getattr(
                usage,
                "candidates_token_count",
                None,
            )
            metadata["thinking_tokens"] = getattr(
                usage,
                "thoughts_token_count",
                None,
            )

    elif provider == "openai":
        usage = getattr(response, "usage", None)

        metadata["model"] = getattr(
            response,
            "model",
            None,
        )

        if usage is not None:
            metadata["input_tokens"] = getattr(
                usage,
                "prompt_tokens",
                None,
            )
            metadata["output_tokens"] = getattr(
                usage,
                "completion_tokens",
                None,
            )

            details = getattr(
                usage,
                "prompt_tokens_details",
                None,
            )

            if details is not None:
                metadata["cached_input_tokens"] = getattr(
                    details,
                    "cached_tokens",
                    None,
                )

    metadata["impact_status"] = impact_status(
        metadata["impacts"]
    )

    return metadata