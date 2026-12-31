"""Bedrock Converse 호출. Haiku 5.5가 막히면 Nova로 넘어간다."""
import logging
import time

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from . import config

log = logging.getLogger()
_client = None


class LlmError(Exception):
    pass


def client():
    global _client
    if _client is None:
        _client = boto3.client("bedrock-runtime", config=Config(
            connect_timeout=3, read_timeout=24, retries={"total_max_attempts": 2}))
    return _client


def _call(model_id, prompt, system, max_tokens):
    req = {
        "modelId": model_id,
        "messages": [{"role": "user", "content": [{"text": prompt}]}],
        # Haiku 5.5는 temperature를 기본값 말고는 받지 않는다
        "inferenceConfig": {"maxTokens": max_tokens},
    }
    if system:
        req["system"] = [{"text": system}]
    if "anthropic" not in model_id:
        # 데이터에 없는 말을 덜 지어내도록 낮춘다
        req["inferenceConfig"]["temperature"] = 0.2
    else:
        # 생각 토큰도 maxTokens에 들어가므로 낮은 effort로 줄인다
        req["additionalModelRequestFields"] = {"output_config": {"effort": "low"}}
    res = client().converse(**req)
    # 생각 블록이 먼저 올 수 있어서 text 블록만 모은다
    text = "".join(b["text"] for b in res["output"]["message"]["content"] if "text" in b).strip()
    usage = res.get("usage", {})
    log.info("bedrock model=%s stop=%s in=%s out=%s", model_id, res.get("stopReason"),
             usage.get("inputTokens"), usage.get("outputTokens"))
    if not text or res.get("stopReason") == "max_tokens":
        raise LlmError(f"응답이 비었거나 잘림: {res.get('stopReason')}")
    return text


def ask(prompt, system=None, max_tokens=3000):
    """(답변, 실제로 쓴 모델)을 돌려준다."""
    last = None
    started = time.monotonic()
    for model_id in dict.fromkeys(m for m in (config.MODEL_ID, config.FALLBACK_MODEL_ID) if m):
        try:
            return _call(model_id, prompt, system, max_tokens), model_id
        except (ClientError, BotoCoreError, LlmError) as e:
            log.warning("bedrock 실패 model=%s error=%s", model_id, e)
            last = e
            # API Gateway가 30초에 끊으므로 남은 시간이 적으면 다음 모델을 부르지 않는다
            if time.monotonic() - started > 12:
                break
    raise LlmError(str(last))
