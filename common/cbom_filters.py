from typing import Any

# Allowed component.type labels for cryptographic assets (case-insensitive)
INCLUDE_COMPONENT_TYPE_ONLY: list[str] = [
    "cryptographic-asset",
    "cryptographic asset",
    "crypto-assets",
    "crypto asset",
    "crypto-asset",
    "crypto assets",
]


def is_included_component_type(type_value: Any) -> bool:
    """Return True if the provided component type matches allowed labels (case-insensitive)."""
    if type_value is None:
        return False
    val = str(type_value).strip().lower()
    return val in {s.lower() for s in INCLUDE_COMPONENT_TYPE_ONLY}
