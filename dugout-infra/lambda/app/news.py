"""네이버 뉴스 검색. 팀별로 30분 동안 저장해 두고 쓴다."""
import json
import logging
import re
import urllib.parse
import urllib.request

import boto3

from . import config, store

log = logging.getLogger()
MLB = "메이저리그 코리안리거"
_keys = None


def keys():
    """파라미터 값은 {"id": "...", "secret": "..."} 모양."""
    global _keys
    if _keys is None:
        value = boto3.client("ssm").get_parameter(Name=config.NAVER_PARAM, WithDecryption=True)["Parameter"]["Value"]
        _keys = json.loads(value)
    return _keys


def fetch(team):
    query = "MLB 한국인 선수" if team == MLB else f'"{team}" 야구'
    url = "https://openapi.naver.com/v1/search/news.json?" + urllib.parse.urlencode(
        {"query": query, "display": 15, "sort": "date"})
    k = keys()
    req = urllib.request.Request(url, headers={"X-Naver-Client-Id": k["id"], "X-Naver-Client-Secret": k["secret"]})
    with urllib.request.urlopen(req, timeout=5) as r:
        items = json.load(r)["items"]
    if team == MLB:
        return items
    plain = lambda s: re.sub(r"<[^>]+>", "", s)
    return [i for i in items if team in plain(i["title"]) or team in plain(i["description"])][:6]


def get(team):
    if team != MLB and team not in config.TEAMS.values():
        return {"items": []}
    cached = store.get_news(team)
    if cached:
        return cached
    try:
        body = {"items": fetch(team)}
    except Exception as e:  # 뉴스가 안 돼도 화면은 떠야 한다
        log.warning("뉴스 조회 실패: %s", type(e).__name__)
        return {"items": []}
    store.save_news(team, body)
    return body
