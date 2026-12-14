from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from ..signal_filter import secondary_review_threshold


@dataclass(frozen=True)
class AgentOpinion:
    agent: str
    verdict: str
    confidence: int
    reasons: tuple[str, ...]
    blockers: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentDecision:
    status: str
    instrument: str
    direction: str
    horizon: str | None
    score: int
    consensus: int
    opinions: tuple[AgentOpinion, ...]
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["opinions"] = [asdict(item) for item in self.opinions]
        return value


class AIReviewer(Protocol):
    def review(self, candidate: dict[str, Any]) -> AgentOpinion: ...


_PRICE_CLAIM_RE = re.compile(
    r"(?:цена\s+входа|вход|entry(?:\s+price)?|стоп(?:[\s-]*лосс)?|"
    r"stop(?:[\s-]*loss)?|тейк(?:[\s-]*профит)?|take[\s-]*profit|"
    r"цель\s*(?:tp\d*)?|target(?:\s+price)?|tp\d*)\s*[:=]?\s*[\(\[]?\s*"
    r"(-?\d+(?:[.,]\d+)?)",
    re.IGNORECASE,
)


def _decimal_key(value: Any) -> Decimal | None:
    try:
        parsed = Decimal(str(value).replace(",", ".").strip())
        return parsed if parsed.is_finite() else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _guard_ai_price_claims(candidate: dict[str, Any], opinion: AgentOpinion) -> AgentOpinion:
    """Downgrade AI reviews that attribute unsupported price levels to a signal."""
    plan = candidate.get("trade_plan") or {}
    allowed: set[Decimal] = set()

    # Only numbers explicitly labelled as entry/stop/target in the source
    # substantiate provider levels. Unrelated numbers (dates, ticker codes,
    # percentages, contract expiries) must never whitelist an AI price claim.
    source_text = " ".join((
        str(candidate.get("raw_text") or ""),
        str(candidate.get("entry_text") or ""),
    ))
    for match in _PRICE_CLAIM_RE.finditer(source_text):
        value = _decimal_key(match.group(1))
        if value is not None:
            allowed.add(value)

    # System-generated levels are trusted only when the deterministic plan passed.
    if isinstance(plan, dict) and plan.get("available") is True:
        for value in [plan.get("entry"), plan.get("stop"), *(plan.get("targets") or [])]:
            parsed = _decimal_key(value)
            if parsed is not None:
                allowed.add(parsed)

    claims = []
    for reason in (*opinion.reasons, *opinion.blockers):
        for match in _PRICE_CLAIM_RE.finditer(str(reason)):
            claimed = _decimal_key(match.group(1))
            if claimed is not None and claimed not in allowed:
                claims.append(match.group(1))

    if not claims:
        return opinion
    unique_claims = ", ".join(dict.fromkeys(claims))
    return AgentOpinion(
        opinion.agent, "uncertain", min(opinion.confidence, 40),
        opinion.reasons + (
            "AI указал неподтверждённые цены "
            f"({unique_claims}); ценовые утверждения не принимаются.",
        ),
        opinion.blockers + ("AI price claim is not grounded in source text or verified trade plan",),
    )


def _timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _source_agent(candidate: dict[str, Any]) -> AgentOpinion:
    blockers: list[str] = []
    reasons: list[str] = []
    instrument = str(candidate.get("instrument") or "").strip().upper()
    direction = str(candidate.get("direction") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,30}@(MISX|RTSX|RUSX|FORTS)", instrument):
        blockers.append("Нет однозначного биржевого инструмента с поддерживаемым MIC")
    if direction not in {"LONG", "SHORT"}:
        blockers.append("Направление не определено как LONG или SHORT")
    if not str(candidate.get("source_url") or "").startswith("https://"):
        blockers.append("Нет защищённой HTTPS-ссылки на первоисточник")
    if not str(candidate.get("raw_text") or "").strip():
        blockers.append("Нет исходного текста публикации")
    published = _timestamp(candidate.get("published_at"))
    if published is None:
        blockers.append("Нет корректного времени публикации")
    else:
        age = (datetime.now(timezone.utc) - published.astimezone(timezone.utc)).total_seconds() / 3600
        if age < -1:
            blockers.append("Время публикации находится в будущем")
        elif age > 72:
            blockers.append("Публикация старше 72 часов")
        else:
            reasons.append(f"Время публикации проверено: {age:.1f} ч")
    if candidate.get("source"):
        reasons.append(f"Источник: {candidate['source']}")
    return AgentOpinion("source_verifier", "reject" if blockers else "approve",
                        95 if not blockers else 100, tuple(reasons), tuple(blockers))


def _technical_agent(candidate: dict[str, Any]) -> AgentOpinion:
    technical = candidate.get("technical_confirmation") or {}
    h1 = technical.get("h1_confirmed") is True
    trend = technical.get("trend_confirmed") is True
    reasons = tuple(str(x) for x in technical.get("reasons", []) if x)
    if h1 and trend:
        return AgentOpinion("technical_analyst", "approve", 90,
                            reasons or ("H1 и D1 подтверждают направление",))
    return AgentOpinion("technical_analyst", "uncertain", 40,
                        reasons or ("Нет полного подтверждения H1 и D1",))


def _corroboration_agent(candidate: dict[str, Any]) -> AgentOpinion:
    try:
        count = int(candidate.get("independent_sources") or 0)
    except (TypeError, ValueError):
        count = 0
    if count >= 2:
        return AgentOpinion("corroboration_analyst", "approve", 85,
                            (f"Есть {count} независимых источника",))
    return AgentOpinion("corroboration_analyst", "uncertain", 35,
                        ("Независимое подтверждение из второго источника отсутствует",))


def _risk_critic(candidate: dict[str, Any]) -> AgentOpinion:
    direction = str(candidate.get("direction") or "").upper()
    plan = candidate.get("trade_plan") or {}
    blockers: list[str] = []
    reasons: list[str] = []
    if plan.get("available") is not True:
        blockers.append("Нет рассчитанного плана входа/стопа/тейков по свежим данным")
        entry = stop = None
        targets = []
    else:
        entry = plan.get("entry")
        stop = plan.get("stop")
        targets = plan.get("targets") or []
        try:
            if len(targets) < 3:
                blockers.append("Для плана обязательны три индивидуальные цели TP1–TP3")
            if candidate.get("idea_origin") == "independent_agent_analysis":
                costs = plan.get("cost_analysis") or {}
                net_rr = [float(value) for value in (costs.get("net_reward_risk") or [])]
                if (costs.get("tp1_net_positive") is not True
                        or len(net_rr) < 2
                        or not all(math.isfinite(value) and value > 0 for value in net_rr[:2])
                        or net_rr[1] < 1.25):
                    blockers.append(
                        "После комиссии и спреда TP1 должен быть прибыльным, "
                        "а чистое отношение TP2 — не ниже 1.25"
                    )
                else:
                    reasons.append(
                        f"Чистое R/R после комиссии и спреда: "
                        f"TP1 {net_rr[0]:.2f}, TP2 {net_rr[1]:.2f}"
                    )
            else:
                reward_risk = [float(value) for value in (plan.get("reward_risk") or [])]
                if (len(reward_risk) < 3
                        or not all(math.isfinite(value) and value > 0 for value in reward_risk[:3])
                        or reward_risk[1] < 2.0 or reward_risk[2] < 3.0
                        or not reward_risk[0] < reward_risk[1] < reward_risk[2]):
                    blockers.append("Для обычных внешних сигналов сохраняются прежние требования TP2 не ниже 2R и TP3 не ниже 3R")
        except (TypeError, ValueError, IndexError, OverflowError):
            blockers.append("В плане отсутствует корректный анализ риск/прибыль")
        if not plan.get("quote_at") or not plan.get("last_closed_h1_at"):
            blockers.append("В плане отсутствуют временные метки котировки или H1-свечи")
        reasons.append("Вход, стоп и цели рассчитаны по Finam и закрытым H1-свечам")
    try:
        entry_value = float(entry) if entry is not None else None
        stop_value = float(stop) if stop is not None else None
        target_values = [float(x) for x in targets]
        values = [x for x in ([entry_value, stop_value] + target_values) if x is not None]
        if any(not math.isfinite(x) or x <= 0 for x in values):
            blockers.append("Ценовые уровни должны быть конечными положительными числами")
        if entry_value is not None and stop_value is not None:
            if direction == "LONG" and stop_value >= entry_value:
                blockers.append("Для LONG стоп должен быть ниже входа")
            if direction == "SHORT" and stop_value <= entry_value:
                blockers.append("Для SHORT стоп должен быть выше входа")
            if direction == "LONG" and any(x <= entry_value for x in target_values):
                blockers.append("Для LONG цели должны быть выше входа")
            if direction == "SHORT" and any(x >= entry_value for x in target_values):
                blockers.append("Для SHORT цели должны быть ниже входа")
            if len(target_values) >= 3:
                distances = [abs(x - entry_value) for x in target_values[:3]]
                if not distances[0] < distances[1] < distances[2]:
                    blockers.append("TP1, TP2 и TP3 должны располагаться последовательно дальше от входа")
        elif entry is None:
            reasons.append("Цена входа не указана источником; не подставляется")
        if stop is None:
            reasons.append("Стоп-уровень отсутствует; риск нельзя количественно оценить")
        if not target_values:
            reasons.append("Цели отсутствуют; доходность не рассчитывается")
    except (TypeError, ValueError, OverflowError):
        blockers.append("Ценовые уровни содержат некорректные значения")
    return AgentOpinion("risk_critic", "reject" if blockers else "approve",
                        100 if blockers else 80, tuple(reasons), tuple(blockers))


def _equity_analyst(candidate: dict[str, Any]) -> AgentOpinion:
    """Identify equity-specific scope without substituting for measured liquidity."""
    instrument = str(candidate.get("instrument") or "").upper()
    if instrument.endswith("@MISX"):
        return AgentOpinion("equity_analyst", "approve", 75,
                            ("Инструмент распознан как акция MOEX",))
    return AgentOpinion("equity_analyst", "uncertain", 50,
                        ("Специализация на акциях; для фьючерса не применяется",))


def _liquidity_analyst(candidate: dict[str, Any]) -> AgentOpinion:
    """Require explicit Finam spread and recent closed-H1 volume evidence."""
    technical = candidate.get("technical_confirmation") or {}
    metrics = technical.get("liquidity_metrics") or {}
    if technical.get("liquidity_confirmed") is True:
        spread = metrics.get("spread_pct")
        active = metrics.get("active_h1_bars")
        checked = metrics.get("h1_bars_checked")
        median_volume = metrics.get("median_positive_h1_volume")
        return AgentOpinion(
            "liquidity_analyst", "approve", 85,
            (f"Спред {spread}% и активность H1: {active}/{checked} баров; "
             f"медианный положительный объём {median_volume}.",),
        )
    if technical.get("liquidity_confirmed") is False:
        reason = str(metrics.get("reason") or "Показатели ликвидности не прошли проверку")
        return AgentOpinion("liquidity_analyst", "reject", 95,
                            (reason,), (reason,))
    return AgentOpinion(
        "liquidity_analyst", "uncertain", 25,
        ("Недостаточно проверяемых данных Finam о спреде или объёме H1.",),
        ("Ликвидность не подтверждена измерениями Finam",),
    )

def _market_context_analyst(candidate: dict[str, Any]) -> AgentOpinion:
    """Use only an explicitly supplied market-context assessment; never infer index data."""
    context = candidate.get("market_context") or {}
    if not isinstance(context, dict) or not context:
        return AgentOpinion("market_context_analyst", "uncertain", 30,
                            ("Нет отдельного подтверждённого контекста индекса/сектора",))
    if context.get("reliable") is not True:
        return AgentOpinion("market_context_analyst", "uncertain", 30,
                            ("Контекст рынка не помечен как достоверный",))
    if context.get("aligned") is False:
        return AgentOpinion("market_context_analyst", "reject", 90,
                            ("Рыночный контекст явно против направления сигнала",),
                            ("Рынок/сектор движется против сигнала",))
    if context.get("aligned") is True:
        return AgentOpinion("market_context_analyst", "approve", 85,
                            ("Подтверждённый контекст рынка согласуется с направлением",))
    return AgentOpinion("market_context_analyst", "uncertain", 30,
                        ("В данных контекста нет однозначной оценки согласованности",))


def review_candidate(candidate: dict[str, Any], ai_reviewer: AIReviewer) -> AgentDecision:
    """Review one candidate; keep source, risk, AI and evidence gates mandatory."""
    source = _source_agent(candidate)
    technical = _technical_agent(candidate)
    corroboration = _corroboration_agent(candidate)
    critic = _risk_critic(candidate)
    equity = _equity_analyst(candidate)
    market_context = _market_context_analyst(candidate)
    try:
        ai = _guard_ai_price_claims(candidate, ai_reviewer.review(candidate))
    except Exception as exc:
        ai = AgentOpinion("ai_reviewer", "uncertain", 0,
                          (f"AI-проверка недоступна: {type(exc).__name__}: {str(exc)[:240]}",))
    # Liquidity is a scanner-only gate. Do not alter the established external-signal
    # collector's review count, thresholds or approval behavior.
    if candidate.get("idea_origin") == "independent_agent_analysis":
        liquidity = _liquidity_analyst(candidate)
        opinions = (source, technical, corroboration, critic, equity, liquidity, market_context, ai)
    else:
        opinions = (source, technical, corroboration, critic, equity, market_context, ai)
    blockers = [reason for opinion in opinions for reason in opinion.blockers]
    evidence_path = technical.verdict == "approve" or corroboration.verdict == "approve"
    ai_ok = ai.verdict == "approve" and ai.confidence >= 70
    consensus = sum(1 for opinion in opinions if opinion.verdict == "approve")
    try:
        score = int((candidate.get("filter_result") or {}).get("score") or 0)
    except (TypeError, ValueError):
        score = 0
    tier = str(candidate.get("review_tier") or "primary")
    required_score = (
        0 if candidate.get("idea_origin") == "independent_agent_analysis"
        else secondary_review_threshold(candidate.get("instrument"))
        if tier == "secondary" else 70
    )
    approved = (source.verdict == "approve" and critic.verdict == "approve"
                and ai_ok and evidence_path and not blockers and score >= required_score)
    reasons = [f"Подтверждение агентов: {consensus}/{len(opinions)}"]
    if not evidence_path:
        reasons.append("Нет ни полного технического, ни независимого межисточникового подтверждения")
    if not ai_ok:
        reasons.append("AI-аналитик не дал уверенное подтверждение")
    if score < required_score:
        reasons.append(f"Исходный фильтр ниже порога {required_score}/100 для уровня {tier}: {score}")
    if blockers:
        reasons.extend(blockers)
    if approved:
        reasons.append("Сигнал прошёл обязательные проверки источника, AI, риска и подтверждения")
    return AgentDecision(
        status="approved" if approved else "rejected",
        instrument=str(candidate.get("instrument") or ""),
        direction=str(candidate.get("direction") or ""),
        horizon=candidate.get("horizon"), score=score, consensus=consensus,
        opinions=opinions, reasons=tuple(reasons),
    )
