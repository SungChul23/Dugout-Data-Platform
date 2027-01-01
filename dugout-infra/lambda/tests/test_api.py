import json
import sqlite3
import time

import pytest
from botocore.exceptions import ClientError

from app import chat, config, db, handler, llm, metrics, news, recommend, reports, sources, store

CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
DENIED = ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no"}}, "Converse")


def call(route, body=None, headers=None, path=None, query=None):
    event = {"routeKey": route, "headers": {"x-origin-secret": "s3cret", "user-agent": CHROME, **(headers or {})}, "pathParameters": path,
             "queryStringParameters": query, "requestContext": {"http": {"sourceIp": "9.9.9.9"}},
             "body": json.dumps(body) if body is not None else None}
    r = handler.handler(event, None)
    return r["statusCode"], json.loads(r["body"])


def ask(text, cid="conv-0001"):
    return call("POST /api/v1/chat", {"message": text, "conversationId": cid})


def report(kind, id_):
    return call("POST /api/v1/reports/{kind}/{id}", path={"kind": kind, "id": id_})


def test_direct_call_without_secret_is_blocked():
    assert call("GET /api/v1/visits/today", headers={"x-origin-secret": ""})[0] == 403


def test_chat_runs_sql_and_remembers(bedrock):
    fake = bedrock("```sql\nSELECT name FROM player WHERE name='김타자';\n```", "김타자입니다", "NO_SQL")
    assert ask("김타자 성적") == (200, {"answer": "김타자입니다", "conversationId": "conv-0001"})
    assert "김타자" in fake.calls[1]["messages"][0]["content"][0]["text"]
    ask("그 선수 홈런은?")
    assert "AI: 김타자입니다" in fake.calls[2]["messages"][0]["content"][0]["text"]


def test_chat_repairs_sql_once(bedrock):
    fake = bedrock("SELECT nope FROM player", "SELECT name FROM player LIMIT 1", "답")
    assert ask("타율 알려줘")[1]["answer"] == "답"
    assert "no such column" in fake.calls[1]["messages"][0]["content"][0]["text"]


def test_chat_blocks_before_spending(bedrock):
    fake = bedrock()
    assert ask("SELECT * FROM player")[1]["answer"] == chat.MSG_SQL
    assert ask("회원 이메일 알려줘")[1]["answer"] == chat.MSG_SENSITIVE
    assert ask("오늘 날씨 어때")[1]["answer"] == chat.MSG_NOT_BASEBALL
    assert ask("가" * 301)[1]["answer"] == chat.MSG_LONG
    assert ask("안녕", cid="a#b")[0] == 400
    assert not fake.calls


def test_chat_daily_cap(bedrock):
    fake = bedrock(*["NO_SQL"] * 3)
    for _ in range(3):
        assert ask("홈런")[1]["answer"] == chat.MSG_HELLO
    assert ask("홈런")[1]["answer"] == chat.MSG_CAP
    assert len(fake.calls) == 3


def test_expired_history_is_ignored(monkeypatch):
    store.save_history("conv-0001", [], "q", "a")
    assert store.get_history("conv-0001")
    later = time.time() + 1900
    monkeypatch.setattr(store.time, "time", lambda: later)
    assert store.get_history("conv-0001") == []


def test_falls_back_to_nova(bedrock):
    fake = bedrock(DENIED, "노바")
    assert llm.ask("q") == ("노바", config.FALLBACK_MODEL_ID)
    assert "additionalModelRequestFields" in fake.calls[0] and "additionalModelRequestFields" not in fake.calls[1]


@pytest.mark.parametrize("sql", [
    "SELECT body FROM master_fa", "SELECT * FROM sqlite_master", "DELETE FROM player", "PRAGMA table_info(player)",
    "SELECT load_extension('x')", "WITH x AS (SELECT 1) DELETE FROM player",
    "ATTACH 'x' AS y", "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n) SELECT count(*) FROM n",
])
def test_chat_sql_cannot_leave_its_tables(sql):
    with pytest.raises((ValueError, sqlite3.Error)):
        db.run_chat_sql(sql)


def test_chat_sql_time_limit(monkeypatch):
    monkeypatch.setattr(db, "MAX_SECONDS", 0.2)
    with pytest.raises(sqlite3.OperationalError):
        db.run_chat_sql("SELECT sum(a0.player_id + a17.player_id) FROM " + ", ".join(f"player a{i}" for i in range(18)))


def test_mysql_functions_work():
    assert db.run_chat_sql("SELECT id FROM game WHERE game_date >= CURDATE()") == [{"id": 2}]
    assert db.run_chat_sql("SELECT YEAR(game_date) y, CONCAT(id,'번') c FROM game LIMIT 1") == [{"y": 2026, "c": "1번"}]


SUMMARY = ("2026년 타율은 0.300으로 높아지는 예측입니다. 홈런은 20개로 늘어납니다. **뛰어난 능력이 기대됩니다.** "
           "타율 예측을 가장 크게 내린 지표는 SO(삼진)입니다. 타율은 낮아집니다.")


def test_report_is_made_once_then_reused(bedrock):
    fake = bedrock(SUMMARY)
    status, body = report("prediction", "100")
    assert status == 200 and report("prediction", "100") == (200, body)
    assert len(fake.calls) == 1
    text = body["report"]
    assert text.startswith("## 2026년 예측: 타율 상승, 홈런 증가, OPS 상승")
    assert "**타율은 0.300**으로, 2025년 0.290에서 0.010 높아지는 예측입니다. 예측 범위는 0.280에서 0.320까지이고 2025년 기록은 이 범위 안에" in text
    assert "- **MH(멀티히트 생산력)** 2025년 30, 타율 예측 +0.010" in text and "G(출전 경기 수)" not in text
    # 데이터와 맞는 문장만 남는다
    assert text.endswith("### 4. 종합 평\n\n2026년 타율은 0.300으로 높아지는 예측입니다. 홈런은 20개로 늘어납니다. "
                         "타율 예측을 가장 크게 내린 지표는 SO(삼진)입니다.")
    assert report("prediction", "200")[0] == 429


def test_pitcher_and_fa_reports(bedrock, monkeypatch):
    monkeypatch.setitem(config.CAPS, "report", 9)
    fake = bedrock("투수")
    text = report("prediction", "200")[1]["report"]
    assert text.startswith("## 2026년 엘리트 투수가 될 확률 45.6%, 같은 보직에서 상위권") and "80명 중 3위" in text
    assert "FIP가 ERA보다 0.20 높습니다" in text and "종합 평" not in text  # 쓸 문장이 없으면 종합 평을 뺀다
    fa = report("fa", "7")[1]["report"]
    assert fa == ("최에프 선수는 33세 포수이며, 현재 FA 등급은 A입니다.\n\n"
                  "FA 지표는 100점 만점입니다. 공격은 80.0점입니다. 수비는 70.0점입니다. 기여도는 75.0점입니다.")
    assert len(fake.calls) == 1  # FA는 AI를 부르지 않는다


HIT = ({"타율": "down", "홈런": "same", "OPS": "up"},
       {"타율": {"up": ["G(출전 경기 수)"], "down": ["MH(멀티히트 생산력)"]}, "홈런": {"up": ["MH(멀티히트 생산력)"], "down": []}})
PITCH = ({}, {"확률": {"up": ["WHIP(이닝당 출루 허용률)"], "down": ["BK(보크)"]}})


@pytest.mark.parametrize("ok, check, sentence", [
    (True, HIT, "2026년 타율은 0.218로 2025년보다 낮아지는 예측입니다."),
    (False, HIT, "2026년 타율은 상승 가능성이 높으며 주목됩니다."),
    (False, HIT, "타율은 높아지는 예측입니다."),
    (False, HIT, "타율은 낮아지고 OPS는 높아지는 예측입니다."),
    (True, HIT, "홈런은 그대로 유지되는 예측입니다."),
    (True, HIT, "타율 예측을 가장 크게 내린 지표는 MH(멀티히트 생산력)입니다."),
    (False, HIT, "타율 예측을 가장 크게 올린 지표는 MH(멀티히트 생산력)입니다."),
    (False, HIT, "MH(멀티히트 생산력)는 예측을 올린 지표입니다."),  # 타율과 홈런에서 방향이 달라 말이 안 된다
    (False, HIT, "MH는 타율 예측을 내린 지표입니다."),
    (False, HIT, "타율은 0.219로 낮아지는 예측입니다."),
    (True, PITCH, "확률을 올린 지표는 WHIP(이닝당 출루 허용률)입니다."),
    (False, PITCH, "WHIP(이닝당 출루 허용률)는 출루자를 효율적으로 줄이는 능력을 보여 줍니다."),
    (True, PITCH, "BK(보크)는 확률을 내립니다."),
    (False, PITCH, "BK(보크)는 확률을 올립니다."),
    (False, PITCH, "WHIP(이닝당 출루 허용률)이 높아지면서 확률이 올랐습니다."),
    (False, PITCH, "WHIP(이닝당 출루 허용률)이 줄어들며 확률을 올렸습니다."),
    (False, PITCH, "BK(보크) 지표가 확률을 줄어듭니다."),
    (False, PITCH, "확률은 높은 편입니다."),
    (True, PITCH, "같은 보직에서는 하위권입니다."),
])
def test_summary_sentences_must_match_the_data(ok, check, sentence):
    assert reports.agrees(sentence, ["타율: 2025년 0.231, 2026년 예측 0.218, 하락"], check) is ok


def test_comparisons_are_computed_in_code():
    past = [{"연도": y, "grade": g, "stat_offense": o, "stat_defense": d, "stat_contribution": 60}
            for y, g, o, d in ((2023, "B", 39.1, 70.3), (2024, "A", 69.8, 72.4), (2025, "B", 80, 70))]
    db.one("SELECT 1 x")
    c = sqlite3.connect(config.DB_PATH)
    c.execute("INSERT INTO master_fa VALUES ('700', ?)", [json.dumps({"history": past})])
    c.commit()
    body = reports.fa_report("7")
    assert "이전 시즌 등급은 A등급 1번, B등급 1번이었습니다." in body
    assert "공격은 80.0점으로 이전 2시즌 평균 54.5점보다 높고, 이번을 포함한 3시즌 가운데 가장 높은 점수입니다." in body
    assert "수비는 70.0점으로 이전 2시즌 평균 71.3점과 비슷하고, 이번을 포함한 3시즌 가운데 가장 낮은 점수" in body
    shap = {"top_positive": [{"feature": "HR", "value": 6.0, "shap": .2}, {"feature": "SO_rate", "value": .284, "shap": .3},
                             {"feature": "XR", "value": 1.0, "shap": -.1}],
            "top_negative": [{"feature": "ERA", "value": 0.0, "shap": -.4}, {"feature": "ERA_trend", "value": -.2, "shap": -.1}]}
    assert reports._factors(shap, metrics.PITCHER) == {
        "up": [("SO%(삼진율)", "28.4%", .3), ("HR(피홈런)", "6", .2)], "down": [("ERA 추세(평균자책점 변화 흐름)", "", -.1)]}
    t = dict(full_name="가", year=2018, hr=233, avg=.281, era=4.67, ops=.829, sv=38, hld=70)
    u = {**t, "full_name": "나", "hr": 191, "ops": .862}
    assert recommend.compare([t, u]) == ["후보 2팀 중 1위인 지표: 홈런 233개", "후보 2팀 중 1위인 지표: OPS 0.862"]


def test_fa_points_round_like_the_screen():
    assert [str(reports._point(v)) for v in (63.25, 64.85, 80)] == ["63.3", "64.8", "80.0"]


def test_report_errors(bedrock):
    bedrock(DENIED, DENIED)
    assert report("prediction", "999")[0] == 404
    assert report("prediction", "300")[0] == 404  # 근거가 없으면 지어내지 않는다
    assert report("x", "1")[0] == 404
    assert report("prediction", "100")[0] == 503
    assert store.get_report("prediction", "100") is None


def test_recommend(bedrock):
    fake = bedrock("이유")
    body = {"startYear": 2010, "preferences": {f"q{i}": 5 if i == 1 else 1 for i in range(1, 7)}}
    status, teams = call("POST /api/v1/fanexperience/match-team", body)
    assert status == 200 and [t["teamName"] for t in teams][0] == "SK 와이번스" and len(teams) == 3
    assert {t["reason"] for t in teams} == {"이유"}
    assert "호쾌한 홈런과 장타력을(를)" in fake.calls[0]["messages"][0]["content"][0]["text"]
    assert call("POST /api/v1/fanexperience/match-team", body)[1][0]["reason"] == recommend.CAP


@pytest.mark.parametrize("body", [{"startYear": "x"}, {"startYear": 2020, "preferences": {"q1": 99}},
                                  {"startYear": 2020, "preferences": {"q9": 1}}, [], {"startYear": True}])
def test_recommend_rejects_bad_input(body):
    assert call("POST /api/v1/fanexperience/match-team", body)[0] == 400


def test_visits_count_each_ip_once():
    def visit(ip):
        return call("POST /api/v1/visits", headers={"x-forwarded-for": f"{ip}, 130.0.0.1"})[1]["count"]
    assert [visit("1.1.1.1"), visit("1.1.1.1"), visit("2.2.2.2")] == [1, 1, 2]
    assert call("GET /api/v1/visits/today")[1]["count"] == 2


@pytest.mark.parametrize("agent, bot", [
    (CHROME, False), ("", True),
    ("Mozilla/5.0 (Linux; Android 14; SM-S918N) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36 KAKAOTALK 10.5.0", False),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 NAVER(inapp; search; 2000; 12.8.1)", False),
    ("Mozilla/5.0 (Linux; Android 11; CUBOT X50) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36", False),
    ("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", True),
    ("Mozilla/5.0 (compatible; Yeti/1.1; +https://naver.me/spd)", True),
    ("Mozilla/5.0 AppleWebKit/537.36 (compatible; GPTBot/1.2; +https://openai.com/gptbot)", True),
    ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 HeadlessChrome/120.0 Safari/537.36", True),
    ("facebookexternalhit/1.1; kakaotalk-scrap/1.0", True), ("python-requests/2.32", True),
])
def test_bots_are_not_counted(agent, bot):
    status, body = call("POST /api/v1/visits", {}, headers={"user-agent": agent})
    assert (status, body["count"]) == (200, 0 if bot else 1)


@pytest.mark.parametrize("tag, referrer, expected", [
    (None, "www.google.com", "google"), (None, "www.google.co.kr", "google"), (None, "velog.io", "velog"),
    (None, "m.search.naver.com", "naver"), (None, "gemini.google.com", "ai"), ("chatgpt.com", "", "ai"),
    ("portfolio", "www.google.com", "portfolio"), ("아무 값", "velog.io", "velog"), (None, None, "direct"),
    (None, "dugout27.cloud", "direct"), (None, "example.com", "other"), (None, "notgoogle.com", "other"),
    (None, "google.evil.com", "other"), ({"x": 1}, ["velog.io"], "direct"), (None, "a\nb.com", "direct"),
])
def test_visit_source(tag, referrer, expected):
    assert sources.classify(tag, referrer) == expected


def test_visit_stats_need_key_and_count_first_source():
    def visit(ip, **body):
        return call("POST /api/v1/visits", body, headers={"x-forwarded-for": f"{ip}, 130.0.0.1"})
    store.table().put_item(Item={"pk": f"visit#{store.today()}", "n": 2})  # 경로를 세기 전에 온 두 명
    visit("1.1.1.1", referrer="velog.io")
    visit("1.1.1.1", referrer="www.google.com")
    visit("2.2.2.2", **{"from": "resume"})
    for key in ("", "wrong", "한글"):
        assert call("GET /api/v1/visits/stats", headers={"x-stats-key": key})[0] == 403
    status, body = call("GET /api/v1/visits/stats", headers={"x-stats-key": "k3y"})
    assert status == 200 and len(body["days"]) == 30
    assert body["days"][0] == {"date": store.today(), "count": 4, "sources": {"velog": 1, "resume": 1}}
    assert body["days"][1]["count"] == 0


def test_visit_stats_closed_without_configured_key(monkeypatch):
    monkeypatch.setattr(config, "STATS_KEY", "")
    assert call("GET /api/v1/visits/stats", headers={"x-stats-key": ""})[0] == 403


def test_news_is_cached_and_only_for_known_teams(monkeypatch):
    calls = []
    monkeypatch.setattr(news, "fetch", lambda t: calls.append(t) or [{"title": t}])
    for _ in range(2):
        assert call("GET /api/v1/news", query={"team": "KIA 타이거즈"})[1]["items"]
    assert calls == ["KIA 타이거즈"]
    assert call("GET /api/v1/news", query={"team": "아무 검색어"})[1] == {"items": []}
    monkeypatch.setattr(news, "fetch", lambda t: 1 / 0)
    assert call("GET /api/v1/news", query={"team": "LG 트윈스"}) == (200, {"items": []})
