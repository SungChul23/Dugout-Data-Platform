"""export_screens.py가 만든 원본 JSON을 화면에서 바로 쓰는 모양으로 다듬는다.

사용법: python export/finalize_screens.py <원본 폴더> <build_db.py가 만든 DB> <출력 폴더>
"""
import json
import shutil
import sqlite3
import sys
from pathlib import Path

PENDING = "__PENDING__"
HOME = {"WILD_CARD": "HH", "SEMI_PLAYOFF": "HHLLH", "PLAYOFF": "HHLLH", "KOREAN_SERIES": "HHLLLHH"}
CLOSING_NOTICE = {
    "id": 1000, "type": "EVENT", "version": "v2.0.0", "title": "2026 시즌 종료 안내", "updateDate": "2026.12.31",
    "content": "2026 시즌이 종료되면서 더그아웃 프로젝트도 이번 시즌을 마무리합니다.\n"
               "그동안 찾아 주신 모든 분께 감사드립니다.\n더 향상된 엔지니어링으로 2027 시즌에 다시 찾아오겠습니다.",
}

raw, db_path, out = map(Path, sys.argv[1:4])
load = lambda name: json.loads((out / f"{name}.json").read_text("utf-8"))
save = lambda name, data: (out / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")

shutil.rmtree(out, ignore_errors=True)
shutil.copytree(raw, out)

# 아직 없는 AI 리포트는 null로 두고, 화면이 처음 열릴 때 API에 요청한다
for folder, key in (("prediction", "aiReport"), ("fa-detail", "aiFeedback")):
    for f in (out / folder).glob("*.json"):
        data = json.loads(f.read_text("utf-8"))
        if data[key] == PENDING:
            data[key] = None
            save(f"{folder}/{f.stem}", data)

ranking = load("ranking")
last = max(r["rankingDate"] for r in ranking)
final = {r["teamId"]: r for r in ranking if r["rankingDate"] == last}
con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
save("teams", [{
    "id": i, "name": name, "slogan": slogan, "bookingUrl": url, "rank": final[i]["teamRank"],
    "wdl": f"{final[i]['wins']}승-{final[i]['draws']}무-{final[i]['losses']}패", "winRate": f"{final[i]['winRate']:.3f}",
} for i, name, slogan, url in con.execute("SELECT id, name, slogan, booking_url FROM team ORDER BY id")])

save("notices", [CLOSING_NOTICE] + load("notices"))

# 가을야구: 경기 결과는 postseason_2026.json, 상대 전적과 팀 지표는 정규시즌 기록에서 계산한다
names = {t["id"]: t["name"] for t in load("teams")}
stadium = {t["id"]: t["stadiumName"] for t in load("tickets")}
stats = {t["teamId"]: t for t in load("stats")}
season = [g for m in range(3, 11) for g in load(f"schedule/{m}") if g["status"] == "FINISHED"]


def head_to_head(a, b):
    wins = {a: 0, b: 0, None: 0}
    for g in season:
        if {g["home"], g["away"]} == {names[a], names[b]}:
            diff = g["homeScore"] - g["awayScore"]
            home, away = (a, b) if g["home"] == names[a] else (b, a)
            wins[None if diff == 0 else home if diff > 0 else away] += 1
    return {"higherWins": wins[a], "lowerWins": wins[b], "draws": wins[None]}


def team_stats(i):
    s = stats[i]
    return {"winRate": final[i]["winRate"], "avg": s["avg"], "era": s["era"], "hr": s["hr"], "ops": s["ops"], "whip": s["whip"], "qs": s["qs"]}


series = json.loads(Path(__file__).with_name("postseason_2026.json").read_text("utf-8"))
matchups = []
for name, home in HOME.items():
    s = series[name]
    high, low = s["higher"], s["lower"]
    games = [{"gameNo": n, "date": d, "stadium": stadium[high if home[n - 1] == "H" else low], "higherScore": hs, "lowerScore": ls, "note": note}
             for n, (d, hs, ls, note) in enumerate(s["games"], 1)]
    hw = sum(g["higherScore"] > g["lowerScore"] for g in games)
    lw = len(games) - hw
    matchups.append({
        "round": name, "higherSeedTeamId": high, "higherSeedTeamName": names[high], "lowerSeedTeamId": low, "lowerSeedTeamName": names[low],
        "result": {"higherWins": hw, "lowerWins": lw, "winnerTeamName": names[high if hw > lw else low], "mvp": s["mvp"], "games": games, "points": s["points"]},
        "h2h": head_to_head(high, low), "higherStats": team_stats(high), "lowerStats": team_stats(low),
    })
for a, b in zip(matchups, matchups[1:]):  # 이긴 팀이 다음 단계에 올라갔는지 확인
    assert a["result"]["winnerTeamName"] == b["lowerSeedTeamName"], b["round"]
save("postseason/bracket", {**load("postseason/bracket"), "matchups": matchups})

left = [f.name for f in out.rglob("*.json") if PENDING in f.read_text("utf-8")]
assert not left, left
print("파일", sum(1 for _ in out.rglob("*.json")), "개, 우승", matchups[-1]["result"]["winnerTeamName"])
