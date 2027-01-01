"""방문자가 어디서 들어왔는지 정한다. 링크에 붙인 ?from= 값이 먼저이고, 없으면 이전 사이트 주소를 본다."""
import logging
import re

log = logging.getLogger()

# 링크에 직접 붙일 수 있는 이름. 아무 값이나 저장되지 않도록 여기 있는 것만 받는다
TAGS = {"portfolio", "resume", "velog", "github", "linkedin", "google", "naver", "daum", "bing", "kakao", "ai"}
SITES = {
    "velog.io": "velog", "github.com": "github", "linkedin.com": "linkedin", "lnkd.in": "linkedin",
    "naver.com": "naver", "daum.net": "daum", "bing.com": "bing", "kakao.com": "kakao",
    "chatgpt.com": "ai", "claude.ai": "ai", "perplexity.ai": "ai", "gemini.google.com": "ai",
}
OWN = ("dugout27.cloud", "cloudfront.net")
HOST = re.compile(r"[a-z0-9-]{1,63}(\.[a-z0-9-]{1,63}){1,5}")
GOOGLE = re.compile(r"(.+\.)?google\.(com|[a-z]{2}|com?\.[a-z]{2})")


def _under(host, domain):
    return host == domain or host.endswith("." + domain)


def _by_host(value):
    host = value.strip().lower() if isinstance(value, str) else ""
    if not HOST.fullmatch(host) or any(_under(host, d) for d in OWN):
        return None
    for domain, name in SITES.items():
        if _under(host, domain):
            return name
    if GOOGLE.fullmatch(host):
        return "google"
    log.info("처음 보는 유입 사이트 host=%s", host)
    return "other"


def classify(tag, referrer):
    if isinstance(tag, str) and tag.strip().lower() in TAGS:
        return tag.strip().lower()
    # 챗GPT처럼 utm_source에 사이트 주소를 붙여 보내는 곳도 있다
    return _by_host(tag) or _by_host(referrer) or "direct"
