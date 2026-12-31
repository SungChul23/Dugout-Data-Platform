"""챗봇. 질문을 SQL로 바꿔 SQLite에서 조회하고, 결과를 다시 문장으로 만든다."""
import json
import logging
import re
import sqlite3

from . import config, db, llm, prompts, schema, store

log = logging.getLogger()

SENSITIVE = ["users", "이메일", "email", "비밀번호", "password", "passwd", "refresh_token", "토큰", "token",
             "개인정보", "회원정보", "로그인정보"]
NOT_BASEBALL = ["주식", "코인", "부동산", "날씨", "맛집", "레시피", "쇼핑", "영화", "드라마", "음악", "정치", "선거",
                "의학", "병원", "법률", "세금"]
SQL_START = re.compile(r"\s*(SELECT|INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|TRUNCATE)\b", re.I)

MSG_SQL = ("SQL 쿼리는 직접 입력할 수 없습니다. 😅\n자연어로 질문해주세요!\n"
           "예) '현재 타율 상위 3명 보여줘', '홈런 1위 타자 누구야?' , '예상 골든글러브 유격수 1위 누구야?' ")
MSG_SENSITIVE = "보안상 해당 요청은 처리할 수 없습니다. 🔒\nKBO 야구 데이터 관련 질문만 답변 가능합니다!"
MSG_NOT_BASEBALL = "저는 KBO 야구 관련 질문만 답변할 수 있습니다. ⚾\n선수 성적, 팀 순위, 경기 일정, FA 분석 등을 물어보세요!"
MSG_HELLO = ("안녕하세요! KBO 야구 데이터 전문 AI 어시스턴트 '더그아웃 AI'입니다. "
             "팀 순위, 선수 성적, 일정 , 수상 정보, FA 등 궁금한 점을 편하게 물어보세요! ")
MSG_LONG = f"질문은 {config.MAX_QUESTION}자까지 입력할 수 있습니다. 조금 짧게 다시 물어봐 주세요."
MSG_CAP = "오늘 준비된 AI 답변을 모두 사용했습니다. 내일 다시 질문해 주세요. ⚾\n순위와 선수 기록은 각 메뉴에서 바로 볼 수 있습니다."
MSG_AI_DOWN = "AI 서비스가 일시적으로 응답하지 않습니다. 잠시 후 다시 질문해주세요."
MSG_NO_DATA = "죄송합니다. 해당 질문에 대한 데이터를 조회할 수 없습니다.\n다른 방식으로 질문해 보시겠어요? ⚾"


def route(question):
    tables = []
    for words, names in schema.KEYWORDS:
        if any(w in question for w in words):
            tables += names
    return list(dict.fromkeys(tables + ["player", "team"])) if tables else []


def route_by_llm(question):
    prompt = (f'{schema.TABLE_LIST}\n\n질문: "{question}"\n\n'
              '위 질문에 답하기 위해 필요한 테이블 번호만 JSON 배열로 반환해줘.\n'
              '반드시 아래 형식만 반환하고 다른 설명은 절대 쓰지 마.\n예시: {"tables": [1, 9, 10]}')
    try:
        text, _ = llm.ask(prompt, max_tokens=1000)
        numbers = json.loads(re.search(r"\{.*\}", text, re.S).group(0))["tables"]
        picked = [schema.ORDER[int(n) - 1] for n in numbers if 1 <= int(n) <= len(schema.ORDER)]
    except (llm.LlmError, AttributeError, KeyError, TypeError, ValueError) as e:
        log.warning("테이블 고르기 실패: %s", e)
        picked = ["daily_player_hitter", "daily_player_pitcher", "daily_team_ranking"]
    return list(dict.fromkeys(picked + ["player", "team"]))


def make_sql(question, history, tables, error=None):
    history_text = "\n".join(f"{who}: {text}" for who, text in history) or "없음"
    prompt = (f"{prompts.load('chat-sql-system')}\n\n[DB 스키마]\n" + "\n".join(schema.TABLES[t] for t in tables)
              + f"\n\n{prompts.load('chat-sql-fewshot')}\n\n[대화 히스토리]\n{history_text}\n\n[현재 질문]\n{question}")
    if error:
        prompt += f"\n\n[앞에서 만든 SQL이 실패함]\n{error}\n오류를 고친 SQL만 다시 반환해줘."
    return llm.ask(prompt + "\n\nSQL:")[0]


def query(question, history, tables):
    """SQL이 한 번 실패하면 오류를 알려 주고 한 번만 다시 만든다. NO_SQL이면 None."""
    error = None
    for _ in range(2):
        raw = make_sql(question, history, tables, error)
        if raw.strip().strip("`") == "NO_SQL":
            return None
        sql = db.extract_sql(raw)
        log.info("sql=%s", sql)
        try:
            return db.run_chat_sql(sql)
        except (ValueError, sqlite3.Error) as e:
            log.warning("sql 실패: %s", e)
            error = f"{sql}\n오류: {e}"
    raise ValueError(error)


def answer(question, conversation_id):
    history = store.get_history(conversation_id)

    def reply(text):
        store.save_history(conversation_id, history, question, text)
        return text

    if len(question) > config.MAX_QUESTION:
        return MSG_LONG
    if SQL_START.match(question):
        return reply(MSG_SQL)
    if any(w in question.lower() for w in SENSITIVE):
        return reply(MSG_SENSITIVE)
    if any(w in question for w in NOT_BASEBALL):
        return reply(MSG_NOT_BASEBALL)
    if not store.take("chat"):
        return MSG_CAP

    try:
        rows = query(question, history, route(question) or route_by_llm(question))
        if rows is None:
            return reply(MSG_HELLO)
        result = json.dumps(rows, ensure_ascii=False) if rows else "조회 결과가 없습니다."
        prompt = (f"{prompts.load('chat-answer-system')}\n\n[오늘 날짜]\n{store.today()}\n\n[사용자 질문]\n{question}"
                  f"\n\n[DB 조회 결과]\n{result}\n\n답변:")
        return reply(llm.ask(prompt)[0])
    except llm.LlmError:
        return reply(MSG_AI_DOWN)
    except ValueError:
        return reply(MSG_NO_DATA)
