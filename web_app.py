"""本地网页版配装求解器：约束设置 + 配装结果 + 装备屏蔽列表。

作者: @德德Dellyla
运行:
    python web_app.py --open
然后浏览器打开 http://127.0.0.1:8000
"""

import argparse
import json
import os
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import pandas as pd

from solve_gear import ITEM_META_COLS, solve_gear_data

BASE_DIR = Path(__file__).resolve().parent
ITEMS_PATH = BASE_DIR / "solver_items.csv"
SETS_PATH = BASE_DIR / "solver_sets.csv"
INDEX_PATH = BASE_DIR / "index.html"
BLOCKLIST_PATH = BASE_DIR / "blocklist.json"
DEFAULT_BLOCKLIST_PATH = BASE_DIR / "default_blocklist.json"

# 前端展示用：属性名、单位、槽位名
STAT_LABELS = {
    "armor": "护甲",
    "sta": "耐力",
    "str": "力量",
    "agi": "敏捷",
    "int": "智力",
    "defense": "防御等级",
    "dodge": "闪避",
    "parry": "招架",
    "block": "格挡",
    "block_value": "格挡值",
    "hit": "命中",
    "crit": "暴击",
    "ap": "攻击强度",
    "spell_power": "法术强度",
    "healing": "治疗强度",
    "spell_crit": "法术暴击",
    "expertise": "精准",
    "mp5": "五回",
}
STAT_UNITS = {"hit": "%", "crit": "%", "spell_crit": "%", "mp5": ""}
STAT_ORDER = [
    "spell_power", "healing", "int", "defense", "hit", "sta", "armor",
    "str", "agi", "ap", "crit", "dodge", "parry", "block", "block_value",
    "spell_crit", "expertise", "mp5",
]
SLOT_NAMES = {
    1: "头盔", 2: "项链", 3: "护肩", 5: "胸甲", 6: "腰带", 7: "腿甲",
    8: "靴子", 9: "护腕", 10: "手套", 11: "戒指", 12: "饰品",
    13: "单手武器", 14: "盾牌", 15: "远程", 16: "披风",
    17: "双手武器", 21: "主手武器",
}

_items_cache = {"mtime": None, "df": None}
_solve_lock = threading.Lock()


def get_items_df() -> pd.DataFrame:
    """按文件修改时间缓存装备表，重新导出 CSV 后无需重启服务。"""
    mtime = ITEMS_PATH.stat().st_mtime
    if _items_cache["df"] is None or _items_cache["mtime"] != mtime:
        _items_cache["df"] = pd.read_csv(ITEMS_PATH)
        _items_cache["mtime"] = mtime
    return _items_cache["df"]


def stat_keys() -> list[str]:
    df = get_items_df()
    present = [c for c in df.columns if c not in ITEM_META_COLS]
    ordered = [c for c in STAT_ORDER if c in present]
    ordered += [c for c in present if c not in ordered]
    return ordered


def _clean_keywords(raw) -> list[str]:
    clean, seen = [], set()
    for kw in raw or []:
        text = str(kw).strip()
        if not text or len(text) > 60:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        clean.append(text)
    return clean


def load_blocklist() -> dict:
    """屏蔽规则：
    {
        "blocked":  [id],   # 不使用（TAQ 等确定不用的装备）
        "ignored":  [id],   # 暂时忽略（可能能用，可一键全部取消）
        "keywords": [str],  # 名称关键词屏蔽
    }

    兼容旧版纯 id 列表 / {"items": [...]} 格式，旧数据统一归入“不使用”。
    """
    empty = {"blocked": [], "ignored": [], "keywords": []}
    path = BLOCKLIST_PATH if BLOCKLIST_PATH.exists() else DEFAULT_BLOCKLIST_PATH
    if not path.exists():
        return empty
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, TypeError):
        return empty
    if isinstance(data, list):
        return {"blocked": sorted({int(x) for x in data}), "ignored": [], "keywords": []}
    if isinstance(data, dict):
        blocked_src = data.get("blocked")
        if blocked_src is None:
            blocked_src = data.get("items") or []
        blocked = {int(x) for x in blocked_src}
        ignored = {int(x) for x in data.get("ignored") or []} - blocked
        return {
            "blocked": sorted(blocked),
            "ignored": sorted(ignored),
            "keywords": _clean_keywords(data.get("keywords")),
        }
    return empty


def save_blocklist(block: dict) -> None:
    blocked = {int(x) for x in block.get("blocked") or []}
    ignored = {int(x) for x in block.get("ignored") or []} - blocked
    payload = {
        "blocked": sorted(blocked),
        "ignored": sorted(ignored),
        "keywords": _clean_keywords(block.get("keywords")),
    }
    tmp = BLOCKLIST_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, BLOCKLIST_PATH)


def keyword_mask(df: pd.DataFrame, keyword: str):
    names = df["name"].fillna("").astype(str)
    return names.str.contains(keyword, case=False, regex=False)


def blocked_ids(df: pd.DataFrame, block: dict) -> set[int]:
    """展开出所有本次求解不可用的 id：不使用 + 暂时忽略 + 关键词命中。"""
    ids = {int(x) for x in block.get("blocked") or []}
    ids.update(int(x) for x in block.get("ignored") or [])
    for keyword in block.get("keywords") or []:
        ids.update(df.loc[keyword_mask(df, keyword), "id"].astype(int).tolist())
    return ids


def wowhead_item_url(item_id: int, name: str) -> str:
    base = f"https://www.wowhead.com/forever/cn/item={item_id}"
    slug = re.sub(r"[^0-9a-zA-Z一-鿿]+", "-", str(name or "").lower()).strip("-")
    return f"{base}/{quote(slug, safe='-')}" if slug else base


def wowhead_set_url(set_id: int) -> str:
    return f"https://www.wowhead.com/forever/cn/item-set={set_id}"


def item_stats(row: pd.Series, keys: list[str]) -> dict:
    out = {}
    for k in keys:
        try:
            v = float(row[k])
        except (TypeError, ValueError):
            continue
        if v != 0:
            out[k] = round(v, 4)
    return out


def item_brief(row: pd.Series, keys: list[str], blocked: bool,
               blocked_by: str | None = None, matched_keyword: str | None = None) -> dict:
    item_id = int(row["id"])
    raw_name = "" if pd.isna(row["name"]) else str(row["name"])
    return {
        "id": item_id,
        "name": raw_name or f"未知装备 #{item_id}",
        "url": wowhead_item_url(item_id, raw_name),
        "slot_id": int(row["slot_id"]),
        "slot_name": SLOT_NAMES.get(int(row["slot_id"]), "其他"),
        "quality": int(row["quality"]),
        "itemset": int(row["itemset"]),
        "stats": item_stats(row, keys),
        "blocked": blocked,
        "blocked_by": blocked_by,              # "item" / "keyword" / None
        "matched_keyword": matched_keyword,
    }


def _item_list_payload(df: pd.DataFrame, keys: list[str], by_id: dict,
                       item_ids: list[int], reason: str) -> list[dict]:
    out = []
    for item_id in item_ids:
        row = by_id.get(item_id)
        if row is None:
            out.append({
                "id": item_id, "name": f"未知装备 #{item_id}", "url": wowhead_item_url(item_id, ""),
                "slot_id": 0, "slot_name": "—", "quality": 0, "itemset": 0,
                "stats": {}, "blocked": True, "blocked_by": reason, "matched_keyword": None,
            })
        else:
            out.append(item_brief(row, keys, True, reason))
    return out


def blocklist_payload() -> dict:
    df = get_items_df()
    keys = stat_keys()
    block = load_blocklist()
    by_id = {int(r["id"]): r for _, r in df.iterrows()}

    blocked = _item_list_payload(df, keys, by_id, block["blocked"], "blocked")
    ignored = _item_list_payload(df, keys, by_id, block["ignored"], "ignored")

    keywords = []
    matched = set()
    for keyword in block["keywords"]:
        mask = keyword_mask(df, keyword)
        ids = df.loc[mask, "id"].astype(int).tolist()
        matched.update(ids)
        keywords.append({"keyword": keyword, "match_count": len(ids)})

    return {
        "blocked": blocked,
        "ignored": ignored,
        "keywords": keywords,
        "matched_count": len(matched),
        "counts": {
            "blocked": len(blocked),
            "ignored": len(ignored),
            "keywords": len(keywords),
            "keyword_matched": len(matched),
        },
    }


def search_items(query: str, limit: int = 30) -> list[dict]:
    df = get_items_df()
    keys = stat_keys()
    block = load_blocklist()
    blocked_item_ids = set(block["blocked"])
    ignored_item_ids = set(block["ignored"])
    keywords = block["keywords"]
    q = (query or "").strip()
    if q:
        name_mask = df["name"].fillna("").astype(str).str.contains(q, case=False, regex=False)
        if q.isdigit():
            id_mask = df["id"].astype(str).str.startswith(q)
            mask = name_mask | id_mask
        else:
            mask = name_mask
        sub = df[mask].copy()
    else:
        sub = df.copy()

    def reason_for(row):
        item_id = int(row["id"])
        if item_id in blocked_item_ids:
            return True, "blocked", None
        if item_id in ignored_item_ids:
            return True, "ignored", None
        name = "" if pd.isna(row["name"]) else str(row["name"])
        for kw in keywords:
            if kw.casefold() in name.casefold():
                return True, "keyword", kw
        return False, None, None

    # 排序：精确 ID 优先，其次品质、名称
    sub["_exact"] = (sub["id"].astype(str) == q).astype(int)
    sub = sub.sort_values(["_exact", "quality", "name"], ascending=[False, False, True])
    sub = sub.head(limit)

    out = []
    for _, row in sub.iterrows():
        blocked, by, kw = reason_for(row)
        out.append(item_brief(row, keys, blocked, by, kw))
    return out


def config_payload() -> dict:
    keys = stat_keys()
    return {
        "stats": [
            {"key": k, "label": STAT_LABELS.get(k, k), "unit": STAT_UNITS.get(k, "")}
            for k in keys
        ],
        "slots": {str(k): v for k, v in SLOT_NAMES.items()},
        "item_count": len(get_items_df()),
        "defaults": {
            "constraints": [
                {"stat": "int", "min": 50},
                {"stat": "defense", "min": 105},
                {"stat": "hit", "min": 5},
                {"stat": "armor", "min": 6200},
            ],
            "target_stat": "spell_power",
            "allow_dual_wield": False,
            "force_shield": False,
        },
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "GearSolver/1.0"

    # 静默默认日志，出错时再打印
    def log_message(self, fmt, *args):
        pass

    def _send_json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: Path, content_type: str):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 2 * 1024 * 1024:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path in ("/", "/index.html"):
                self._send_file(INDEX_PATH, "text/html; charset=utf-8")
            elif path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            elif path == "/api/config":
                self._send_json(config_payload())
            elif path == "/api/items":
                qs = parse_qs(parsed.query)
                query = (qs.get("q") or [""])[0]
                self._send_json({"items": search_items(query)})
            elif path == "/api/blocklist":
                self._send_json(blocklist_payload())
            else:
                self._send_json({"error": "Not found"}, 404)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"error": str(exc)}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            payload = self._read_json()

            if path == "/api/solve":
                constraints = {}
                for row in payload.get("constraints") or []:
                    stat = str(row.get("stat") or "").strip()
                    try:
                        value = float(row.get("min") or 0)
                    except (TypeError, ValueError):
                        continue
                    if stat and value > 0:
                        constraints[stat] = value
                target = str(payload.get("target_stat") or "spell_power")

                conversions = []
                for row in payload.get("conversions") or []:
                    if not isinstance(row, dict):
                        continue
                    source = str(row.get("source") or "").strip()
                    conv_target = str(row.get("target") or "").strip()
                    try:
                        ratio = float(row.get("ratio") or 0)
                    except (TypeError, ValueError):
                        ratio = 0.0
                    if source and conv_target and source != conv_target and ratio > 0:
                        conversions.append({"source": source, "target": conv_target, "ratio": ratio})

                # 兼容旧版前端参数：crit_conversion = 1% 暴击折算为多少点目标属性
                if not conversions:
                    try:
                        legacy = float(payload.get("crit_conversion") or 0)
                    except (TypeError, ValueError):
                        legacy = 0.0
                    if legacy > 0 and target != "crit":
                        conversions.append({"source": "crit", "target": target, "ratio": legacy})

                df = get_items_df()
                excluded = blocked_ids(df, load_blocklist())
                with _solve_lock:
                    result = solve_gear_data(
                        items_path=str(ITEMS_PATH),
                        sets_path=str(SETS_PATH),
                        constraints=constraints,
                        target_stat=target,
                        allow_dual_wield=bool(payload.get("allow_dual_wield")),
                        force_shield=bool(payload.get("force_shield")),
                        excluded_ids=excluded,
                        conversions=conversions,
                    )
                for item in result.get("items") or []:
                    item["url"] = wowhead_item_url(item["id"], item["name"])
                    if not item["name"]:
                        item["name"] = f"未知装备 #{item['id']}"
                for item_set in result.get("sets") or []:
                    item_set["url"] = wowhead_set_url(item_set["set_id"])
                self._send_json(result)

            elif path == "/api/blocklist":
                item_id = int(payload.get("item_id"))
                df = get_items_df()
                if item_id not in set(df["id"].astype(int)):
                    self._send_json({"error": f"装备不存在: {item_id}"}, 404)
                    return
                block = load_blocklist()
                if item_id not in block["blocked"]:
                    block["blocked"].append(item_id)
                block["ignored"] = [i for i in block["ignored"] if i != item_id]
                save_blocklist(block)
                self._send_json({"ok": True, **blocklist_payload()})

            elif path == "/api/unblock":
                item_id = int(payload.get("item_id"))
                block = load_blocklist()
                block["blocked"] = [i for i in block["blocked"] if i != item_id]
                save_blocklist(block)
                self._send_json({"ok": True, **blocklist_payload()})

            elif path == "/api/ignore":
                item_id = int(payload.get("item_id"))
                df = get_items_df()
                if item_id not in set(df["id"].astype(int)):
                    self._send_json({"error": f"装备不存在: {item_id}"}, 404)
                    return
                block = load_blocklist()
                if item_id not in block["ignored"]:
                    block["ignored"].append(item_id)
                block["blocked"] = [i for i in block["blocked"] if i != item_id]
                save_blocklist(block)
                self._send_json({"ok": True, **blocklist_payload()})

            elif path == "/api/unignore":
                item_id = int(payload.get("item_id"))
                block = load_blocklist()
                block["ignored"] = [i for i in block["ignored"] if i != item_id]
                save_blocklist(block)
                self._send_json({"ok": True, **blocklist_payload()})

            elif path == "/api/unignore-all":
                block = load_blocklist()
                cleared = len(block["ignored"])
                block["ignored"] = []
                save_blocklist(block)
                self._send_json({"ok": True, "cleared": cleared, **blocklist_payload()})

            elif path == "/api/keywords":
                keyword = str(payload.get("keyword") or "").strip()
                if not keyword:
                    self._send_json({"error": "关键词不能为空"}, 400)
                    return
                if len(keyword) > 60:
                    self._send_json({"error": "关键词过长（最多 60 字）"}, 400)
                    return
                block = load_blocklist()
                if keyword.casefold() not in {k.casefold() for k in block["keywords"]}:
                    block["keywords"].append(keyword)
                    save_blocklist(block)
                self._send_json({"ok": True, **blocklist_payload()})

            elif path == "/api/keywords/remove":
                keyword = str(payload.get("keyword") or "").strip()
                block = load_blocklist()
                block["keywords"] = [k for k in block["keywords"] if k.casefold() != keyword.casefold()]
                save_blocklist(block)
                self._send_json({"ok": True, **blocklist_payload()})

            else:
                self._send_json({"error": "Not found"}, 404)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            self._send_json({"error": f"请求格式错误: {exc}"}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"error": str(exc)}, 500)


def main():
    parser = argparse.ArgumentParser(description="配装求解器网页版")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}"
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"配装求解器已启动: {url}")
    print("按 Ctrl+C 停止")
    if args.open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
