"""취향 점수로 2001~2025년 팀 기록을 매겨 상위 3팀을 고르고, 이유를 한 번에 쓴다."""
from . import db, llm, prompts, store

TRAITS = {
    "q1": "호쾌한 홈런과 장타력", "q2": "정교하고 높은 팀 타율", "q3": "탄탄한 선발 투수진과 낮은 방어율",
    "q4": "뒷문이 강한 불펜진(세이브/홀드)", "q5": "출루율과 장타율이 조화로운 OPS",
    "q6": "패배보다 승리가 익숙한 높은 승률",
}
FALLBACK = ("데이터 분석 중 오류가 발생했습니다. 하지만 추천된 팀들은 모두 KBO 역사에 남을 명팀들입니다. "
            "상세 기록을 확인해 보시기 바랍니다.")
CAP = "오늘 준비된 AI 해설을 모두 사용했습니다. 추천 순위와 팀 기록은 그대로 확인하실 수 있고, 해설은 내일 다시 볼 수 있습니다."


def summary(prefs):
    if not prefs:
        return "전반적으로 균형 잡힌 팀을 선호합니다."
    high = ", ".join(TRAITS[q] for q in TRAITS if prefs.get(q, 0) >= 4)
    return high + "을(를) 중요하게 생각하는 야구팬입니다." if high else "모든 지표에서 기복 없는 안정적인 팀을 선호합니다."


def top3(start_year, prefs):
    w = [prefs.get(f"q{i}", 3) / 5 for i in range(1, 7)]
    return db.rows("""
        SELECT *, hr / 234.0 * ? + avg / 0.300 * ? + (5.0 - era) / 5.0 * ? + (sv + hld) / 140.0 * ? + ops * ? + wpct * ?
                  AS score
        FROM team_season WHERE year >= ? ORDER BY score DESC LIMIT 3""", *w, start_year)


METRICS = (("홈런", "hr", "%g개", 1), ("팀 타율", "avg", "%.3f", 1), ("ERA", "era", "%.2f", -1), ("OPS", "ops", "%.3f", 1),
           ("세이브", "sv", "%g개", 1), ("홀드", "hld", "%g개", 1))


def compare(teams):
    """모델이 숫자를 비교하다 틀리지 않게, 팀마다 후보 중 가장 좋은 지표를 미리 적어 준다."""
    best = {t["full_name"] + str(t["year"]): [] for t in teams}
    for label, key, fmt, sign in METRICS:
        top = max(t[key] * sign for t in teams)
        firsts = [t for t in teams if t[key] * sign == top]
        if len(firsts) == 1:
            t = firsts[0]
            best[t["full_name"] + str(t["year"])].append(f"{label} {fmt % t[key]}")
    return [f"후보 {len(teams)}팀 중 1위인 지표: {', '.join(b)}" if b else "후보 중 1위인 지표 없음" for b in best.values()]


def recommend(start_year, prefs):
    found = top3(start_year, prefs)
    teams = [{
        "year": str(t["year"]), "originalName": t["short_name"], "teamName": t["full_name"], "score": t["score"],
        "statsSummary": "홈런 %g, 타율 %.3f, ERA %.2f, OPS %.3f, 세이브 %g, 홀드 %g" % (
            t["hr"], t["avg"], t["era"], t["ops"], t["sv"], t["hld"]),
    } for t in found]
    if not teams:
        return []
    if not store.take("recommend"):
        reason = CAP
    else:
        data = "".join(f"[{i}순위 추천 후보]\n- 추천 팀: {t['teamName']} ({t['year']}년)\n- 팀 기록: {t['statsSummary']}\n"
                       f"- 세 팀 비교: {c}\n\n" for i, (t, c) in enumerate(zip(teams, compare(found)), 1))
        try:
            reason = llm.ask(prompts.load("recommend") % {"teams": data, "pref": summary(prefs)}, max_tokens=4000)[0]
        except llm.LlmError:
            reason = FALLBACK
    return [{**t, "reason": reason} for t in teams]
