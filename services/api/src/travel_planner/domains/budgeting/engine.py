"""Pure deterministic expansion, conversion, and aggregation of trip costs."""

from __future__ import annotations

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal, DecimalException, localcontext
from typing import TYPE_CHECKING

from travel_planner.domains.budgeting.models import (
    BASIS_POINTS_DENOMINATOR,
    MAX_MINOR_AMOUNT,
    BudgetIssue,
    BudgetIssueCode,
    BudgetIssueScope,
    BudgetLine,
    BudgetRequest,
    BudgetResult,
    BudgetStatus,
    CategoryTotal,
    CostCategory,
    CostEstimate,
    CurrencyDefinition,
    ExchangeRateSnapshot,
    MoneyRange,
    PricingBasis,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime

_CATEGORY_ORDER = {category: index for index, category in enumerate(CostCategory)}
_SCOPE_ORDER = {scope: index for index, scope in enumerate(BudgetIssueScope)}


def calculate_budget(request: BudgetRequest) -> BudgetResult:
    """Calculate one budget without I/O, floats, inverse rates, or rate triangulation."""
    target_currency = request.budget.currency
    currency_definitions = {definition.currency: definition for definition in request.currencies}
    target_definition = currency_definitions.get(target_currency)
    if target_definition is None:
        return _incomplete_result(
            request,
            issues=(
                BudgetIssue(
                    code=BudgetIssueCode.CURRENCY_DEFINITION_MISSING,
                    scope=BudgetIssueScope.CURRENCY,
                    target_currency=target_currency,
                    source_currency=target_currency,
                ),
            ),
        )

    lines: list[BudgetLine] = []
    issues: list[BudgetIssue] = []
    for item in sorted(
        request.items,
        key=lambda value: (_CATEGORY_ORDER[value.category], value.item_id),
    ):
        multiplier = _cost_multiplier(item, request)
        line, issue = _calculate_line(
            item=item,
            multiplier=multiplier,
            target_definition=target_definition,
            currency_definitions=currency_definitions,
            exchange_rates=request.exchange_rates,
            evaluated_at=request.evaluated_at,
        )
        if line is not None:
            lines.append(line)
        if issue is not None:
            issues.append(issue)

    category_totals, category_issues = _calculate_category_totals(
        lines,
        target_currency=target_currency,
        excluded_categories={issue.category for issue in issues if issue.category is not None},
    )
    issues.extend(category_issues)
    if issues:
        return _incomplete_result(
            request,
            lines=tuple(lines),
            category_totals=tuple(category_totals),
            issues=_sort_issues(issues),
        )

    subtotal = _sum_ranges(
        (category.amount for category in category_totals),
        currency=target_currency,
    )
    if subtotal is None:
        return _incomplete_result(
            request,
            lines=tuple(lines),
            category_totals=tuple(category_totals),
            issues=(
                BudgetIssue(
                    code=BudgetIssueCode.AMOUNT_OVERFLOW,
                    scope=BudgetIssueScope.SUBTOTAL,
                    target_currency=target_currency,
                ),
            ),
        )

    contingency = MoneyRange(
        currency=target_currency,
        lower_minor=_ceil_basis_points(
            subtotal.lower_minor,
            request.contingency_basis_points,
        ),
        upper_minor=_ceil_basis_points(
            subtotal.upper_minor,
            request.contingency_basis_points,
        ),
    )
    total = _add_ranges(subtotal, contingency)
    if total is None:
        return _incomplete_result(
            request,
            lines=tuple(lines),
            category_totals=tuple(category_totals),
            subtotal=subtotal,
            contingency=contingency,
            issues=(
                BudgetIssue(
                    code=BudgetIssueCode.AMOUNT_OVERFLOW,
                    scope=BudgetIssueScope.TOTAL,
                    target_currency=target_currency,
                ),
            ),
        )

    return BudgetResult(
        budget=request.budget,
        lines=tuple(lines),
        category_totals=tuple(category_totals),
        subtotal=subtotal,
        contingency=contingency,
        total=total,
        status=_budget_status(total, budget_minor=request.budget.amount_minor),
        issues=(),
    )


def _cost_multiplier(item: CostEstimate, request: BudgetRequest) -> int:
    if item.pricing_basis is PricingBasis.FIXED:
        return 1
    if item.pricing_basis is PricingBasis.PER_OCCURRENCE:
        return item.occurrences
    if item.pricing_basis is PricingBasis.PER_PERSON:
        return request.party_size
    if item.pricing_basis is PricingBasis.PER_NIGHT:
        return request.night_count
    return request.party_size * request.night_count


def _calculate_line(
    *,
    item: CostEstimate,
    multiplier: int,
    target_definition: CurrencyDefinition,
    currency_definitions: dict[str, CurrencyDefinition],
    exchange_rates: tuple[ExchangeRateSnapshot, ...],
    evaluated_at: datetime,
) -> tuple[BudgetLine | None, BudgetIssue | None]:
    source_currency = item.unit_price.currency
    target_currency = target_definition.currency
    source_definition = currency_definitions.get(source_currency)
    if source_definition is None:
        return None, _item_issue(
            BudgetIssueCode.CURRENCY_DEFINITION_MISSING,
            item=item,
            target_currency=target_currency,
        )

    exchange_rate: ExchangeRateSnapshot | None = None
    if source_currency != target_currency:
        matching_rates = tuple(
            rate
            for rate in exchange_rates
            if rate.base_currency == source_currency and rate.quote_currency == target_currency
        )
        if not matching_rates:
            return None, _item_issue(
                BudgetIssueCode.EXCHANGE_RATE_MISSING,
                item=item,
                target_currency=target_currency,
            )
        usable_rates = tuple(
            rate for rate in matching_rates if rate.effective_at <= evaluated_at < rate.expires_at
        )
        if not usable_rates:
            return None, _item_issue(
                BudgetIssueCode.EXCHANGE_RATE_STALE,
                item=item,
                target_currency=target_currency,
            )
        exchange_rate = max(usable_rates, key=lambda rate: rate.effective_at)

    converted = _convert_range(
        item.unit_price,
        multiplier=multiplier,
        source_definition=source_definition,
        target_definition=target_definition,
        exchange_rate=exchange_rate,
    )
    if converted is None:
        return None, _item_issue(
            BudgetIssueCode.AMOUNT_OVERFLOW,
            item=item,
            target_currency=target_currency,
        )
    return (
        BudgetLine(
            item_id=item.item_id,
            category=item.category,
            pricing_basis=item.pricing_basis,
            multiplier=multiplier,
            unit_price=item.unit_price,
            converted_total=converted,
            exchange_rate=exchange_rate,
        ),
        None,
    )


def _convert_range(
    amount: MoneyRange,
    *,
    multiplier: int,
    source_definition: CurrencyDefinition,
    target_definition: CurrencyDefinition,
    exchange_rate: ExchangeRateSnapshot | None,
) -> MoneyRange | None:
    if multiplier > MAX_MINOR_AMOUNT:
        return None
    lower: int | None
    upper: int | None
    if exchange_rate is None:
        lower = amount.lower_minor * multiplier
        upper = amount.upper_minor * multiplier
    else:
        lower = _convert_minor_amount(
            amount.lower_minor,
            multiplier=multiplier,
            source_exponent=source_definition.minor_unit_exponent,
            target_exponent=target_definition.minor_unit_exponent,
            rate=exchange_rate.rate,
        )
        upper = _convert_minor_amount(
            amount.upper_minor,
            multiplier=multiplier,
            source_exponent=source_definition.minor_unit_exponent,
            target_exponent=target_definition.minor_unit_exponent,
            rate=exchange_rate.rate,
        )
    if lower is None or upper is None:
        return None
    if lower > MAX_MINOR_AMOUNT or upper > MAX_MINOR_AMOUNT:
        return None
    return MoneyRange(
        currency=target_definition.currency,
        lower_minor=lower,
        upper_minor=upper,
    )


def _convert_minor_amount(
    amount_minor: int,
    *,
    multiplier: int,
    source_exponent: int,
    target_exponent: int,
    rate: Decimal,
) -> int | None:
    try:
        with localcontext() as context:
            context.prec = 100
            context.Emax = 999_999_999
            context.Emin = -999_999_999
            source_scale = Decimal(10) ** source_exponent
            target_scale = Decimal(10) ** target_exponent
            converted = (
                Decimal(amount_minor) * Decimal(multiplier) * rate * target_scale / source_scale
            )
            rounded = converted.to_integral_value(rounding=ROUND_HALF_UP)
    except DecimalException:
        return None
    if not rounded.is_finite() or rounded < 0 or rounded > MAX_MINOR_AMOUNT:
        return None
    return int(rounded)


def _calculate_category_totals(
    lines: list[BudgetLine],
    *,
    target_currency: str,
    excluded_categories: set[CostCategory],
) -> tuple[list[CategoryTotal], list[BudgetIssue]]:
    grouped: defaultdict[CostCategory, list[MoneyRange]] = defaultdict(list)
    for line in lines:
        grouped[line.category].append(line.converted_total)

    totals: list[CategoryTotal] = []
    issues: list[BudgetIssue] = []
    for category in CostCategory:
        if category in excluded_categories:
            continue
        amounts = grouped.get(category)
        if not amounts:
            continue
        total = _sum_ranges(amounts, currency=target_currency)
        if total is None:
            issues.append(
                BudgetIssue(
                    code=BudgetIssueCode.AMOUNT_OVERFLOW,
                    scope=BudgetIssueScope.CATEGORY,
                    target_currency=target_currency,
                    category=category,
                )
            )
        else:
            totals.append(CategoryTotal(category=category, amount=total))
    return totals, issues


def _sum_ranges(amounts: Iterable[MoneyRange], *, currency: str) -> MoneyRange | None:
    lower = 0
    upper = 0
    for amount in amounts:
        lower += amount.lower_minor
        upper += amount.upper_minor
        if lower > MAX_MINOR_AMOUNT or upper > MAX_MINOR_AMOUNT:
            return None
    return MoneyRange(currency=currency, lower_minor=lower, upper_minor=upper)


def _add_ranges(left: MoneyRange, right: MoneyRange) -> MoneyRange | None:
    lower = left.lower_minor + right.lower_minor
    upper = left.upper_minor + right.upper_minor
    if lower > MAX_MINOR_AMOUNT or upper > MAX_MINOR_AMOUNT:
        return None
    return MoneyRange(currency=left.currency, lower_minor=lower, upper_minor=upper)


def _ceil_basis_points(amount_minor: int, basis_points: int) -> int:
    if amount_minor == 0 or basis_points == 0:
        return 0
    return (amount_minor * basis_points + BASIS_POINTS_DENOMINATOR - 1) // BASIS_POINTS_DENOMINATOR


def _budget_status(total: MoneyRange, *, budget_minor: int) -> BudgetStatus:
    if total.upper_minor <= budget_minor:
        return BudgetStatus.WITHIN
    if total.lower_minor > budget_minor:
        return BudgetStatus.OVER
    return BudgetStatus.AT_RISK


def _item_issue(
    code: BudgetIssueCode,
    *,
    item: CostEstimate,
    target_currency: str,
) -> BudgetIssue:
    return BudgetIssue(
        code=code,
        scope=BudgetIssueScope.ITEM,
        target_currency=target_currency,
        item_id=item.item_id,
        source_currency=item.unit_price.currency,
        category=item.category,
    )


def _sort_issues(issues: list[BudgetIssue]) -> tuple[BudgetIssue, ...]:
    return tuple(
        sorted(
            issues,
            key=lambda issue: (
                _SCOPE_ORDER[issue.scope],
                _CATEGORY_ORDER[issue.category] if issue.category is not None else -1,
                issue.item_id or "",
                issue.code.value,
                issue.source_currency or "",
            ),
        )
    )


def _incomplete_result(
    request: BudgetRequest,
    *,
    lines: tuple[BudgetLine, ...] = (),
    category_totals: tuple[CategoryTotal, ...] = (),
    subtotal: MoneyRange | None = None,
    contingency: MoneyRange | None = None,
    issues: tuple[BudgetIssue, ...],
) -> BudgetResult:
    return BudgetResult(
        budget=request.budget,
        lines=lines,
        category_totals=category_totals,
        subtotal=subtotal,
        contingency=contingency,
        total=None,
        status=None,
        issues=issues,
    )
