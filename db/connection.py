"""
DB 연결 모듈 (#2)

모든 파트가 이 파일의 engine 하나로 MySQL에 접속한다.
    from db.connection import engine

접속 정보는 프로젝트 최상위의 .env 파일에서 읽는다.
    DB_URL=mysql+pymysql://risk:비밀번호@localhost:3306/stock_risk?charset=utf8mb4
.env는 Git에 올리지 않으며, 형식은 .env.example을 참고한다.
"""
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine

load_dotenv()  # .env 파일의 값을 환경변수로 불러옴

DB_URL = os.environ.get("DB_URL")
if not DB_URL:
    raise RuntimeError(".env 파일에 DB_URL이 없습니다. .env.example을 복사해서 만드세요.")

# pool_pre_ping=True : 쿼리 전에 연결이 살아있는지 확인해서
#                      오래 쉬다가 접속이 끊겨도 자동으로 다시 연결
engine = create_engine(DB_URL, pool_pre_ping=True)

