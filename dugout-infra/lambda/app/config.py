"""환경 변수로 받는 설정. 모델과 한도는 테라폼 변수로 바꾼다."""
import os

TABLE = os.environ.get("TABLE_NAME", "dugout")
DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "..", "data", "dugout.db"))
PROMPT_DIR = os.environ.get("PROMPT_DIR", os.path.join(os.path.dirname(__file__), "..", "prompts"))

MODEL_ID = os.environ.get("MODEL_ID", "global.anthropic.claude-haiku-5-5")
FALLBACK_MODEL_ID = os.environ.get("FALLBACK_MODEL_ID", "global.amazon.nova-2-lite-v1:0")

CAPS = {
    "chat": int(os.environ.get("CAP_CHAT", "200")),
    "recommend": int(os.environ.get("CAP_RECOMMEND", "50")),
    "report": int(os.environ.get("CAP_REPORT", "50")),
}
MAX_QUESTION = 300
NAVER_PARAM = os.environ.get("NAVER_PARAM", "")
ORIGIN_SECRET = os.environ.get("ORIGIN_SECRET", "")
STATS_KEY = os.environ.get("STATS_KEY", "")

TEAMS = {
    1: "삼성 라이온즈", 2: "두산 베어스", 3: "LG 트윈스", 4: "롯데 자이언츠", 5: "KIA 타이거즈",
    6: "한화 이글스", 7: "SSG 랜더스", 8: "키움 히어로즈", 9: "NC 다이노스", 10: "KT 위즈",
}
