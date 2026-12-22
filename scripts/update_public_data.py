#!/usr/bin/env python3
"""Public read-only updater for JAYD Swimwear AU stock & drop tracker.

Fetches JAYD Australia's official public Shopify UCP MCP catalog + real-time
sitemaps ($0 cost, zero credentials) and writes compact public JSON files
under `data/` for GitHub Pages.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SNAPSHOT_PATH = DATA / "snapshot.json"
EVENTS_PATH = DATA / "events.json"
SEEN_PATH = DATA / "seen.json"

KST = timezone(timedelta(hours=9))
DOMAIN = "https://jaydswimwear.com"
MCP_URL = "https://jaydswimwear.myshopify.com/api/ucp/mcp"
PROFILE_URL = "https://jaydswimwear.com/.well-known/ucp"
SITEMAP_INDEX = "https://jaydswimwear.com/sitemap.xml"

KNOWN_MODELS = [
    "LENNOX", "IBIZA", "ZAMBIA", "RIVA", "TALLOW", "ZIMMY", "APSLEY",
    "ISLA", "ALBI", "LEVANTO", "SORAYA", "FINLEY", "SIENA", "AIRLIE",
    "AMALFI", "VIENNA", "CABANA", "SWIM CAP", "TOWEL", "BAG", "CAP",
]

COLOR_MAP: dict[str, tuple[str, str]] = {
    "black": ("🖤", "블랙"),
    "carbon": ("🖤", "카본(다크차콜)"),
    "charcoal": ("🩶", "차콜"),
    "navy": ("🫐", "네이비"),
    "storm": ("🩶", "스톰(슬레이트블루)"),
    "cobalt": ("🔵", "코발트(로얄블루)"),
    "atlantic": ("💙", "아틀란틱(딥블루)"),
    "mykonos": ("🩵", "미코노스(하늘·아쿠아)"),
    "nordic": ("🧊", "노르딕(아이스블루)"),
    "breeze": ("🫧", "브리즈(연하늘)"),
    "cove": ("🌊", "코브(청록·틸)"),
    "cancun": ("🐬", "칸쿤(터콰이즈)"),
    "laguna": ("🌊", "라구나(블루그린)"),
    "sea mist": ("🫧", "씨미스트(민트)"),
    "mint": ("🌿", "민트"),
    "matcha": ("🍵", "말차(그린)"),
    "meadow": ("🌱", "메도우(연그린)"),
    "olive": ("🫒", "올리브(카키)"),
    "moss": ("🪴", "모스(딥그린)"),
    "ruby": ("🔴", "루비(레드)"),
    "red": ("🔴", "레드"),
    "sangria": ("🍷", "상그리아(버건디·와인)"),
    "fiesta": ("❤️‍🔥", "피에스타(코랄레드)"),
    "classic coral": ("🪸", "클래식코랄"),
    "blaze": ("🔥", "블레이즈(형광레드오렌지)"),
    "flare": ("🔥", "플레어(비비드코랄)"),
    "ignite": ("🧡", "이그나이트(네온오렌지레드)"),
    "neon orange": ("🧡", "네온오렌지"),
    "cinnamon": ("🤎", "시나몬(테라코타)"),
    "cacao": ("🤎", "카카오(딥브라운)"),
    "brown": ("🤎", "브라운"),
    "pink sorbet": ("🩷", "핑크소르베(선명한 핑크)"),
    "fairy floss": ("🩰", "페어리플로스(솜사탕 핑크)"),
    "fairy floss v2": ("🩰", "페어리플로스 v2(솜사탕 핑크)"),
    "pink": ("🩷", "핑크"),
    "shell": ("🐚", "쉘(연피치핑크)"),
    "orchid": ("🪻", "오키드(보라빛 핑크)"),
    "lilac haze": ("🪻", "라일락헤이즈(연보라)"),
    "murasaki": ("💜", "무라사키(딥퍼플)"),
    "acai": ("🍇", "아사이(딥베리퍼플)"),
    "purple": ("💜", "퍼플"),
    "sunshine": ("☀️", "선샤인(비비드옐로우)"),
    "daffodil": ("💛", "다포딜(레몬옐로우)"),
    "solana": ("💛", "솔라나(옐로우)"),
    "vibe": ("🌈", "바이브(멀티배색)"),
    "rave": ("🌈", "레이브(네온멀티)"),
    "splice": ("🎨", "스플라이스(컬러블록)"),
    "waikiki": ("🌺", "와이키키(트로피컬)"),
    "cabana": ("🏖️", "카바나(스트라이프)"),
}


def now_kst() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def detect_model(title: str) -> str:
    upper = (title or "").upper()
    for m in KNOWN_MODELS:
        if m in upper:
            if "CAP" in m:
                return "Swim Cap"
            return m.title()
    if "CAP" in upper:
        return "Swim Cap"
    if any(k in upper for k in ("BAG", "BACKPACK", "MESH")):
        return "Swim Bag"
    return "Other"


def detect_category(title: str, model: str, variants: list[dict[str, Any]]) -> str:
    upper = (title or "").upper()
    if ("CAP" in upper and "SWIM" in upper) or model == "Swim Cap":
        return "수모"
    if any(k in upper for k in ("BAG", "BACKPACK", "TOWEL", "GOGGLE", "BOTTLE", "STICKER")):
        return "수영 용품"
    if "GIRL" in upper or (variants and all("GIRL" in (v.get("t") or "").upper() for v in variants)):
        return "아동용(Girls)"
    if any(k in upper for k in ("BIKINI", "TOP", "BOTTOM", "BRIEF", "SEPARATE")):
        return "비키니·세퍼레이트"
    if "ONE PIECE" in upper or "ONE-PIECE" in upper:
        return "원피스"
    return "기타"


def parse_color(title: str) -> str:
    return title.split(" - ", 1)[1].strip() if " - " in title else ""


def describe_color(color: str) -> str:
    raw = (color or "").strip()
    if not raw:
        return ""
    parts = [p.strip() for p in re.split(r"[|/&+]|(?:\bx\b)", raw, flags=re.I) if p.strip()]
    emojis, ko = [], []
    for part in parts:
        hit = COLOR_MAP.get(part.lower())
        if hit:
            emojis.append(hit[0])
            ko.append(hit[1])
        else:
            ko.append(part)
    prefix = ("".join(emojis) + " ") if emojis else "🎨 "
    return f"{prefix}{' + '.join(ko)} ({raw})"


def minor_to_major(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return round(float(v) / 100.0, 2)
    except (TypeError, ValueError):
        return None


def ucp_page(cursor: str | None = None) -> dict[str, Any]:
    cat: dict[str, Any] = {"query": "", "pagination": {"limit": 50}}
    if cursor:
        cat["pagination"]["cursor"] = cursor
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "search_catalog",
            "arguments": {
                "meta": {"ucp-agent": {"profile": PROFILE_URL}},
                "catalog": cat,
            },
        },
    }
    req = urllib.request.Request(
        MCP_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=25) as res:
                raw = json.loads(res.read().decode("utf-8"))
            return json.loads(raw["result"]["content"][0]["text"])
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                time.sleep(min(int(exc.headers.get("Retry-After") or 20) + 1, 60))
                continue
            raise
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def fetch_sitemaps() -> tuple[set[str], dict[str, dict[str, str]]]:
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "img": "http://www.google.com/schemas/sitemap-image/1.1"}
    req = urllib.request.Request(SITEMAP_INDEX, headers={"User-Agent": "Mozilla/5.0"})
    idx = ET.fromstring(urllib.request.urlopen(req, timeout=20).read())
    prod_handles: set[str] = set()
    colls: dict[str, dict[str, str]] = {}
    for sm in idx.findall("s:sitemap/s:loc", ns):
        loc = (sm.text or "").strip()
        if "sitemap_products_" in loc:
            root = ET.fromstring(urllib.request.urlopen(urllib.request.Request(loc, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read())
            for u in root.findall("s:url", ns):
                uloc = (u.findtext("s:loc", default="", namespaces=ns) or "").strip()
                if "/products/" in uloc:
                    prod_handles.add(uloc.rsplit("/products/", 1)[1].split("?", 1)[0].strip("/"))
        elif "sitemap_collections_" in loc:
            root = ET.fromstring(urllib.request.urlopen(urllib.request.Request(loc, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read())
            for u in root.findall("s:url", ns):
                uloc = (u.findtext("s:loc", default="", namespaces=ns) or "").strip()
                if "/collections/" not in uloc:
                    continue
                h = uloc.rsplit("/collections/", 1)[1].split("?", 1)[0].strip("/")
                img = u.find("img:image", ns)
                title = (img.findtext("img:title", default="", namespaces=ns) if img is not None else "") or urllib.parse.unquote(h).replace("-", " ").title()
                colls[h] = {"h": h, "t": title.strip(), "u": uloc}
    return prod_handles, colls


def pid_num(pid: str) -> int:
    m = re.search(r"(\d+)$", str(pid or ""))
    return int(m.group(1)) if m else 0


def fetch_all_products() -> list[dict[str, Any]]:
    cursor = None
    by_id: dict[str, dict[str, Any]] = {}
    for page in range(25):
        if page > 0:
            time.sleep(1.8)
        data = ucp_page(cursor)
        for p in data.get("products") or []:
            pid = str(p.get("id") or "")
            if not pid:
                continue
            title = str(p.get("title") or "").strip()
            handle = str(p.get("handle") or "").strip()
            url = str(p.get("url") or f"{DOMAIN}/products/{handle}")
            media = p.get("media") or []
            img = next((m.get("url") for m in media if isinstance(m, dict) and m.get("url")), "")
            variants = []
            for v in p.get("variants") or []:
                po = v.get("price") or {}
                lo = v.get("list_price") or {}
                pr = minor_to_major(po.get("amount"))
                lp = minor_to_major(lo.get("amount"))
                if lp == 0:
                    lp = None
                variants.append({
                    "id": str(v.get("id") or ""),
                    "t": str(v.get("title") or "").strip(),
                    "p": pr,
                    "lp": lp,
                    "a": bool((v.get("availability") or {}).get("available")),
                    "c": str(v.get("checkout_url") or ""),
                })
            model = detect_model(title)
            cat = detect_category(title, model, variants)
            color = parse_color(title)
            prices = [v["p"] for v in variants if v["p"] is not None]
            lps = [v["lp"] for v in variants if v["lp"] is not None]
            min_p = min(prices) if prices else minor_to_major((p.get("price_range") or {}).get("min", {}).get("amount"))
            max_lp = max(lps) if lps else None
            in_sizes = [v["t"] for v in variants if v["a"]]
            by_id[pid] = {
                "id": pid,
                "h": handle,
                "t": title,
                "m": model,
                "col": color,
                "col_ko": describe_color(color),
                "cat": cat,
                "g": cat.startswith("아동용"),
                "u": url,
                "img": img,
                "p": min_p,
                "lp": max_lp,
                "sale": bool(min_p is not None and max_lp is not None and max_lp > min_p),
                "in": bool(in_sizes),
                "sz": in_sizes,
                "v": variants,
            }
        pag = data.get("pagination") or {}
        if not pag.get("has_next_page") or not pag.get("cursor"):
            break
        cursor = pag["cursor"]
    return list(by_id.values())


def main() -> None:
    ts = now_kst()
    prev_snap = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8")) if SNAPSHOT_PATH.exists() else None
    prev_events = json.loads(EVENTS_PATH.read_text(encoding="utf-8")) if EVENTS_PATH.exists() else []
    seen = json.loads(SEEN_PATH.read_text(encoding="utf-8")) if SEEN_PATH.exists() else {"handles": [], "collections": [], "max_seen_pid": 0}
    seen_handles = set(seen.get("handles") or [])
    seen_colls = set(seen.get("collections") or [])
    max_pid = int(seen.get("max_seen_pid") or 0)

    sm_handles, colls = fetch_sitemaps()
    # Keep only active storefront products (in live sitemap) so UCP archived ghost products never pollute public board or events
    prods = [p for p in fetch_all_products() if not sm_handles or p["h"] in sm_handles]
    if max_pid == 0 and prev_snap:
        max_pid = max((pid_num(p["id"]) for p in (prev_snap.get("products") or []) if not sm_handles or p["h"] in sm_handles), default=0)
    new_events: list[dict[str, Any]] = []

    if prev_snap:
        prev_by_id = {p["id"]: p for p in prev_snap.get("products") or []}
        for p in prods:
            old = prev_by_id.get(p["id"])
            if old is None:
                avail = [v for v in p["v"] if v["a"]]
                pnum = pid_num(p["id"])
                is_old_gen = max_pid > 0 and pnum > 0 and pnum < max_pid - 50_000_000_000
                is_ret = (p["h"] in seen_handles) or is_old_gen
                if is_ret and not avail:
                    continue
                new_events.append({
                    "at": ts, "type": "RESTOCK" if is_ret else "NEW_PRODUCT",
                    "h": p["h"], "t": p["t"], "m": p["m"], "col": p["col"], "col_ko": p["col_ko"],
                    "g": p["g"], "p": p["p"], "sz": [v["t"] for v in avail],
                    "ck": {v["t"]: v["c"] for v in avail if v["c"]}, "u": p["u"], "img": p["img"],
                })
                continue
            ov_map = {v["id"]: v for v in old.get("v") or []}
            restocked = [v for v in p["v"] if v["id"] in ov_map and not ov_map[v["id"]].get("a") and v["a"]]
            drops = [v for v in p["v"] if v["a"] and v["id"] in ov_map and ov_map[v["id"]].get("p") is not None and v["p"] is not None and v["p"] < ov_map[v["id"]]["p"] - 0.01]
            if restocked:
                new_events.append({
                    "at": ts, "type": "RESTOCK", "h": p["h"], "t": p["t"], "m": p["m"],
                    "col": p["col"], "col_ko": p["col_ko"], "g": p["g"], "p": p["p"],
                    "sz": [v["t"] for v in restocked],
                    "ck": {v["t"]: v["c"] for v in restocked if v["c"]}, "u": p["u"], "img": p["img"],
                })
            if drops:
                new_events.append({
                    "at": ts, "type": "PRICE_DROP", "h": p["h"], "t": p["t"], "m": p["m"],
                    "col": p["col"], "col_ko": p["col_ko"], "g": p["g"], "p": drops[0]["p"],
                    "old_p": ov_map[drops[0]["id"]]["p"], "sz": [v["t"] for v in drops],
                    "ck": {v["t"]: v["c"] for v in drops if v["c"]}, "u": p["u"], "img": p["img"],
                })

        if seen_colls:
            for ch, cinfo in colls.items():
                if ch not in seen_colls:
                    new_events.append({
                        "at": ts, "type": "NEW_COLLECTION", "h": ch, "t": cinfo["t"], "m": "Collection",
                        "col": "", "col_ko": "", "g": False, "p": None, "sz": [], "ck": {}, "u": cinfo["u"], "img": "",
                    })

    seen_handles.update(p["h"] for p in prods if p["h"])
    seen_colls.update(colls.keys())
    max_pid = max([max_pid] + [pid_num(p["id"]) for p in prods])

    # Sort products: in-stock adult swimsuits first, then rest
    prods.sort(key=lambda p: (p["g"], not p["in"], not p["sale"], p["m"], p["t"]))

    in_v = sum(1 for p in prods for v in p["v"] if v["a"])
    tot_v = sum(len(p["v"]) for p in prods)
    snap_out = {
        "updated_at": ts,
        "stats": {
            "products": len(prods),
            "in_stock_products": sum(1 for p in prods if p["in"]),
            "in_stock_variants": in_v,
            "total_variants": tot_v,
            "sale_products": sum(1 for p in prods if p["sale"] and p["in"]),
        },
        "color_map": COLOR_MAP,
        "products": prods,
    }
    merged_events = (new_events + prev_events)[:150]

    write_json(SNAPSHOT_PATH, snap_out)
    write_json(EVENTS_PATH, merged_events)
    write_json(SEEN_PATH, {"handles": sorted(seen_handles), "collections": sorted(seen_colls), "max_seen_pid": max_pid})
    print(f"Updated public data at {ts}: {len(prods)} products ({in_v}/{tot_v} variants in stock), +{len(new_events)} events")


if __name__ == "__main__":
    main()
