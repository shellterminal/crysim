from decimal import Decimal


def calculate_ema(values: list[Decimal], period: int) -> Decimal:
    if not values:
        return Decimal("0")
    multiplier = Decimal("2") / Decimal(period + 1)
    ema = values[0]
    for value in values[1:]:
        ema = (value - ema) * multiplier + ema
    return ema.quantize(Decimal("0.000000000001"))


def calculate_rsi(values: list[Decimal], period: int = 14) -> Decimal:
    if len(values) < period + 1:
        return Decimal("50")
    gains: list[Decimal] = []
    losses: list[Decimal] = []
    for prev, current in zip(values[:-1], values[1:], strict=False):
        delta = current - prev
        gains.append(max(delta, Decimal("0")))
        losses.append(abs(min(delta, Decimal("0"))))
    avg_gain = sum(gains[-period:], Decimal("0")) / Decimal(period)
    avg_loss = sum(losses[-period:], Decimal("0")) / Decimal(period)
    if avg_loss == 0:
        return Decimal("100")
    rs = avg_gain / avg_loss
    rsi = Decimal("100") - (Decimal("100") / (Decimal("1") + rs))
    return rsi.quantize(Decimal("0.000001"))


def calculate_volume_signal(volumes: list[Decimal]) -> Decimal:
    if len(volumes) < 5:
        return Decimal("1")
    recent = volumes[-1]
    baseline = sum(volumes[-5:-1], Decimal("0")) / Decimal("4")
    if baseline == 0:
        return Decimal("1")
    return (recent / baseline).quantize(Decimal("0.000001"))


def infer_regime(ema_fast: Decimal, ema_slow: Decimal, rsi: Decimal) -> str:
    if ema_fast > ema_slow and rsi >= Decimal("55"):
        return "bullish"
    if ema_fast < ema_slow and rsi <= Decimal("45"):
        return "bearish"
    return "neutral"
