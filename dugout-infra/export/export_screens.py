"""덤프를 복원한 기존 Spring 서버를 로컬에 띄워 두고, 화면이 쓰는 응답을 JSON 파일로 받아 둔다. 한 번만 쓰는 스크립트다.

사용법: python export/export_screens.py <http://127.0.0.1:포트> <출력 폴더>
AI 리포트는 원본 서버에서 만들지 않고 "__PENDING__"으로 남긴 뒤 finalize_screens.py가 null로 바꾼다.
팀별 기록 API가 로그인을 요구해서 로컬 DB에 임시 회원을 만든다. 운영 DB를 향해 실행하지 않는다.
"""

import json
import os
import secrets
import sys
import urllib.parse
import urllib.request

B, O = sys.argv[1].rstrip("/") + "/api/v1/", sys.argv[2]
if urllib.parse.urlparse(B).hostname not in ("127.0.0.1", "localhost"):
    sys.exit("로컬 서버에만 실행할 수 있습니다")
if os.path.isdir(O) and os.listdir(O):
    sys.exit("출력 폴더가 비어 있지 않습니다")
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def req(p, q=None, body=None, cookie=None):
    u = B + p + ("?" + urllib.parse.urlencode(q) if q else "")
    h = {"Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = cookie
    return op.open(urllib.request.Request(u, data=json.dumps(body).encode() if body else None, headers=h), timeout=60)


def get(p, q=None, cookie=None):
    return json.loads(req(p, q, cookie=cookie).read())


def save(n, d):
    f = f"{O}/{n}.json"
    os.makedirs(os.path.dirname(f), exist_ok=True)
    s = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    open(f, "w", encoding="utf-8").write(s)


T = {
    1: "삼성 라이온즈",
    2: "두산 베어스",
    3: "LG 트윈스",
    4: "롯데 자이언츠",
    5: "KIA 타이거즈",
    6: "한화 이글스",
    7: "SSG 랜더스",
    8: "키움 히어로즈",
    9: "NC 다이노스",
    10: "KT 위즈",
}
err = []


def g(n, p, q=None, **k):
    try:
        d = get(p, q, **k)
        save(n, d)
        return d
    except Exception as e:
        err.append((n, str(e)[:120]))
        return None


g("gg", "gg/leaderboard/latest")
g("ranking", "performance/team-ranking")
g("stats", "performance/stats")
g("notices", "notices")
g("tickets", "tickets/teams")
g("postseason/bracket", "postseason/bracket")
for m in range(1, 13):
    g(f"schedule/{m}", "schedule", {"year": 2026, "month": m})
for ht in ("hitter", "pitcher"):
    for t in ("NORMAL", "ADVANCED"):
        g(f"leaderboard/{ht}-{t.lower()}", "leaderboard/" + ht, {"type": t})
pl = {}
fa = {}
for i, t in T.items():
    for ty in ("hitter", "pitcher"):
        for r in g(f"players/{i}-{ty}", "players", {"team": t, "type": ty}) or []:
            pl[r["playerId"]] = r
    for y in (2026, 2027, 2028):
        for r in g(f"fa/{y}-{i}", "fa-market/list", {"year": y, "team": t}) or []:
            fa[r.get("id") or r.get("playerId")] = r
    for k in ("top-players", "overview", "rank-trend"):
        g(f"postseason/{i}-{k}", f"postseason/teams/{i}/{k}")
    r = req(
        "members/signup",
        body={
            "nickname": f"x{i}{secrets.token_hex(2)}",
            "email": f"x{i}{secrets.token_hex(3)}@example.invalid",
            "password": "a1" + secrets.token_hex(8),
            "favoriteTeamName": t,
        },
    )
    ck = [c.split(";")[0] for c in r.headers.get_all("Set-Cookie") if c.startswith("accessToken")][0]
    g(f"teamdaily/{i}", "dashboard/team-daily-stats", cookie=ck)
P = "__PENDING__"
c = dict(pred=0, predrep=0, fa=0, farep=0)
for p in pl:
    d = g(f"prediction/{p}", "prediction", {"playerId": p})
    if d:
        c["pred"] += 1
        c["predrep"] += d["aiReport"] != P
for p in fa:
    d = g(f"fa-detail/{p}", "fa-market/detail", {"playerId": p})
    if d:
        c["fa"] += 1
        c["farep"] += d["aiFeedback"] != P
print(len(pl), len(fa), c, "errors", len(err), err[:15])
