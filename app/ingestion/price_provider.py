"""Price provider interface + implementations (§9.1).

Default: YFinanceProvider (free, personal use). EODHDProvider ships dormant —
a licensed, commercially clean source is a one-line .env switch in a SaaS
pivot (Appendix A). FakeProvider reads fixture CSVs for tests and
PRICE_PROVIDER=fake.
"""
import csv
import logging
import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Protocol

logger = logging.getLogger(__name__)

EXCHANGE_SUFFIX = {"TSXV": ".V", "TSX": ".TO", "CSE": ".CN"}
SUFFIX_EXCHANGE = {v: k for k, v in EXCHANGE_SUFFIX.items()}


def sanitize_ticker(raw: str) -> str:
    """Strip non-breaking spaces (\\xa0), whitespace, and uppercase (§9.1).

    Tickers pasted from spreadsheets carry \\xa0 prefixes that fail silently —
    a known operator gotcha.
    """
    return raw.replace("\xa0", "").strip().upper()


@dataclass(frozen=True)
class Bar:
    date: date
    open: Decimal | None
    high: Decimal | None
    low: Decimal | None
    close: Decimal
    volume: int | None


@dataclass(frozen=True)
class SymbolInfo:
    symbol: str
    name: str | None
    exchange: str | None
    currency: str | None


class PriceProvider(Protocol):
    def eod(self, symbol: str, start: date, end: date) -> list[Bar]: ...

    def resolve(self, symbol: str) -> SymbolInfo | None: ...


def _retry(fn, attempts: int = 3, base_delay: float = 1.0):
    """yfinance is unofficial and occasionally flaky: retry 3x with backoff (§9.1)."""
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 — provider failures must not crash callers
            last = e
            if i < attempts - 1:
                time.sleep(base_delay * (2**i))
    raise last  # type: ignore[misc]


class YFinanceProvider:
    def eod(self, symbol: str, start: date, end: date) -> list[Bar]:
        import yfinance as yf

        symbol = sanitize_ticker(symbol)

        def pull():
            t = yf.Ticker(symbol)
            return t.history(start=start.isoformat(), end=end.isoformat(), auto_adjust=False)

        try:
            df = _retry(pull)
        except Exception:
            logger.warning("prices.fetch_failed symbol=%s", symbol)
            return []
        bars: list[Bar] = []
        for idx, row in df.iterrows():
            if row.isna().get("Close", True):
                continue
            bars.append(
                Bar(
                    date=idx.date(),
                    open=Decimal(str(round(row["Open"], 4))) if row.notna().get("Open") else None,
                    high=Decimal(str(round(row["High"], 4))) if row.notna().get("High") else None,
                    low=Decimal(str(round(row["Low"], 4))) if row.notna().get("Low") else None,
                    close=Decimal(str(round(row["Close"], 4))),
                    volume=int(row["Volume"]) if row.notna().get("Volume") else None,
                )
            )
        return bars

    def resolve(self, symbol: str) -> SymbolInfo | None:
        """5-day history probe + Ticker.info name fetch; empty history → unresolved."""
        import yfinance as yf

        symbol = sanitize_ticker(symbol)
        try:
            t = yf.Ticker(symbol)
            hist = _retry(lambda: t.history(period="5d", auto_adjust=False))
            if hist is None or hist.empty:
                return None
            name = None
            currency = None
            try:
                info = t.info
                name = info.get("shortName") or info.get("longName")
                currency = info.get("currency")
            except Exception:  # noqa: BLE001
                pass
            suffix = "." + symbol.rsplit(".", 1)[1] if "." in symbol else ""
            return SymbolInfo(
                symbol=symbol,
                name=name,
                exchange=SUFFIX_EXCHANGE.get(suffix),
                currency=currency,
            )
        except Exception:  # noqa: BLE001
            return None


class EODHDProvider:
    """Dormant by default (D-03). EODHD lists TSXV under exchange code `V`,
    TSX under `TO`; requires All World Extended plan or higher."""

    BASE = "https://eodhd.com/api"

    def __init__(self, api_key: str):
        self.api_key = api_key

    def _eodhd_symbol(self, symbol: str) -> str:
        symbol = sanitize_ticker(symbol)
        if symbol.endswith(".V"):
            return symbol  # EODHD also uses .V for TSXV
        if symbol.endswith(".TO"):
            return symbol
        if symbol.endswith(".CN"):
            return symbol[: -len(".CN")] + ".CN"
        return symbol

    def eod(self, symbol: str, start: date, end: date) -> list[Bar]:
        import httpx

        sym = self._eodhd_symbol(symbol)
        resp = httpx.get(
            f"{self.BASE}/eod/{sym}",
            params={
                "api_token": self.api_key,
                "fmt": "json",
                "from": start.isoformat(),
                "to": end.isoformat(),
            },
            timeout=30,
        )
        resp.raise_for_status()
        bars = []
        for row in resp.json():
            bars.append(
                Bar(
                    date=date.fromisoformat(row["date"]),
                    open=Decimal(str(row["open"])),
                    high=Decimal(str(row["high"])),
                    low=Decimal(str(row["low"])),
                    close=Decimal(str(row["close"])),
                    volume=int(row.get("volume") or 0),
                )
            )
        return bars

    def resolve(self, symbol: str) -> SymbolInfo | None:
        import httpx

        sym = self._eodhd_symbol(symbol)
        try:
            resp = httpx.get(
                f"{self.BASE}/search/{sym}",
                params={"api_token": self.api_key, "fmt": "json"},
                timeout=30,
            )
            resp.raise_for_status()
            results = resp.json()
            if not results:
                return None
            hit = results[0]
            return SymbolInfo(
                symbol=sym,
                name=hit.get("Name"),
                exchange=hit.get("Exchange"),
                currency=hit.get("Currency"),
            )
        except Exception:  # noqa: BLE001
            return None


class FakeProvider:
    """Reads fixture CSVs in tests/fixtures/prices/ (§9.1).

    A symbol resolves iff a fixture CSV named `{SYMBOL}.csv` exists. An
    optional `meta.csv` (symbol,name,exchange,currency) supplies names.
    """

    def __init__(self, fixture_dir: str | Path | None = None):
        self.fixture_dir = Path(fixture_dir or "tests/fixtures/prices")

    def _meta(self) -> dict[str, dict]:
        meta_path = self.fixture_dir / "meta.csv"
        out: dict[str, dict] = {}
        if meta_path.exists():
            with open(meta_path) as f:
                for row in csv.DictReader(f):
                    out[row["symbol"]] = row
        return out

    def eod(self, symbol: str, start: date, end: date) -> list[Bar]:
        symbol = sanitize_ticker(symbol)
        path = self.fixture_dir / f"{symbol}.csv"
        if not path.exists():
            return []
        bars = []
        with open(path) as f:
            for row in csv.DictReader(f):
                d = date.fromisoformat(row["date"])
                if not (start <= d <= end):
                    continue
                bars.append(
                    Bar(
                        date=d,
                        open=Decimal(row["open"]) if row.get("open") else None,
                        high=Decimal(row["high"]) if row.get("high") else None,
                        low=Decimal(row["low"]) if row.get("low") else None,
                        close=Decimal(row["close"]),
                        volume=int(row["volume"]) if row.get("volume") else None,
                    )
                )
        return sorted(bars, key=lambda b: b.date)

    def resolve(self, symbol: str) -> SymbolInfo | None:
        symbol = sanitize_ticker(symbol)
        if not (self.fixture_dir / f"{symbol}.csv").exists():
            return None
        meta = self._meta().get(symbol, {})
        suffix = "." + symbol.rsplit(".", 1)[1] if "." in symbol else ""
        return SymbolInfo(
            symbol=symbol,
            name=meta.get("name"),
            exchange=meta.get("exchange") or SUFFIX_EXCHANGE.get(suffix),
            currency=meta.get("currency", "CAD"),
        )


def get_price_provider():
    from app.config import get_settings

    s = get_settings()
    if s.PRICE_PROVIDER == "fake":
        return FakeProvider()
    if s.PRICE_PROVIDER == "eodhd":
        return EODHDProvider(s.EODHD_API_KEY)
    return YFinanceProvider()
