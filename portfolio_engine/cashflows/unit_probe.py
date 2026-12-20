"""Public schema diagnostics; do not log company profiles or responses."""
import json
import re
from pathlib import Path
import requests
from ..data.fns_disclosure_probe import get

def inspect(value, prefix=""):
    if isinstance(value,dict):
        for k,v in value.items():
            path=prefix+"."+k
            if re.search("oke|measure|unit|scale|dimension|currency|razmer",k,re.I):
                print("UNIT",path,str(v) if str(v).isdigit() and len(str(v))<=4 else type(v).__name__)
            if isinstance(v,(dict,list)):
                inspect(v,path)
    elif isinstance(value,list) and value:
        inspect(value[0],prefix+"[]")


if __name__=="__main__":
    oid=json.loads(Path("docs/portfolio/data/gir_checks.json").read_text())["records"][0]["organization_id"]
    forms,_=get(requests.Session(),f"/nbo/organizations/{oid}/bfo/")
    for form in forms:
        if str(form["period"]) in ("2024","2025"):
            print("FORM",form["period"],sorted(form))
            for item in form["typeCorrections"]:
                if item["type"]==12:
                    print("SCHEMA",sorted(item["correction"]))
            inspect(form)
