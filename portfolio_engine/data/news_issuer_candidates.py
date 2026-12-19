"""Conservative headline-only issuer candidates; not verified identity."""
import re
ALIASES={
"SBER":("сбербанк",), "GAZP":("газпром",), "LKOH":("лукойл",),
"GMKN":("норникель","норильский никель"),"NVTK":("новатэк",),
"PHOR":("фосагро",),"YDEX":("яндекс",),"PLZL":("полюс",),
"TRNFP":("транснефть",),"SIBN":("газпром нефть",),
"VKCO":("вк компания","vk company"),"SMLT":("группа самолет",),
"MDMG":("мать и дитя",),"CHMF":("северсталь",),
"ALRS":("алроса",),"ROSN":("роснефть",),"MTSS":("мобильные телесистемы",),
"RTKM":("ростелеком",),"AFLT":("аэрофлот",),"POSI":("positive technologies",),
"VTBR":("банк втб",),"TATN":("татнефть",),"RUAL":("русал",),
"MOEX":("московская биржа",),"NLMK":("новолипецкий металлургический комбинат",),
}
def headline_candidates(title, universe):
    normalized=title.casefold().replace("ё","е")
    # Avoid attributing the subsidiary name to the parent by substring.
    normalized=re.sub(r"(?<!\w)газпром[\s-]+нефть(?!\w)","газпром_нефть",normalized)
    found=set()
    for ticker,aliases in ALIASES.items():
        if ticker not in universe: continue
        for alias in aliases:
            alias=alias.replace("газпром нефть","газпром_нефть")
            if re.search(r"(?<!\w)"+re.escape(alias)+r"(?!\w)",normalized):
                found.add(ticker)
    return found

def normalize(value):
    return " ".join(re.findall(r"[^\W_]+",value.casefold().replace("ё","е")))

def inventory_aliases(shares):
    """Use unique multiword exchange short names; reject ambiguous labels."""
    owners={}
    for row in shares:
        name=normalize(row.get("shortname") or "")
        if len(name)<8 or len(name.split())<2: continue
        if name.split()[-1] in {"ап","ао","пао","п","прив","об"}: continue
        owners.setdefault(name,set()).add(row["secid"])
    return {name:next(iter(ids)) for name,ids in owners.items() if len(ids)==1}

def inventory_candidates(text, aliases):
    normalized=" "+normalize(text)+" "
    return {ticker for name,ticker in aliases.items() if " "+name+" " in normalized}

EVENT_PATTERNS={
    "financial_reporting":r"отчетност|финансовые результат|мсфо|рсбу",
    "dividends":r"дивиденд",
    "debt":r"долговая нагрузка|дефолт|реструктуризац|погашение долга",
    "sanctions":r"санкци",
    "corporate_actions":r"реорганизац|выкуп акци|допэмисси|слияние|поглощение",
}
def event_candidates(text):
    normalized=normalize(text)
    return {label for label,pattern in EVENT_PATTERNS.items() if re.search(pattern,normalized)}
