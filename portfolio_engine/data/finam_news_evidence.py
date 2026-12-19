"""Issuer attribution gate for Finam research. Never verifies an economic effect."""
import hashlib
import json
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ALIASES = {
    "MTSS": r"(?<!\w)(?:мтс|mtss)(?!\w)",
    "NVTK": r"(?<!\w)(?:новатэк\w*|nvtk)(?!\w)",
    "PHOR": r"(?<!\w)(?:фосагро|phor)(?!\w)",
    "PLZL": r"(?<!\w)(?:полюс(?:а|у|ом|е)?|plzl)(?!\w)",
    "YDEX": r"(?<!\w)(?:яндекс\w*|ydex)(?!\w)",
}
TOPICS = {
    "reporting": r"отч[её]тност|мсфо|рсбу|выручк|чист(?:ая|ой|ую)\s+прибыл|чист(?:ый|ого)\s+убыт|ebitda",
    "dividends": r"дивиденд",
    "debt": r"реструктуризац|долгов|дефолт|кредитн|облигаци",
    "investment": r"капвложен|инвестпрограмм|строительств|запуск\s+проект",
    "sanctions": r"санкци|лицензи|ограничени",
    "corporate": r"совет\s+директоров|выкуп|реорганизац|поглощен|корпоративн\w+\s+действи",
}
COMMENTARY = re.compile(r"обзор|прогноз|наш[аи]?\s+(?:ожидани|оценк)|по\s+наш(?:им|ей)\s+оценк|стратеги[яию]|подборк|топ[- ]?\d|аналитик|рынок\s+акци|лучшие\s+акции|инвестиционн\w+\s+иде", re.I)
OTHER_COMPANIES = re.compile(r"(?<!\w)(?:лукойл\w*|lkoh|сбербанк\w*|сбер|sber|газпром\w*|gazp|втб|vtbr|займер\w*|zaym)(?!\w)", re.I)
HEADLINE_CONTEXT = re.compile(r"что\s+не\s+так|перспективн|потенциал\s+роста|выглядит|свободных\s+денег|в\s+ожидании|основные\s+события|если\s+|может\s+|могут\s+|вероятност|предпосылк|приблизит|акции.{0,100}(?:растут|падают|подскочили|снизились|выросли)", re.I)
GUIDANCE = re.compile(r"рассчитывает|ожидает|планирует|намерен|прогнозирует|ориентир", re.I)
REPORTED_ACTION = re.compile(r"опубликовал|представил|сообщил|(?:выросл|снизил|увеличил|сократил|достигл|составил)|рекомендовал|одобрил|утвердил|подтвердил|повысил|понизил|объявил|завершил|разместил|погасил|вступил", re.I)
SUBSIDIARY_AMBIGUITY = {"MTSS": re.compile(r"мтс[\s-]+банк|mts[\s-]+bank", re.I)}
BLOCK = {"p", "div", "section", "article", "br", "li", "tr", "h1", "h2", "h3", "h4", "blockquote", "table", "figure", "ul", "ol"}

class TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.hidden += 1
        elif not self.hidden:
            if tag in BLOCK:
                self.parts.append("\n")
            elif tag in {"td", "th"}:
                self.parts.append(" | ")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"}:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

def normalize(raw):
    parser = TextParser()
    parser.feed(raw or "")
    parser.close()
    return "\n".join(line for line in
        (re.sub(r"\s+", " ", x).strip() for x in "".join(parser.parts).splitlines())
        if line)

def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def mentions(text):
    return sorted(t for t, pattern in ALIASES.items() if re.search(pattern, text, re.I))

def topics(text):
    return sorted(t for t, pattern in TOPICS.items() if re.search(pattern, text, re.I))

def segments(text):
    # Offsets are measured in the normalized document, never in raw HTML.
    # Preserve complete paragraph/table-row spans rather than cutting at 180 chars.
    for block in re.finditer(r"[^\n]+", text):
        yield {"start": block.start(), "end": block.end(), "text": block.group()}

def evidence_for(text, ticker):
    out = []
    for span in segments(text):
        names = mentions(span["text"])
        labels = topics(span["text"])
        if ticker not in names or not labels:
            continue
        out.append({**span, "topics": labels,
                    "multiple_issuers": len(names) > 1 or bool(OTHER_COMPANIES.search(span["text"])),
                    "commentary": bool(COMMENTARY.search(span["text"]))})
    return out

def classify(row, ticker, title, body, blocked):
    title_names = mentions(title)
    title_topics = topics(title)
    spans = evidence_for(body, ticker)
    title_direct = title_names == [ticker] and bool(title_topics) and not OTHER_COMPANIES.search(title)
    ambiguous = ticker in SUBSIDIARY_AMBIGUITY and bool(SUBSIDIARY_AMBIGUITY[ticker].search(title))
    direct_spans = [s for s in spans if not s["multiple_issuers"] and not s["commentary"]]
    if blocked:
        state = "provider_moderation_deferred"
    elif ambiguous or COMMENTARY.search(title) or HEADLINE_CONTEXT.search(title) or len(title_names) > 1 or OTHER_COMPANIES.search(title):
        state = "context_only"
    elif title_direct and row["source"] == "depositary":
        state = "corporate_notice_candidate"
    elif title_direct and GUIDANCE.search(title):
        state = "issuer_guidance_candidate"
    elif title_direct and direct_spans and REPORTED_ACTION.search(title):
        state = "issuer_event_candidate"
    elif spans or ticker in title_names:
        state = "context_only"
    else:
        state = "insufficient_evidence"
    return {
        "ticker": ticker, "state": state, "title_topics": title_topics,
        "title_mentions": title_names, "evidence_spans": spans,
        "event_verified": False, "economic_effect_verified": False,
        "eligible_for_human_review": state in {"corporate_notice_candidate", "issuer_event_candidate", "issuer_guidance_candidate"},
    }

def identity(row):
    return (row["source"], row["news_id"], row["version"], row["body_sha256"])

def audit_old(old):
    review = old.get("review")
    if not review:
        return "missing_review"
    quote = normalize(review["evidence"])
    if old["ticker"] not in mentions(quote):
        return "missing_issuer_in_citation"
    if not topics(quote):
        return "missing_event_in_citation"
    if OTHER_COMPANIES.search(quote) or len(mentions(quote)) > 1:
        return "ambiguous_attribution"
    return "citation_candidate_only"

def build(originals, old):
    if originals.get("research_only") is not True or originals["missing"] or originals["failed"]:
        raise ValueError("Incomplete original dataset")
    if old.get("research_only") is not True:
        raise ValueError("Not a research artifact")
    blocked = {identity(r) for r in old["results"]
               if any(f.get("stage") == "Provider moderation" for f in r.get("failures", []))}
    seen = set()
    documents = []
    links = []
    for row in originals["originals"]:
        ident = identity(row)
        if ident in seen or digest(row["body"]) != row["body_sha256"]:
            raise ValueError("Duplicate or corrupt original")
        seen.add(ident)
        title, body = normalize(row["title"]), normalize(row["body"])
        doc = {"identity": list(ident), "title": title, "body": body,
               "normalized_sha256": digest(title + "\n" + body),
               "published_at": row["published_at"], "normalization": "html_text_v1"}
        documents.append(doc)
        for ticker in sorted(set(row["tickers"])):
            result = classify(row, ticker, title, body, ident in blocked)
            links.append({"identity": list(ident), "title": title,
                          "published_at": row["published_at"], **result})
    old_audit = []
    for r in old["results"]:
        if identity(r) not in seen:
            raise ValueError("Review source missing")
        old_audit.append({"ticker": r["ticker"], "identity": list(identity(r)),
                          "status": audit_old(r), "usable_as_economic_signal": False})
    return {"research_only": True, "trading_enabled": False,
            "originals_run": 50492749902, "previous_reviews_run": 50492954056,
            "documents": documents, "links": links, "previous_review_audit": old_audit}

def main():
    report = build(json.loads(Path("originals/news_originals.json").read_text()),
                   json.loads(Path("previous/news_review.json").read_text()))
    Path("issuer_news_evidence.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print("EVIDENCE_TOTAL", len(report["documents"]), len(report["links"]))
    for ticker in ALIASES:
        links = [r for r in report["links"] if r["ticker"] == ticker]
        print("EVIDENCE_COUNTS", ticker, json.dumps(Counter(r["state"] for r in links)))
        for r in links:
            if r["eligible_for_human_review"]:
                print("EVIDENCE_CANDIDATE", json.dumps({
                    "ticker": ticker, "identity": r["identity"][:3], "title": r["title"][:300],
                    "state": r["state"], "topics": r["title_topics"]}, ensure_ascii=False))
    for audit in report["previous_review_audit"]:
        print("OLD_REVIEW_AUDIT", audit["ticker"], audit["status"])

if __name__ == "__main__":
    main()
