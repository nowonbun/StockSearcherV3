"""저장 OHLCV의 결정적 관찰 수치. 네트워크·파일·미래 후행스팬을 사용하지 않는다."""

from __future__ import annotations

import datetime as dt
import math
import statistics
from typing import Any


VERSION = "volume-observations-v1"


def validate_date(value: str) -> str:
    """날짜 축약형·SQL 조각·잘못된 날짜를 거부한다."""
    try:
        if not isinstance(value, str) or dt.date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("date must be a valid YYYY-MM-DD date") from None
    return value


def _ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator > 0 else None


def calculate(history: list[dict[str, Any]], date: str) -> dict[str, Any]:
    """상한 이하 최근 300봉만 계산한다. 무효 데이터는 건너뛰지 않고 오류로 보존한다.

    기간은 관측 거래봉이다. 수정주가·휴장·수집 누락·거래 가능 여부는 검증하지 않는다.
    DB 정수 지표가 아니라 원 OHLCV에서 재계산한 반올림 전 실수 관찰값이다.
    """
    validate_date(date)
    rows = []
    for source in history:
        row_date = source["date"]
        if isinstance(row_date, dt.date):
            row_date = row_date.isoformat()
        validate_date(row_date)
        if row_date <= date:
            rows.append(dict(source, date=row_date))
    rows.sort(key=lambda row: row["date"])
    if len({row["date"] for row in rows}) != len(rows):
        raise ValueError("duplicate OHLCV dates")
    rows = rows[-300:]
    if not rows:
        return {"status": "no_data", "history_count": 0, "version": VERSION}
    for row in rows:
        for key in ("open", "high", "low", "close", "volume"):
            value = row.get(key)
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0
                    or (key != "volume" and value == 0)):
                raise ValueError(f"invalid OHLCV {key} at {row['date']}")
        if not row["low"] <= min(row["open"], row["close"]) <= max(row["open"], row["close"]) <= row["high"]:
            raise ValueError(f"inconsistent OHLCV prices at {row['date']}")
    closes = [row["close"] for row in rows]
    volumes = [row["volume"] for row in rows]
    count = len(rows)

    def sma(period: int, offset: int = 0) -> float | None:
        end = count-offset
        return statistics.mean(closes[end-period:end]) if end >= period else None

    def midpoint(period: int, offset: int = 0) -> float | None:
        end = count-offset
        window = rows[end-period:end]
        if end < period:
            return None
        return (max(row["high"] for row in window) + min(row["low"] for row in window))/2

    means = {str(period): sma(period) for period in (5, 20, 60, 120, 240)}
    slopes = {str(period): (sma(period)-sma(period, 5)) if count >= period+5 else None
              for period in (5, 20, 60, 120, 240)}
    prior20 = statistics.mean(volumes[-21:-1]) if count >= 21 else None
    recent5 = statistics.mean(volumes[-5:]) if count >= 5 else None
    previous5 = statistics.mean(volumes[-10:-5]) if count >= 10 else None
    recent20 = statistics.mean(volumes[-20:]) if count >= 20 else None
    persistence = sum(volumes[i] > statistics.mean(volumes[i-20:i])
                      for i in range(count-5, count)) if count >= 25 else None
    trs = [max(rows[i]["high"]-rows[i]["low"], abs(rows[i]["high"]-closes[i-1]),
               abs(rows[i]["low"]-closes[i-1])) for i in range(1, count)]
    span_a = (midpoint(9, 26)+midpoint(26, 26))/2 if count >= 52 else None
    span_b = midpoint(52, 26)
    sigma = statistics.stdev(closes[-60:]) if count >= 60 else None
    upward_volumes = [volumes[i] for i in range(max(1, count-5), count) if closes[i] > closes[i-1]]
    downward_volumes = [volumes[i] for i in range(max(1, count-5), count) if closes[i] < closes[i-1]]
    return {
        "version": VERSION, "status": "ok" if rows[-1]["date"] == date else "date_missing",
        "date": rows[-1]["date"], "history_count": count, "source": "raw_ohlcv_recomputed_float",
        "close": closes[-1], "volume": {
            "current": volumes[-1], "prior20_mean": prior20,
            "rvol20": _ratio(volumes[-1], prior20) if prior20 is not None else None,
            "recent5_mean": recent5, "previous5_mean": previous5, "recent20_mean": recent20,
            "recent5_vs_previous5": _ratio(recent5, previous5) if previous5 is not None else None,
            "recent5_vs_recent20": _ratio(recent5, recent20) if recent20 is not None else None,
            "above_prior20_days5": persistence,
            "rising_volume_days5": sum(volumes[i] > volumes[i-1] for i in range(count-5, count)) if count >= 6 else None,
            "up_day_mean5": statistics.mean(upward_volumes) if upward_volumes else None,
            "down_day_mean5": statistics.mean(downward_volumes) if downward_volumes else None,
        },
        "turnover_approx": closes[-1]*volumes[-1], "sma": means, "sma_change5": slopes,
        "return5": closes[-1]/closes[-6]-1 if count >= 6 else None,
        "return20": closes[-1]/closes[-21]-1 if count >= 21 else None,
        "atr14_sma": statistics.mean(trs[-14:]) if count >= 15 else None,
        "bollinger60": {"ddof": 1, "sigma": sigma,
                        "upper1": means["60"]+sigma if sigma is not None else None,
                        "lower1": means["60"]-sigma if sigma is not None else None,
                        "lower3": means["60"]-3*sigma if sigma is not None else None},
        "ichimoku": {"conversion": midpoint(9), "base": midpoint(26),
                     "span_a": span_a, "span_b": span_b},
        "observations": {
            "short_alignment": closes[-1] > means["5"] > means["20"] if count >= 20 else None,
            "medium_alignment": closes[-1] > means["20"] > means["60"] if count >= 60 else None,
            "long_alignment": closes[-1] > means["60"] > means["120"] > means["240"] if count >= 240 else None,
            "above_cloud": closes[-1] > max(span_a, span_b) if span_b is not None else None,
        },
        "quality": {"adjustment_verified": False, "calendar_completeness_verified": False,
                    "discontinuity_suspected": any(abs(closes[i]/closes[i-1]-1) > .30 for i in range(1, count))},
    }
