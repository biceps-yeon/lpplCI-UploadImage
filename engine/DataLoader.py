import re

import requests
import yfinance as yf
import numpy as np
import pandas as pd
from datetime import timedelta

YEAR_LENGTH = 10

# 한국 지수/종목은 네이버 차트 API에서 종가를 받는다 (실패 시 Yahoo로 대체)
# - Yahoo는 일부 날짜의 지수 일봉이 빠지고(예: 수능일), 개별 종목 종가가 KRX 종가와 다른 경우가 있음
NAVER_CHART_URL = "https://fchart.stock.naver.com/sise.nhn"
NAVER_INDEX_SYMBOLS = {"^KS11": "KOSPI", "^KQ11": "KOSDAQ"}

# 환율은 네이버 시장지표 API (하나은행 고시 매매기준율, 한국 영업일 기준). 한 번에 최대 60건
NAVER_FX_URL = "https://m.stock.naver.com/front-api/marketIndex/prices"
NAVER_FX_SYMBOLS = {"KRW=X": "FX_USDKRW"}
NAVER_FX_PAGE_SIZE = 60


def _naver_symbol(ticker_symbol):
    if ticker_symbol in NAVER_INDEX_SYMBOLS:
        return NAVER_INDEX_SYMBOLS[ticker_symbol]
    if ticker_symbol.endswith((".KS", ".KQ")):
        return ticker_symbol[:-3]
    return None


def _load_close_naver(naver_symbol):
    resp = requests.get(
        NAVER_CHART_URL,
        params={"timeframe": "day", "count": 365 * YEAR_LENGTH, "requestType": 0, "symbol": naver_symbol},
        timeout=10,
    )
    resp.raise_for_status()
    # 각 행: data="YYYYMMDD|시가|고가|저가|종가|거래량"
    rows = re.findall(r'data="([^"]*)"', resp.text)
    if not rows:
        raise ValueError("응답에 시세 데이터가 없습니다.")
    dates, closes = [], []
    for row in rows:
        fields = row.split("|")
        dates.append(pd.Timestamp(fields[0]))
        closes.append(float(fields[4]))
    return pd.Series(closes, index=pd.DatetimeIndex(dates, name="Date"), name="Close")


def _load_close_naver_fx(reuters_code):
    start_date = (pd.Timestamp.today() - pd.Timedelta(days=365 * YEAR_LENGTH + 10)).date()
    dates, closes = [], []
    with requests.Session() as session:
        session.headers["User-Agent"] = "Mozilla/5.0"
        page = 1
        # 최신 날짜부터 페이지 단위로 받아 10년 전보다 오래된 데이터가 나오면 중단
        while True:
            resp = session.get(
                NAVER_FX_URL,
                params={"category": "exchange", "reutersCode": reuters_code,
                        "page": page, "pageSize": NAVER_FX_PAGE_SIZE},
                timeout=10,
            )
            resp.raise_for_status()
            body = resp.json()
            if not body.get("isSuccess"):
                raise ValueError(body.get("message"))
            rows = body["result"]
            for row in rows:
                dates.append(pd.Timestamp(row["localTradedAt"]))
                closes.append(float(row["closePrice"].replace(",", "")))
            if len(rows) < NAVER_FX_PAGE_SIZE or dates[-1].date() < start_date:
                break
            page += 1
    if not dates:
        raise ValueError("응답에 시세 데이터가 없습니다.")
    close = pd.Series(closes, index=pd.DatetimeIndex(dates, name="Date"), name="Close")
    # 최신순 → 날짜순, 페이지 경계 중복 제거
    return close[~close.index.duplicated()].sort_index()


def _load_close_yahoo(ticker_symbol):
    dat = yf.Ticker(ticker_symbol)

    recent_data = dat.history(
        period='1mo',
        interval="1d",
        auto_adjust=False,
        )["Close"].dropna()
    if recent_data.empty:
        raise ValueError(f"{ticker_symbol}: 최근 1달 Close 데이터가 없습니다.")
    end_date = recent_data.index[-1].date()

    start_date = end_date - timedelta(days=365 * YEAR_LENGTH)

    return dat.history(
        start=start_date.isoformat(),
        end=(end_date + timedelta(days=1)).isoformat(),
        interval="1d",
        auto_adjust=False
        )["Close"].dropna()


def load_data(ticker_symbol):
    close = None
    naver_symbol = _naver_symbol(ticker_symbol)
    if ticker_symbol in NAVER_FX_SYMBOLS:
        try:
            close = _load_close_naver_fx(NAVER_FX_SYMBOLS[ticker_symbol])
            print(f"  source: naver fx ({NAVER_FX_SYMBOLS[ticker_symbol]})")
        except Exception as e:
            print(f"  naver fx failed ({type(e).__name__}: {e}), fallback to yahoo")
    elif naver_symbol:
        try:
            close = _load_close_naver(naver_symbol)
            print(f"  source: naver ({naver_symbol})")
        except Exception as e:
            print(f"  naver failed ({type(e).__name__}: {e}), fallback to yahoo")
    if close is None:
        close = _load_close_yahoo(ticker_symbol)
        print("  source: yahoo")
    if close.empty:
        raise ValueError(f"{ticker_symbol}: Close 데이터가 없습니다.")

    end_date = close.index[-1].date()
    start_date = end_date - timedelta(days=365 * YEAR_LENGTH)
    close = close[close.index.date >= start_date]

    time = close.index.map(pd.Timestamp.toordinal).values
    price = np.log(close).values.reshape(-1)

    observations = np.array([time, price])

    return observations, end_date
