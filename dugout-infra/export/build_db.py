"""덤프, SHAP 근거 JSON, 2001~2025년 팀 기록을 챗봇용 SQLite 파일 하나로 합친다.

사용법: python export/build_db.py <덤프.sql> <export/source 폴더> <나올 파일.db>
회원 이메일이 든 테이블이 섞이지 않도록 KEEP에 적은 테이블만 읽는다.
"""
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

KEEP = {"daily_player_hitter", "daily_player_pitcher", "daily_team_ranking", "daily_team_stats", "game",
        "prediction_result", "fa_market", "gg_leaderboard", "player", "team"}
TYPES = {"int": "INTEGER", "bigint": "INTEGER", "bit": "INTEGER", "decimal": "REAL", "double": "REAL"}
ESC = {"n": "\n", "r": "\r", "t": "\t", "0": "\0", "Z": "\x1a"}
MASTERS = {
    "master_prediction": ["bedrock_feedback_batting_MASTER_final_V3.json", "bedrock_feedback_pitching_MASTER_final_V3.json"],
    "master_fa": ["bedrock_fa_market_batting_MASTER_final_V2.json", "bedrock_fa_market_pitching_MASTER_final_V2.json"],
}
FULL_NAMES = {
    "삼성": "삼성 라이온즈", "두산": "두산 베어스", "LG": "LG 트윈스", "롯데": "롯데 자이언츠", "KIA": "KIA 타이거즈",
    "한화": "한화 이글스", "SSG": "SSG 랜더스", "키움": "키움 히어로즈", "NC": "NC 다이노스", "KT": "KT 위즈",
    "해태": "해태 타이거즈", "현대": "현대 유니콘스", "SK": "SK 와이번스", "넥센": "넥센 히어로즈", "우리": "우리 히어로즈",
    "히어로즈": "히어로즈",
}


def parse_rows(s):
    i, row = 0, None
    while i < len(s):
        ch = s[i]
        if ch == "(":
            row = []
        elif ch == ")":
            yield row
        elif ch == ";":
            return
        elif s.startswith("_binary ", i):
            i += 8
            continue
        elif ch == "'":
            i += 1
            out = []
            while s[i] != "'":
                if s[i] == "\\":
                    out.append(ESC.get(s[i + 1], s[i + 1]))
                    i += 2
                else:
                    out.append(s[i])
                    i += 1
            v = "".join(out)
            row.append(ord(v) if v in ("\0", "\x01") else v)
        elif ch not in ", ":
            j = i
            while s[j] not in ",)":
                j += 1
            v = s[i:j]
            row.append(None if v == "NULL" else int(v, 16) if v[:2] == "0x"
                       else float(v) if "." in v or "e" in v else int(v))
            i = j
            continue
        i += 1


def load_dump(db, path):
    text = Path(path).read_text(encoding="utf-8")
    width = {}
    for m in re.finditer(r"CREATE TABLE `(\w+)` \((.*?)\n\) ENGINE", text, re.S):
        if m[1] not in KEEP:
            continue
        cols, pk = [], ""
        for line in m[2].split("\n"):
            line = line.strip().rstrip(",")
            if c := re.match(r"`([^`]+)` (\w+)", line):
                cols.append(f'"{c[1]}" {TYPES.get(c[2], "TEXT")}')
            if c := re.match(r"PRIMARY KEY \((.*)\)", line):
                pk = f", PRIMARY KEY({c[1].replace('`', chr(34))})"
        db.execute(f'CREATE TABLE "{m[1]}" ({",".join(cols)}{pk})')
        width[m[1]] = len(cols)
    assert set(width) == KEEP, f"덤프에 없는 테이블: {KEEP - set(width)}"
    for line in text.split("\n"):
        m = re.match(r"INSERT INTO `(\w+)` VALUES ", line)
        if m and m[1] in KEEP:
            db.executemany(f'INSERT INTO "{m[1]}" VALUES({",".join("?" * width[m[1]])})', parse_rows(line[m.end():]))


def clean(db):
    # 화면과 챗봇은 마지막 예측만 쓴다
    db.execute("DELETE FROM gg_leaderboard WHERE base_date < (SELECT MAX(base_date) FROM gg_leaderboard)")
    # 예전에 오류 문구가 리포트로 저장된 것은 비워서 새로 만들게 한다
    db.execute("UPDATE prediction_result SET insight_json = NULL WHERE insight_json LIKE '%오류가 발생%'")
    db.execute("UPDATE fa_market SET ai_feedback = NULL WHERE ai_feedback LIKE '%분석 중입니다%'")


def load_masters(db, source):
    for table, files in MASTERS.items():
        db.execute(f"CREATE TABLE {table} (pcode TEXT PRIMARY KEY, body TEXT NOT NULL)")
        for name in files:
            for obj in json.loads((source / "master" / name).read_text(encoding="utf-8")):
                pcode = obj.get("kbo_pcode", obj.get("pcode"))
                db.execute(f"INSERT OR REPLACE INTO {table} VALUES (?, ?)",
                           (str(pcode), json.dumps(obj, ensure_ascii=False)))


def load_seasons(db, source):
    import pyarrow.parquet as pq

    def read(kind):
        out = {}
        for f in sorted((source / "parquet").rglob("*.parquet")):
            path = f.as_posix().lower()
            year = re.search(r"(20\d\d)", f.relative_to(source / "parquet").as_posix())
            if kind in path and year:
                for r in pq.ParquetFile(f).read().to_pylist():
                    r = {k.lower(): v for k, v in r.items()}
                    out[int(year[1]), str(r["team_id"])] = r
        return out

    hit, pit = read("hitter"), read("pitcher")
    assert hit and hit.keys() == pit.keys(), "타자와 투수 기록의 팀이 다름"
    db.execute("""CREATE TABLE team_season (year INTEGER, team_id TEXT, short_name TEXT, full_name TEXT,
                  hr REAL, avg REAL, ops REAL, era REAL, sv REAL, hld REAL, wpct REAL, PRIMARY KEY (year, team_id))""")
    for key, h in hit.items():
        p, short = pit[key], str(h["팀명"]).strip()
        full = FULL_NAMES.get(short, FULL_NAMES.get(short.upper()))
        assert full, f"모르는 팀명: {short}"
        db.execute("INSERT INTO team_season VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (*key, short, full, *(float(h[c]) for c in ("hr", "avg", "ops")),
                    *(float(p[c]) for c in ("era", "sv", "hld", "wpct"))))


def main(dump, source, out):
    source, out = Path(source), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    db = sqlite3.connect(out)
    load_dump(db, dump)
    clean(db)
    load_masters(db, source)
    load_seasons(db, source)
    db.commit()
    db.execute("VACUUM")
    for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY 1").fetchall():
        print(f"{t:22}", db.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0])
    db.close()
    print("크기", os.path.getsize(out))


if __name__ == "__main__":
    main(*sys.argv[1:4])
