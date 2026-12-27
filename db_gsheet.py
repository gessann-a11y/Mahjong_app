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
    "session_tables",
    "games",
    "game_results",
    "win_events",
    "win_yaku",
    "daily_summaries",
]

SESSION_TABLES_HEADERS = ["session_id", "table_name", "player_name"]

scope = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# ルール設定
DEFAULT_UMA = [20, 10, -10, -20]
RETURN_SCORE = 30000
TOBI_PENALTY = 10


# ------------------------
# 型変換・サニタイズ・ID生成ヘルパー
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
    combined = ([header] + keep_rows) if header else keep_rows
    safe_rows = _sanitize_rows(combined)
    if not safe_rows:
        ws.clear()
        return
    ws.clear()
    ws.append_rows(safe_rows)


def _normalize_excel_date(raw_val) -> str:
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


def _ensure_session_tables_worksheet(book_target: str | None = None):
    book = open_target_book(book_target)
    try:
        ws = book.worksheet("session_tables")
    except Exception:
        ws = book.add_worksheet(title="session_tables", rows=200, cols=5)
        ws.append_row(SESSION_TABLES_HEADERS, value_input_option="USER_ENTERED")
        return ws

    vals = ws.get_all_values()
    if not vals:
        ws.append_row(SESSION_TABLES_HEADERS, value_input_option="USER_ENTERED")
    elif vals[0][:3] != SESSION_TABLES_HEADERS:
        ws.update(
            "A1:C1",
            [SESSION_TABLES_HEADERS],
            value_input_option="USER_ENTERED",
        )
    return ws


def init_db():
    pass


def now_jst_str() -> str:
    return datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")


def fetch_all_sheets_data(book_target: str | None = None):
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
# 卓割り当て・半荘の卓紐づけ（Google Sheets 連動）
# ------------------------
def load_session_tables_from_sheet(
    book_target: str | None, session_id: int | str
) -> dict[str, list[str]]:
    target_sid = str(session_id).strip()
    if not target_sid:
        return {}
    try:
        ws = get_worksheet("session_tables", book_target)
        rows = ws.get_all_values()
    except Exception:
        return {}

    grouped: dict[str, list[str]] = {}
    for row in rows[1:]:
        if len(row) >= 3:
            sid = str(row[0]).strip()
            t_name = str(row[1]).strip()
            p_name = str(row[2]).strip()
            if sid == target_sid and t_name and p_name:
                lst = grouped.setdefault(t_name, [])
                if p_name not in lst:
                    lst.append(p_name)
    return grouped


def save_session_tables_to_sheet(
    book_target: str | None,
    session_id: int | str,
    assignments: dict[str, list[str]],
) -> None:
    target_sid = str(session_id).strip()
    if not target_sid:
        return

    ws = _ensure_session_tables_worksheet(book_target)
    all_rows = ws.get_all_values()

    kept_rows: list[list[str]] = []
    for row in all_rows[1:]:
        if not any(str(c).strip() for c in row):
            continue
        sid = str(row[0]).strip() if len(row) >= 1 else ""
        if sid != target_sid:
            kept_rows.append(
                [
                    str(row[0]).strip() if len(row) >= 1 else "",
                    str(row[1]).strip() if len(row) >= 2 else "",
                    str(row[2]).strip() if len(row) >= 3 else "",
                ]
            )

    new_rows: list[list[str]] = []
    for t_name, players in (assignments or {}).items():
        t_clean = str(t_name).strip()
        if not t_clean:
            continue
        seen_p: set[str] = set()
        for p in players or []:
            p_clean = str(p).strip()
            if p_clean and p_clean not in seen_p:
                seen_p.add(p_clean)
                new_rows.append([target_sid, t_clean, p_clean])

    _replace_sheet_rows(ws, SESSION_TABLES_HEADERS, kept_rows + new_rows)


def save_game_table_to_sheet(
    book_target: str | None,
    game_id: int | str,
    table_name: str | None,
) -> None:
    target_gid = str(game_id).strip()
    t_clean = str(table_name).strip() if table_name else ""
    if not target_gid or not t_clean:
        return

    ws = get_worksheet("games", book_target)
    rows = ws.get_all_values()
    if not rows:
        return

    header = list(rows[0])
    while len(header) < 4:
        header.append("")
    if not str(header[3]).strip():
        header[3] = "table_name"
        ws.update("A1:D1", [header[:4]], value_input_option="USER_ENTERED")

    for idx, row in enumerate(rows[1:], start=2):
        gid = str(row[0]).strip() if len(row) >= 1 else ""
        if gid == target_gid:
            ws.update_cell(idx, 4, _sanitize_cell(t_clean))
            break


# ------------------------
# 横並びExcel取込・日次サマリ保存
# ------------------------
def parse_wide_daily_summary_excel(
    file_bytes: bytes,
    sheet_name: str | int = 0,
    date_col: str | None = None,
) -> tuple[list[tuple[str, str, float]], list[str], list[str]]:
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
# 書き込み・削除系
# ------------------------
def add_player(name, book_target: str | None = None):
    clean_name = str(name).strip()
    if not clean_name:
        return
    ws = get_worksheet("players", book_target)
    try:
        existing = [
            r[0].strip() for r in ws.get_all_values()[1:] if r and r[0].strip()
        ]
        if clean_name in existing:
            return
    except Exception:
        pass
    ws.append_row([_sanitize_cell(clean_name)])


def create_session(play_date, book_target: str | None = None):
    ws = get_worksheet("sessions", book_target)
    target_date = str(play_date).strip()
    next_id = int(datetime.now(JST).timestamp() * 1000) % 1000000000
    try:
        rows = ws.get_all_values()
        for r in rows[1:]:
            if len(r) >= 2 and r[1].strip() == target_date:
                return
        next_id = _next_id_from_rows(rows, 0)
    except Exception:
        pass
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


def create_game(
    session_id, round_no: int | None = None, book_target: str | None = None
):
    sid_target = _safe_int(session_id, default=session_id)
    ws = get_worksheet("games", book_target)

    fallback_gid = int(datetime.now(JST).timestamp() * 1000) % 1000000000
    game_id = fallback_gid
    resolved_round = _safe_int(round_no)

    try:
        rows = ws.get_all_values()
        game_id = _next_id_from_rows(rows, 0)
        if resolved_round is None or resolved_round <= 0:
            existing_rounds = [
                _safe_int(r[2])
                for r in rows[1:]
                if len(r) >= 3 and _safe_int(r[1]) == _safe_int(sid_target)
            ]
            valid_rounds = [
                rn for rn in existing_rounds if rn is not None and rn > 0
            ]
            resolved_round = (max(valid_rounds) + 1) if valid_rounds else 1
    except Exception:
        if resolved_round is None or resolved_round <= 0:
            resolved_round = 1

    ws.append_row(
        [
            _sanitize_cell(game_id),
            _sanitize_cell(sid_target),
            int(resolved_round),
            "",
        ]
    )
    return game_id, int(resolved_round)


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
    overwrite_win_id=None,
):
    book = open_target_book(book_target)
    ev_ws = book.worksheet("win_events")
    yk_ws = book.worksheet("win_yaku")

    overwrite_id_str = (
        str(overwrite_win_id).strip() if overwrite_win_id is not None else ""
    )
    is_overwrite = bool(overwrite_id_str)

    ev_rows = ev_ws.get_all_values()
    if is_overwrite:
        parsed_oid = _safe_int(overwrite_id_str)
        win_id = parsed_oid if parsed_oid is not None else overwrite_id_str
        if ev_rows:
            ev_header = ev_rows[0]
            ev_keep = [
                r
                for r in ev_rows[1:]
                if not (r and str(r[0]).strip() == overwrite_id_str)
            ]
            _replace_sheet_rows(ev_ws, ev_header, ev_keep)

        yk_rows = yk_ws.get_all_values()
        if yk_rows:
            yk_header = yk_rows[0]
            yk_keep = [
                r
                for r in yk_rows[1:]
                if not (r and str(r[0]).strip() == overwrite_id_str)
            ]
            _replace_sheet_rows(yk_ws, yk_header, yk_keep)
    else:
        win_id = int(datetime.now(JST).timestamp() * 1000) % 1000000000
        try:
            win_id = _next_id_from_rows(ev_rows, 0)
        except Exception:
            pass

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
    return win_id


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
# ポイント計算ロジック（2〜4位は素点を1000点単位で5捨6入、1位は残りのマイナス）
# ------------------------
def mahjong_round(value):
    tenths = int(round(float(value) * 10.0))
    sign = 1 if tenths >= 0 else -1
    abs_tenths = abs(tenths)
    integer = abs_tenths // 10
    decimal_tenths = abs_tenths % 10
    rounded_abs = integer + 1 if decimal_tenths >= 6 else integer
    return sign * rounded_abs


def round_score_to_1000(score: int) -> int:
    """素点を1000点単位で5捨6入する（例: 14,600 -> 15,000, 14,500 -> 14,000）"""
    return mahjong_round(int(score) / 1000.0) * 1000


def calc_points(
    scores,
    rank_order=None,
    attacker=None,
    uma=None,
    tobi_awarded_count: int | None = None,
    tobi_exempt_players=None,
):
    if uma is None:
        uma = DEFAULT_UMA

    exempt_set = {
        str(p).strip()
        for p in (tobi_exempt_players or [])
        if str(p).strip()
    }

    if rank_order:
        items = [(player, scores[player]) for player in rank_order]
    else:
        items = sorted(scores.items(), key=lambda x: x[1], reverse=True)

    rounded_return = round_score_to_1000(RETURN_SCORE)
    results = []
    total_other = 0
    first_player = None
    first_score = None

    for rank, (name, score) in enumerate(items, start=1):
        sc_int = int(score)
        if rank == 1:
            first_player = name
            first_score = sc_int
            continue

        rounded_sc = round_score_to_1000(sc_int)
        base = (rounded_sc - rounded_return) // 1000
        point = int(base) + int(uma[rank - 1])
        total_other += point

        results.append(
            {
                "player": name,
                "score": sc_int,
                "rank": rank,
                "point": point,
            }
        )

    first_point = int(-total_other)

    results.append(
        {
            "player": first_player,
            "score": first_score,
            "rank": 1,
            "point": first_point,
        }
    )

    tobi_penalty_players = [
        row["player"]
        for row in results
        if int(row["score"]) < 0 and str(row["player"]).strip() not in exempt_set
    ]
    if tobi_penalty_players:
        for row in results:
            if row["player"] in tobi_penalty_players:
                row["point"] -= TOBI_PENALTY

        if attacker and attacker in {row["player"] for row in results}:
            award_cnt = (
                len(tobi_penalty_players)
                if tobi_awarded_count is None
                else max(0, min(int(tobi_awarded_count), len(tobi_penalty_players)))
            )
            if award_cnt > 0:
                for row in results:
                    if row["player"] == attacker:
                        row["point"] += TOBI_PENALTY * award_cnt

    results.sort(key=lambda x: x["rank"])
    return results