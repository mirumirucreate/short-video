"""同じジャンルで伸びているショート動画を、週1回Apifyで集める（台本づくりの参考。内容や言葉はそのまま使わない）。
必要なGitHubシークレット: APIFY_TOKEN（2026-12-07 登録済み）
出力: output/research.md（読みやすい一覧）, output/research.json（元データの要約）
"""
import datetime as dt
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN = os.environ.get("APIFY_TOKEN", "")
CFG = json.loads(Path("config.json").read_text(encoding="utf-8"))
R = CFG.get("research", {})
KEYWORDS = R.get("keywords", ["一人暮らし 自炊", "冷凍保存", "時短家事", "キッチン 便利グッズ"])
TT_ACTOR = R.get("tiktok_actor", "clockworks~tiktok-scraper")
YT_ACTOR = R.get("youtube_actor", "streamers~youtube-scraper")
PER_KW = int(R.get("per_keyword", 25))
OUT = Path("output")
DEBUG = {}


def api(method, path, body=None, params=None, timeout=600):
    q = urllib.parse.urlencode(params or {})
    url = f"https://api.apify.com/v2/{path}" + (f"?{q}" if q else "")
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} {path}: {e.read().decode()[:400]}")


def input_fields(actor):
    """その道具が受け付ける入力の名前（初回の確認用）"""
    try:
        b = api("GET", f"acts/{actor}/builds/default")
        schema = (b.get("data") or {}).get("inputSchema")
        schema = json.loads(schema) if isinstance(schema, str) else (schema or {})
        return {k: {"type": v.get("type"), "enum": v.get("enum"), "default": v.get("default")}
                for k, v in (schema.get("properties") or {}).items()}
    except Exception as e:
        return {"error": str(e)}


def run(actor, body, max_items):
    return api("POST", f"acts/{actor}/run-sync-get-dataset-items", body,
               {"maxItems": max_items, "timeout": 300, "memory": 1024}) or []


def pick(d, *keys, default=None):
    for k in keys:
        cur = d
        for part in k.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
        if cur not in (None, ""):
            return cur
    return default


def num(v):
    try:
        return int(float(str(v).replace(",", "")))
    except Exception:
        return 0


def normalize(item, platform, kw):
    return {
        "platform": platform, "keyword": kw,
        "title": str(pick(item, "text", "title", "desc", default=""))[:120].replace("\n", " "),
        "views": num(pick(item, "playCount", "viewCount", "views", "stats.playCount", default=0)),
        "likes": num(pick(item, "diggCount", "likes", "likeCount", "stats.diggCount", default=0)),
        "saves": num(pick(item, "collectCount", "stats.collectCount", default=0)),
        "shares": num(pick(item, "shareCount", "stats.shareCount", default=0)),
        "date": str(pick(item, "createTimeISO", "date", "uploadDate", "publishedAt", default=""))[:10],
        "duration": pick(item, "videoMeta.duration", "duration", default=""),
        "author": pick(item, "authorMeta.name", "channelName", "author", default=""),
        "url": pick(item, "webVideoUrl", "url", default=""),
    }


def main():
    if not TOKEN:
        (OUT / "research.md").write_text("ApifyのAPIトークンが未登録のため、まだリサーチしていません。\n", encoding="utf-8")
        print("skip: no APIFY_TOKEN")
        return
    DEBUG["tiktok_input"] = input_fields(TT_ACTOR)
    DEBUG["youtube_input"] = input_fields(YT_ACTOR)
    rows = []
    for kw in KEYWORDS:
        try:
            items = run(TT_ACTOR, {"searchQueries": [kw], "resultsPerPage": PER_KW, "searchSection": "/video",
                                   "shouldDownloadVideos": False, "shouldDownloadCovers": False,
                                   "shouldDownloadSubtitles": False, "shouldDownloadSlideshowImages": False}, PER_KW)
            DEBUG.setdefault("tiktok_sample_keys", sorted(items[0].keys()) if items else [])
            rows += [normalize(i, "TikTok", kw) for i in items]
        except Exception as e:
            DEBUG.setdefault("errors", []).append(f"TikTok {kw}: {e}")
        try:
            items = run(YT_ACTOR, {"searchQueries": [kw], "maxResults": 0, "maxResultsShorts": PER_KW,
                                   "maxResultStreams": 0, "sortingOrder": "views", "dateFilter": "month"}, PER_KW)
            DEBUG.setdefault("youtube_sample_keys", sorted(items[0].keys()) if items else [])
            rows += [normalize(i, "YouTube", kw) for i in items]
        except Exception as e:
            DEBUG.setdefault("errors", []).append(f"YouTube {kw}: {e}")
    since = (dt.date.today() - dt.timedelta(days=45)).isoformat()
    fresh = [r for r in rows if r["title"] and r["views"] > 0 and (not r["date"] or r["date"] >= since)]
    seen, uniq = set(), []
    for r in sorted(fresh, key=lambda r: r["views"], reverse=True):
        if r["url"] in seen:
            continue
        seen.add(r["url"])
        uniq.append(r)
    (OUT / "research.json").write_text(json.dumps({"made": dt.date.today().isoformat(), "rows": uniq[:200],
                                                   "debug": DEBUG}, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"# 伸びている類似ショート（{dt.date.today()} 時点・直近45日）", "",
             "台本づくりの参考。型・テーマ・冒頭の言い回しの傾向だけを使い、内容や言葉はそのまま使わない。", ""]
    for plat in ("TikTok", "YouTube"):
        top = [r for r in uniq if r["platform"] == plat][:15]
        lines += [f"## {plat} 上位{len(top)}本", "", "| 再生 | いいね | 保存 | 日付 | キーワード | タイトル・冒頭 |", "|---|---|---|---|---|---|"]
        for r in top:
            lines.append(f"| {r['views']:,} | {r['likes']:,} | {r['saves']:,} | {r['date']} | {r['keyword']} | {r['title'][:60]} |")
        lines.append("")
    if DEBUG.get("errors"):
        lines += ["## エラー", ""] + [f"- {e}" for e in DEBUG["errors"]]
    (OUT / "research.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(uniq)} rows")


if __name__ == "__main__":
    main()
