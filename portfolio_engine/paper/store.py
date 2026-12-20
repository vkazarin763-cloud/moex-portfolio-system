"""One compare-and-swap per slot. Never retry an ambiguous write blindly."""
import os
import requests

URL = "https://hbvyrznthzpstutcriuw.supabase.co/rest/v1/lt_paper_v1"


def request(slot, revision=None, payload=None):
    if slot not in ("research", "verified", "book", "news", "monitor"):
        raise ValueError("Unknown slot")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    headers = {"Authorization": "Bearer " + key, "apikey": key, "Prefer": "return=representation"}
    if key.startswith("sb_secret_"):
        headers.pop("Authorization")
    params = {"slot": "eq." + slot, "select": "revision,payload"}
    body = None
    if revision is not None:
        if slot == "verified":
            raise ValueError("Verified evidence is read only")
        params["revision"] = f"eq.{revision}"
        body = {"revision": revision+1, "payload": payload}
    r = requests.request("PATCH" if body else "GET", URL, params=params, headers=headers,
                         json=body, timeout=15, allow_redirects=False)
    if r.status_code != 200:
        raise RuntimeError(f"Paper database HTTP {r.status_code}")
    rows = r.json()
    if len(rows) != 1 or (body and rows[0] != body):
        raise RuntimeError("Paper revision conflict or missing slot")
    return rows[0]["revision"], rows[0]["payload"]
