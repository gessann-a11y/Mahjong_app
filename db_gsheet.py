from datetime import datetime
import io
import math
import re
from zoneinfo import ZoneInfo

import gspread
from oauth2client.service_account import ServiceAccountCredentials
import pandas as pd
import streamlit as st

JST = ZoneInfo("Asia/Tokyo")
DEFAULT_BOOK_NAME = "麻雀戦績DB"

REQUIRED_SHEETS = [
    "players",
    "sessions",
    "session_players",
    "games",
    "game_results",
    "win_events",
    "win_yaku",
    "daily_summaries",
]

scope = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


# ------------------------
# 型変換・ID生成ヘルパー
# ------------------------
def _safe_int(val, default=None):
    if val is None:
        return default
    try:
        if pd.isna(val):
            return default
    except (TypeError, ValueError):
        pass
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null", "inf", "-inf"):
        return default
    try:
        f = float(s)
        if math.isnan(f) or math.isinf(f):
            return default
        return int(f)
    except (ValueError, TypeError):
        return default


def _safe_float(val, default=None):
    if val is None:
        return default
    try:
        if pd.isna(val):
            return default
    except (TypeError, ValueError):
        pass
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null", "inf", "-inf"):
        return default
    try:
        f = float(s)
        if math.isnan(f) or math.isinf(f):
            return default
        return f
    except (ValueError, TypeError):
        return default


def _sanitize_cell(val):
    """JSONシリアライズ不可な NaN / Inf / None 等を安全な値に変換する"""
    if val is None:
        return ""
    try:
        if pd.isna(val):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return ""
        return val
    if isinstance(val, (int, bool, str)):
        return val
    if isinstance(val, (datetime, pd.Timestamp)):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    return str(val)


def _sanitize_rows(rows: list[list]) -> list[list]:
    return [[_sanitize_cell(cell) for cell in row] for row in rows]


def _next_id_from_rows(rows: list[list], col_idx: int = 0) -> int:
    if len(rows) <= 1:
        return 1
    ids = []
    for r in rows[1:]:
        if len(r) > col_idx:
            parsed = _safe_int(r[col_idx])
            if parsed is not None and parsed > 0:
                ids.append(parsed)
    return (max(ids) + 1) if ids else 1


def _replace_sheet_rows(ws, header: list, keep_rows: list[list]):
    """データ欠損リスクを抑えつつシート内容を更新する"""
    combined = ([header] + keep_rows) if header else keep_rows
    safe_rows = _sanitize_rows(combined)
    if not safe_rows:
        ws.clear()
        return
    ws.clear()
    ws.append_rows(safe_rows)


def _normalize_excel_date(raw_val) -> str:
    """Excelの日付セルを YYYY-MM-DD 形式の文字列に正規化"""
    if raw_val is None or pd.isna(raw_val):
        return ""
    if isinstance(raw_val, (datetime, pd.Timestamp)):
        return raw_val.strftime("%Y-%m-%d")
    s = str(raw_val).strip()
    if not s:
        return ""
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


# ------------------------
# Google Sheets 接続・取得
# ------------------------
@st.cache_resource
def get_gspread_client():
    creds_dict = dict(st.secrets["gcp_service_account"])
    creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, scope)
    return gspread.authorize(creds)


@st.cache_data(ttl=300)
def list_available_spreadsheets() -> list[dict]:
    """サービスアカウントからアクセス可能なスプレッドシート一覧を返す"""
    client = get_gspread_client()
    try:
        books = client.openall()
    except Exception:
        return []
    return [
        {
            "title": b.title,
            "id": b.id,
            "url": f"https://docs.google.com/spreadsheets/d/{b.id}",
        }
        for b in books
    ]


def _extract_spreadsheet_id(target: str) -> str | None:
    if not target:
        return None
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", target.strip())
    return m.group(1) if m else None


def open_target_book(book_target: str | None = None):
    client = get_gspread_client()
    target = (book_target or "").strip() or DEFAULT_BOOK_NAME
    sheet_id = _extract_spreadsheet_id(target)
    if sheet_id:
        return client.open_by_key(sheet_id)
    return client.open(target)


def get_worksheet(sheet_name: str, book_target: str | None = None):
    book = open_target_book(book_target)
    return book.worksheet(sheet_name)


def get_worksheets(book_target: str | None = None):
    book = open_target_book(book_target)
    return {name: book.worksheet(name) for name in REQUIRED_SHEETS}


# ルール設定
DEFAULT_UMA = [20, 10, -10, -20]
RETURN_SCORE = 30000
TOBI_PENALTY = 10


def init_db():
    pass


def now_jst_str() -> str:
    return datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")


def fetch_all_sheets_data(book_target: str | None = None):
    """
    全シートの値を可能な限り1回の batch_get リクエストでまとめて取得し、
    Read requests のクォータ消費を抑える。
    """
    book = open_target_book(book_target)
    ranges = [f"{name}!A:Z" for name in REQUIRED_SHEETS]

    try:
        resp = book.values_batch_get(ranges)
        value_ranges = resp.get("valueRanges", []) if isinstance(resp, dict) else []
        result = {name: [] for name in REQUIRED_SHEETS}

        for idx, name in enumerate(REQUIRED_SHEETS):
            if idx < len(value_ranges):
                vals = value_ranges[idx].get("values", [])
                result[name] = vals if isinstance(vals, list) else []
        return result
    except Exception:
        # batch_get 非対応や一部シート欠損等のフォールバック
        fallback = {}
        for name in REQUIRED_SHEETS:
            try:
                fallback[name] = book.worksheet(name).get_all_values()
            except Exception:
                fallback[name] = []
        return fallback


@st.cache_data(show_spinner=False)
def build_excel_backup(all_data: dict):
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for sheet_name, rows in all_data.items():
            if rows:
                header = rows[0]
                body = rows[1:]
                max_len = max(
                    len(header), max((len(r) for r in body), default=0)
                )
                padded_header = header + [
                    f"col_{i+1}" for i in range(len(header), max_len)
                ]
                padded_body = [r + [""] * (max_len - len(r)) for r in body]
                df = pd.DataFrame(padded_body, columns=padded_header)
            else:
                df = pd.DataFrame()
            df.to_excel(writer, sheet_name=sheet_name[:31], index=False)
    output.seek(0)
    return output.getvalue()


# ------------------------
# 横並びExcel取込・日次サマリ保存
# ------------------------
def parse_wide_daily_summary_excel(
    file_bytes: bytes,
    sheet_name: str | int = 0,
    date_col: str | None = None,
) -> tuple[list[tuple[str, str, float]], list[str], list[str]]:
    """
    日付列 + プレイヤー横並び列のExcelを読み込み、
    (date_str, player, point) のリスト、検出プレイヤー名一覧、日付一覧を返す。
    """
    df = pd.read_excel(io.BytesIO(file_bytes), sheet_name=sheet_name)
    if df.empty or len(df.columns) < 2:
        return [], [], []

    cols = [str(c).strip() for c in df.columns]
    df.columns = cols

    target_date_col = date_col if date_col in cols else cols[0]
    player_cols = [
        c
        for c in cols
        if c != target_date_col
        and not c.startswith("Unnamed:")
        and c.lower() not in ("合計", "total", "備考", "メモ")
    ]

    records: list[tuple[str, str, float]] = []
    dates_found: list[str] = []

    for _, row in df.iterrows():
        d_str = _normalize_excel_date(row[target_date_col])
        if not d_str:
            continue
        if d_str not in dates_found:
            dates_found.append(d_str)

        for p_name in player_cols:
            val = _safe_float(row[p_name])
            if val is not None and val != 0.0:
                records.append((d_str, p_name, float(val)))

    return records, player_cols, dates_found


def save_daily_summaries_batch(
    records: list[tuple[str, str, float]],
    source: str = "excel_wide_import",
    book_target: str | None = None,
):
    """
    daily_summaries に日次合計ptを保存する。
    同一（date, player）が存在する場合は上書き更新する。
    """
    if not records:
        return
    ws = get_worksheet("daily_summaries", book_target)
    rows = ws.get_all_values()
    header = rows[0] if rows else ["date", "player", "point", "source"]

    incoming_map: dict[tuple[str, str], float] = {}
    for d_str, player, pt in records:
        d_clean = str(d_str).strip()
        p_clean = str(player).strip()
        parsed_pt = _safe_float(pt)
        if d_clean and p_clean and parsed_pt is not None:
            incoming_map[(d_clean, p_clean)] = parsed_pt

    keep: list[list] = []
    for r in rows[1:]:
        if len(r) >= 3:
            r_date = r[0].strip()
            r_player = r[1].strip()
            if (r_date, r_player) not in incoming_map:
                keep.append(r)

    clean_source = _sanitize_cell(source)
    for (d_str, player), pt in incoming_map.items():
        keep.append([d_str, player, _sanitize_cell(pt), clean_source])

    keep.sort(key=lambda x: (str(x[0]), str(x[1])))
    _replace_sheet_rows(ws, header, keep)


def parse_daily_summary_by_date(all_data: dict) -> dict[str, dict[str, float]]:
    """daily_summaries から {date_str: {player: total_pt}} を返す"""
    rows = all_data.get("daily_summaries", [])
    by_date: dict[str, dict[str, float]] = {}
    for r in rows[1:]:
        if len(r) >= 3:
            d_str = r[0].strip()
            player = r[1].strip()
            pt = _safe_float(r[2])
            if d_str and player and pt is not None:
                by_date.setdefault(d_str, {})
                by_date[d_str][player] = by_date[d_str].get(player, 0.0) + pt
    return by_date


# ------------------------
# 書き込み・削除系（必要シートのみ取得）
# ------------------------
def add_player(name, book_target: str | None = None):
    clean_name = str(name).strip()
    if not clean_name:
        return
    ws = get_worksheet("players", book_target)
    existing = [
        r[0].strip() for r in ws.get_all_values()[1:] if r and r[0].strip()
    ]
    if clean_name not in existing:
        ws.append_row([_sanitize_cell(clean_name)])


def create_session(play_date, book_target: str | None = None):
    ws = get_worksheet("sessions", book_target)
    rows = ws.get_all_values()
    target_date = str(play_date).strip()
    for r in rows[1:]:
        if len(r) >= 2 and r[1].strip() == target_date:
            return
    next_id = _next_id_from_rows(rows, 0)
    ws.append_row([next_id, _sanitize_cell(target_date)])


def add_session_players(session_id, players, book_target: str | None = None):
    sid_target = _safe_int(session_id)
    if sid_target is None:
        return
    ws = get_worksheet("session_players", book_target)
    rows = ws.get_all_values()
    header = rows[0] if rows else ["session_id", "player"]
    keep = []

    for r in rows[1:]:
        if len(r) >= 2:
            r_sid = _safe_int(r[0])
            if r_sid is not None and r_sid != sid_target:
                keep.append(r)

    for p in players:
        if str(p).strip():
            keep.append([sid_target, str(p).strip()])

    _replace_sheet_rows(ws, header, keep)


def create_game(session_id, book_target: str | None = None):
    sid_target = _safe_int(session_id)
    ws = get_worksheet("games", book_target)
    rows = ws.get_all_values()
    game_id = _next_id_from_rows(rows, 0)
    round_no = (
        sum(
            1
            for r in rows[1:]
            if len(r) >= 2 and _safe_int(r[1]) == sid_target
        )
        + 1
    )
    ws.append_row([game_id, sid_target, round_no])
    return game_id, round_no


def save_game_results_batch(game_id, results, book_target: str | None = None):
    if not results:
        return
    ws = get_worksheet("game_results", book_target)
    rows = _sanitize_rows(
        [
            [game_id, row["player"], row["score"], row["rank"], row["point"]]
            for row in results
        ]
    )
    ws.append_rows(rows)


def delete_game(game_id, book_target: str | None = None):
    target_id = _safe_int(game_id)
    if target_id is None:
        return
    book = open_target_book(book_target)

    g_ws = book.worksheet("games")
    g_rows = g_ws.get_all_values()
    if g_rows:
        g_header = g_rows[0]
        g_keep = [
            r
            for r in g_rows[1:]
            if not (r and _safe_int(r[0]) == target_id)
        ]
        _replace_sheet_rows(g_ws, g_header, g_keep)

    r_ws = book.worksheet("game_results")
    r_rows = r_ws.get_all_values()
    if r_rows:
        r_header = r_rows[0]
        r_keep = [
            r
            for r in r_rows[1:]
            if not (r and _safe_int(r[0]) == target_id)
        ]
        _replace_sheet_rows(r_ws, r_header, r_keep)


def save_win(
    player,
    yaku_data,
    win_type="ツモ",
    loser=None,
    session_id=None,
    hand_type="門前",
    fu=None,
    han=None,
    book_target: str | None = None,
):
    book = open_target_book(book_target)
    ev_ws = book.worksheet("win_events")
    yk_ws = book.worksheet("win_yaku")

    ev_rows = ev_ws.get_all_values()
    win_id = _next_id_from_rows(ev_rows, 0)

    loser_value = loser if (win_type == "ロン" and loser) else ""
    sid_value = session_id if session_id is not None else ""
    hand_value = hand_type if hand_type in ("門前", "鳴き") else "門前"

    row_to_add = [
        win_id,
        player,
        now_jst_str(),
        win_type,
        loser_value,
        sid_value,
        hand_value,
    ]
    if fu is not None or han is not None:
        row_to_add.extend(
            [fu if fu is not None else "", han if han is not None else ""]
        )

    ev_ws.append_row(_sanitize_rows([row_to_add])[0])

    if yaku_data:
        yk_ws.append_rows(
            _sanitize_rows(
                [[win_id, yaku, cnt] for yaku, cnt in yaku_data.items()]
            )
        )


def delete_win(win_id, book_target: str | None = None):
    target_id = str(win_id).strip()
    if not target_id:
        return
    book = open_target_book(book_target)

    e_ws = book.worksheet("win_events")
    e_rows = e_ws.get_all_values()
    if e_rows:
        e_header = e_rows[0]
        e_keep = [
            r for r in e_rows[1:] if not (r and str(r[0]).strip() == target_id)
        ]
        _replace_sheet_rows(e_ws, e_header, e_keep)

    y_ws = book.worksheet("win_yaku")
    y_rows = y_ws.get_all_values()
    if y_rows:
        y_header = y_rows[0]
        y_keep = [
            r for r in y_rows[1:] if not (r and str(r[0]).strip() == target_id)
        ]
        _replace_sheet_rows(y_ws, y_header, y_keep)


# ------------------------
# ポイント計算ロジック
# ------------------------
def mahjong_round(value):
    if value >= 0:
        integer = int(value)
        decimal = value - integer
        return integer + 1 if decimal >= 0.6 else integer
    abs_value = abs(value)
    integer = int(abs_value)
    decimal = abs_value - integer
    return -(integer + 1) if decimal >= 0.6 else -integer


def calc_points(
    scores,
    rank_order=None,
    attacker=None,
    uma=None,
    tobi_awarded_count: int | None = None,
):
    if uma is None:
        uma = DEFAULT_UMA

    if rank_order:
        items = [(player, scores[player]) for player in rank_order]
    else:
        items = sorted(scores.items(), key=lambda x: x[1], reverse=True)

    results = []
    total_other = 0
    first_player = None
    first_score = None

    for rank, (name, score) in enumerate(items, start=1):
        if rank == 1:
            first_player = name
            first_score = score
            continue

        adjusted_score = mahjong_round(score / 1000) * 1000
        base = (adjusted_score - RETURN_SCORE) / 1000
        point = int(base) + uma[rank - 1]
        total_other += point

        results.append(
            {
                "player": name,
                "score": score,
                "rank": rank,
                "point": point,
            }
        )

    first_point = -total_other

    results.append(
        {
            "player": first_player,
            "score": first_score,
            "rank": 1,
            "point": first_point,
        }
    )

    tobi_players = [row["player"] for row in results if row["score"] < 0]
    if tobi_players:
        for row in results:
            if row["player"] in tobi_players:
                row["point"] -= TOBI_PENALTY

        if attacker and attacker in {row["player"] for row in results}:
            award_cnt = (
                len(tobi_players)
                if tobi_awarded_count is None
                else max(0, min(int(tobi_awarded_count), len(tobi_players)))
            )
            if award_cnt > 0:
                for row in results:
                    if row["player"] == attacker:
                        row["point"] += TOBI_PENALTY * award_cnt

    results.sort(key=lambda x: x["rank"])
    return results


# ------------------------
# メモリ上データからの抽出・分析関数
# ------------------------
def parse_players(all_data):
    rows = all_data.get("players", [])
    return [r[0].strip() for r in rows[1:] if r and r[0].strip()]


def parse_sessions(all_data):
    rows = all_data.get("sessions", [])
    result = []
    for r in rows[1:]:
        if len(r) >= 2:
            sid = _safe_int(r[0])
            d_str = r[1].strip()
            if sid is not None and d_str:
                result.append((sid, d_str))
    return sorted(result, key=lambda x: (x[1], x[0]), reverse=True)


def parse_session_players(all_data, session_id):
    sid_target = _safe_int(session_id)
    if sid_target is None:
        return []
    rows = all_data.get("session_players", [])
    return [
        r[1].strip()
        for r in rows[1:]
        if len(r) >= 2 and _safe_int(r[0]) == sid_target and r[1].strip()
    ]


def parse_games(all_data, session_id):
    sid_target = _safe_int(session_id)
    if sid_target is None:
        return []
    rows = all_data.get("games", [])
    result = []
    for r in rows[1:]:
        if len(r) >= 3:
            gid = _safe_int(r[0])
            sid = _safe_int(r[1])
            rnd = _safe_int(r[2])
            if gid is not None and sid == sid_target and rnd is not None:
                result.append((gid, rnd))
    return sorted(result, key=lambda x: x[1])


def parse_session_results(all_data, session_id):
    sid_target = _safe_int(session_id)
    if sid_target is None:
        return []
    game_rows = all_data.get("games", [])
    result_rows = all_data.get("game_results", [])

    session_game_round = {}
    for g in game_rows[1:]:
        if len(g) >= 3:
            gid = _safe_int(g[0])
            sid = _safe_int(g[1])
            rnd = _safe_int(g[2])
            if gid is not None and sid == sid_target and rnd is not None:
                session_game_round[gid] = rnd

    results = []
    for r in result_rows[1:]:
        if len(r) >= 5:
            gid = _safe_int(r[0])
            pt = _safe_float(r[4])
            if gid in session_game_round and pt is not None and r[1].strip():
                results.append((session_game_round[gid], r[1].strip(), pt))

    return sorted(results, key=lambda x: x[0])


def parse_daily_total(all_data, session_id):
    sid_target = _safe_int(session_id)
    if sid_target is None:
        return []
    game_rows = all_data.get("games", [])
    result_rows = all_data.get("game_results", [])

    game_ids = {
        _safe_int(g[0])
        for g in game_rows[1:]
        if len(g) >= 2
        and _safe_int(g[0]) is not None
        and _safe_int(g[1]) == sid_target
    }

    totals = {}
    for r in result_rows[1:]:
        if len(r) >= 5:
            gid = _safe_int(r[0])
            pt = _safe_float(r[4])
            player = r[1].strip()
            if gid in game_ids and pt is not None and player:
                totals[player] = totals.get(player, 0.0) + pt

    return sorted(totals.items(), key=lambda x: x[1], reverse=True)


def get_filtered_game_ids(
    all_data, session_id=None, recent_n_games=None, date_from=None, date_to=None
):
    sid_filter = _safe_int(session_id) if session_id is not None else None
    game_rows = all_data.get("games", [])
    session_rows = all_data.get("sessions", [])

    sid_to_date = {}
    for s in session_rows[1:]:
        if len(s) >= 2:
            sid = _safe_int(s[0])
            if sid is not None and s[1].strip():
                sid_to_date[sid] = s[1].strip()

    ordered = []
    for g in game_rows[1:]:
        if len(g) >= 3:
            gid = _safe_int(g[0])
            sid = _safe_int(g[1])
            rnd = _safe_int(g[2], 0)
            if gid is None or sid is None:
                continue
            d_str = sid_to_date.get(sid, "")
            if sid_filter is not None and sid != sid_filter:
                continue
            if date_from and d_str and d_str < date_from:
                continue
            if date_to and d_str and d_str > date_to:
                continue
            ordered.append((gid, sid, rnd, d_str))

    ordered.sort(key=lambda x: (x[3], x[1], x[2], x[0]))
    if recent_n_games and recent_n_games > 0:
        ordered = ordered[-recent_n_games:]
    return [item[0] for item in ordered]


def _match_date_filter(
    d_str: str,
    year: str | int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> bool:
    if not d_str:
        return False

    d_from = _normalize_excel_date(date_from) if date_from else ""
    d_to = _normalize_excel_date(date_to) if date_to else ""

    if d_from or d_to:
        if d_from and d_str < d_from:
            return False
        if d_to and d_str > d_to:
            return False
        return True

    if year is not None and str(year).strip() not in ("", "すべて", "All"):
        target_year = str(year).strip()
        if not d_str.startswith(f"{target_year}-"):
            return False

    return True


def parse_daily_point_matrix(
    all_data,
    players,
    allowed_game_ids=None,
    year: str | int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
):
    session_rows = all_data.get("sessions", [])
    game_rows = all_data.get("games", [])
    result_rows = all_data.get("game_results", [])
    summary_by_date = parse_daily_summary_by_date(all_data)

    allowed_set = set(allowed_game_ids) if allowed_game_ids is not None else None
    is_filtered_by_games = allowed_set is not None

    sessions_by_date: dict[str, list[int]] = {}
    for s in session_rows[1:]:
        if len(s) >= 2:
            sid = _safe_int(s[0])
            d_str = s[1].strip()
            if sid is not None and d_str:
                sessions_by_date.setdefault(d_str, []).append(sid)

    game_to_sid: dict[int, int] = {}
    for g in game_rows[1:]:
        if len(g) >= 2:
            gid = _safe_int(g[0])
            sid = _safe_int(g[1])
            if gid is not None and sid is not None:
                if allowed_set is None or gid in allowed_set:
                    game_to_sid[gid] = sid

    pt_by_sid: dict[int, dict[str, float]] = {}
    for r in result_rows[1:]:
        if len(r) >= 5:
            gid = _safe_int(r[0])
            pt = _safe_float(r[4])
            p = r[1].strip()
            sid = game_to_sid.get(gid) if gid is not None else None
            if sid is not None and pt is not None and p:
                pt_by_sid.setdefault(sid, {})
                pt_by_sid[sid][p] = pt_by_sid[sid].get(p, 0.0) + pt

    all_dates = set(sessions_by_date.keys())
    if not is_filtered_by_games:
        all_dates |= set(summary_by_date.keys())

    filtered_dates = [
        d_str
        for d_str in all_dates
        if _match_date_filter(d_str, year=year, date_from=date_from, date_to=date_to)
    ]

    sorted_dates = sorted(filtered_dates, reverse=True)
    records = []
    session_id_by_label: dict[str, list[int]] = {}

    for d_str in sorted_dates:
        sids = sessions_by_date.get(d_str, [])
        has_game_pt = any(sid in pt_by_sid for sid in sids)
        has_summary_pt = (not is_filtered_by_games) and (d_str in summary_by_date)

        if not has_game_pt and not has_summary_pt:
            continue

        if len(sids) == 0:
            label = f"{d_str} (日次取込)"
        elif len(sids) == 1:
            label = f"{d_str} (日次込)" if has_summary_pt else d_str
        else:
            label = f"{d_str} (計{len(sids)}枠)"

        session_id_by_label[label] = sids

        row_dict = {"対戦日": label}
        for p in players:
            game_val = sum(pt_by_sid.get(sid, {}).get(p, 0.0) for sid in sids)
            sum_val = (
                summary_by_date.get(d_str, {}).get(p, 0.0)
                if has_summary_pt
                else 0.0
            )
            row_dict[p] = round(game_val + sum_val)
        records.append(row_dict)

    if not records:
        return pd.DataFrame(), session_id_by_label

    df = pd.DataFrame(records).set_index("対戦日")
    df.loc["合計"] = df.sum().round().astype(int)
    return df, session_id_by_label


def parse_games_detail_for_session_ids(all_data, session_ids):
    sid_set = {_safe_int(s) for s in session_ids if _safe_int(s) is not None}
    if not sid_set:
        return pd.DataFrame()
    game_rows = all_data.get("games", [])
    result_rows = all_data.get("game_results", [])

    game_info = {}
    for g in game_rows[1:]:
        if len(g) >= 3:
            gid = _safe_int(g[0])
            sid = _safe_int(g[1])
            rnd = _safe_int(g[2])
            if gid is not None and sid in sid_set and rnd is not None:
                game_info[gid] = (sid, rnd)

    if not game_info:
        return pd.DataFrame()

    sorted_gids = sorted(
        game_info.keys(), key=lambda gid: (game_info[gid][0], game_info[gid][1])
    )
    multi_session = len(sid_set) > 1
    gid_to_label = {
        gid: (
            f"枠{game_info[gid][0]}-{game_info[gid][1]}回戦"
            if multi_session
            else f"{game_info[gid][1]}回戦"
        )
        for gid in sorted_gids
    }

    records = []
    player_order = []
    present_gids = set()
    for r in result_rows[1:]:
        if len(r) >= 5:
            gid = _safe_int(r[0])
            pt = _safe_float(r[4])
            p = r[1].strip()
            if gid in gid_to_label and pt is not None and p:
                present_gids.add(gid)
                if p not in player_order:
                    player_order.append(p)
                records.append(
                    {
                        "回戦": gid_to_label[gid],
                        "プレイヤー": p,
                        "pt": round(pt),
                    }
                )

    if not records:
        return pd.DataFrame()

    df = pd.DataFrame(records)
    ordered_labels = [
        gid_to_label[gid] for gid in sorted_gids if gid in present_gids
    ]
    table = df.pivot(index="回戦", columns="プレイヤー", values="pt").fillna(0)
    table = table.reindex(index=ordered_labels, columns=player_order).astype(int)
    table.loc["合計"] = table.sum().astype(int)
    return table


def parse_recent_wins(
    all_data, limit=15, session_id=None, player=None, win_type=None
):
    event_rows = all_data.get("win_events", [])
    yaku_rows = all_data.get("win_yaku", [])

    yaku_by_win = {}
    for r in yaku_rows[1:]:
        if len(r) >= 3 and r[0].strip():
            wid = r[0].strip()
            cnt = _safe_int(r[2], 1)
            yaku_by_win.setdefault(wid, []).append((r[1].strip(), cnt))

    items = []
    for r in reversed(event_rows[1:]):
        if len(r) < 2 or not r[0].strip():
            continue
        wid = r[0].strip()
        w_player = r[1].strip()
        ts = r[2].strip() if len(r) >= 3 else ""
        w_type = r[3].strip() if len(r) >= 4 and r[3].strip() else "ツモ"
        loser = r[4].strip() if len(r) >= 5 and r[4].strip() else ""
        row_sid = r[5].strip() if len(r) >= 6 and r[5].strip() else ""
        hand_type = r[6].strip() if len(r) >= 7 and r[6].strip() else "門前"
        fu_val = _safe_int(r[7]) if len(r) >= 8 else None
        han_val = _safe_int(r[8]) if len(r) >= 9 else None

        if session_id is not None and row_sid != str(session_id):
            continue
        if player and player != "全員" and w_player != player and loser != player:
            continue
        if win_type and win_type != "すべて" and w_type != win_type:
            continue

        items.append(
            {
                "win_id": wid,
                "player": w_player,
                "timestamp": ts,
                "win_type": w_type,
                "loser": loser,
                "hand_type": hand_type,
                "fu": fu_val,
                "han": han_val,
                "yaku_list": yaku_by_win.get(wid, []),
            }
        )
        if len(items) >= limit:
            break

    return items


def _session_game_id_set(all_data, session_id):
    sid_target = _safe_int(session_id)
    if sid_target is None:
        return set()
    game_rows = all_data.get("games", [])
    return {
        _safe_int(g[0])
        for g in game_rows[1:]
        if len(g) >= 2
        and _safe_int(g[0]) is not None
        and _safe_int(g[1]) == sid_target
    }


def parse_all_player_stats_extended(
    all_data, players, allowed_game_ids=None, include_daily_summary: bool = False
):
    """全プレイヤー分の拡張成績を1パスで集計（必要に応じて日次合計ptも合算）"""
    rows = all_data.get("game_results", [])
    allowed_set = set(allowed_game_ids) if allowed_game_ids is not None else None

    game_players = {}
    for r in rows[1:]:
        if len(r) >= 5:
            gid = _safe_int(r[0])
            sc = _safe_float(r[2])
            rk = _safe_int(r[3])
            pt = _safe_float(r[4])
            p = r[1].strip()
            if gid is None or sc is None or rk is None or pt is None or not p:
                continue
            if allowed_set is not None and gid not in allowed_set:
                continue
            game_players.setdefault(gid, []).append((p, sc, rk, pt))

    stats_map = {
        p: {
            "games": 0,
            "rank_sum": 0,
            "first_count": 0,
            "second_count": 0,
            "third_count": 0,
            "fourth_count": 0,
            "total_pt": 0.0,
            "max_pt": None,
            "max_score": None,
            "tobi_count": 0,
            "tobashi_count": 0,
        }
        for p in players
    }

    for _, entries in game_players.items():
        tobi_names = [p for p, sc, _, _ in entries if sc < 0]
        top_player = min(entries, key=lambda x: x[2])[0] if entries else None

        for p, sc, rk, pt in entries:
            if p not in stats_map:
                continue
            st_item = stats_map[p]
            st_item["games"] += 1
            st_item["rank_sum"] += rk
            if rk == 1:
                st_item["first_count"] += 1
            elif rk == 2:
                st_item["second_count"] += 1
            elif rk == 3:
                st_item["third_count"] += 1
            elif rk == 4:
                st_item["fourth_count"] += 1
            st_item["total_pt"] += pt
            if st_item["max_pt"] is None or pt > st_item["max_pt"]:
                st_item["max_pt"] = pt
            if st_item["max_score"] is None or sc > st_item["max_score"]:
                st_item["max_score"] = sc
            if sc < 0:
                st_item["tobi_count"] += 1
            if tobi_names and top_player == p:
                st_item["tobashi_count"] += len(tobi_names)

    if include_daily_summary:
        summary_by_date = parse_daily_summary_by_date(all_data)
        for _, p_map in summary_by_date.items():
            for p, pt in p_map.items():
                if p in stats_map:
                    stats_map[p]["total_pt"] += pt

    result = {}
    for p, item in stats_map.items():
        g_cnt = item["games"]
        result[p] = {
            "games": g_cnt,
            "avg_rank": (item["rank_sum"] / g_cnt) if g_cnt > 0 else 0.0,
            "first_count": item["first_count"],
            "second_count": item["second_count"],
            "third_count": item["third_count"],
            "fourth_count": item["fourth_count"],
            "total_pt": item["total_pt"],
            "max_pt": item["max_pt"] if item["max_pt"] is not None else 0.0,
            "max_score": (
                int(item["max_score"]) if item["max_score"] is not None else 0
            ),
            "tobi_count": item["tobi_count"],
            "tobashi_count": item["tobashi_count"],
        }
    return result


def parse_player_stats_extended(
    all_data, player, allowed_game_ids=None, include_daily_summary: bool = False
):
    all_stats = parse_all_player_stats_extended(
        all_data,
        [player],
        allowed_game_ids=allowed_game_ids,
        include_daily_summary=include_daily_summary,
    )
    return all_stats[player]


def parse_player_stats(all_data, player, session_id=None):
    gids = (
        list(_session_game_id_set(all_data, session_id))
        if session_id is not None
        else None
    )
    st_ext = parse_player_stats_extended(all_data, player, allowed_game_ids=gids)
    return (
        st_ext["games"],
        st_ext["avg_rank"],
        st_ext["first_count"],
        st_ext["fourth_count"],
        st_ext["total_pt"],
    )


def parse_head_to_head(all_data, players, allowed_game_ids=None):
    rows = all_data.get("game_results", [])
    allowed_set = set(allowed_game_ids) if allowed_game_ids is not None else None

    by_game = {}
    for r in rows[1:]:
        if len(r) >= 5:
            gid = _safe_int(r[0])
            pt = _safe_float(r[4])
            p = r[1].strip()
            if gid is None or pt is None or not p:
                continue
            if allowed_set is not None and gid not in allowed_set:
                continue
            by_game.setdefault(gid, {})[p] = pt

    pt_diff_matrix = {a: {b: 0.0 for b in players} for a in players}
    match_cnt_matrix = {a: {b: 0 for b in players} for a in players}

    for _, p_map in by_game.items():
        present = [p for p in players if p in p_map]
        for i, a in enumerate(present):
            for b in present[i + 1 :]:
                diff = p_map[a] - p_map[b]
                pt_diff_matrix[a][b] += diff
                pt_diff_matrix[b][a] -= diff
                match_cnt_matrix[a][b] += 1
                match_cnt_matrix[b][a] += 1

    diff_df = (
        pd.DataFrame.from_dict(pt_diff_matrix, orient="index")
        .round()
        .astype(int)
    )
    cnt_df = pd.DataFrame.from_dict(match_cnt_matrix, orient="index").astype(int)
    if not diff_df.empty:
        diff_df.index.name = "基準 \\ 相手(pt差)"
        cnt_df.index.name = "同卓半荘数"
    return diff_df, cnt_df


def parse_win_detail_stats(all_data, player, session_id=None):
    event_rows = all_data.get("win_events", [])

    tsumo_count = 0
    ron_count = 0
    menzen_count = 0
    furo_count = 0
    deal_in_count = 0
    deal_in_by_winner = {}

    for r in event_rows[1:]:
        if len(r) < 2:
            continue
        if session_id is not None:
            row_sid = r[5].strip() if len(r) >= 6 else ""
            if row_sid != str(session_id):
                continue

        winner = r[1].strip()
        win_type = r[3].strip() if len(r) >= 4 and r[3].strip() else "ツモ"
        loser = r[4].strip() if len(r) >= 5 and r[4].strip() else ""
        hand_type = r[6].strip() if len(r) >= 7 and r[6].strip() else "門前"

        if winner == player:
            if win_type == "ロン":
                ron_count += 1
            else:
                tsumo_count += 1

            if hand_type == "鳴き":
                furo_count += 1
            else:
                menzen_count += 1

        if win_type == "ロン" and loser == player:
            deal_in_count += 1
            deal_in_by_winner[winner] = deal_in_by_winner.get(winner, 0) + 1

    total_wins = tsumo_count + ron_count
    tsumo_rate = (tsumo_count / total_wins * 100) if total_wins > 0 else 0.0
    furo_rate = (furo_count / total_wins * 100) if total_wins > 0 else 0.0

    return {
        "total_wins": total_wins,
        "tsumo_count": tsumo_count,
        "ron_count": ron_count,
        "tsumo_rate": tsumo_rate,
        "menzen_count": menzen_count,
        "furo_count": furo_count,
        "furo_rate": furo_rate,
        "deal_in_count": deal_in_count,
        "deal_in_by_winner": sorted(
            deal_in_by_winner.items(), key=lambda x: x[1], reverse=True
        ),
    }


def parse_yaku_stats(all_data, player, session_id=None):
    event_rows = all_data.get("win_events", [])
    yaku_rows = all_data.get("win_yaku", [])

    target_ids = set()
    for r in event_rows[1:]:
        if len(r) >= 2 and r[1].strip() == player:
            if session_id is not None:
                row_sid = r[5].strip() if len(r) >= 6 else ""
                if row_sid != str(session_id):
                    continue
            target_ids.add(r[0].strip())

    result = {}
    for r in yaku_rows[1:]:
        if len(r) < 3 or r[0].strip() not in target_ids:
            continue
        y_name = r[1].strip()
        cnt = _safe_int(r[2], 1)
        if y_name:
            result[y_name] = result.get(y_name, 0) + cnt

    return sorted(result.items(), key=lambda x: x[1], reverse=True)


def parse_deal_in_matrix(all_data, players, session_id=None):
    event_rows = all_data.get("win_events", [])
    matrix = {loser: {winner: 0 for winner in players} for loser in players}

    for r in event_rows[1:]:
        if len(r) < 5:
            continue
        if session_id is not None:
            row_sid = r[5].strip() if len(r) >= 6 else ""
            if row_sid != str(session_id):
                continue

        winner = r[1].strip()
        win_type = r[3].strip() if r[3].strip() else "ツモ"
        loser = r[4].strip() if r[4].strip() else ""

        if win_type == "ロン" and loser in matrix and winner in matrix[loser]:
            matrix[loser][winner] += 1

    df = pd.DataFrame.from_dict(matrix, orient="index")
    if not df.empty:
        df.index.name = "放銃者 \\ 和了者"
        df["放銃合計"] = df.sum(axis=1)
    return df


def parse_cumulative_pt_trend(
    all_data, players, session_id=None, allowed_game_ids=None
):
    sid_filter = _safe_int(session_id) if session_id is not None else None
    game_rows = all_data.get("games", [])
    result_rows = all_data.get("game_results", [])
    session_rows = all_data.get("sessions", [])

    allowed_set = set(allowed_game_ids) if allowed_game_ids is not None else None
    session_dates = {}
    for s in session_rows[1:]:
        if len(s) >= 2:
            sid = _safe_int(s[0])
            if sid is not None and s[1].strip():
                session_dates[sid] = s[1].strip()

    ordered_games = []
    for g in game_rows[1:]:
        if len(g) >= 3:
            gid = _safe_int(g[0])
            sid = _safe_int(g[1])
            rnd = _safe_int(g[2], 0)
            if gid is None or sid is None:
                continue
            if allowed_set is not None and gid not in allowed_set:
                continue
            if sid_filter is not None and sid != sid_filter:
                continue
            d_str = session_dates.get(sid, "")
            ordered_games.append((gid, f"#{gid} ({d_str} {rnd}R)"))

    ordered_games.sort(key=lambda x: x[0])
    if not ordered_games:
        return pd.DataFrame()

    pt_by_game = {}
    for r in result_rows[1:]:
        if len(r) >= 5:
            gid = _safe_int(r[0])
            pt = _safe_float(r[4])
            p = r[1].strip()
            if gid is not None and pt is not None and p:
                pt_by_game.setdefault(gid, {})[p] = pt

    running = {p: 0.0 for p in players}
    records = [dict(running)]
    labels = ["開始"]

    for gid, label in ordered_games:
        game_pts = pt_by_game.get(gid, {})
        for p in players:
            running[p] += game_pts.get(p, 0.0)
        labels.append(label)
        records.append(dict(running))

    return pd.DataFrame(records, index=labels)