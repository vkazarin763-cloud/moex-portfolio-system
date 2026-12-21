"""Deterministic issuer research; no provider calls, order actions, or scores."""
import argparse
import hashlib
import json
from decimal import Decimal
from pathlib import Path
from portfolio_engine.fundamentals.issuer_analyst_research import make_packets

# Explicit rules for the current issuer universe. All comparisons are within issuer,
# accounting basis and matched periods; conditional text is not a causal finding.
# Each predicate references (metric, field) or a decimal literal.
RULES={
"MTSS":[
 ("operating_margin", [("oibda","yoy_pct_reported",">","revenue","yoy_pct_reported")],
  ["revenue","oibda"],"Рост OIBDA опережает рост выручки; это совместимо с улучшением операционной маржи. Устойчивость зависит от структуры выручки и затрат.",
  "Проверить сопоставимую OIBDA, выручку и маржу по сегментам в следующем раскрытии."),
 ("debt_service",[("net_debt","value",">",None,"0"),("key_rate","value",">",None,"0")],
  ["net_debt","net_debt_ltm_oibda","key_rate","group_net_income"],"При положительном чистом долге стоимость рефинансирования может ограничивать денежный поток. Рост прибыли сам по себе не доказывает устойчивость, поскольку включает разовую сделку.",
  "Проверить процентные расходы, сроки погашения долга, долю плавающей ставки и прибыль без разовых эффектов."),
 ("cash_conversion",[("operating_cash_flow","value","<","operating_cash_flow","prior"),("databook_net_income","value",">","databook_net_income","prior")],
  ["operating_cash_flow","databook_net_income"],"Снижение операционного потока при росте чистой прибыли по Databook требует проверки денежной конверсии, разовых статей и влияния банковского бизнеса. Это не оценка свободного денежного потока.",
  "Сверить состав операционных потоков финансовых сервисов, оборотный капитал и результат без разовых статей.")],
"NVTK":[
 ("earnings_divergence",[("revenue","value",">","revenue","prior"),("normalized_ebitda_including_jv_share","value","<","normalized_ebitda_including_jv_share","prior")],
  ["revenue","normalized_ebitda_including_jv_share","normalized_attributable_profit_ex_fx"],"Рост выручки при снижении нормализованной EBITDA совместим с ухудшением маржи или изменением вклада совместных предприятий; причина не установлена.",
  "Проверить реализованные цены, объёмы продаж, затраты и вклад совместных предприятий."),
 ("cash_conversion",[("cash_flow_proxy","cash_flow_proxy","<","cash_flow_proxy","prior_cash_flow_proxy"),("net_debt","value","<",None,"0")],
  ["cash_flow_proxy","operating_cash_flow","cash_capex","net_debt"],"Снижение расчётного денежного остатка после капвложений при чистой денежной позиции показывает, что запас ликвидности и способность генерировать денежный поток требуют раздельной оценки.",
  "Проверить операционный поток, капитальные затраты, валюту обязательств и изменение чистого долга.")],
"PHOR":[
 ("cost_pressure",[("revenue","value",">","revenue","prior"),("gross_profit","value","<","gross_profit","prior")],
  ["revenue","gross_profit","operating_profit"],"Рост выручки при снижении валовой прибыли совместим с ухудшением маржи. Возможные причины включают изменение себестоимости и структуры реализации.",
  "Проверить столбцы первичного PDF, себестоимость, цены и объёмы удобрений."),
 ("cash_coverage",[("cash_flow_proxy","cash_flow_proxy","<",None,"0"),("cash_flow_proxy","prior_cash_flow_proxy",">",None,"0")],
  ["cash_flow_proxy","purchase_of_ppe_and_intangibles","profit_for_period"],"Отрицательная разность операционного потока и покупок основных средств и НМА может ограничивать финансирование из собственных средств. Это не полный свободный денежный поток.",
  "Визуально сверить периоды PDF; проверить оборотный капитал, график инвестиций и источники финансирования.")],
"PLZL":[
 ("unit_economics",[("total_cash_cost_per_ounce","value",">","total_cash_cost_per_ounce","prior"),("gold_sold","value","<","gold_sold","prior")],
  ["total_cash_cost_per_ounce","gold_sold","revenue"],"Рост денежных затрат на унцию при сокращении реализации создаёт риск ухудшения удельной экономики; рост выручки сам по себе не объясняет изменение маржи.",
  "Проверить продажи в унциях, реализованную цену, затраты на унцию и влияние курса."),
 ("capital_intensity",[("profit_for_period","value","<","profit_for_period","prior"),("net_debt_incl_derivatives_ltm_adjusted_ebitda","value",">","net_debt_incl_derivatives_ltm_adjusted_ebitda","prior")],
  ["profit_for_period","net_debt_incl_derivatives_ltm_adjusted_ebitda","gold"],"Снижение прибыли при увеличении заявленного долгового коэффициента требует проверки финансовых расходов и инвестиций. Учётная цена золота не равна цене реализации.",
  "Проверить денежный поток, CAPEX, долговой коэффициент и разовые статьи прибыли.")],
"YDEX":[
 ("operating_margin",[("adjusted_ebitda","yoy_pct_reported",">","revenue","yoy_pct_reported")],
  ["revenue","adjusted_ebitda","adjusted_net_income"],"Опережающий рост скорректированной EBITDA совместим с улучшением операционной маржи, но устойчивость зависит от сегментов и характера корректировок.",
  "Проверить динамику маржи по сегментам и сверку скорректированной прибыли с МСФО."),
 ("cash_and_capital",[("cash_flow_proxy","cash_flow_proxy",">","cash_flow_proxy","prior_cash_flow_proxy")],
  ["cash_flow_proxy","adjusted_net_debt","adjusted_net_debt_ltm_adjusted_ebitda"],"Улучшение расчётного денежного остатка требует проверки влияния финансовых сервисов. Низкий скорректированный долг не устраняет риск изменения числа акций.",
  "Проверить денежные потоки финансовых сервисов, методику чистого долга и актуальное число акций.")],
"SBER":[
 ("bank_earnings",[("net_interest_margin","value",">","net_interest_margin","prior"),("cost_of_risk","value","<","cost_of_risk","prior")],
  ["net_income","net_interest_margin","cost_of_risk"],"Расширение процентной маржи и снижение стоимости риска совместимы с улучшением банковской прибыли. Причинный вклад каждого фактора пока не измерен.",
  "Сверить полный отчёт МСФО, чистый процентный доход, резервирование и качество кредитного портфеля."),
 ("capital_buffer",[("capital_adequacy_N20_0","quarter_change_pp","<",None,"0")],
  ["capital_adequacy_N20_0","roe","key_rate"],"Снижение нормативного показателя достаточности капитала требует анализа риск-взвешенных активов и источников капитала; это не равнозначно нарушению норматива.",
  "Проверить официальный норматив, действующее требование и его буферы, риск-взвешенные активы и капитал.")],
"X5":[
 ("financing_drag",[("operating_profit_ifrs16","value",">","operating_profit_ifrs16","prior"),("net_income_ifrs16","value","<","net_income_ifrs16","prior"),("net_finance_expense_ifrs16","value",">","net_finance_expense_ifrs16","prior")],
  ["operating_profit_ifrs16","net_income_ifrs16","net_finance_expense_ifrs16"],"Рост операционной прибыли при снижении чистой прибыли и росте финансовых расходов совместим с усилением финансовой нагрузки. Требуется сверка всех статей между операционной и чистой прибылью.",
  "Сверить таблицы МСФО с арендой, финансовые расходы и разовые статьи."),
 ("refinancing",[("net_debt_pre_ifrs16","value",">","net_debt_pre_ifrs16","prior")],
  ["net_debt_pre_ifrs16","adjusted_ocf_pre_ifrs16","key_rate"],"Рост чистого долга без учёта аренды делает стоимость рефинансирования предметом наблюдения. Валовые привлечения не означают равный прирост чистого долга.",
  "Проверить сроки и ставки выпусков, погашения, денежный поток и сверку арендных обязательств.")],
"GMKN":[
 ("commodity_exposure",[("ebitda","value",">",None,"0")],
  ["revenue","ebitda","ebitda_margin","USD_RUB_official"],"Положительная заявленная EBITDA не позволяет оценить устойчивость маржи без сопоставимых цен, объёмов реализации и затрат по металлам.",
  "Получить полный отчёт, сравнительные показатели, реализованные цены и объёмы никеля, меди и МПГ."),
 ("cash_quality",[("issuer_fcf","value",">","adjusted_issuer_fcf","value")],
  ["issuer_fcf","adjusted_issuer_fcf","net_debt_ebitda"],"Разрыв между заявленным и скорректированным свободным потоком указывает на необходимость сверить методики. Ни один показатель нельзя автоматически считать денежными средствами для распределения.",
  "Проверить расчёт обеих версий FCF, оборотный капитал, инвестиции и сроки погашения долга.")]
}

def number(v):
    n=Decimal(str(v))
    if not n.is_finite(): raise ValueError("Nonfinite evidence")
    return n

def evaluate(rule, by_metric):
    rid, predicates, metrics, hypothesis, check=rule
    refs=[]; tests=[]
    try:
        for metric in metrics:
            refs.append(by_metric[metric]["id"])
        for lm,lf,op,rm,rf in predicates:
            l=number(by_metric[lm]["data"][lf])
            r=number(by_metric[rm]["data"][rf] if rm else rf)
            if rm and by_metric[lm]["data"]["unit"]!=by_metric[rm]["data"]["unit"]:
                raise ValueError("Comparison unit mismatch")
            passed={">":l>r,"<":l<r,"==":l==r}[op]
            tests.append({"left_metric":lm,"left_field":lf,"left_value":str(l),"op":op,
                          "right_metric":rm,"right_field_or_literal":rf,"right_value":str(r),"passed":passed})
    except (KeyError,ValueError,ArithmeticError) as e:
        return {"rule_id":rid,"status":"insufficient_evidence","evidence_ids":refs,"error_type":type(e).__name__}
    triggered=all(t["passed"] for t in tests)
    return {"rule_id":rid,"status":"conditional_hypothesis" if triggered else "condition_not_met",
            "evidence_ids":refs,"predicates":tests,"hypothesis":hypothesis if triggered else None,"check":check}

def attach_primary_evidence(packets,evidence):
    ledgers=[json.loads(Path(__file__).with_name(name).read_text(encoding="utf-8")) for name in (
        "focused_primary_evidence_2026_09_30.json","issuer_release_text_evidence_2026_12_19.json")]
    if any(ledger.get("research_only") is not True or ledger.get("trading_enabled") is not False for ledger in ledgers):
        raise ValueError("Invalid source ledger")
    by_ticker={p["ticker"]:p for p in packets}
    results=[]
    documents=[(ledger,doc) for ledger in ledgers for doc in ledger["documents"]]
    for ledger,doc in documents:
        t=doc["ticker"]
        packet=by_ticker[t]
        by_metric={f["data"].get("metric"):f for f in packet["facts"] if f["type"]=="financial"}
        periods={f["data"].get("period_end") for f in by_metric.values()}
        if doc["period_end"] not in periods:
            results.append({"ticker":t,"status":"period_mismatch","metrics":[]})
            continue
        matched=[]; added=[]; unresolved=[]
        for m in doc["metrics"]:
            metric=m["metric"]
            source={"source_run":ledger.get("source_run"),"source_job":ledger.get("source_job"),
                    "retrieved_date":ledger.get("retrieved_date"),"source_kind":ledger.get("source_kind","retrieved_document"),
                    "source_url":doc["source_url"],"source_sha256":doc["sha256"],
                    "verification_status":doc["status"],"metric_evidence":m}
            old=by_metric.get(metric)
            if old:
                d=old["data"]
                scale=Decimal("1000") if d["unit"]=="billion RUB" and m["unit"]=="million RUB" else Decimal(1)
                if d.get("period_end")!=doc["period_end"] or (scale==1 and d["unit"]!=m["unit"]):
                    unresolved.append({"metric":metric,"reason":"period_or_unit_mismatch"})
                    continue
                # MTS baseline was rounded to 0.1 billion RUB. Do not silently overwrite it.
                tolerance=Decimal("0.05") if scale==1000 else Decimal("0")
                checks=[abs(number(d["value"])-number(m["value"])/scale)<=tolerance]
                if "prior" in d:
                    checks.append("prior" in m and abs(number(d["prior"])-number(m["prior"])/scale)<=tolerance)
                if "yoy_pct_reported" in d:
                    if "prior" not in m or number(m["prior"])==0:
                        checks.append(False)
                    else:
                        change=(number(m["value"])/number(m["prior"])-1)*100
                        checks.append(abs(number(d["yoy_pct_reported"])-change)<=Decimal("0.06"))
                if "quarter_change_pp" in d:
                    checks.append("quarter_change_pp" in m and number(d["quarter_change_pp"])==number(m["quarter_change_pp"]))
                ev=evidence[old["id"]]
                ev["primary_source_comparison"]=source
                if all(checks):
                    ev["source_quality_override"]=doc["status"]
                    matched.append(metric)
                else:
                    ev["source_quality_override"]="primary_source_comparison_discrepancy"
                    unresolved.append({"metric":metric,"reason":"numeric_mismatch"})
            elif t=="MTSS" and metric in {"operating_cash_flow","databook_net_income"}:
                key=f"{t}:primary:{metric}"
                item={"id":key,"type":"financial",
                      "data":{"metric":metric,"value":m["value"],"prior":m["prior"],"unit":m["unit"],
                              "period_end":doc["period_end"]},"status":doc["status"]}
                packet["facts"].append(item)
                evidence[key]={**item,"ticker":t,"source_url":doc["source_url"],
                               "primary_source_comparison":source,"source_quality_override":doc["status"],
                               "independent_reverification_in_this_run":False}
                added.append(metric)
        results.append({"ticker":t,"status":"reviewed_saved_source_evidence",
                        "matched_metrics":matched,"additional_metrics":added,"unresolved":unresolved})
    return results

def main():
    parser=argparse.ArgumentParser(description="Evaluate research rules on the supplied information snapshot")
    parser.add_argument("--input",default="refresh/issuer_information_refresh.json")
    parser.add_argument("--source-run",type=int,default=50509736663)
    args=parser.parse_args()
    if args.source_run<=0: raise ValueError("Invalid source run")
    source=Path(args.input).read_bytes()
    refresh=json.loads(source)
    packets,evidence=make_packets(refresh,allow_partial=True)
    if {p["ticker"] for p in packets}!=set(RULES): raise ValueError("Issuer coverage")
    reviews=[]
    # Annotate preliminary baseline before attaching metric-specific evidence.
    for p in packets:
        ticker=p["ticker"]
        # The stored financial values are not automatically re-verified by this module.
        for item in p["facts"]:
            e=evidence[item["id"]]
            e["independent_reverification_in_this_run"]=False
            if item["type"]=="financial" and ticker in {"GMKN","SBER","X5"}:
                e["source_quality_override"]="preliminary_saved_source_claim_requires_primary_recheck"
            elif item["type"]=="financial" and ticker=="PHOR":
                e["source_quality_override"]="primary_pdf_text_column_visual_review_pending"
    primary_comparisons=attach_primary_evidence(packets,evidence)
    for p in packets:
        ticker=p["ticker"]
        by_metric={f["data"]["metric"]:f for f in p["facts"] if "metric" in f["data"]}
        hypotheses=[evaluate(r,by_metric) for r in RULES[ticker]]
        for h in hypotheses:
            qualities={eid:evidence[eid].get("source_quality_override",evidence[eid]["status"]) for eid in h["evidence_ids"]}
            pending=[eid for eid,q in qualities.items() if any(token in q.lower() for token in ("pending","preliminary","discrepancy","unverified"))]
            h["evidence_quality"]=qualities
            h["primary_verification_pending_ids"]=pending
            h["economic_effect_verified"]=False
            if h["status"]=="conditional_hypothesis" and pending:
                h["evidence_readiness"]="arithmetic_match_primary_review_pending"
            elif h["status"]=="conditional_hypothesis":
                h["evidence_readiness"]="arithmetic_match_saved_evidence_only"
            else:
                h["evidence_readiness"]=h["status"]
        reviews.append({"ticker":ticker,"hypotheses":hypotheses,"limitations":p["limitations"],
                        "method":"explicit_author_defined_rules_not_model_output"})
    counts={}
    for p in reviews:
        for h in p["hypotheses"]: counts[h["status"]]=counts.get(h["status"],0)+1
    out={"research_only":True,"trading_enabled":False,"ai_used":False,"source_run":args.source_run,
         "source_sha256":hashlib.sha256(source).hexdigest(),"baseline_as_of":refresh["baseline_as_of"],
         "observed_at":refresh["observed_at"],"source_collection_complete":refresh["collection_complete"],
         "source_failures":refresh["failures"],"primary_source_comparisons":primary_comparisons,"reviews":reviews,"evidence":evidence,"counts":counts,
         "limitations":["Predicates use saved evidence, not newly verified disclosures. Preliminary source claims require rechecking.",
            "Rule matches are arithmetic conditions, not established economic causality.",
            "No backtesting, ranking, price forecast, recommendation, allocation or orders.",
            "Rules are fixed for the current eight issuers and do not infer new business models."]}
    Path("issuer_rule_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Экономический обзор по сохранённым данным","Финансовая база: "+out["baseline_as_of"],
           "Полнота входного сбора: "+str(out["source_collection_complete"]),
           "Ошибки сбора: "+json.dumps(out["source_failures"],ensure_ascii=False),
           "Явные экономические правила; ИИ не вызывался. Условные гипотезы, не торговые сигналы.",
           "Первичные раскрытия в этом запуске заново не загружались. Сбер и Норникель: отдельные цифры сверены с индексированным текстом пресс-релизов; полные отчёты ещё не получены. PHOR и X5 PDF требуют визуальной проверки. МТС: отдельные показатели сверены по ячейкам Databook."]
    for p in reviews:
        lines.extend(["","## "+p["ticker"]])
        for h in p["hypotheses"]:
            lines.append("- "+h["rule_id"]+": "+h["status"]+"; "+h["evidence_readiness"])
            if h.get("hypothesis"): lines.extend(["  - "+h["hypothesis"],"  - Проверить: "+h["check"]])
            for eid in h["evidence_ids"]:
                e=evidence[eid]
                source_url=e.get("primary_source_comparison",{}).get("source_url",e["source_url"])
                lines.append("  - "+json.dumps(e["data"],ensure_ascii=False)+" ["+e.get("source_quality_override",e["status"])+"]("+source_url+")")
        print("RULE_PROFILE",p["ticker"],json.dumps([{"rule_id":h["rule_id"],"status":h["status"]} for h in p["hypotheses"]],ensure_ascii=False))
    Path("issuer_rule_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("PRIMARY_SOURCE_COMPARISONS",json.dumps(primary_comparisons,ensure_ascii=False))
    print("RULE_COVERAGE",len(reviews),json.dumps(counts))
    print("RULE_INPUT_COMPLETENESS",out["source_collection_complete"],json.dumps(out["source_failures"]))
    if counts.get("insufficient_evidence"): raise SystemExit("Incomplete evidence")

if __name__=="__main__":
    main()
