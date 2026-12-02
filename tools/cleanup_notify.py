"""TikTokの「通知で手動投稿」の枠で出さなかった分を、Bufferから消す。
見分け方：TikTokのチャンネルで、schedulingType が notification、または通知用の動画（_tn.mp4）を使っている投稿。
Bufferの記録を消すだけで、TikTokに出ている動画には触れない。
結果は output/cleanup_log.txt に書く。
ふだんは一覧を出すだけ。cleanup_notify.txt に delete と書いた時だけ消す。
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

KEY = os.environ["BUFFER_API_KEY"]
CFG = json.loads(Path("config.json").read_text(encoding="utf-8"))
ORG = CFG.get("org", "6715160d6ebd9c191c9ccab2")
TT = CFG["channels"]["tiktok"]
LOG = []


def log(m):
    print(m)
    LOG.append(m)


def gql(q, v=None):
    req = urllib.request.Request("https://api.buffer.com", data=json.dumps({"query": q, "variables": v or {}}).encode(),
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json", "User-Agent": "short-video-bot"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"http_error": e.code, "body": e.read().decode()[:500]}


def type_info(name):
    r = gql('query($n:String!){__type(name:$n){fields{name} enumValues{name} inputFields{name}}}', {"n": name})
    return (r.get("data") or {}).get("__type") or {}


def main():
    post_fields = {f["name"] for f in (type_info("Post").get("fields") or [])}
    statuses = [e["name"] for e in (type_info("PostStatus").get("enumValues") or [])] or ["draft", "scheduled", "sent", "error"]
    statuses = [s for s in statuses if s not in ("sending",)]
    log(f"状態: {statuses}  Postの項目に schedulingType: {'schedulingType' in post_fields}")
    extra = " schedulingType" if "schedulingType" in post_fields else ""
    q = f"""query($org: OrganizationId!, $ch: [ChannelId!], $after: String) {{
      posts(first: 100, after: $after, input: {{organizationId: $org, filter: {{status: [{', '.join(statuses)}], channelIds: $ch}}}}) {{
        edges {{ node {{ id status dueAt text{extra} assets {{ source }} }} }}
        pageInfo {{ endCursor hasNextPage }}
      }}
    }}"""
    targets, after, total = [], None, 0
    for _ in range(20):
        r = gql(q, {"org": ORG, "ch": [TT], "after": after})
        data = (r.get("data") or {}).get("posts")
        if not data:
            log(f"一覧を読めませんでした: {json.dumps(r, ensure_ascii=False)[:300]}")
            break
        for e in data["edges"]:
            n = e["node"]
            total += 1
            srcs = " ".join(a.get("source") or "" for a in (n.get("assets") or []))
            if n.get("schedulingType") == "notification" or "_tn.mp4" in srcs:
                targets.append(n)
        if not data["pageInfo"]["hasNextPage"]:
            break
        after = data["pageInfo"]["endCursor"]
    log(f"TikTokの投稿 {total}件中、通知の枠 {len(targets)}件")
    do_delete = len(sys.argv) > 1 and sys.argv[1] == "delete"
    if not do_delete:
        for n in targets:
            first = (n.get("text") or "").splitlines()[0][:30] if n.get("text") else ""
            log(f"{n.get('dueAt')} {n.get('status')} {first} （一覧のみ）")
        targets = []
    dq = "mutation($v:DeletePostInput!){deletePost(input:$v){__typename ... on MutationError{message}}}"
    for n in targets:
        r = gql(dq, {"v": {"id": n["id"]}})
        res = (r.get("data") or {}).get("deletePost") or {}
        ok = bool(res) and "message" not in res and "errors" not in r
        first = (n.get("text") or "").splitlines()[0][:30] if n.get("text") else ""
        log(f"{n.get('dueAt')} {n.get('status')} {first} 削除{'OK' if ok else 'NG ' + json.dumps(r, ensure_ascii=False)[:200]}")
    Path("output/cleanup_log.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
