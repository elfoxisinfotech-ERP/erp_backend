"""Pure totals for the floor logbook.

Department figures count a shared batch once. A worker's figures credit that
same batch in full. Kilograms and pieces are never added together.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal


class FloorFact:
    def __init__(
        self,
        *,
        entry_id: str,
        operation_id: str,
        entry_date: date,
        output_name: str,
        output_unit: str,
        output_quantity: Decimal,
        scrap_quantity: Decimal,
        scrap_unit: str | None,
        input_quantity: Decimal | None,
        input_unit: str | None,
        worker_ids: tuple[str, ...],
    ) -> None:
        self.entry_id = entry_id
        self.operation_id = operation_id
        self.entry_date = entry_date
        self.output_name = output_name
        self.output_unit = output_unit
        self.output_quantity = output_quantity
        self.scrap_quantity = scrap_quantity
        self.scrap_unit = scrap_unit or None
        self.input_quantity = input_quantity
        self.input_unit = input_unit or None
        self.worker_ids = worker_ids


def _add(bucket: dict[str, Decimal], unit: str | None, quantity: Decimal | None) -> None:
    if not unit or quantity is None:
        return
    amount = Decimal(quantity)
    if amount == 0:
        return
    bucket[unit] = bucket.get(unit, Decimal("0")) + amount


def _rates(output: dict[str, Decimal], matched_scrap: dict[str, Decimal]) -> dict[str, Decimal | None]:
    rates: dict[str, Decimal | None] = {}
    for unit, made in output.items():
        scrap = matched_scrap.get(unit)
        if scrap is None or made <= 0:
            rates[unit] = None
            continue
        rates[unit] = (scrap / made * Decimal("100")).quantize(Decimal("0.01"))
    return rates


class Rollup:
    def __init__(self) -> None:
        self.output: dict[str, Decimal] = {}
        self.used: dict[str, Decimal] = {}
        self.scrap: dict[str, Decimal] = {}
        self.matched_scrap: dict[str, Decimal] = {}
        self.entries = 0
        self.shared_entries = 0
        self.active_days: set[date] = set()

    def absorb(self, fact: FloorFact) -> None:
        self.entries += 1
        if len(fact.worker_ids) > 1:
            self.shared_entries += 1
        self.active_days.add(fact.entry_date)
        _add(self.output, fact.output_unit, fact.output_quantity)
        _add(self.used, fact.input_unit, fact.input_quantity)
        scrap_unit = fact.scrap_unit or fact.output_unit
        _add(self.scrap, scrap_unit, fact.scrap_quantity)
        if scrap_unit == fact.output_unit:
            _add(self.matched_scrap, fact.output_unit, fact.scrap_quantity)

    @property
    def scrap_pct(self) -> dict[str, Decimal | None]:
        return _rates(self.output, self.matched_scrap)


def department_rollup(facts: list[FloorFact]) -> Rollup:
    rolled = Rollup()
    for fact in facts:
        rolled.absorb(fact)
    return rolled


def worker_rollup(facts: list[FloorFact], worker_id: str) -> Rollup:
    rolled = Rollup()
    for fact in facts:
        if worker_id in fact.worker_ids:
            rolled.absorb(fact)
    return rolled


def people_rollup(facts: list[FloorFact]) -> dict[str, Rollup]:
    by_worker: dict[str, Rollup] = defaultdict(Rollup)
    for fact in facts:
        seen: set[str] = set()
        for worker_id in fact.worker_ids:
            if worker_id in seen:
                continue
            seen.add(worker_id)
            by_worker[worker_id].absorb(fact)
    return dict(by_worker)


def department_average(facts: list[FloorFact], operation_id: str) -> dict[str, Decimal]:
    """Output per worker-day in one department. A shared batch still counts once per person."""

    totals: dict[str, Decimal] = {}
    days: dict[str, set[tuple[str, date]]] = defaultdict(set)
    for fact in facts:
        if fact.operation_id != operation_id or fact.output_quantity == 0:
            continue
        people = fact.worker_ids or ("",)
        _add(totals, fact.output_unit, fact.output_quantity * len(set(people)))
        for worker_id in set(people):
            days[fact.output_unit].add((worker_id, fact.entry_date))
    return {
        unit: (totals[unit] / Decimal(len(days[unit]))).quantize(Decimal("0.001"))
        for unit in totals
        if days[unit]
    }


def daily_series(facts: list[FloorFact], worker_id: str) -> list[dict]:
    rows: dict[tuple[date, str], dict] = {}
    for fact in facts:
        if worker_id not in fact.worker_ids:
            continue
        key = (fact.entry_date, fact.output_unit)
        row = rows.setdefault(
            key,
            {"date": fact.entry_date, "unit": fact.output_unit, "output": Decimal("0"), "scrap": Decimal("0"), "entries": 0},
        )
        row["output"] += fact.output_quantity
        row["entries"] += 1
        scrap_unit = fact.scrap_unit or fact.output_unit
        if scrap_unit == fact.output_unit:
            row["scrap"] += fact.scrap_quantity
        elif fact.scrap_quantity:
            other = rows.setdefault(
                (fact.entry_date, scrap_unit),
                {"date": fact.entry_date, "unit": scrap_unit, "output": Decimal("0"), "scrap": Decimal("0"), "entries": 0},
            )
            other["scrap"] += fact.scrap_quantity
    return [rows[key] for key in sorted(rows)]


def previous_calendar_month(today: date) -> tuple[date, date]:
    """The calendar month before `today`, first day through last day."""

    first_of_this = today.replace(day=1)
    last_of_prev = first_of_this.fromordinal(first_of_this.toordinal() - 1)
    return last_of_prev.replace(day=1), last_of_prev


def _dominant(bucket: dict[str, Decimal]) -> str | None:
    best_unit: str | None = None
    best_amount = Decimal("-1")
    for unit, amount in bucket.items():
        tied = amount == best_amount and (best_unit is None or unit > best_unit)
        if amount > best_amount or tied:
            best_amount = amount
            best_unit = unit
    if best_unit is None or best_amount <= 0:
        return None
    return best_unit


def _days(start: date, end: date) -> list[date]:
    days: list[date] = []
    cursor = start
    while cursor <= end:
        days.append(cursor)
        cursor = cursor.fromordinal(cursor.toordinal() + 1)
    return days


def _fact_quantity(fact: FloorFact, kind: str) -> tuple[str | None, Decimal | None]:
    if kind == "made":
        return fact.output_unit, fact.output_quantity
    if kind == "used":
        return fact.input_unit, fact.input_quantity
    return fact.scrap_unit or fact.output_unit, fact.scrap_quantity


def metric_line(
    facts: list[FloorFact],
    kind: str,
    start: date,
    end: date,
) -> tuple[str, list[tuple[date, Decimal]]] | None:
    """Daily totals for the unit with the largest sum. Other units stay off this line."""

    totals: dict[str, Decimal] = {}
    for fact in facts:
        unit, quantity = _fact_quantity(fact, kind)
        _add(totals, unit, quantity)
    unit = _dominant(totals)
    if unit is None:
        return None
    points = {day: Decimal("0") for day in _days(start, end)}
    for fact in facts:
        got, quantity = _fact_quantity(fact, kind)
        if got != unit or quantity is None or fact.entry_date not in points:
            continue
        points[fact.entry_date] += quantity
    return unit, [(day, points[day]) for day in sorted(points)]


def made_in_unit(facts: list[FloorFact], unit: str | None) -> Decimal:
    if unit is None:
        return Decimal("0")
    total = Decimal("0")
    for fact in facts:
        if fact.output_unit == unit:
            total += fact.output_quantity
    return total


def top_scrap_worker_id(facts: list[FloorFact]) -> str | None:
    """Worker with the most scrap in the dominant scrap unit.

    A shared line counts in full for each person on it.
    """

    unit = _dominant(department_rollup(facts).scrap)
    if unit is None:
        return None
    scores: dict[str, Decimal] = {}
    for fact in facts:
        scrap_unit = fact.scrap_unit or fact.output_unit
        if scrap_unit != unit or fact.scrap_quantity == 0:
            continue
        seen: set[str] = set()
        for worker_id in fact.worker_ids:
            if not worker_id or worker_id in seen:
                continue
            seen.add(worker_id)
            scores[worker_id] = scores.get(worker_id, Decimal("0")) + fact.scrap_quantity
    if not scores:
        return None
    return max(scores, key=lambda worker_id: (scores[worker_id], worker_id))


def item_breakdown(facts: list[FloorFact], worker_id: str) -> list[dict]:
    rows: dict[tuple[str, str], dict] = {}
    for fact in facts:
        if worker_id not in fact.worker_ids:
            continue
        key = (fact.output_name, fact.output_unit)
        row = rows.setdefault(
            key,
            {"name": fact.output_name, "unit": fact.output_unit, "output": Decimal("0"), "scrap": Decimal("0"), "entries": 0},
        )
        row["output"] += fact.output_quantity
        row["entries"] += 1
        scrap_unit = fact.scrap_unit or fact.output_unit
        if scrap_unit == fact.output_unit:
            row["scrap"] += fact.scrap_quantity
    return sorted(rows.values(), key=lambda item: (-item["output"], item["name"]))
