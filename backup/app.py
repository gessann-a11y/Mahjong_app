from datetime import datetime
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
from ui_pages import (
    render_game_page,
    render_player_page,
    render_session_page,
    render_win_page,
)

JST = ZoneInfo("Asia/Tokyo")

init_db()

st.set_page_config(
    page_title="雀譜",
    layout="centered",
)

if "active_spreadsheet" not in st.session_state:
    st.session_state.active_spreadsheet = DEFAULT_BOOK_NAME

if "last_good_all_data" not in st.session_state:
    st.session_state.last_good_all_data = {}

active_book = st.session_state.active_spreadsheet

st.title("🀄 雀譜")
st.caption(f"対局戦績・和了役・相性分析 ｜ 接続先: {active_book}")

MENU_PAGES = [
    "プレイヤー管理",
    "対局日管理",
    "半荘登録",
    "和了登録",
    "分析",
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
    "平和",
    "役牌",
    "ドラ",
    "赤ドラ",
    "裏ドラ",
]


# ------------------------
# 日付・キャッシュ・通知・翻数計算ヘルパー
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


@st.cache_data(ttl=300)
def cached_yaku_master():
    return load_yaku_master()


@st.cache_data(ttl=180)
def _fetch_all_data_cached(book_target: str):
    return fetch_all_sheets_data(book_target)


def load_all_data_with_fallback(book_target: str) -> dict:
    """
    通常はキャッシュ経由で取得し、429等のAPIエラー時は直前の正常データへフォールバックする。
    """
    cache_store = st.session_state.setdefault("last_good_all_data", {})
    try:
        data = _fetch_all_data_cached(book_target)
        cache_store[book_target] = data
        return data
    except gspread.exceptions.APIError as e:
        err_text = str(e)
        fallback_data = cache_store.get(book_target)
        if "429" in err_text or "Quota exceeded" in err_text:
            if fallback_data is not None:
                st.warning(
                    "Google Sheets の読み取り回数制限（429）に達したため、直前のキャッシュデータを表示しています。1〜2分ほど時間を置いてから最新データを再取得してください。"
                )
                return fallback_data
            st.error(
                "Google Sheets の読み取り回数制限（429）に達しました。1〜2分ほど待ってから画面を更新してください。"
            )
            st.stop()
        if fallback_data is not None:
            st.warning(
                "Google Sheets との通信で一時的なエラーが発生したため、直前のキャッシュデータを表示しています。"
            )
            return fallback_data
        st.error(
            "Google Sheets への接続に失敗しました。共有権限やシート名を確認してください。"
        )
        st.stop()
    except Exception as e:
        fallback_data = cache_store.get(book_target)
        if fallback_data is not None:
            st.warning(
                f"データ取得中に問題が発生したため、直前のキャッシュデータを表示しています。（詳細: {e}）"
            )
            return fallback_data
        st.error(f"データの読み込みに失敗しました。\n詳細: {e}")
        st.stop()


def clear_all_caches():
    st.cache_data.clear()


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


YAKUMAN_HAN = 13


def calc_auto_han_from_master(
    yaku_df: pd.DataFrame,
    selected: dict[str, int],
    hand_type: str = "門前",
) -> int:
    """
    役名 / 門前 / 鳴き 列を持つ yaku_df から翻数を自動計算する。
    カテゴリが「役満」の役は13翻として扱う。
    役牌・ドラ・赤ドラ・裏ドラは枚数（cnt）に応じて加算する。
    """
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


def reset_win_form_state():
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
    st.session_state["win_fu_preset"] = "30"
    st.session_state["win_han_manual_chk"] = False


# ウィジェット描画前に保留中の状態リセット・確定を処理する（StreamlitWidgetAlreadyInstantiatedError 防止）
if st.session_state.pop("win_reset_requested", False):
    reset_win_form_state()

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
        save_win(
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
        clear_all_caches()
        reset_win_form_state()
        st.session_state.pending_win = None
        set_flash("success", "和了を登録しました！")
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
    "set_flash": set_flash,
    "load_all_data_with_fallback": load_all_data_with_fallback,
    "calc_auto_han_from_master": calc_auto_han_from_master,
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
elif page == "分析":
    render_analysis_page(ctx)