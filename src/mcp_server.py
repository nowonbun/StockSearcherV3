"""Read-only Streamable HTTP MCP server for PostgreSQL stock data."""

from __future__ import annotations

import datetime as dt
import asyncio
import math
import os
from decimal import Decimal
from typing import Any
from time import perf_counter

import psycopg
from psycopg.rows import dict_row
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.middleware import Middleware
import uvicorn

from mcp_audit import AuditMiddleware, request_metadata, safe_record
from stock_technicals import VERSION as TECHNICAL_VERSION, calculate, validate_date


MARKETS = ("KR", "JP")


def _market(value: str) -> str:
    market = value.upper()
    if market not in MARKETS:
        raise ValueError("market must be KR or JP")
    return market


def _table(prefix: str, market: str) -> str:
    """Return an identifier selected only from fixed application table names."""
    return f"{prefix}_{_market(market).lower()}"


def _allowed_mcp_hosts() -> list[str]:
    """Return the configured public hosts plus local hosts for the active port."""
    port = os.getenv("MCP_PORT", "8000")
    configured = [
        host.strip()
        for host in os.getenv("MCP_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    ]
    return list(dict.fromkeys([*configured, f"127.0.0.1:{port}", f"localhost:{port}"]))


def _db_config() -> dict[str, Any]:
    required = ("STOCK_DB_HOST", "STOCK_DB_PORT", "STOCK_DB_NAME", "STOCK_DB_USER", "STOCK_DB_PASSWORD")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise RuntimeError(f"Missing required database environment variables: {', '.join(missing)}")
    return {
        "host": os.environ["STOCK_DB_HOST"],
        "port": int(os.environ["STOCK_DB_PORT"]),
        "dbname": os.environ["STOCK_DB_NAME"],
        "user": os.environ["STOCK_DB_USER"],
        "password": os.environ["STOCK_DB_PASSWORD"],
    }


def _normalize(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def _rows(query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    with psycopg.connect(**_db_config(), row_factory=dict_row) as connection:
        with connection.cursor() as cursor:
            cursor.execute(query, params)
            return [{key: _normalize(value) for key, value in row.items()} for row in cursor.fetchall()]


def _research_rows(query: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    """신규 리서치는 읽기 전용 트랜잭션·연결 5초·문장 15초로 제한한다."""
    with psycopg.connect(**_db_config(), row_factory=dict_row, connect_timeout=5) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("SET LOCAL statement_timeout = '15s'")
            cursor.execute(query, params)
            return [{key: _normalize(value) for key, value in row.items()} for row in cursor.fetchall()]


def _stock_data(market: str, code: str, limit: int, start_date: str | None, end_date: str | None, *, weekly: bool) -> list[dict[str, Any]]:
    if not code:
        raise ValueError("code is required")
    # 분리 뷰의 OHLCV·이동평균·볼린저밴드·일목 5개 컬럼을 그대로 반환한다.
    # 일목 컬럼이 포함된 뷰 SQL 적용이 필요하며, 저장된 NULL도 그대로 유지한다.
    table = _table("stock_data_split_week" if weekly else "stock_data_split", market)
    clauses = ["code = %s"]
    params: list[Any] = [code]
    if start_date:
        clauses.append("date >= %s")
        params.append(start_date)
    if end_date:
        clauses.append("date <= %s")
        params.append(end_date)
    query = f"SELECT * FROM {table} WHERE {' AND '.join(clauses)} ORDER BY date DESC"
    if limit > 0:
        query += " LIMIT %s"
        params.append(limit)
    return _rows(query, tuple(params))


class AuditedFastMCP(FastMCP):
    """MCP 디스패치 경계에서 검증 실패·알 수 없는 도구까지 한 번씩 기록한다."""
    async def call_tool(self, name: str, arguments: dict[str, Any]):
        start, status, error_type = perf_counter(), 'success', ''
        metadata = {'client': 'unknown', 'ip': ''}
        try:
            request = self.get_context().request_context.request
        except ValueError:
            request = None  # 직접 호출/stdio에서는 HTTP 클라이언트 정보를 사용할 수 없다.
        if request is not None:
            metadata = request_metadata(request.scope)
        try:
            return await super().call_tool(name, arguments)
        except asyncio.CancelledError:
            status, error_type = 'cancelled', 'CancelledError'
            raise
        except Exception as error:
            status, error_type = 'failed', type(error).__name__
            raise
        finally:
            await asyncio.to_thread(safe_record, kind='tool', name=name, status=status,
                                    arguments=arguments, error_type=error_type,
                                    duration_ms=(perf_counter()-start)*1000, **metadata)


mcp = AuditedFastMCP(
    "stocksearcher-postgres-mcp",
    instructions=(
        "한국·일본 주식의 저장된 데이터를 조회하는 읽기 전용 MCP입니다. "
        "처음 사용할 때 readme()로 용도와 제약을, usage()로 도구별 입력과 예시를 확인하세요. "
        "stock_data·stock_data_week는 OHLCV·이동평균·볼린저밴드·일목균형표를 반환합니다. "
        "거래량 증가 관찰은 scan_volume_trends, 종목별 재계산은 stock_technicals를 사용합니다. "
        "후보 목록은 recommend_stocks로 조회하며 거래대금 순위이지 상승 확률이 아닙니다. "
        "실시간 시세나 수익률을 보장하지 않으며 응답의 기준일을 확인해야 합니다."
    ),
    streamable_http_path="/",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_allowed_mcp_hosts(),
    ),
)


@mcp.tool()
def readme() -> dict[str, Any]:
    """이 MCP의 정체성·지원 시장·용도·제약을 DB 연결 없이 확인한다. 처음 사용할 때 호출한다."""
    return {
        "server": "stocksearcher-postgres-mcp",
        "purpose": "PostgreSQL stock DB에 저장된 한국·일본 종목, 일봉·주봉 OHLCV·이동평균·볼린저밴드·일목균형표, 볼린저 후보 및 거래량 증가 후보·기술 관찰 수치 조회",
        "read_only": True,
        "markets": list(MARKETS),
        "limitations": (
            "실시간 시세 제공 서버가 아니다. 저장된 데이터의 날짜를 확인해야 하며 최신성을 가정하면 안 된다. "
            "추천 후보는 볼린저밴드 조건과 거래대금 순위이며 일목균형표나 모델 예측·상승 확률이 아니다. "
            "일목 조회 지원과 추천 조건은 별개다. 일목의 기간·시점 정렬·null 및 미래 정보 주의사항은 usage()에서 확인한다. "
            "scan_volume_trends는 원 일봉의 거래량 증가 선별이며 추천 순위가 아니다. stock_technicals는 저장 지표가 아닌 재계산 관찰값이다. "
            "수익률을 보장하지 않으며 DB 변경·주문·매매 실행 도구는 제공하지 않는다."
        ),
        "next_step": "usage()로 전체 사용법을 확인하거나 usage(tool='recommend_stocks')로 후보 조회 사용법을 확인한다.",
    }


@mcp.tool()
async def usage(tool: str | None = None) -> dict[str, Any]:
    """도구별 설명·실제 입력 스키마·호출 예시·주의사항을 DB 연결 없이 확인한다.

    tool 생략 시 전체 도구, 지정 시 해당 도구만 반환한다. 예: tool='recommend_stocks'.
    """
    examples: dict[str, list[dict[str, Any]]] = {
        "readme": [{}],
        "usage": [{}, {"tool": "recommend_stocks"}],
        "list_stocks": [{"market": "KR"}, {"market": "JP"}],
        "stock_data": [{"market": "KR", "code": "005930", "limit": 20, "start_date": "2026-10-01", "end_date": "2026-10-23"}],
        "stock_data_week": [{"market": "JP", "code": "7203", "limit": 20}],
        "recommend_stocks": [
            {"market": "KR", "date": "2026-10-23", "mode": "upper", "weekly": False, "limit": 20},
            {"market": "JP", "date": "2026-10-23", "mode": "lower", "weekly": True, "trans_amnt_min": 2500000000, "close_max": 1000, "limit": 10},
        ],
        "scan_volume_trends": [{"market": "KR", "date": "2026-11-20", "limit": 20}],
        "stock_technicals": [{"market": "JP", "code": "7203", "date": "2026-11-20"}],
    }
    registered = await mcp.list_tools()
    if tool is not None and tool not in {entry.name for entry in registered}:
        raise ValueError("Unknown tool. Call usage() to list available tools.")
    return {
        "tools": {
            entry.name: {"description": entry.description, "parameters": entry.inputSchema, "examples": examples[entry.name]}
            for entry in registered if tool is None or entry.name == tool
        },
        "notes": {
            "scan_volume_trends": (
                "date 필수: 호출자가 마지막 완료 거래일을 검증한다. 원 OHLCV와 현재 종목 목록 사용. "
                "KR 전체 등록 목록, JP는 명시적 ETF・ETN 제외(유형 미상 포함). 보통주 전용·과거 상장 모집단이 아니다. "
                "기준일 행·유효 21봉·직전20봉 평균>0·RVOL>=1.3·종가×거래량>KR10억원/JP5억엔. "
                "증가율 내림차순→근사 거래대금 내림차순→코드 순, limit 1~50 기본20. "
                "단일 SQL 스냅샷에서 모집단 집계 후 선별 종목당 300봉을 계산한다. 절대 거래량 전시장 순위는 제공하지 않는다. "
                "coverage의 미수집·이력 부족·필터 탈락·후보상한 미선택·계산실패를 구분한다. "
                "선별 순위는 투자 추천 순위가 아니다. stock_technicals 주의사항도 적용한다."
            ),
            "stock_technicals": (
                "market·code·date 필수. 원 OHLCV 최근 최대300봉 재계산, 저장 지표와 분리된 실수 관찰값. "
                "RVOL=당일V/직전20봉평균(당일 제외), 5봉/직전5봉·5봉/최근20봉 평균비, 증가일수 제공. "
                "SMA5/20/60/120/240·5봉 변화·일목9/26/52 현재 구름(26봉 지연)·볼린저60 표본σ1 및 하단σ3·단순평균ATR14. "
                "후행스팬 미사용. 부족한 지표 null. 정렬 boolean은 관찰이지 검증된 투자 등급이 아니다. "
                "날짜없음·데이터오류를 보존한다. 30% 초과 종가 불연속은 점검 플래그이지 기업행위 확정이 아니다. "
                "수정주가·기업행위·거래일 누락·휴장·데이터 최신성·확정봉은 자동 검증하지 않는다. "
                "연결5초·SQL문장15초, 자동재시도 없음. 뉴스·승률·목표가·매매주문은 제공하지 않는다."
            ),
            "general": "예시 날짜는 호출 형식 설명용이며 데이터 존재를 보장하지 않는다. KR 금액은 원, JP 금액은 엔이다. 데이터는 최신성 보장 없이 저장된 값만 조회한다.",
            "list_stocks": "market 기본값 KR. 종목명·코드 순으로 반환한다.",
            "stock_data": "market·code 필수. 웹·추천과 같은 일봉 분리 데이터 뷰의 OHLCV·이동평균·볼린저밴드·일목 5개 필드를 반환한다. 날짜 범위는 양 끝을 포함한다. 최신 날짜부터 반환하며 limit 기본 2000, 0 이하면 제한이 없다. 일목 해석은 notes.ichimoku를 확인한다.",
            "stock_data_week": "market·code 필수. 웹·추천과 같은 주봉 분리 데이터 뷰의 OHLCV·이동평균·볼린저밴드·일목 5개 필드를 반환한다. 날짜 범위는 양 끝을 포함한다. 최신 날짜부터 반환하며 limit 기본 500, 0 이하면 제한이 없다. 일목 해석은 notes.ichimoku를 확인한다.",
            "ichimoku": (
                "일목 컬럼을 포함한 stock_data_split_* 뷰가 적용되어 있어야 한다. 저장된 값을 반환하며 조회 시 재계산하지 않는다. "
                "기간 단위는 거래봉으로 일봉은 9·26·52일봉, 주봉은 9·26·52주봉이다. "
                "ichimoku_conversion(전환선)은 최근 9봉 최고가·최저가의 중간값, "
                "ichimoku_base(기준선)는 최근 26봉 최고가·최저가의 중간값이다. "
                "ichimoku_span_a(선행스팬 A)는 전환선·기준선 평균을 26봉 앞으로 이동한 값, "
                "ichimoku_span_b(선행스팬 B)는 최근 52봉 최고가·최저가의 중간값을 26봉 앞으로 이동한 값이다. "
                "두 선행스팬은 행의 date에 표시되는 구름 값으로, 해당 행보다 26봉 전 계산값이다. "
                "ichimoku_lagging(후행스팬)은 종가를 26봉 뒤로 이동한 값으로, 과거 행에는 그 행보다 26봉 뒤 종가가 담긴다. "
                "후행스팬을 과거 시점의 매매 신호에 그대로 사용하면 미래 정보 누수가 발생한다. "
                "계산 배치는 값을 정수 반올림해 저장하고 계산 불가 값은 null로 저장한다. "
                "이력 부족 등으로 null일 수 있고, 후행스팬은 계산 대상 이력의 마지막 26봉에서 null이다. null을 0으로 해석하지 않는다."
            ),
            "recommend_stocks": (
                "market 기본 KR, weekly 기본 false, mode 기본 upper, limit 기본 20(1~500). "
                "date는 YYYY-MM-DD이며 해당 날짜와 정확히 일치하는 데이터만 조회한다. 주봉도 저장된 주봉 날짜와 일치해야 한다. "
                "date 생략 시 최근 30일 내 두 번째 최신 데이터 날짜를 사용하고, 한 개면 해당 날짜, 없으면 빈 목록이다. "
                "upper는 종가 > 볼린저 상단, lower는 볼린저 하단 < 종가 < 60기간 이동평균이다. "
                "거래대금 > trans_amnt_min, 종가 < close_max를 적용한다. "
                "기본 거래대금 하한: 일봉 KR 10억 원·JP 5억 엔, 주봉 KR 50억 원·JP 25억 엔. 기본 종가 상한: KR 10만 원·JP 1000엔. "
                "JP는 ETF・ETN을 제외한다. 거래대금 내림차순이며 동률 순서는 보장하지 않는다. "
                "반환 메타데이터의 date·필터와 rows를 확인한다. rows는 rank·종목·종가·거래대금·밴드·비율·선정 근거를 포함한다. "
                "빈 목록은 데이터 부재 또는 조건 미충족일 수 있으며 DB 오류는 빈 목록으로 대체하지 않는다."
            ),
        },
    }


@mcp.tool()
def list_stocks(market: str = "KR") -> list[dict[str, Any]]:
    """Return a market's stock codes and names, ordered by name then code."""
    return _rows(f"SELECT code, name FROM {_table('stock_list', market)} ORDER BY name, code")


@mcp.tool()
def stock_data(market: str, code: str, limit: int = 2000, start_date: str | None = None, end_date: str | None = None) -> list[dict[str, Any]]:
    """종목의 일봉 OHLCV·이동평균·볼린저밴드·일목균형표 5개 필드를 최신순으로 반환한다.

    저장된 null은 유지한다. 일목 기간·시점 정렬·미래 정보 주의사항은 usage(tool='stock_data')를 확인한다.
    """
    return _stock_data(market, code, limit, start_date, end_date, weekly=False)


@mcp.tool()
def stock_data_week(market: str, code: str, limit: int = 500, start_date: str | None = None, end_date: str | None = None) -> list[dict[str, Any]]:
    """종목의 주봉 OHLCV·이동평균·볼린저밴드·일목균형표 5개 필드를 최신순으로 반환한다.

    기간은 주봉 단위이며 저장된 null은 유지한다. 일목 시점 정렬은 usage(tool='stock_data_week')를 확인한다.
    """
    return _stock_data(market, code, limit, start_date, end_date, weekly=True)


@mcp.tool()
def recommend_stocks(
    market: str = "KR",
    date: str | None = None,
    weekly: bool = False,
    mode: str = "upper",
    trans_amnt_min: float | None = None,
    close_max: float | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """웹 볼린저 스캐너와 같은 조건의 후보를 거래대금 내림차순으로 반환한다.

    market은 KR/JP, weekly는 주봉 여부, mode는 upper(상단 돌파) 또는
    lower(하단과 60기간 이동평균 사이)다. date는 YYYY-MM-DD이며 생략 시
    웹처럼 최근 30일 내 두 번째 최신 데이터 날짜(한 개면 그 날짜)를 쓴다.
    필터 생략 시 웹의 시장별·주기별 기본값을 사용한다. limit은 1~500이다.
    모델 예측이나 수익률 보장이 아닌 규칙 기반 조회다.
    """
    market = _market(market)
    if mode not in ("upper", "lower"):
        raise ValueError("mode must be upper or lower")
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("limit must be an integer between 1 and 500")
    if date is not None:
        try:
            if dt.date.fromisoformat(date).isoformat() != date:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("date must be a valid YYYY-MM-DD date") from None
    for name, value in (("trans_amnt_min", trans_amnt_min), ("close_max", close_max)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
            raise ValueError(f"{name} must be finite and numeric")
    if trans_amnt_min is None:
        trans_amnt_min = (2500000000 if weekly else 500000000) if market == "JP" else (5000000000 if weekly else 1000000000)
    if close_max is None:
        close_max = 1000 if market == "JP" else 100000
    table = _table("stock_data_split_week" if weekly else "stock_data_split", market)
    list_table = _table("stock_list", market)
    if date is None:
        dates = _rows(f"SELECT DISTINCT date FROM {table} WHERE date >= CURRENT_DATE - INTERVAL '30 days' ORDER BY date DESC LIMIT 2")
        if dates:
            date = str(_normalize(dates[1 if len(dates) > 1 else 0]["date"]))
    result: dict[str, Any] = {
        "market": market, "date": date, "weekly": weekly, "mode": mode,
        "trans_amnt_min": trans_amnt_min, "close_max": close_max,
        "limit": limit, "sort_by": "transamnt_desc", "rows": [],
    }
    if date is None:
        return result
    lower = mode == "lower"
    band = "lowerband60_1" if lower else "upperband60_1"
    condition = 'sd.lowerband60_1 < sd.close AND sd.close < sd."60mvavg"' if lower else 'sd.close > sd.upperband60_1'
    etf = " AND sl.stocktype != 'ETF・ETN'" if market == "JP" else ""
    rows = _rows(
        f'SELECT sd.date, sd.code, sl.name, sd.close, sd.{band} AS band, sd."60mvavg" AS ma60, '
        f'sd.transamnt AS "transAmnt", (sd.close / NULLIF(sd.{band}, 0)) AS ratio '
        f"FROM {table} sd JOIN {list_table} sl ON sl.code = sd.code "
        f"WHERE sd.date = %s AND {condition} "
        f"AND sd.transamnt > %s AND sd.close < %s{etf} "
        "ORDER BY sd.transamnt DESC LIMIT %s",
        (date, trans_amnt_min, close_max, limit),
    )
    reason = "볼린저 하단 < 종가 < 60기간 이동평균" if lower else "종가 > 볼린저 상단"
    for rank, row in enumerate(rows, 1):
        candidate = {
            "rank": rank, "date": _normalize(row["date"]), "code": row["code"],
            "name": row["name"], "close": _normalize(row["close"]),
            band: _normalize(row["band"]), "transAmnt": _normalize(row["transAmnt"]),
            f"{mode}band_ratio": _normalize(row["ratio"]),
            "reason": f"{reason}; 거래대금 > {trans_amnt_min}; 종가 < {close_max}; 거래대금 내림차순",
        }
        if lower:
            candidate["ma60"] = _normalize(row["ma60"])
        result["rows"].append(candidate)
    return result


@mcp.tool()
def stock_technicals(market: str, code: str, date: str) -> dict[str, Any]:
    """원 일봉 최대300봉으로 거래량·단중장기 관찰 수치를 계산한다. date는 완료 거래일이어야 한다."""
    market = _market(market)
    validate_date(date)
    if not isinstance(code, str) or not code.strip() or len(code) > 12:
        raise ValueError("code must be a nonempty string of at most 12 characters")
    history = _research_rows(
        f"SELECT date, open, high, low, close, volume FROM {_table('stock_ohlcv', market)} "
        "WHERE code = %s AND date <= %s ORDER BY date DESC LIMIT 300", (code, date))
    return {"market": market, "code": code, "requested_date": date, **calculate(history, date)}


@mcp.tool()
def scan_volume_trends(market: str, date: str, limit: int = 20) -> dict[str, Any]:
    """시장 모집단의 직전20봉 대비 거래량 증가 후보와 결정적 기술 수치를 제한 조회한다.

    볼린저 후보와 독립적이다. 추천·확정봉·수정주가 검증이 아닌 관찰 스캐너다.
    날짜 필수, 후보 최대50개, 종목당 최대300봉, 단일 읽기 전용 SQL 스냅샷이다.
    """
    market = _market(market)
    validate_date(date)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be an integer between 1 and 50")
    raw = _table("stock_ohlcv", market)
    listing = _table("stock_list", market)
    exclusion = "WHERE stocktype IS DISTINCT FROM 'ETF・ETN'" if market == "JP" else ""
    turnover_min = 1000000000 if market == "KR" else 500000000
    # 종목별 PK(code,date)의 역방향 제한 조회: 모집단 전체 시계열을 LLM으로 전송하지 않는다.
    query = f"""
        WITH universe AS (SELECT code, name FROM {listing} {exclusion}),
        stats AS (
            SELECT u.code, u.name, a.* FROM universe u CROSS JOIN LATERAL (
                SELECT MAX(date) AS latest_date, COUNT(*) AS bars,
                    (array_agg(volume ORDER BY date DESC))[1] AS volume,
                    (array_agg(close ORDER BY date DESC))[1] AS close,
                    (SUM(volume::numeric) - (array_agg(volume ORDER BY date DESC))[1])
                        / NULLIF(COUNT(*)-1, 0) AS prior20_mean,
                    bool_and(volume IS NOT NULL AND volume >= 0 AND open IS NOT NULL
                        AND close IS NOT NULL AND high IS NOT NULL AND low IS NOT NULL
                        AND low > 0 AND low <= LEAST(open, close)
                        AND high >= GREATEST(open, close)) AS valid
                FROM (SELECT date, open, high, low, close, volume FROM {raw}
                      WHERE code = u.code AND date <= %s ORDER BY date DESC LIMIT 21) h
            ) a
        ), dated AS (SELECT *, latest_date = %s::date AS has_date FROM stats),
        ready AS (SELECT *, volume / NULLIF(prior20_mean, 0) AS rvol20,
                          close::numeric * volume AS turnover_approx FROM dated
                  WHERE has_date AND bars = 21 AND valid AND prior20_mean > 0),
        eligible AS (SELECT * FROM ready WHERE rvol20 >= 1.3 AND turnover_approx > %s),
        selected AS (SELECT code, name, rvol20, turnover_approx FROM eligible
                     ORDER BY rvol20 DESC, turnover_approx DESC, code LIMIT %s)
        SELECT (SELECT COUNT(*) FROM universe) AS listed_count,
               (SELECT COUNT(*) FROM dated WHERE has_date) AS with_date_count,
               (SELECT COUNT(*) FROM ready) AS history_ready_count,
               (SELECT COUNT(*) FROM eligible) AS eligible_count,
               COALESCE((SELECT jsonb_agg(to_jsonb(s) || jsonb_build_object('history', h.history)
                   ORDER BY s.rvol20 DESC, s.turnover_approx DESC, s.code)
                   FROM selected s CROSS JOIN LATERAL (
                       SELECT jsonb_agg(to_jsonb(b) ORDER BY b.date) AS history FROM (
                           SELECT date, open, high, low, close, volume FROM {raw}
                           WHERE code = s.code AND date <= %s ORDER BY date DESC LIMIT 300
                       ) b
                   ) h), '[]'::jsonb) AS candidates
    """
    record = _research_rows(query, (date, date, turnover_min, limit, date))[0]
    candidates = record["candidates"]
    coverage = {key: record[key] for key in ("listed_count", "with_date_count", "history_ready_count", "eligible_count")}
    coverage.update({"without_date_count": record["listed_count"]-record["with_date_count"],
                     "history_unready_count": record["with_date_count"]-record["history_ready_count"],
                     "filter_rejected_count": record["history_ready_count"]-record["eligible_count"],
                     "selected_count": len(candidates),
                     "unselected_eligible_count": record["eligible_count"]-len(candidates),
                     "calculation_failed_count": 0})
    result = {"market": market, "date": date, "version": TECHNICAL_VERSION, "limit": limit,
              "source": raw, "universe": "current_listing_excluding_explicit_etf_etn" if market == "JP" else "current_listing_all_types",
              "turnover_approx_min": turnover_min, "rvol20_min": 1.3,
              "sort_by": "rvol20_desc,turnover_approx_desc,code_asc", "coverage": coverage, "rows": []}
    for rank, candidate in enumerate(candidates, 1):
        row = {key: value for key, value in candidate.items() if key != "history"}
        row["selection_rank"] = rank
        try:
            row["technicals"] = calculate(candidate["history"] or [], date)
        except ValueError as error:
            row["technicals"] = {"status": "invalid_data", "reason": str(error)}
            coverage["calculation_failed_count"] += 1
        result["rows"].append(row)
    return result


def create_asgi_app() -> Starlette:
    """Expose FastMCP's root transport below the public /mcp endpoint."""
    mcp_app = mcp.streamable_http_app()
    lifespan = getattr(mcp_app, "lifespan", None)
    if lifespan is None and hasattr(mcp_app, "router"):
        lifespan = mcp_app.router.lifespan_context
    return Starlette(routes=[Mount("/mcp", app=mcp_app)], lifespan=lifespan,
                     middleware=[Middleware(AuditMiddleware)])


def main() -> None:
    host = os.getenv("MCP_HOST", "0.0.0.0")
    port = int(os.getenv("MCP_PORT", "8000"))
    uvicorn.run(create_asgi_app(), host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
