"""Decodes raw CAN signal values: unsigned scaling and two's-complement signed fields."""


def signed(raw: int, bits: int) -> int:
    """Two's-complement value of a raw field `bits` wide."""
    if not 0 <= raw < (1 << bits):
        raise ValueError(f"raw value does not fit in {bits} bits")
    return raw & ((1 << (bits - 1)) - 1)


def scaled(raw: int, factor: float, offset: float) -> float:
    return raw * factor + offset
