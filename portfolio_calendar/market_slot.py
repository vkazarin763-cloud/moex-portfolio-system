"""January 4, 2027: read-only diagnostics. Never publishes identifiers."""
from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
import route
from route import d,MSK,require
p=d.p

def history():
    paper=route.restore()
    watch={}
    h=d.evidence(watch)
    subset={k:v for k,v in watch.items() if v=="diagnostic_analysis"}
    require(len(paper["book"]["positions"])==41 and h["screened"]==62 and h["long_watch"]==41,"archive")
    return subset,dict(positions=41,screened=62,long_watch=41,asof=h["asof"],
                       stages=h["filing_queue"],selected=len(subset),fresh=h["screened"]-h["no_quote_pass"])

if __name__=="__main__":
    if sys.argv[1:]==["history"]:
        print("HISTORY",json.dumps(history()[1]))
