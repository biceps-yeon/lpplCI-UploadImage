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
    if naver_symbol:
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
