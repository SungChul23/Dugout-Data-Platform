"""API Gateway(HTTP API)에서 오는 요청을 기능별로 나눈다. 경로와 응답 모양은 예전 Spring API와 같다."""
import base64
import hmac
import json
import logging
import re

from . import chat, config, news, recommend, reports, sources, store

log = logging.getLogger()
log.setLevel(logging.INFO)
CONVERSATION_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")


def respond(status, body):
    return {"statusCode": status, "headers": {"content-type": "application/json; charset=utf-8", "cache-control": "no-store"},
            "body": json.dumps(body, ensure_ascii=False, default=str)}


def client_ip(event):
    # CloudFront가 실제 접속 IP를 X-Forwarded-For 뒤쪽에 붙이고, API Gateway가 CloudFront IP를 그 뒤에 붙인다
    chain = [p.strip() for p in event["headers"].get("x-forwarded-for", "").split(",") if p.strip()]
    if len(chain) >= 2:
        return chain[-2]
    return chain[0] if chain else event["requestContext"]["http"].get("sourceIp", "")


def read_body(event):
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw)
    body = json.loads(raw)
    if not isinstance(body, dict):
        raise ValueError("본문은 JSON 객체여야 합니다.")
    return body


def do_chat(event):
    body = read_body(event)
    message, cid = body.get("message"), body.get("conversationId")
    if not isinstance(message, str) or not message.strip():
        return respond(400, {"answer": "질문을 입력해주세요.", "conversationId": cid})
    if not isinstance(cid, str) or not CONVERSATION_ID.fullmatch(cid):
        return respond(400, {"answer": "대화 번호가 올바르지 않습니다. 새로고침 후 다시 시도해주세요.", "conversationId": None})
    return respond(200, {"answer": chat.answer(message.strip(), cid), "conversationId": cid})


def do_match(event):
    body = read_body(event)
    prefs = body.get("preferences") or {}
    year = body.get("startYear")
    if (type(year) is not int or not 1900 <= year <= 2100 or not isinstance(prefs, dict)
            or any(k not in recommend.TRAITS or type(v) is not int or not 1 <= v <= 5 for k, v in prefs.items())):
        return respond(400, {"message": "설문 값이 올바르지 않습니다."})
    teams = recommend.recommend(year, prefs)
    return respond(200, teams) if teams else respond(404, {"message": "추천 팀 데이터가 없습니다."})


def do_report(event):
    p = event["pathParameters"]
    if p["kind"] not in ("prediction", "fa") or not re.fullmatch(r"\d{1,10}", p["id"]):
        return respond(404, {"message": "없는 리포트입니다."})
    try:
        return respond(200, {"report": reports.get(p["kind"], p["id"])})
    except reports.NotFound:
        return respond(404, {"message": "해당 선수를 찾을 수 없습니다."})
    except reports.NoEvidence:
        return respond(404, {"message": "해당 선수의 세부 분석 데이터가 없어 리포트를 만들 수 없습니다."})
    except reports.CapReached:
        return respond(429, {"message": "오늘 만들 수 있는 AI 리포트를 모두 사용했습니다. 내일 다시 확인해 주세요."})
    except reports.llm.LlmError:
        return respond(503, {"message": "AI 리포트를 만들지 못했습니다. 잠시 후 다시 시도해 주세요."})


def do_news(event):
    return respond(200, news.get((event.get("queryStringParameters") or {}).get("team", "")))


def do_visit(event):
    if sources.is_bot(event["headers"].get("user-agent", "")):
        return respond(200, {"date": store.today(), "count": store.visits_today()})
    body = read_body(event)
    return respond(200, store.visit(client_ip(event), sources.classify(body.get("from"), body.get("referrer"))))


def do_visit_stats(event):
    key = event["headers"].get("x-stats-key", "")
    if not config.STATS_KEY or not hmac.compare_digest(key.encode(), config.STATS_KEY.encode()):
        return respond(403, {"message": "볼 수 있는 링크가 아닙니다."})
    return respond(200, {"days": store.visit_stats()})


ROUTES = {
    "POST /api/v1/chat": do_chat,
    "POST /api/v1/fanexperience/match-team": do_match,
    "POST /api/v1/reports/{kind}/{id}": do_report,
    "GET /api/v1/news": do_news,
    "POST /api/v1/visits": do_visit,
    "GET /api/v1/visits/stats": do_visit_stats,
    "GET /api/v1/visits/today": lambda e: respond(200, {"date": store.today(), "count": store.visits_today()}),
}


def handler(event, context):
    # CloudFront를 거치지 않고 API 주소로 바로 들어온 요청은 막는다
    if not config.ORIGIN_SECRET or not hmac.compare_digest(
            event["headers"].get("x-origin-secret", "").encode(), config.ORIGIN_SECRET.encode()):
        return respond(403, {"message": "Forbidden"})
    route = ROUTES.get(event.get("routeKey"))
    if not route:
        return respond(404, {"message": "Not Found"})
    try:
        return route(event)
    except ValueError:
        return respond(400, {"message": "요청 형식이 올바르지 않습니다."})
    except Exception:
        log.exception("처리 실패 route=%s", event.get("routeKey"))
        return respond(500, {"message": "일시적인 오류가 발생했습니다."})
