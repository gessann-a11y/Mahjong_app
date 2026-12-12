from datetime import datetime
import inspect
import math
import time
from zoneinfo import ZoneInfo

import gspread
import pandas as pd
import streamlit as st

from ai_analyzer import analyze_play_style_with_ai
from analytics import (
    build_style_win_summary,
    get_filtered_game_ids,
    parse_all_player_stats_extended,
    parse_cumulative_pt_trend,
    parse_daily_point_matrix,
    parse_daily_total,
    parse_deal_in_matrix,
    parse_games,
    parse_games_detail_for_session_ids,
    parse_head_to_head,
    parse_players,
    parse_recent_wins,
    parse_session_players,
    parse_session_results,
    parse_sessions,
    parse_win_detail_stats,
    parse_yaku_stats,
)
from db_gsheet import (
    DEFAULT_BOOK_NAME,
    DEFAULT_UMA,
    RETURN_SCORE,
    TOBI_PENALTY,
    add_player,
    add_session_players,
    build_excel_backup,
    calc_points,
    create_game,
    create_session,
    delete_game,
    delete_win,
    fetch_all_sheets_data,
    init_db,
    list_available_spreadsheets,
    parse_wide_daily_summary_excel,
    save_daily_summaries_batch,
    save_game_results_batch,
    save_win,
)
from master_loader import load_yaku_master
from ui_analysis import render_analysis_page
from ui_game_admin import (
    render_game_page,
    render_player_page,
    render_session_page,
)
from ui_score_table import render_score_table_page
from ui_today_results import render_today_results_page
from ui_win import render_win_page

JST = ZoneInfo("Asia/Tokyo")

SHEET_HEADERS = {
    "players": ["player_name"],
    "sessions": ["session_id", "date"],
    "session_players": ["session_id", "player_name"],
    "games": ["game_id", "session_id", "round_no"],
    "game_results": ["game_id", "player", "score", "rank", "point"],
    "win_events": [
        "win_id",
        "player",
        "timestamp",
        "win_type",
        "loser",
        "session_id",
        "hand_type",
        "fu",
        "han",
    ],
    "win_yaku": ["win_id", "yaku_name", "count"],
    "daily_summaries": ["date", "player", "point", "source"],
}

YAKUMAN_HAN = 13

init_db()

st.set_page_config(
    page_title="雀譜",
    layout="centered",
)

if "active_spreadsheet" not in st.session_state:
    st.session_state.active_spreadsheet = DEFAULT_BOOK_NAME

if "last_good_all_data" not in st.session_state:
    st.session_state.last_good_all_data = {}

if "pending_write_queue" not in st.session_state:
    st.session_state.pending_write_queue = []

active_book = st.session_state.active_spreadsheet

st.title("🀄 雀譜")
st.caption(f"対局戦績・和了役・相性分析 ｜ 接続先: {active_book}")

MENU_PAGES = [
    "プレイヤー管理",
    "対局日管理",
    "半荘登録",
    "和了登録",
    "本日の結果",
    "分析",
    "点数一覧",
]

DORA_YAKU = ["ドラ", "赤ドラ", "裏ドラ"]
SPECIAL_YAKU = ["役牌", "ドラ", "赤ドラ", "裏ドラ"]
FU_PRESETS = ["20", "25", "30", "40", "50", "その他"]
QUICK_YAKU_CANDIDATES = [
    "リーチ",
    "立直",
    "ツモ",
    "門前清自摸和",
    "タンヤオ",
    "断么九",
    "ピンフ",
    "役牌",
    "ドラ",
    "赤ドラ",
    "裏ドラ",
]


# ------------------------
# 日付・キャッシュ・通知・翻数・点数計算ヘルパー
# ------------------------
def get_today_jst_str() -> str:
    return datetime.now(JST).date().isoformat()


def pick_default_session_label(
    sessions: list[tuple[int, str]], today_str: str
) -> str | None:
    if not sessions:
        return None
    today_labels = [f"{d} (ID:{sid})" for sid, d in sessions if d == today_str]
    if today_labels:
        return today_labels[0]
    latest_sid, latest_date = sessions[0]
    return f"{latest_date} (ID:{latest_sid})"


def _round_up_100(val: float) -> int:
    return int(math.ceil(val / 100.0) * 100)


def calculate_mahjong_score_summary(
    han: int,
    fu: int,
    win_type: str = "ツモ",
    hand_type: str = "門前",
) -> str:
    """
    ハン数・符・和了方法（ツモ/ロン）・門前/鳴きから、子・親それぞれの点数を返す。
    例: ツモなら「子 2000/4000 ｜ 親 4000オール」、ロンなら「子 8000 ｜ 親 12000」
    """
    h = max(1, int(han))
    f_raw = max(20, int(fu))
    is_tsumo = str(win_type) == "ツモ"
    is_menzen = str(hand_type) == "門前"

    # 1翻20符・2翻20符は門前ツモ（ピンフツモ）のみ成立
    if f_raw == 20 and h < 2:
        return "20符は2翻以上"
    if f_raw == 20 and h == 2 and not (is_tsumo and is_menzen):
        return "20符2翻は門前ツモのみ"

    # 25符（チートイツ）は原則2翻以上（1翻25符は通常成立しない）
    if f_raw == 25 and h < 2:
        return "25符は2翻以上"

    # 満貫以上の判定
    # 5翻: 満貫 / 6-7翻: 跳満 / 8-10翻: 倍満 / 11-12翻: 三倍満 / 13翻以上: 役満
    if h >= 13:
        ko_ron = 32000
        ko_tsumo_ko = 8000
        ko_tsumo_oya = 16000
        oya_ron = 48000
        oya_tsumo_all = 16000
    elif h >= 11:
        ko_ron = 24000
        ko_tsumo_ko = 6000
        ko_tsumo_oya = 12000
        oya_ron = 36000
        oya_tsumo_all = 12000
    elif h >= 8:
        ko_ron = 16000
        ko_tsumo_ko = 4000
        ko_tsumo_oya = 8000
        oya_ron = 24000
        oya_tsumo_all = 8000
    elif h >= 6:
        ko_ron = 12000
        ko_tsumo_ko = 3000
        ko_tsumo_oya = 6000
        oya_ron = 18000
        oya_tsumo_all = 6000
    elif h == 5:
        ko_ron = 8000
        ko_tsumo_ko = 2000
        ko_tsumo_oya = 4000
        oya_ron = 12000
        oya_tsumo_all = 4000
    else:
        # 1〜4翻：符の1の位は切り上げ（25符以外）
        eff_fu = 25 if f_raw == 25 else int(math.ceil(f_raw / 10.0) * 10)
        base = eff_fu * (2 ** (h + 2))
        if base >= 2000:
            # 満貫到達
            ko_ron = 8000
            ko_tsumo_ko = 2000
            ko_tsumo_oya = 4000
            oya_ron = 12000
            oya_tsumo_all = 4000
        else:
            ko_ron = _round_up_100(base * 4)
            ko_tsumo_ko = _round_up_100(base)
            ko_tsumo_oya = _round_up_100(base * 2)
            oya_ron = _round_up_100(base * 6)
            oya_tsumo_all = _round_up_100(base * 2)

    if is_tsumo:
        return (
            f"子 {ko_tsumo_ko}/{ko_tsumo_oya} ｜ "
            f"親 {oya_tsumo_all}オール"
        )
    return f"子 {ko_ron} ｜ 親 {oya_ron}"


@st.cache_data(ttl=300)
def cached_yaku_master():
    return load_yaku_master()


@st.cache_data(ttl=180)
def _fetch_all_data_cached(book_target: str):
    return fetch_all_sheets_data(book_target)


def load_all_data_with_fallback(book_target: str) -> dict:
    """
    通常はキャッシュ経由で取得し、429等のAPIエラーやシート不足時は
    直前の正常データまたは空シート構造へフォールバックする。
    """
    empty_structure = {name: [] for name in SHEET_HEADERS.keys()}
    cache_store = st.session_state.setdefault("last_good_all_data", {})
    try:
        data = _fetch_all_data_cached(book_target)
        if isinstance(data, dict):
            cache_store[book_target] = data
            return data
        return cache_store.get(book_target) or empty_structure
    except Exception:
        fallback_data = cache_store.get(book_target)
        if fallback_data is not None:
            return fallback_data
        return empty_structure


def clear_all_caches():
    st.cache_data.clear()


def force_refresh_all_data(book_target: str) -> dict:
    """キャッシュを破棄して最新データを取得する。"""
    clear_all_caches()
    return load_all_data_with_fallback(book_target)


def run_with_retry(
    fn, *args, max_retries: int = 4, base_delay: float = 0.7, **kwargs
):
    """
    複数同時入力時の Google Sheets 一時エラー / 429 に対してリトライを行う。
    """
    last_err = None
    for attempt in range(max_retries):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            last_err = e
            if attempt == max_retries - 1:
                raise
            time.sleep(base_delay * (attempt + 1))
    if last_err:
        raise last_err


def enqueue_failed_write(item: dict):
    """書き込み失敗時のデータをセッション内に退避して後から再送できるようにする。"""
    queue = st.session_state.setdefault("pending_write_queue", [])
    item_with_ts = dict(item)
    item_with_ts.setdefault("saved_at", datetime.now(JST).strftime("%H:%M:%S"))
    queue.append(item_with_ts)


def retry_queued_writes() -> tuple[int, int]:
    """退避されている未送信データを順番に再送する。戻り値: (成功数, 残件数)"""
    queue = st.session_state.get("pending_write_queue", [])
    if not queue:
        return 0, 0

    succeeded = 0
    remaining: list[dict] = []

    for entry in queue:
        kind = entry.get("kind")
        book = entry.get("book_target") or active_book
        try:
            if kind == "game":
                sid = entry["session_id"]
                results = entry["results"]
                gid, _ = create_game_safe(sid, book_target=book)
                run_with_retry(
                    save_game_results_batch, gid, results, book_target=book
                )
                succeeded += 1
            elif kind == "win":
                run_with_retry(
                    save_win,
                    entry["player"],
                    entry["selected"],
                    win_type=entry["win_type"],
                    loser=entry["loser"],
                    session_id=entry["session_id"],
                    hand_type=entry["hand_type"],
                    fu=entry.get("fu"),
                    han=entry.get("han"),
                    book_target=book,
                )
                succeeded += 1
            else:
                remaining.append(entry)
        except Exception:
            remaining.append(entry)

    st.session_state["pending_write_queue"] = remaining
    if succeeded > 0:
        clear_all_caches()
    return succeeded, len(remaining)


def create_game_safe(session_id: int, book_target: str) -> tuple[str, int]:
    """
    同時入力時に回戦番号が被りにくくするため、保存直前に最新データを取得して
    現在の最大 round_no + 1 を算出する。取得に失敗しても書き込み自体は進める。
    """
    next_round: int | None = None
    try:
        latest_data = force_refresh_all_data(book_target)
        existing_games = parse_games(latest_data, session_id)
        max_round = max((r for _, r in existing_games), default=0)
        next_round = int(max_round) + 1
    except Exception:
        next_round = None

    sig = inspect.signature(create_game)
    if "round_no" in sig.parameters and next_round is not None:
        return run_with_retry(
            create_game,
            session_id,
            round_no=next_round,
            book_target=book_target,
        )

    gid, created_round = run_with_retry(
        create_game, session_id, book_target=book_target
    )
    return gid, int(created_round)


def set_flash(level, msg):
    st.session_state.flash = (level, msg)


def show_flash():
    flash = st.session_state.get("flash")
    if flash:
        level, msg = flash
        if level == "success":
            st.success(msg)
        elif level == "warning":
            st.warning(msg)
        elif level == "error":
            st.error(msg)
        else:
            st.info(msg)
        st.session_state.flash = None


def _render_pending_write_queue_banner():
    queue = st.session_state.get("pending_write_queue", [])
    if not queue:
        return
    with st.container(border=True):
        st.warning(
            f"通信エラー等で未送信の記録が {len(queue)} 件あります。スプレッドシートへ再送できます。"
        )
        for idx, item in enumerate(queue, start=1):
            if item.get("kind") == "game":
                pts_txt = ", ".join(
                    f"{r['player']}:{int(r['point']):+d}"
                    for r in item.get("results", [])
                )
                st.caption(
                    f"{idx}. [{item.get('saved_at', '')}] 半荘控え（対局ID:{item.get('session_id')} / {pts_txt}）"
                )
            elif item.get("kind") == "win":
                st.caption(
                    f"{idx}. [{item.get('saved_at', '')}] 和了控え（{item.get('player')} / {item.get('win_type')}）"
                )
        c_retry, c_clear = st.columns([2, 1])
        with c_retry:
            if st.button(
                "未送信データを今すぐ再送", type="primary", width="stretch"
            ):
                ok_cnt, rem_cnt = retry_queued_writes()
                if rem_cnt == 0:
                    set_flash(
                        "success",
                        f"未送信データ {ok_cnt} 件をスプレッドシートに記録しました！",
                    )
                else:
                    set_flash(
                        "warning",
                        f"{ok_cnt} 件送信完了、残り {rem_cnt} 件は再試行が必要です。",
                    )
                st.rerun()
        with c_clear:
            if st.button("控えを破棄", width="stretch"):
                st.session_state["pending_write_queue"] = []
                set_flash("info", "未送信の控えを破棄しました")
                st.rerun()


def calc_auto_han_from_master(
    yaku_df: pd.DataFrame,
    selected: dict[str, int],
    hand_type: str = "門前",
) -> int:
    if not selected:
        return 0

    col_name = "鳴き" if hand_type == "鳴き" else "門前"
    han_lookup: dict[str, int] = {}
    yakuman_names: set[str] = set()

    if yaku_df is not None and not yaku_df.empty and "役名" in yaku_df.columns:
        has_category = "カテゴリ" in yaku_df.columns
        for _, row in yaku_df.iterrows():
            y_name = str(row.get("役名", "")).strip()
            if not y_name:
                continue

            category_val = (
                str(row.get("カテゴリ", "")).strip() if has_category else ""
            )
            if "役満" in category_val:
                yakuman_names.add(y_name)
                han_lookup[y_name] = YAKUMAN_HAN
                continue

            raw_val = (
                row.get(col_name)
                if col_name in yaku_df.columns
                else row.get("門前")
            )
            parsed = pd.to_numeric(raw_val, errors="coerce")
            han_lookup[y_name] = int(parsed) if pd.notna(parsed) else 0

    total_han = 0
    for name, cnt in selected.items():
        count_val = int(cnt)
        if name in yakuman_names:
            total_han += YAKUMAN_HAN * max(1, count_val)
        elif name in DORA_YAKU:
            total_han += count_val
        elif name == "役牌":
            base_yakuhai = han_lookup.get("役牌", 1)
            total_han += base_yakuhai * count_val
        elif name in han_lookup:
            mult = count_val if name in SPECIAL_YAKU else 1
            total_han += han_lookup[name] * mult

    return total_han


# ------------------------
# スプレッドシート初期化・クリアヘルパー
# ------------------------
def _get_gspread_client_from_secrets():
    import db_gsheet as db_mod

    for fn_name in (
        "_get_gspread_client",
        "get_gspread_client",
        "_get_client",
        "get_client",
    ):
        fn = getattr(db_mod, fn_name, None)
        if callable(fn):
            return fn()

    if "gcp_service_account" in st.secrets:
        creds_dict = dict(st.secrets["gcp_service_account"])
        return gspread.service_account_from_dict(creds_dict)

    raise RuntimeError(
        "Google Sheets クライアントを取得できませんでした。[gcp_service_account] の設定を確認してください。"
    )


def clear_sheets_except_header(
    book_target: str, target_sheets: list[str] | None = None
) -> list[str]:
    import db_gsheet as db_mod

    existing_fn = getattr(db_mod, "clear_sheets_except_header", None)
    if callable(existing_fn):
        return existing_fn(book_target, target_sheets=target_sheets)

    client = _get_gspread_client_from_secrets()
    clean_target = book_target.strip()
    if clean_target.startswith("http"):
        sh = client.open_by_url(clean_target)
    else:
        sh = client.open(clean_target)

    sheet_names = target_sheets or list(SHEET_HEADERS.keys())
    cleared_titles: list[str] = []

    for title in sheet_names:
        try:
            ws = sh.worksheet(title)
        except gspread.WorksheetNotFound:
            continue

        row_cnt = ws.row_count
        col_cnt = max(1, ws.col_count)
        if row_cnt > 1:
            last_col_letter = gspread.utils.rowcol_to_a1(1, col_cnt).rstrip("1")
            ws.batch_clear([f"A2:{last_col_letter}{row_cnt}"])
        cleared_titles.append(title)

    return cleared_titles


# ------------------------
# 直近調子・連勝/連敗・ラス回避・月間MVP・高打点抽出ヘルパー
# ------------------------
def _build_game_sequence_rows(all_data: dict) -> list[dict]:
    sessions_map: dict[str, str] = {}
    for row in all_data.get("sessions", [])[1:]:
        if len(row) >= 2:
            sid = str(row[0]).strip()
            sdate = str(row[1]).strip()
            if sid:
                sessions_map[sid] = sdate

    games_list: list[tuple[str, str, int, int]] = []
    for idx, row in enumerate(all_data.get("games", [])[1:], start=1):
        if len(row) >= 2:
            gid = str(row[0]).strip()
            sid = str(row[1]).strip()
            if len(row) >= 3:
                parsed_r = pd.to_numeric(row[2], errors="coerce")
                round_no = int(parsed_r) if pd.notna(parsed_r) else idx
            else:
                round_no = idx
            games_list.append((gid, sid, round_no, idx))

    games_list.sort(
        key=lambda item: (sessions_map.get(item[1], ""), item[2], item[3])
    )
    game_order_lookup = {
        gid: pos for pos, (gid, _, _, _) in enumerate(games_list)
    }
    game_meta_lookup = {
        gid: (sid, sessions_map.get(sid, ""), round_no)
        for gid, sid, round_no, _ in games_list
    }

    records: list[dict] = []
    for row in all_data.get("game_results", [])[1:]:
        if len(row) >= 5:
            gid = str(row[0]).strip()
            player = str(row[1]).strip()
            rank_val = pd.to_numeric(row[3], errors="coerce")
            pt_val = pd.to_numeric(row[4], errors="coerce")
            if gid and player and pd.notna(pt_val) and pd.notna(rank_val):
                sid, sdate, round_no = game_meta_lookup.get(gid, ("", "", 0))
                records.append(
                    {
                        "game_id": gid,
                        "order": game_order_lookup.get(gid, 999999),
                        "session_id": sid,
                        "date": sdate,
                        "round_no": round_no,
                        "player": player,
                        "pt": float(pt_val),
                        "rank": int(rank_val),
                    }
                )
    return records


def compute_form_streaks_and_mvp(
    all_data: dict, players: list[str], recent_n: int = 5
) -> dict:
    seq_rows = _build_game_sequence_rows(all_data)
    per_player_rows: dict[str, list[dict]] = {p: [] for p in players}
    for r in seq_rows:
        if r["player"] in per_player_rows:
            per_player_rows[r["player"]].append(r)

    rows_out: list[dict] = []
    for p in players:
        p_rows = per_player_rows.get(p, [])
        total_g = len(p_rows)
        recent_slice = p_rows[-recent_n:] if recent_n > 0 else p_rows
        recent_pt = sum(item["pt"] for item in recent_slice)
        recent_avg_rank = (
            sum(item["rank"] for item in recent_slice) / len(recent_slice)
            if recent_slice
            else 0.0
        )

        fourth_cnt = sum(1 for item in p_rows if item["rank"] == 4)
        avoid_fourth_rate = (
            ((total_g - fourth_cnt) / total_g * 100.0) if total_g > 0 else 0.0
        )

        current_streak = 0
        if p_rows:
            last_is_win = p_rows[-1]["rank"] == 1
            last_is_loss = p_rows[-1]["rank"] == 4
            if last_is_win:
                for item in reversed(p_rows):
                    if item["rank"] == 1:
                        current_streak += 1
                    else:
                        break
            elif last_is_loss:
                for item in reversed(p_rows):
                    if item["rank"] == 4:
                        current_streak -= 1
                    else:
                        break

        max_win_streak = 0
        run_w = 0
        for item in p_rows:
            if item["rank"] == 1:
                run_w += 1
                max_win_streak = max(max_win_streak, run_w)
            else:
                run_w = 0

        if current_streak > 0:
            streak_label = f"{current_streak}連勝中"
        elif current_streak < 0:
            streak_label = f"{abs(current_streak)}連ラス中"
        else:
            streak_label = "—"

        rows_out.append(
            {
                "プレイヤー": p,
                f"直近{recent_n}戦pt": round(recent_pt),
                f"直近{recent_n}戦平均着順": (
                    round(recent_avg_rank, 2) if recent_slice else 0.0
                ),
                "現在の流れ": streak_label,
                "最大連勝": max_win_streak,
                "ラス回避率(%)": round(avoid_fourth_rate, 1),
            }
        )

    month_candidates = sorted(
        {r["date"][:7] for r in seq_rows if len(r["date"]) >= 7},
        reverse=True,
    )
    target_month = (
        month_candidates[0] if month_candidates else get_today_jst_str()[:7]
    )
    month_pt_map: dict[str, float] = {p: 0.0 for p in players}
    month_first_map: dict[str, int] = {p: 0 for p in players}
    for r in seq_rows:
        if r["date"].startswith(target_month) and r["player"] in month_pt_map:
            month_pt_map[r["player"]] += r["pt"]
            if r["rank"] == 1:
                month_first_map[r["player"]] += 1

    mvp_player = None
    mvp_pt = 0.0
    mvp_firsts = 0
    if month_pt_map and any(
        v != 0.0 or month_first_map[k] > 0 for k, v in month_pt_map.items()
    ):
        mvp_player = max(
            players,
            key=lambda p: (
                month_pt_map.get(p, 0.0),
                month_first_map.get(p, 0),
            ),
        )
        mvp_pt = month_pt_map.get(mvp_player, 0.0)
        mvp_firsts = month_first_map.get(mvp_player, 0)

    return {
        "table_rows": rows_out,
        "mvp_month": target_month,
        "mvp_player": mvp_player,
        "mvp_pt": mvp_pt,
        "mvp_firsts": mvp_firsts,
    }


def extract_high_score_wins(
    all_data: dict, min_han: int = 5
) -> list[dict]:
    session_date_map: dict[str, str] = {}
    for row in all_data.get("sessions", [])[1:]:
        if len(row) >= 2:
            session_date_map[str(row[0]).strip()] = str(row[1]).strip()

    yaku_by_win: dict[str, list[str]] = {}
    for row in all_data.get("win_yaku", [])[1:]:
        if len(row) >= 2:
            wid = str(row[0]).strip()
            yname = str(row[1]).strip()
            cnt_val = (
                pd.to_numeric(row[2], errors="coerce") if len(row) >= 3 else 1
            )
            cnt = (
                int(cnt_val)
                if pd.notna(cnt_val) and int(cnt_val) > 0
                else 1
            )
            if wid and yname:
                label = f"{yname}×{cnt}" if yname in SPECIAL_YAKU else yname
                yaku_by_win.setdefault(wid, []).append(label)

    highlights: list[dict] = []
    for row in all_data.get("win_events", [])[1:]:
        if len(row) >= 9:
            wid = str(row[0]).strip()
            player = str(row[1]).strip()
            win_type = str(row[3]).strip() or "ツモ"
            loser = str(row[4]).strip()
            sid = str(row[5]).strip()
            hand_type = str(row[6]).strip() or "門前"
            fu_num = pd.to_numeric(row[7], errors="coerce")
            han_num = pd.to_numeric(row[8], errors="coerce")
            if pd.notna(han_num) and int(han_num) >= min_han:
                han_int = int(han_num)
                fu_int = int(fu_num) if pd.notna(fu_num) else None
                if han_int >= 13:
                    grade = "役満"
                elif han_int >= 8:
                    grade = "倍満以上"
                elif han_int >= 6:
                    grade = "跳満"
                else:
                    grade = "満貫"

                method_disp = (
                    "ツモ"
                    if win_type == "ツモ"
                    else f"ロン（放銃:{loser or '—'}）"
                )
                highlights.append(
                    {
                        "日付": session_date_map.get(sid, "通算"),
                        "区分": grade,
                        "プレイヤー": player,
                        "翻数": f"{han_int}翻"
                        + (f" / {fu_int}符" if fu_int else ""),
                        "和了方法": f"{hand_type}・{method_disp}",
                        "役": "、".join(yaku_by_win.get(wid, [])) or "—",
                    }
                )

    return highlights


def build_session_review_payload(
    all_data: dict, players: list[str], session_id: str, scope_label: str
) -> tuple[list[dict], dict]:
    target_sid = str(session_id).strip()
    game_ids_in_session = {
        str(row[0]).strip()
        for row in all_data.get("games", [])[1:]
        if len(row) >= 2 and str(row[1]).strip() == target_sid
    }

    per_p: dict[str, dict] = {
        p: {
            "プレイヤー": p,
            "半荘数": 0,
            "累計pt": 0.0,
            "1着数": 0,
            "4着数": 0,
            "ranks": [],
        }
        for p in players
    }

    for row in all_data.get("game_results", [])[1:]:
        if len(row) >= 5:
            gid = str(row[0]).strip()
            p = str(row[1]).strip()
            if gid in game_ids_in_session and p in per_p:
                rk_val = pd.to_numeric(row[3], errors="coerce")
                pt_val = pd.to_numeric(row[4], errors="coerce")
                pt_f = float(pt_val) if pd.notna(pt_val) else 0.0
                rk_i = int(rk_val) if pd.notna(rk_val) else 0
                per_p[p]["半荘数"] += 1
                per_p[p]["累計pt"] += pt_f
                if rk_i > 0:
                    per_p[p]["ranks"].append(rk_i)
                if rk_i == 1:
                    per_p[p]["1着数"] += 1
                elif rk_i == 4:
                    per_p[p]["4着数"] += 1

    summary_rows: list[dict] = []
    for p in players:
        d = per_p[p]
        ranks = d.pop("ranks")
        avg_rk = round(sum(ranks) / len(ranks), 2) if ranks else 0.0
        d["累計pt"] = round(d["累計pt"], 1)
        d["平均順位"] = avg_rk
        summary_rows.append(d)

    summary_rows.sort(key=lambda x: x["累計pt"], reverse=True)

    wins_in_session = []
    for row in all_data.get("win_events", [])[1:]:
        if len(row) >= 7 and str(row[5]).strip() == target_sid:
            wins_in_session.append(
                {
                    "player": str(row[1]).strip(),
                    "win_type": str(row[3]).strip() or "ツモ",
                    "loser": str(row[4]).strip(),
                    "hand_type": str(row[6]).strip() or "門前",
                    "fu": str(row[7]).strip() if len(row) >= 8 else "",
                    "han": str(row[8]).strip() if len(row) >= 9 else "",
                }
            )

    extra_context = {
        "対局日": scope_label,
        "半荘数": len(game_ids_in_session),
        "和了一覧": wins_in_session,
    }
    return summary_rows, extra_context


def reset_win_form_state(default_player: str | None = None):
    for k in list(st.session_state.keys()):
        if (
            k.startswith("yaku_chk_")
            or k.startswith("quick_chk_")
            or k.startswith("dora_chk_")
        ):
            st.session_state[k] = False
        elif (
            k.startswith("yaku_cnt_")
            or k.startswith("quick_cnt_")
            or k.startswith("dora_cnt_")
        ):
            st.session_state[k] = 1
        elif k.startswith("dora_choice_") or k.startswith("yakuhai_choice_"):
            st.session_state[k] = "0"
        elif k.startswith("dora_custom_") or k.startswith("yakuhai_custom_"):
            st.session_state[k] = 4

    # 手入力欄（役名・ハン数）
    st.session_state["win_manual_yaku_name"] = ""
    st.session_state["win_manual_yaku_han"] = 1

    # 符・和了方法・門前/鳴き・例外セレクトボックス
    st.session_state["win_fu_preset"] = "30"
    st.session_state["win_type_ctrl"] = "ツモ"
    st.session_state["hand_type_ctrl"] = "門前"
    st.session_state["win_player_other_select"] = "— 並んでいる人から選ぶ —"
    st.session_state["win_loser_other_select"] = "— 並んでいる人から選ぶ —"
    st.session_state["win_han_manual_chk"] = False

    # 和了者（初期プレイヤーに戻す）
    target_default_player = (
        default_player or st.session_state.get("last_default_win_player")
    )
    if target_default_player:
        st.session_state["win_player_seg"] = target_default_player


# ウィジェット描画前に保留中の状態リセット・確定を処理する（StreamlitWidgetAlreadyInstantiatedError 防止）
if st.session_state.pop("win_reset_requested", False):
    reset_win_form_state(st.session_state.get("last_default_win_player"))

if "pending_win" not in st.session_state:
    st.session_state.pending_win = None
if "submitting_win" not in st.session_state:
    st.session_state.submitting_win = False

if (
    st.session_state.pop("confirm_win_requested", False)
    and st.session_state.pending_win is not None
):
    pending = st.session_state.pending_win
    st.session_state.submitting_win = True
    try:
        run_with_retry(
            save_win,
            pending["player"],
            pending["selected"],
            win_type=pending["win_type"],
            loser=pending["loser"],
            session_id=pending["session_id"],
            hand_type=pending["hand_type"],
            fu=pending.get("fu"),
            han=pending.get("han"),
            book_target=active_book,
        )
        reset_win_form_state(st.session_state.get("last_default_win_player"))
        st.session_state.pending_win = None
        try:
            clear_all_caches()
        except Exception:
            pass
        set_flash("success", "和了をスプレッドシートに記録しました！")
    except Exception as e:
        enqueue_failed_write(
            {
                "kind": "win",
                "book_target": active_book,
                "player": pending["player"],
                "selected": dict(pending["selected"]),
                "win_type": pending["win_type"],
                "loser": pending["loser"],
                "session_id": pending["session_id"],
                "hand_type": pending["hand_type"],
                "fu": pending.get("fu"),
                "han": pending.get("han"),
            }
        )
        st.session_state.pending_win = None
        set_flash(
            "error",
            f"スプレッドシートへの和了記録に失敗したため「未送信控え」に保存しました。再送ボタンを押してください。（詳細: {e}）",
        )
    finally:
        st.session_state.submitting_win = False

yaku_df = cached_yaku_master()
all_data = load_all_data_with_fallback(active_book)
today_str = get_today_jst_str()
sessions = parse_sessions(all_data)
default_session_label = pick_default_session_label(sessions, today_str)

if "pending_session_select" in st.session_state:
    pending_sel = st.session_state.pop("pending_session_select")
    valid_labels = {f"{d} (ID:{sid})" for sid, d in sessions}
    if pending_sel in valid_labels:
        st.session_state["session_manager_select"] = pending_sel

page = st.segmented_control(
    "メニュー",
    MENU_PAGES,
    default=MENU_PAGES[0],
)

if not page:
    page = MENU_PAGES[0]

show_flash()
_render_pending_write_queue_banner()

ctx = {
    "active_book": active_book,
    "today_str": today_str,
    "sessions": sessions,
    "default_session_label": default_session_label,
    "all_data": all_data,
    "yaku_df": yaku_df,
    "dora_yaku": DORA_YAKU,
    "special_yaku": SPECIAL_YAKU,
    "fu_presets": FU_PRESETS,
    "quick_yaku_candidates": QUICK_YAKU_CANDIDATES,
    "default_uma": DEFAULT_UMA,
    "return_score": RETURN_SCORE,
    "tobi_penalty": TOBI_PENALTY,
    "default_book_name": DEFAULT_BOOK_NAME,
    "clear_all_caches": clear_all_caches,
    "force_refresh_all_data": force_refresh_all_data,
    "run_with_retry": run_with_retry,
    "create_game_safe": create_game_safe,
    "enqueue_failed_write": enqueue_failed_write,
    "set_flash": set_flash,
    "load_all_data_with_fallback": load_all_data_with_fallback,
    "calc_auto_han_from_master": calc_auto_han_from_master,
    "calculate_mahjong_score_summary": calculate_mahjong_score_summary,
    "clear_sheets_except_header": clear_sheets_except_header,
    "compute_form_streaks_and_mvp": compute_form_streaks_and_mvp,
    "extract_high_score_wins": extract_high_score_wins,
    "build_session_review_payload": build_session_review_payload,
    "add_player": add_player,
    "create_session": create_session,
    "add_session_players": add_session_players,
    "create_game": create_game,
    "calc_points": calc_points,
    "save_game_results_batch": save_game_results_batch,
    "delete_game": delete_game,
    "delete_win": delete_win,
    "list_available_spreadsheets": list_available_spreadsheets,
    "fetch_all_sheets_data": fetch_all_sheets_data,
    "parse_wide_daily_summary_excel": parse_wide_daily_summary_excel,
    "save_daily_summaries_batch": save_daily_summaries_batch,
    "build_excel_backup": build_excel_backup,
    "analyze_play_style_with_ai": analyze_play_style_with_ai,
    "parse_players": parse_players,
    "parse_sessions": parse_sessions,
    "parse_session_players": parse_session_players,
    "parse_session_results": parse_session_results,
    "parse_daily_total": parse_daily_total,
    "parse_games": parse_games,
    "parse_recent_wins": parse_recent_wins,
    "get_filtered_game_ids": get_filtered_game_ids,
    "parse_daily_point_matrix": parse_daily_point_matrix,
    "parse_games_detail_for_session_ids": parse_games_detail_for_session_ids,
    "parse_all_player_stats_extended": parse_all_player_stats_extended,
    "parse_cumulative_pt_trend": parse_cumulative_pt_trend,
    "parse_head_to_head": parse_head_to_head,
    "build_style_win_summary": build_style_win_summary,
    "parse_win_detail_stats": parse_win_detail_stats,
    "parse_yaku_stats": parse_yaku_stats,
    "parse_deal_in_matrix": parse_deal_in_matrix,
}

if page == "プレイヤー管理":
    render_player_page(ctx)
elif page == "対局日管理":
    render_session_page(ctx)
elif page == "半荘登録":
    render_game_page(ctx)
elif page == "和了登録":
    render_win_page(ctx)
elif page == "本日の結果":
    render_today_results_page(ctx)
elif page == "分析":
    render_analysis_page(ctx)
elif page == "点数一覧":
    render_score_table_page(ctx)

if ctx.get("default_win_player"):
    st.session_state["last_default_win_player"] = ctx["default_win_player"]