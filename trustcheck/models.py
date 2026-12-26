"""The shape of everything the API sends back.

FastAPI checks each response against these. A field that isn't listed here is silently dropped,
so a new field in build_report must be added here too.
"""
from pydantic import BaseModel


# ---------- /markets ----------

class MarketOption(BaseModel):
    slug: str
    question: str
    name: str
    image: str | None
    yes_price: float | None
    volume: float


class MarketList(BaseModel):
    event: str
    title: str
    markets: list[MarketOption]


# ---------- /report ----------

class Rating(BaseModel):
    label: str
    cost_pct: float | None
    reasons: list[str]


class Cost(BaseModel):
    dollars: float
    spent: float
    unfilled: float
    shares: float
    shares_net: float
    fee: float
    fee_shares: float
    # None when nothing could be bought.
    avg_price: float | None
    break_even: float | None
    # None when one side of the book is empty, so there is no midpoint to compare with.
    mid: float | None
    spread: float | None
    cost_dollars: float | None
    cost_pct: float | None
    total_cost: float | None
    total_pct: float | None


class SimilarRecord(BaseModel):
    bucket: tuple[float, float]
    n: int
    yes: int
    rate: float | None
    interval: tuple[float, float] | None
    enough: bool
    # Only a flipped (NO) record sets these two.
    side: str = "yes"
    hits: int | None = None


class Report(BaseModel):
    question: str | None
    slug: str | None
    side: str
    rating: Rating
    costs: list[Cost]
    similar_all: SimilarRecord | None
    similar_no_recurring: SimilarRecord | None
    # The record used: prices from 7, 30 or 90 days before the scheduled end.
    record_days: int
    flags: list[str]
    mid: float | None
    spread: float | None
    tick_size: float
    fee_schedule: dict | None
    end_date: str | None
    days_left: float | None
    far_from_end: bool
    rules: str | None
    volume: float | None
    sample_floor: float | None
