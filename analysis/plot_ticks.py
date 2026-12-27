"""Independent, readable numeric ticks for Plotly axes."""
import math


def independent_ticks(values, suffix=""):
    numbers = []
    for value in values:
        try:
            number = float(value)
            if math.isfinite(number):
                numbers.append(number)
        except (TypeError, ValueError):
            continue
    if not numbers:
        return {"tickmode": "auto", "nticks": 6, "ticksuffix": suffix}
    low, high = min(numbers), max(numbers)
    span = high - low or abs(high) or 1
    raw = span / 5
    power = 10 ** math.floor(math.log10(raw))
    large = max(abs(low), abs(high)) >= 100
    steps = (1, 2, 5, 10) if large else (1, 2, 2.5, 5, 10)
    step = next(multiplier * power for multiplier in steps if multiplier * power >= raw)
    if large:
        step = max(1, math.ceil(step))
        fmt = ",.0f"
    else:
        exponent = math.floor(math.log10(step))
        decimals = min(4, max(0, -exponent + (1 if step / 10 ** exponent == 2.5 else 0)))
        fmt = f",.{decimals}f"
    return {"tickmode": "linear", "tick0": 0, "dtick": step, "tickformat": fmt, "ticksuffix": suffix}
