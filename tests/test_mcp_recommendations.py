"""웹 스캐너와 MCP 후보 조회의 계약을 DB 호출 없이 검증한다."""

import asyncio
import datetime as dt
from decimal import Decimal
import unittest
from unittest.mock import patch

import mcp_server as server


class RecommendationTests(unittest.TestCase):
    def test_daily_and_weekly_history_use_split_views_and_keep_query_contract(self):
        for market, code in (("KR", "005930"), ("JP", "9432")):
            for weekly in (False, True):
                for limit in (1, 0, -1):
                    with self.subTest(market=market, weekly=weekly, limit=limit):
                        history = server.stock_data_week if weekly else server.stock_data
                        fixture = [{"code": code, "date": "2026-10-23", "close": 175}]
                        with patch.object(server, "_rows", return_value=fixture) as rows:
                            result = history(market.lower(), code, limit=limit, start_date="2026-10-01", end_date="2026-10-23")
                        table = f"stock_data_split_{'week_' if weekly else ''}{market.lower()}"
                        expected = f"SELECT * FROM {table} WHERE code = %s AND date >= %s AND date <= %s ORDER BY date DESC"
                        params = (code, "2026-10-01", "2026-10-23")
                        if limit > 0:
                            expected += " LIMIT %s"
                            params += (limit,)
                        rows.assert_called_once_with(expected, params)
                        self.assertEqual(result, fixture)

    def test_history_preserves_ichimoku_values_and_nulls_from_views(self):
        for market, code in (("KR", "005930"), ("JP", "9432")):
            for history in (server.stock_data, server.stock_data_week):
                for value in (None, 1465):
                    with self.subTest(market=market, history=history.__name__, value=value):
                        fixture = [{"code": code, "date": "2026-11-17", "close": 1500,
                                    **{f"ichimoku_{name}": value for name in
                                       ("conversion", "base", "span_a", "span_b", "lagging")}}]
                        with patch.object(server, "_rows", return_value=fixture):
                            self.assertEqual(history(market, code, limit=1), fixture)

    def test_ntt_history_and_recommendation_read_the_same_split_date_fixture(self):
        fixture = {"date": "2026-10-23", "code": "9432", "name": "ＮＴＴ", "close": 175,
                   "band": 173, "ma60": 170, "transAmnt": 43389920000, "ratio": Decimal("1.01156")}

        def stored_rows(query, params):
            # 구형 테이블에는 당일 행이 없고 분리 뷰에만 있는 상황을 재현한다.
            if "FROM stock_data_split_jp" in query:
                return [dict(fixture)]
            return []

        with patch.object(server, "_rows", side_effect=stored_rows):
            candidate = server.recommend_stocks("JP", "2026-10-23", limit=1)["rows"][0]
            history = server.stock_data("JP", "9432", start_date="2026-10-23", end_date="2026-10-23", limit=1)
        self.assertEqual(len(history), 1)
        for field in ("code", "date", "close"):
            self.assertEqual(history[0][field], candidate[field])

    def test_history_defaults_empty_results_and_database_errors_are_preserved(self):
        for history, default_limit in ((server.stock_data, 2000), (server.stock_data_week, 500)):
            with self.subTest(history=history.__name__):
                with patch.object(server, "_rows", return_value=[]) as rows:
                    self.assertEqual(history("JP", "9432"), [])
                self.assertEqual(rows.call_args.args[1], ("9432", default_limit))
                self.assertNotIn("date >=", rows.call_args.args[0])
                self.assertNotIn("date <=", rows.call_args.args[0])
                with patch.object(server, "_rows", side_effect=RuntimeError("database unavailable")) as rows:
                    with self.assertRaisesRegex(RuntimeError, "database unavailable"):
                        history("JP", "9432")
                    self.assertEqual(rows.call_count, 1)

    def test_registered_tools_replace_predictions_only(self):
        names = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
        self.assertEqual(names, {"readme", "usage", "list_stocks", "stock_data", "stock_data_week", "recommend_stocks", "scan_volume_trends", "stock_technicals"})

    def test_readme_is_self_contained_and_never_connects_to_db(self):
        with patch.object(server, "_rows") as rows, patch.object(server.psycopg, "connect") as connect:
            result = server.readme()
        rows.assert_not_called()
        connect.assert_not_called()
        self.assertEqual(result["server"], "stocksearcher-postgres-mcp")
        self.assertTrue(result["read_only"])
        self.assertEqual(result["markets"], ["KR", "JP"])
        self.assertIn("실시간", result["limitations"])
        self.assertIn("수익률", result["limitations"])
        self.assertIn("usage", result["next_step"])

    def test_usage_describes_all_registered_tools_with_actual_schemas(self):
        with patch.object(server, "_rows") as rows, patch.object(server.psycopg, "connect") as connect:
            result = asyncio.run(server.usage())
        rows.assert_not_called()
        connect.assert_not_called()
        registered = {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}
        self.assertEqual(set(result["tools"]), set(registered))
        for name, tool in registered.items():
            with self.subTest(tool=name):
                entry = result["tools"][name]
                self.assertEqual(entry["parameters"], tool.inputSchema)
                self.assertEqual(entry["description"], tool.description)
                self.assertTrue(entry["examples"])
        recommendation = result["tools"]["recommend_stocks"]
        self.assertIn("date", recommendation["parameters"]["properties"])
        self.assertEqual(recommendation["examples"][0]["date"], "2026-10-23")
        self.assertIn("두 번째", result["notes"]["recommend_stocks"])

    def test_help_documents_ichimoku_fields_alignment_and_lookahead_without_db(self):
        with patch.object(server, "_rows") as rows, patch.object(server.psycopg, "connect") as connect:
            readme = server.readme()
            usage = asyncio.run(server.usage())
            daily = asyncio.run(server.usage("stock_data"))
            weekly = asyncio.run(server.usage("stock_data_week"))
        rows.assert_not_called()
        connect.assert_not_called()
        for term in ("이동평균", "볼린저", "일목"):
            self.assertIn(term, readme["purpose"])
        for result, name in ((daily, "stock_data"), (weekly, "stock_data_week")):
            self.assertIn("일목", result["tools"][name]["description"])
            self.assertIn("일목", result["notes"][name])
            text = result["notes"]["ichimoku"]
            for field in ("conversion", "base", "span_a", "span_b", "lagging"):
                self.assertIn(f"ichimoku_{field}", text)
            for term in ("9", "26", "52", "일봉", "주봉", "null", "미래", "반올림"):
                self.assertIn(term, text)
        self.assertIn("볼린저", usage["notes"]["recommend_stocks"])
        self.assertIn("일목", readme["limitations"])

    def test_usage_selects_one_tool_and_rejects_unknown_tool(self):
        result = asyncio.run(server.usage("recommend_stocks"))
        self.assertEqual(set(result["tools"]), {"recommend_stocks"})
        for name in ("unknown", "predict_rows", "list_predict_dates", ""):
            with self.subTest(name=name), self.assertRaises(ValueError):
                asyncio.run(server.usage(name))

    def test_initial_server_instructions_point_ai_to_help_tools(self):
        self.assertIn("readme", server.mcp.instructions)
        self.assertIn("usage", server.mcp.instructions)

    def test_all_market_period_and_band_combinations_match_web(self):
        for market in ("KR", "JP"):
            for weekly in (False, True):
                for mode in ("upper", "lower"):
                    with self.subTest(market=market, weekly=weekly, mode=mode):
                        fixture = [{"date": dt.date(2026, 10, 23), "code": "TEST", "name": "테스트", "close": 100, "band": 90, "ma60": 110, "transAmnt": 9000000000, "ratio": 100 / 90}]
                        with patch.object(server, "_rows", return_value=fixture) as rows:
                            result = server.recommend_stocks(market, "2026-10-23", weekly=weekly, mode=mode, limit=7)
                        query, params = rows.call_args.args
                        table = f"stock_data_split_{'week_' if weekly else ''}{market.lower()}"
                        self.assertIn(f"FROM {table} sd", query)
                        self.assertIn(f"JOIN stock_list_{market.lower()} sl", query)
                        self.assertIn("ORDER BY sd.transamnt DESC", query)
                        self.assertIn("sd.transamnt > %s AND sd.close < %s", query)
                        self.assertEqual("sl.stocktype != 'ETF・ETN'" in query, market == "JP")
                        condition = 'sd.lowerband60_1 < sd.close AND sd.close < sd."60mvavg"' if mode == "lower" else 'sd.close > sd.upperband60_1'
                        self.assertIn(condition, query)
                        amount = (2500000000 if weekly else 500000000) if market == "JP" else (5000000000 if weekly else 1000000000)
                        self.assertEqual(params, ("2026-10-23", amount, 1000 if market == "JP" else 100000, 7))
                        row = result["rows"][0]
                        self.assertEqual(row["rank"], 1)
                        self.assertEqual(row["date"], "2026-10-23")
                        self.assertEqual(row["name"], "테스트")
                        self.assertEqual(row[f"{mode}band60_1"], 90)
                        self.assertIn("reason", row)
                        self.assertEqual("ma60" in row, mode == "lower")

    def test_defaults_use_web_second_latest_date_in_thirty_day_window(self):
        with patch.object(server, "_rows", side_effect=[[{"date": dt.date(2026, 10, 23)}, {"date": dt.date(2026, 10, 22)}], []]) as rows:
            result = server.recommend_stocks()
        self.assertIn("CURRENT_DATE - INTERVAL '30 days'", rows.call_args_list[0].args[0])
        self.assertEqual(rows.call_args_list[1].args[1][0], "2026-10-22")
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["date"], "2026-10-22")

    def test_single_default_date_and_no_data(self):
        with patch.object(server, "_rows", side_effect=[[{"date": "2026-10-23"}], []]):
            self.assertEqual(server.recommend_stocks()["date"], "2026-10-23")
        with patch.object(server, "_rows", return_value=[]) as rows:
            self.assertIsNone(server.recommend_stocks()["date"])
            self.assertEqual(rows.call_count, 1)

    def test_explicit_filters_are_parameterized_including_zero(self):
        with patch.object(server, "_rows", return_value=[]) as rows:
            server.recommend_stocks("kr", "2026-10-23", trans_amnt_min=0, close_max=12345, limit=1)
        self.assertEqual(rows.call_args.args[1], ("2026-10-23", 0, 12345, 1))

    def test_ranks_and_numeric_values_preserve_database_order(self):
        fixture = [
            {"date": dt.date(2026, 10, 23), "code": "B", "name": "나", "close": Decimal("110"), "band": Decimal("100"), "ma60": 120, "transAmnt": 9000000000, "ratio": Decimal("1.1")},
            {"date": dt.date(2026, 10, 23), "code": "A", "name": "가", "close": Decimal("120"), "band": Decimal("100"), "ma60": 130, "transAmnt": 8000000000, "ratio": Decimal("1.2")},
        ]
        with patch.object(server, "_rows", return_value=fixture):
            result = server.recommend_stocks(date="2026-10-23")
        self.assertEqual([row["code"] for row in result["rows"]], ["B", "A"])
        self.assertEqual([row["rank"] for row in result["rows"]], [1, 2])
        self.assertEqual(result["rows"][0]["upperband_ratio"], 1.1)
        self.assertEqual(result["rows"][0]["close"], 110.0)

    def test_invalid_inputs_never_query_database(self):
        cases = [{"market": "US"}, {"mode": "anything"}, {"date": "2026-02-30"}, {"date": "20261023"}, {"date": "2026-10-23' OR 1=1"}, {"limit": 0}, {"limit": 501}, {"limit": 1.5}, {"limit": True}, {"trans_amnt_min": float("nan")}, {"close_max": float("inf")}]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), patch.object(server, "_rows") as rows:
                with self.assertRaises(ValueError):
                    server.recommend_stocks(**kwargs)
                rows.assert_not_called()


class VolumeResearchTests(unittest.TestCase):
    @staticmethod
    def history(count=300):
        start = dt.date(2025, 1, 1)
        return [{"date": (start + dt.timedelta(days=i)).isoformat(),
                 "open": 100 + i, "high": 102 + i, "low": 99 + i,
                 "close": 101 + i, "volume": 100 if i < count-1 else 200}
                for i in range(count)]

    def test_metrics_exclude_current_volume_and_future_rows(self):
        import stock_technicals as technicals
        history = self.history()
        date = history[-1]["date"]
        result = technicals.calculate(history[::-1], date)
        self.assertEqual(result["history_count"], 300)
        self.assertEqual(result["volume"]["prior20_mean"], 100)
        self.assertEqual(result["volume"]["rvol20"], 2)
        self.assertEqual(result["volume"]["recent5_vs_previous5"], 1.2)
        self.assertEqual(result["volume"]["rising_volume_days5"], 1)
        self.assertAlmostEqual(result["sma"]["240"], 280.5)
        self.assertAlmostEqual(result["atr14_sma"], 3)
        # 현재 구름은 26봉 전 52봉의 고저 중간값이다.
        self.assertEqual(result["ichimoku"]["span_b"], 348)
        future = dict(history[-1], date="2030-01-01", close=999999)
        self.assertEqual(technicals.calculate(history + [future], date), result)

    def test_metrics_insufficient_zero_invalid_and_duplicate_data(self):
        import stock_technicals as technicals
        history = self.history(20)
        result = technicals.calculate(history, history[-1]["date"])
        self.assertIsNone(result["volume"]["rvol20"])
        self.assertIsNone(result["sma"]["240"])
        self.assertIsNone(result["observations"]["medium_alignment"])
        for row in history:
            row["volume"] = 0
        self.assertIsNone(technicals.calculate(history, history[-1]["date"])["volume"]["recent5_vs_previous5"])
        for field, value in (("close", None), ("high", 1), ("volume", -1), ("low", float("nan"))):
            with self.subTest(field=field), self.assertRaises(ValueError):
                technicals.calculate([dict(history[-1], **{field: value})], history[-1]["date"])
        with self.assertRaises(ValueError):
            technicals.calculate(history + [history[-1]], history[-1]["date"])

    def test_metric_warmup_boundaries_and_no_future_lagging_field(self):
        import stock_technicals as technicals
        import statistics
        for count in (9, 20, 21, 51, 52, 59, 60, 77, 78, 239, 240, 244, 245):
            with self.subTest(count=count):
                history = self.history(count)
                result = technicals.calculate(history, history[-1]["date"])
                self.assertEqual(result["volume"]["rvol20"] is not None, count >= 21)
                self.assertEqual(result["ichimoku"]["span_a"] is not None, count >= 52)
                self.assertEqual(result["ichimoku"]["span_b"] is not None, count >= 78)
                self.assertEqual(result["sma"]["240"] is not None, count >= 240)
                self.assertEqual(result["sma_change5"]["240"] is not None, count >= 245)
                self.assertNotIn("lagging", result["ichimoku"])
                if count >= 60:
                    self.assertAlmostEqual(result["bollinger60"]["sigma"], statistics.stdev(range(60)))

    def test_research_database_transaction_has_read_only_timeout_and_normalization(self):
        with patch.object(server, "_db_config", return_value={}), patch.object(server.psycopg, "connect") as connect:
            cursor = connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            cursor.fetchall.return_value = [{"date": dt.date(2026, 11, 20), "close": Decimal("10.5")}]
            result = server._research_rows("SELECT close WHERE code = %s", ("A",))
        connect.assert_called_once_with(row_factory=server.dict_row, connect_timeout=5)
        self.assertEqual(cursor.execute.call_args_list[0].args, ("SET TRANSACTION READ ONLY",))
        self.assertEqual(cursor.execute.call_args_list[1].args, ("SET LOCAL statement_timeout = '15s'",))
        self.assertEqual(cursor.execute.call_args_list[2].args, ("SELECT close WHERE code = %s", ("A",)))
        self.assertEqual(result, [{"date": "2026-11-20", "close": 10.5}])

    def test_scan_empty_coverage_and_invalid_candidate_are_not_hidden(self):
        record = {"listed_count": 2, "with_date_count": 0, "history_ready_count": 0,
                  "eligible_count": 0, "candidates": []}
        with patch.object(server, "_research_rows", return_value=[record]):
            result = server.scan_volume_trends("KR", "2026-11-20")
        self.assertEqual(result["coverage"]["without_date_count"], 2)
        self.assertEqual(result["rows"], [])
        history = self.history()
        history[0]["close"] = None
        record.update(with_date_count=2, history_ready_count=2, eligible_count=2,
                      candidates=[{"code": "A", "history": history}, {"code": "B", "history": self.history()}])
        with patch.object(server, "_research_rows", return_value=[record]):
            result = server.scan_volume_trends("KR", "2025-10-27")
        self.assertEqual(result["coverage"]["calculation_failed_count"], 1)
        self.assertEqual(result["rows"][0]["technicals"]["status"], "invalid_data")
        self.assertEqual(result["rows"][1]["technicals"]["status"], "ok")

    def test_scan_bounded_query_and_coverage_for_both_markets(self):
        for market in ("KR", "JP"):
            fixture = {"listed_count": 100, "with_date_count": 90, "history_ready_count": 80,
                       "eligible_count": 30, "candidates": [{"code": "A", "name": "가", "rvol20": 2,
                       "turnover_approx": 1e10, "history": self.history()}]}
            with patch.object(server, "_research_rows", return_value=[fixture]) as rows:
                result = server.scan_volume_trends(market, "2025-10-27", limit=20)
            query, params = rows.call_args.args
            self.assertIn(f"stock_ohlcv_{market.lower()}", query)
            self.assertNotIn("stock_data_split", query)
            self.assertIn("LIMIT 21", query)
            self.assertIn("LIMIT 300", query)
            self.assertIn("date <= %s", query)
            self.assertIn("ORDER BY rvol20 DESC, turnover_approx DESC, code", query)
            self.assertEqual(params, ("2025-10-27", "2025-10-27", 1e9 if market == "KR" else 5e8, 20, "2025-10-27"))
            self.assertEqual(result["coverage"]["unselected_eligible_count"], 29)
            self.assertEqual(result["coverage"]["without_date_count"], 10)
            self.assertEqual(result["rows"][0]["technicals"]["volume"]["rvol20"], 2)
            self.assertNotIn("history", result["rows"][0])

    def test_research_validation_empty_and_error_no_retry(self):
        for kwargs in ({"market": "US"}, {"date": "20251027"}, {"date": "2025-02-30"},
                       {"limit": 0}, {"limit": 51}, {"limit": True}):
            args = {"market": "KR", "date": "2025-10-27", **kwargs}
            with patch.object(server, "_research_rows") as rows, self.assertRaises(ValueError):
                server.scan_volume_trends(**args)
            rows.assert_not_called()
        with patch.object(server, "_research_rows", return_value=[]) as rows:
            result = server.stock_technicals("KR", "005930", "2025-10-27")
        self.assertEqual(result["status"], "no_data")
        self.assertIn("LIMIT 300", rows.call_args.args[0])
        self.assertEqual(rows.call_args.args[1], ("005930", "2025-10-27"))
        with patch.object(server, "_research_rows", side_effect=RuntimeError("timeout")) as rows:
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                server.scan_volume_trends("KR", "2025-10-27")
        self.assertEqual(rows.call_count, 1)


if __name__ == "__main__":
    unittest.main()
