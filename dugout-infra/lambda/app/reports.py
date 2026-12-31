"""AI 리포트. 처음 요청할 때 만들어 저장하고, 다음부터는 저장한 것을 준다."""
import json
import re
from decimal import ROUND_HALF_UP, Decimal

from . import db, llm, metrics, prompts, store


class NotFound(Exception):
    pass


class CapReached(Exception):
    pass


class NoEvidence(Exception):
    pass


# 수치, 높고 낮음, 요인은 코드가 쓰고 AI는 종합 평만 쓴다. AI에게 해석까지 맡기면 숫자를 반대로 읽을 때가 있다.
KIND = "prediction-v4"  # 리포트를 쓰는 방식을 바꾸면 번호를 올린다. 전에 저장한 리포트를 다시 쓰지 않는다
UP, DOWN, SAME = "up", "down", "same"
WORDS = {UP: re.compile("높|오르|오른|올라|올리|올린|올립|올렸|상승|늘|증가|많"),
         DOWN: re.compile("낮|내리|내린|내립|내려|내렸|하락|떨어|줄|감소|적은|적어|적습"),
         SAME: re.compile("그대로|유지|같은 ?수준|비슷")}
# 지표 이름이 나오는 문장은 '올린, 내린'만 쓸 수 있다. 다른 말을 쓰면 지표 자체가 오르내렸다는 틀린 글이 되기 쉽다
MOVED = {UP: re.compile("올리|올린|올립|올렸"), DOWN: re.compile("내리|내린|내립|내렸")}
CHANGED = re.compile("높|낮|늘|줄|증가|감소|상승|하락|오르|오른|올라|올랐|떨어|내려|많|적[은어습]|커[지졌]|작아|면서")
# 데이터로 확인할 수 없는 평가와 이유
JUDGE = re.compile("리그|평균|다른|상대적|뛰어|탁월|우수|압도|최고|최저|강력|강점|약점|효율|능력|실력|기량|제한|보장|통제|잠재|성장|도약"
                   "|개선|향상|안정|불안|부진|위험|리스크|우려|부담|좋|나쁘|나쁜|훌륭|수비|부상|컨디션|노력|훈련|때문|덕분|원인|가능성"
                   "|보완|필요|전술|역할|긍정|부정|기대|보다|뜻|의미")


def _factors(shap, kor):
    """(지표 이름, 2025년 값, 예측을 움직인 크기). 방향이 반대로 섞인 항목과 뜻이 없는 값은 뺀다."""
    out = {UP: [], DOWN: []}
    for way, key, sign in ((UP, "top_positive", 1), (DOWN, "top_negative", -1)):
        for i in sorted(shap.get(key, []), key=lambda i: -abs(i["shap"])):
            f, value = i["feature"], i.get("value")
            # 원본에 ERA가 0으로 잘못 들어온 투수가 있다. FIP_C는 모든 투수가 같은 상수다
            if i["shap"] * sign <= 0 or f == "FIP_C" or (f == "ERA" and not value):
                continue
            shown = ""
            if value and not re.search("trend|std|mean|diff|gap|LOB", f):
                shown = f"{value * 100:.1f}%" if f.endswith("_rate") else f"{value:.3f}".rstrip("0").rstrip(".")
            out[way].append((kor.get(f, f), shown, i["shap"]))
    return out


def _sentences(line):
    return re.split(r"(?<=[.!?])\s+", line)


def _ro(text):
    """숫자 뒤에 붙는 '로'와 '으로'를 고른다. 영, 삼, 육으로 끝나면 '으로'다."""
    return text + ("으로" if text[-1] in "036" else "로")


def _way(now, was):
    return SAME if now == was else UP if now > was else DOWN


def _bullets(rows, effect=None):
    return [f"- **{n}**" + (f" 2025년 {v}" if v else "") + (effect(x) if effect else "") for n, v, x in rows]


def hitter_report(p, y, shap):
    """(본문, 종합 평 재료, 확인표)"""
    lines, title, ways, facts = [], [], {}, []
    for key, name, josa, fmt, unit, up, down in (
            ("avg", "타율", "은", "%.3f", "", ("상승", "높아지는"), ("하락", "낮아지는")),
            ("hr", "홈런", "은", "%d", "개", ("증가", "늘어나는"), ("감소", "줄어드는")),
            ("ops", "OPS", "는", "%.3f", "", ("상승", "높아지는"), ("하락", "낮아지는"))):
        now, was, low, high = (float(fmt % v) for v in (p["pred_" + key], y[key], p[key + "_min"], p[key + "_max"]))
        way = ways[name] = _way(now, was)
        noun, verb = {UP: up, DOWN: down, SAME: ("유지", "")}[way]
        title.append(f"{name} {noun}")
        n = lambda v: fmt % v + unit
        change = "2025년과 같은 수준을 유지하는 예측입니다." if way == SAME else f"2025년 {n(was)}에서 {n(abs(now - was))} {verb} 예측입니다."
        inside = " 안에 있습니다" if low <= was <= high else "보다 낮습니다" if was < low else "보다 높습니다"
        lines.append(f"- **{name}{josa} {n(now)}**{_ro(n(now))[len(n(now)):]}, {change} 예측 범위는 {n(low)}에서 {n(high)}까지이고 2025년 기록은 이 범위{inside}.")
        facts.append(f"{name}: 2025년 {n(was)}, 2026년 예측 {n(now)}, {verb or noun} 예측")
    found = {n: _factors(shap.get(k, {}), metrics.KOR) for k, n in (("avg", "타율"), ("hr", "홈런"))}
    effects = {"타율": lambda x: f", 타율 예측 {x:+.3f}", "홈런": lambda x: f", 홈런 예측 {x:+.1f}개"}
    part = {way: [b for n in found for b in _bullets(found[n][way][:3], effects[n]) if not re.search(r"[+-]0\.0+개?$", b)] for way in (UP, DOWN)}
    for n in found:
        for way, word in ((UP, "올린"), (DOWN, "내린")):
            if rows := found[n][way]:
                facts.append(f"{n} 예측을 가장 크게 {word} 지표: {rows[0][0]}")
    head = ["## 2026년 예측: " + ", ".join(title),
            "2025년 실제 성적은 **타율 %.3f**, **홈런 %d개**, **OPS %.3f**입니다. 아래는 이 기록으로 2026 시즌이 시작되기 전에 만든 예측입니다."
            % (y["avg"], y["hr"], y["ops"]), "### 1. 2026 시즌 전망", "\n".join(lines)]
    return head, part, facts, (ways, {n: {w: [r[0] for r in found[n][w]] for w in (UP, DOWN)} for n in found})


def pitcher_report(p, y, shap):
    gap = round(y["fip"] - y["era"], 2)
    pct = p["role_percentile_top"]
    level = "상위권" if pct <= 33.4 else "중위권" if pct <= 66.7 else "하위권"
    prob, rank = f"{p['prob_elite'] * 100:.1f}%", f"{p['role_total']}명 중 {p['role_rank']}위"
    if prob == "0.0%":
        prob = "0.1% 미만"
    found = _factors(shap["elite_prob"], metrics.PITCHER)
    compare = ("FIP와 ERA가 비슷해, 실점과 투구 내용이 서로 맞는 시즌이었습니다." if abs(gap) < .2 else
               f"FIP가 ERA보다 {abs(gap):.2f} {'높습니다' if gap > 0 else '낮습니다'}. FIP는 수비의 영향을 뺀 평균자책점이라, "
               f"투구 내용에 비해 자책점이 {'적었던' if gap > 0 else '많았던'} 시즌이라는 뜻입니다.")
    head = [f"## 2026년 엘리트 투수가 될 확률 {prob}, 같은 보직에서 {level}",
            "2025년 실제 성적은 **ERA %.2f**, **WHIP %.2f**, **FIP %.2f**입니다. " % (y["era"], y["whip"], y["fip"]) + compare,
            "### 1. 2026 시즌 전망",
            f"- 엘리트 투수가 될 확률은 **{prob}**입니다. 엘리트는 2026년 FIP가 상위 20%에 드는 투수를 뜻합니다.\n"
            f"- 같은 보직 투수 **{rank}**로 {level}입니다."]
    facts = [f"엘리트 투수가 될 확률: {prob}", f"같은 보직 투수 {rank}, {level}"]
    for way, word in ((UP, "올린"), (DOWN, "내린")):
        facts += [f"확률을 {word} 지표: {r[0]}" for r in found[way][:2]]
    return head, {w: _bullets(found[w][:4]) for w in (UP, DOWN)}, facts, ({}, {"확률": {w: [r[0] for r in found[w]] for w in (UP, DOWN)}})


def agrees(sentence, facts, check):
    """AI가 쓴 문장이 코드가 정한 수치, 방향과 같은지 본다."""
    ways, factors = check
    if set(re.findall(r"\d+(?:\.\d+)?", sentence)) - set(re.findall(r"\d+(?:\.\d+)?", "\n".join(facts) + " 2025 2026")):
        return False
    named, rest = set(), sentence
    for n in sorted({n for f in factors.values() for w in f.values() for n in w}, key=len, reverse=True):
        if n in rest:
            named.add(n)
            rest = rest.replace(n, " ")
    targets = [t for t in factors if t in rest] or list(factors)
    if JUDGE.search(re.sub("|".join(["2025년보다", *ways]), "", rest)) or re.search("[A-Z]", re.sub("OPS|KBO", "", rest)):
        return False  # 적힌 이름 그대로 쓰지 않은 지표도 걸린다
    if named:
        said = {w for w in MOVED if MOVED[w].search(rest)}
        real = {w for t in targets for w in (UP, DOWN) if named & set(factors[t][w])}
        return len(real) == 1 and said == real and not CHANGED.search(rest)
    said = {w for w in WORDS if WORDS[w].search(rest)}
    real = {ways[t] for t in ways if t in rest}
    return said == real and len(real) < 2 if ways else not said


def comment(name, facts, check):
    """종합 평. 데이터와 맞는 문장만 남기고, 두 문장이 안 되면 None을 준다."""
    text, model = llm.ask(prompts.load("report-comment") % (name, "\n".join("- " + f for f in facts)), max_tokens=700)
    kept = [s.strip() for line in text.replace("*", "").splitlines() if not line.startswith("#")
            for s in _sentences(line.strip()) if s.strip() and agrees(s, facts, check)]
    return (" ".join(kept[:5]) if len(kept) > 1 else None), model


def prediction_report(pcode):
    """AI 없이 만드는 부분을 모두 만들고, 종합 평에 넘길 재료를 함께 준다."""
    p = db.one("""SELECT r.*, p.name, p.position_type FROM prediction_result r JOIN player p USING (player_id)
                  WHERE p.kbo_pcode = ? ORDER BY r.predicted_at DESC LIMIT 1""", pcode)
    if not p:
        raise NotFound
    m = db.one("SELECT body FROM master_prediction WHERE pcode = ?", pcode)
    m = json.loads(m["body"]) if m else {}
    shap, y = m.get("shap_explain"), m.get("performance_2025")
    if not shap or not y:
        raise NoEvidence
    pitcher = p["position_type"] == "투수"
    head, part, facts, check = (pitcher_report if pitcher else hitter_report)(p, y, shap)
    none = ["- 두드러진 지표가 없습니다."]
    if not pitcher:
        head.append("아래 지표 옆의 숫자는 2025년 기록과, 그 지표 하나가 예측값을 움직인 크기입니다.")
    what = "확률을" if pitcher else "예측을"
    body = head + [f"### 2. {what} 올린 지표", "\n".join(part[UP] or none), f"### 3. {what} 내린 지표", "\n".join(part[DOWN] or none)]
    return p["name"], "\n\n".join(body), facts, check


FA_LABELS = {
    "투수": (("구위", "stat_pitching", "pitching_score"), ("안정성", "stat_stability", "stability_score"),
           ("기여도", "stat_contribution", "contribution_score")),
    "타자": (("공격", "stat_offense", "stat_offense"), ("수비", "stat_defense", "stat_defense"),
           ("기여도", "stat_contribution", "stat_contribution")),
}
POSITIONS = {"P": "투수", "C": "포수", "1B": "1루수", "2B": "2루수", "3B": "3루수", "SS": "유격수",
             "LF": "좌익수", "CF": "중견수", "RF": "우익수", "DH": "지명타자"}


def _point(v):
    """화면의 toFixed(1)과 같은 반올림. 파이썬 기본 반올림은 63.25를 63.2로 내린다."""
    return Decimal(v).quantize(Decimal("0.1"), ROUND_HALF_UP)


def fa_report(fa_id):
    """등급과 점수 비교뿐이라 AI를 부르지 않는다. AI에게 맡기면 같은 말을 되풀이하거나 용어를 지어낸다."""
    p = db.one("SELECT * FROM fa_market WHERE id = ? AND is_fa_target = 1", fa_id)
    if not p:
        raise NotFound
    m = db.one("SELECT body FROM master_fa WHERE pcode = ?", p["pcode"])
    past = ((json.loads(m["body"]).get("history") if m else None) or [None])[:-1]  # 마지막 시즌이 현재 점수다
    intro = f"{p['player_name']} 선수는 {p['age']}세 {POSITIONS.get(p['sub_position_type'], p['sub_position_type'])}이며, 현재 FA 등급은 {p['grade']}입니다."
    grades = [h["grade"] for h in past]
    if grades:
        intro += " 이전 시즌 등급은 " + ", ".join(f"{g}등급 {grades.count(g)}번" for g in sorted(set(grades))) + "이었습니다."
    lines = []
    for label, now_key, past_key in FA_LABELS["투수" if p["position_type"] == "투수" else "타자"]:
        now, old = p[now_key], [h[past_key] for h in past if h.get(past_key) is not None]
        topic = label + ("은" if label in ("공격", "안정성") else "는")
        if not old:
            lines.append(f"{topic} {_point(now)}점입니다.")
            continue
        avg, rank = sum(old) / len(old), 1 + sum(o > now for o in old)
        word = "과 비슷하고" if abs(now - avg) < 2 else "보다 높고" if now > avg else "보다 낮고"
        place = "가장 높은" if rank == 1 else "가장 낮은" if rank == len(old) + 1 else f"{rank}번째로 높은"
        lines.append(f"{topic} {_point(now)}점으로 이전 {len(old)}시즌 평균 {avg:.1f}점{word}, 이번을 포함한 {len(old) + 1}시즌 가운데 {place} 점수입니다.")
    return intro + "\n\n" + " ".join(["FA 지표는 100점 만점입니다."] + lines)


def get(kind, key):
    if kind == "fa":
        return fa_report(key)
    saved = store.get_report(KIND, key)
    if saved:
        return saved
    name, body, facts, check = prediction_report(key)
    if not store.take("report"):
        raise CapReached
    text, model = comment(name, facts, check)
    if text:
        body += "\n\n### 4. 종합 평\n\n" + text
    store.save_report(KIND, key, body, model)
    return body
