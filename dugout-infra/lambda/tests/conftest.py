import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TABLE_NAME="t", ORIGIN_SECRET="s3cret", STATS_KEY="k3y", AWS_DEFAULT_REGION="ap-northeast-2", AWS_ACCESS_KEY_ID="x",
                  AWS_SECRET_ACCESS_KEY="x", CAP_CHAT="3", CAP_RECOMMEND="1", CAP_REPORT="1", NAVER_PARAM="/x")

import boto3  # noqa: E402
import pytest  # noqa: E402
from moto import mock_aws  # noqa: E402

from app import config, db, llm, store  # noqa: E402

SHAP = {"top_positive": [{"feature": "MH", "value": 30.0, "shap": 0.01}, {"feature": "G", "value": 9.0, "shap": -0.01}],
        "top_negative": [{"feature": "SO", "value": 99.0, "shap": -0.02}]}


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    path = tmp_path / "d.db"
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE player (player_id INTEGER, name TEXT, position_type TEXT, kbo_pcode TEXT, team_id INTEGER);
        INSERT INTO player VALUES (1,'김타자','외야수','100',5),(2,'박투수','투수','200',5),(3,'이없음','외야수','300',5);
        CREATE TABLE team (id INTEGER, name TEXT); INSERT INTO team VALUES (5,'KIA 타이거즈');
        CREATE TABLE game (id INTEGER, game_date TEXT);
        INSERT INTO game VALUES (1,'2026-10-13'),(2,'2099-01-01');
        CREATE TABLE prediction_result (player_id INTEGER, predicted_at TEXT, pred_avg REAL, avg_min REAL, avg_max REAL,
            pred_hr INTEGER, hr_min INTEGER, hr_max INTEGER, pred_ops REAL, ops_min REAL, ops_max REAL,
            prob_elite REAL, role_rank INTEGER, role_total INTEGER, role_percentile_top REAL);
        INSERT INTO prediction_result VALUES (1,'2026-02-01',.3,.28,.32,20,15,25,.9,.85,.95,NULL,NULL,NULL,NULL),
            (2,'2026-02-01',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,.456,3,80,3.75),
            (3,'2026-02-01',.3,.28,.32,20,15,25,.9,.85,.95,NULL,NULL,NULL,NULL);
        CREATE TABLE fa_market (id INTEGER, player_name TEXT, pcode TEXT, position_type TEXT, sub_position_type TEXT,
            stat_offense REAL, stat_defense REAL, stat_pitching REAL, stat_stability REAL, stat_contribution REAL,
            age INTEGER, grade TEXT, is_fa_target INTEGER);
        INSERT INTO fa_market VALUES (7,'최에프','700','타자','포수',80,70,NULL,NULL,75,33,'A',1);
        CREATE TABLE master_prediction (pcode TEXT, body TEXT); CREATE TABLE master_fa (pcode TEXT, body TEXT);
        CREATE TABLE team_season (year INTEGER, team_id TEXT, short_name TEXT, full_name TEXT, hr REAL, avg REAL,
            ops REAL, era REAL, sv REAL, hld REAL, wpct REAL);
        INSERT INTO team_season VALUES (2003,'11','현대','현대 유니콘스',150,.28,.8,3.5,40,50,.6),
            (2018,'7','SK','SK 와이번스',233,.281,.829,4.67,30,60,.545),
            (2024,'5','KIA','KIA 타이거즈',163,.301,.828,4.4,43,80,.613),
            (2025,'3','LG','LG 트윈스',130,.278,.77,3.79,40,90,.603);
    """)
    c.execute("INSERT INTO master_prediction VALUES ('100',?)", [json.dumps(
        {"performance_2025": {"avg": .29, "hr": 18, "ops": .88}, "shap_explain": {"avg": SHAP, "ops": SHAP, "hr": SHAP}})])
    c.execute("INSERT INTO master_prediction VALUES ('200',?)", [json.dumps(
        {"age": 27.0, "performance_2025": {"era": 3.1, "whip": 1.1, "fip": 3.3}, "shap_explain": {"elite_prob": SHAP}})])
    c.commit()
    c.close()
    monkeypatch.setattr(config, "DB_PATH", str(path))
    monkeypatch.setattr(db, "_conn", None)
    monkeypatch.setattr(store, "_table", None)
    with mock_aws():
        boto3.client("dynamodb").create_table(
            TableName="t", BillingMode="PAY_PER_REQUEST", KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}])
        yield


class FakeBedrock:
    """미리 정한 답을 차례로 준다. 예외를 넣으면 그대로 던진다."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def converse(self, **req):
        self.calls.append(req)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return {"stopReason": "end_turn", "usage": {}, "output": {"message": {"content": [
            {"reasoningContent": {"reasoningText": {"text": "생각"}}}, {"text": r}]}}}


@pytest.fixture
def bedrock(monkeypatch):
    def install(*replies):
        fake = FakeBedrock(*replies)
        monkeypatch.setattr(llm, "_client", fake)
        return fake
    return install
