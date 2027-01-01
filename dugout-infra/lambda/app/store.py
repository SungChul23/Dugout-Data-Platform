"""DynamoDB 한 테이블에 대화, 리포트, 하루 한도, 방문자 수, 뉴스 캐시를 둔다."""
import hashlib
import json
import time
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError

from . import config

KST = timezone(timedelta(hours=9))
_table = None


def table():
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb").Table(config.TABLE)
    return _table


def today():
    return datetime.now(KST).strftime("%Y-%m-%d")


def _get(pk):
    # TTL 삭제는 늦을 수 있어서 만료 시각을 직접 확인한다
    item = table().get_item(Key={"pk": pk}).get("Item")
    if not item or (item.get("ttl") and int(item["ttl"]) < time.time()):
        return None
    return item


def _put(pk, ttl_seconds=None, **attrs):
    item = {"pk": pk, **attrs}
    if ttl_seconds:
        item["ttl"] = int(time.time()) + ttl_seconds
    table().put_item(Item=item)


def take(kind):
    """하루 한도를 하나 쓴다. 한도를 넘으면 False."""
    try:
        table().update_item(
            Key={"pk": f"cap#{kind}#{today()}"},
            UpdateExpression="ADD n :one SET #t = :ttl",
            ConditionExpression="attribute_not_exists(n) OR n < :max",
            ExpressionAttributeNames={"#t": "ttl"},
            ExpressionAttributeValues={":one": 1, ":max": config.CAPS[kind], ":ttl": int(time.time()) + 3 * 86400},
        )
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def get_history(conversation_id):
    item = _get(f"chat#{conversation_id}")
    return json.loads(item["messages"]) if item else []


def save_history(conversation_id, history, question, answer):
    history = (history + [["사용자", question], ["AI", answer]])[-10:]
    _put(f"chat#{conversation_id}", 30 * 60, messages=json.dumps(history, ensure_ascii=False))


def get_report(kind, key):
    item = _get(f"report#{kind}#{key}")
    return item["text"] if item else None


def save_report(kind, key, text, model):
    _put(f"report#{kind}#{key}", text=text, model=model, created_at=datetime.now(KST).isoformat(timespec="seconds"))


def get_news(team):
    item = _get(f"news#{team}")
    return json.loads(item["body"]) if item else None


def save_news(team, body):
    _put(f"news#{team}", 30 * 60, body=json.dumps(body, ensure_ascii=False))


def visit(ip, source):
    """같은 IP는 하루 한 번만 센다. 그날 처음 들어온 경로만 함께 센다. IP는 날짜와 함께 해시한 값만 이틀 보관한다."""
    day = today()
    key = hashlib.sha256(f"{day}|{ip}".encode()).hexdigest()
    counter = {"pk": f"visit#{day}"}
    try:
        table().put_item(
            Item={"pk": f"visitor#{day}#{key}", "ttl": int(time.time()) + 2 * 86400},
            ConditionExpression="attribute_not_exists(pk)",
        )
        n = table().update_item(Key=counter, UpdateExpression="ADD n :one, #s :one",
                                ExpressionAttributeNames={"#s": f"src_{source}"},
                                ExpressionAttributeValues={":one": 1}, ReturnValues="UPDATED_NEW")["Attributes"]["n"]
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        n = visits_today()
    return {"date": day, "count": int(n)}


def visits_today():
    item = table().get_item(Key={"pk": f"visit#{today()}"}).get("Item")
    return int(item["n"]) if item else 0


def visit_stats(days=30):
    """최근 날짜부터 하루 방문자 수와 경로별 수. 경로를 세기 전의 방문은 sources에 들어가지 않는다."""
    now = datetime.now(KST)
    dates = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]
    request = {table().name: {"Keys": [{"pk": f"visit#{d}"} for d in dates]}}
    items = {}
    while request:
        r = table().meta.client.batch_get_item(RequestItems=request)
        items.update({i["pk"]: i for page in r["Responses"].values() for i in page})
        request = r.get("UnprocessedKeys")
    out = []
    for d in dates:
        item = items.get(f"visit#{d}", {})
        out.append({"date": d, "count": int(item.get("n", 0)),
                    "sources": {k[4:]: int(v) for k, v in item.items() if k.startswith("src_")}})
    return out
