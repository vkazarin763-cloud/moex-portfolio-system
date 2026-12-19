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
