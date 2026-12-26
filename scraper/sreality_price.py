"""sreality's stated price: one reading for the detail payload and the index card.

Both carry `price` / `price_summary` (the stated amount), `price_currency_cb` (its currency)
and `price_czk` / `price_summary_czk` / `price_czk_m2` (sreality's own conversion, which it
recomputes at the day's rate). A EUR ad follows the crawlers' ruling (2026-11-05,
`scraper.price_reading`): the stored total is the stated amount at the fixed rate and the
content hash reads the stated amount, so the daily rate re-prices nothing (#2792). Any other
currency keeps sreality's own CZK figure.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from scraper.price_reading import PriceReading, ResolvedPrice, resolve

CZK_CB, EUR_CB = 1, 3  # price_currency_cb.value
STATED_KEYS: tuple[str, ...] = ("price_summary", "price")
CZK_KEYS: tuple[str, ...] = ("price_summary_czk", "price_czk")
# What a EUR ad's hash document drops: sreality's daily conversions, and our own record of
# the fixed rate (a rate change must not snapshot either).
EUR_UNHASHED_KEYS: frozenset[str] = frozenset({
    "price_czk", "price_summary_czk", "price_czk_m2", "price_summary_old_czk", "price_reading",
})


def _positive(raw: Mapping[str, Any], keys: tuple[str, ...]) -> int | float | None:
    for key in keys:
        v = raw.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return v
    return None


def is_eur(raw: Mapping[str, Any]) -> bool:
    currency = raw.get("price_currency_cb")
    return isinstance(currency, Mapping) and currency.get("value") == EUR_CB


def unconverted_currency(raw: Mapping[str, Any]) -> str | None:
    """The name of a stated currency that is neither Kč nor EUR: its price stays sreality's daily conversion."""
    currency = raw.get("price_currency_cb")
    if not isinstance(currency, Mapping) or currency.get("value") in (None, CZK_CB, EUR_CB):
        return None
    return str(currency.get("name") or currency.get("value"))


def stated_price(raw: Mapping[str, Any]) -> ResolvedPrice:
    """The CZK total a payload or a card states, with the EUR record and native amount when it is a EUR ad."""
    if is_eur(raw):
        amount = _positive(raw, STATED_KEYS)
        reading = PriceReading(Decimal(repr(amount)), "EUR") if amount is not None else None
        return resolve(reading, area_m2=None, category_main=None, category_type=None)
    czk = _positive(raw, CZK_KEYS)
    return ResolvedPrice(int(czk) if czk is not None else None)
