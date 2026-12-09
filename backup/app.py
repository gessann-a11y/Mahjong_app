from datetime import datetime
import io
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


def calc_auto_han_from_master(
    yaku_df: pd.DataFrame,
    selected: dict[str, int],
    hand_type: str = "門前",
) -> int:
    """
    役名 / 門前 / 鳴き 列を持つ yaku_df から翻数を自動計算する。
    役牌・ドラ・赤ドラ・裏ドラは枚数（cnt）に応じて加算する。
    """
    if not selected:
        return 0

    col_name = "鳴き" if hand_type == "鳴き" else "門前"
    han_lookup: dict[str, int] = {}

    if yaku_df is not None and not yaku_df.empty and "役名" in yaku_df.columns:
        for _, row in yaku_df.iterrows():
            y_name = str(row.get("役名", "")).strip()
            if not y_name:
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
        if name in DORA_YAKU:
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

if st.session_state.pop("confirm_win_requested", False) and st.session_state.pending_win is not None:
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


# ------------------------
# プレイヤー管理
# ------------------------
if page == "プレイヤー管理":
    st.header("プレイヤー管理")

    with st.form("add_player_form", clear_on_submit=True):
        player_name = st.text_input("プレイヤー名", placeholder="例：田中")
        submitted = st.form_submit_button(
            "追加", type="primary", width="stretch"
        )
        if submitted:
            name_clean = player_name.strip()
            if not name_clean:
                st.error("プレイヤー名を入力してください")
            else:
                add_player(name_clean, book_target=active_book)
                clear_all_caches()
                set_flash("success", f"「{name_clean}」を追加しました")
                st.rerun()

    st.subheader("登録済みプレイヤー")
    players = parse_players(all_data)
    if players:
        for idx, p in enumerate(players, start=1):
            st.write(f"{idx}. {p}")
    else:
        st.caption("まだプレイヤーが登録されていません。")


# ------------------------
# 対局日管理
# ------------------------
elif page == "対局日管理":
    st.header("対局日管理")

    st.info(f"今日の対局日（JST）: {today_str}")

    if st.button("今日の対局日を作成 / 更新", width="stretch"):
        create_session(today_str, book_target=active_book)
        clear_all_caches()
        refreshed_data = load_all_data_with_fallback(active_book)
        refreshed_sessions = parse_sessions(refreshed_data)
        today_labels = [
            f"{d} (ID:{sid})" for sid, d in refreshed_sessions if d == today_str
        ]
        if today_labels:
            st.session_state["pending_session_select"] = today_labels[0]
        set_flash("success", f"{today_str} の対局日を用意しました")
        st.rerun()

    if sessions:
        session_options = {f"{d} (ID:{sid})": sid for sid, d in sessions}
        option_labels = list(session_options.keys())

        if (
            "session_manager_select" not in st.session_state
            or st.session_state["session_manager_select"] not in session_options
        ):
            st.session_state["session_manager_select"] = (
                default_session_label or option_labels[0]
            )

        selected_label = st.selectbox(
            "対局日を選択",
            option_labels,
            key="session_manager_select",
        )
        session_id = session_options[selected_label]

        players = parse_players(all_data)
        current_members = parse_session_players(all_data, session_id)

        if not players:
            st.warning("先に「プレイヤー管理」からプレイヤーを登録してください")
        else:
            members = st.multiselect(
                "その日の参加者（4人 / 8人 / 12人など全員選択可）",
                players,
                default=[m for m in current_members if m in players],
                key=f"session_members_{session_id}",
            )
            if len(members) < 4:
                st.caption(
                    f"現在 {len(members)} 人選択中（半荘登録には4人以上必要です）"
                )
            elif len(members) > 4:
                st.caption(
                    f"現在 {len(members)} 人選択中（半荘登録画面で卓ごとの4人を選べます）"
                )

            if st.button(
                "参加者を保存", type="primary", width="stretch"
            ):
                add_session_players(session_id, members, book_target=active_book)
                st.session_state.pop(f"table_players_{session_id}", None)
                st.session_state.pop(f"applied_table_{session_id}", None)
                clear_all_caches()
                set_flash("success", "参加者を保存しました")
                st.rerun()
    else:
        st.caption("対局日がまだありません。上のボタンから作成してください。")


# ------------------------
# 半荘登録
# ------------------------
elif page == "半荘登録":
    if not sessions:
        st.warning("先に対局日を作成してください")
        if st.button(
            f"今日の対局日（{today_str}）を作成",
            type="primary",
            width="stretch",
        ):
            create_session(today_str, book_target=active_book)
            clear_all_caches()
            set_flash("success", f"{today_str} の対局日を作成しました")
            st.rerun()
        st.stop()

    session_options = {f"{d} (ID:{sid})": sid for sid, d in sessions}
    labels = list(session_options.keys())
    default_idx = (
        labels.index(default_session_label)
        if default_session_label in labels
        else 0
    )

    selected_label = st.selectbox(
        "対局日",
        labels,
        index=default_idx,
        key="hanchou_session_select",
    )
    session_id = session_options[selected_label]

    session_members = parse_session_players(all_data, session_id)
    all_registered = parse_players(all_data)
    pool = session_members if session_members else all_registered

    if len(pool) < 4:
        st.warning("「対局日管理」で参加者を4人以上登録してください")
        st.stop()

    table_key = f"table_players_{session_id}"
    last_applied_key = f"applied_table_{session_id}"
    reset_scores_flag_key = f"reset_scores_{session_id}"

    if len(pool) == 4:
        st.session_state[table_key] = list(pool)
    elif table_key in st.session_state:
        valid_saved = [p for p in st.session_state[table_key] if p in pool]
        if len(valid_saved) != 4:
            st.session_state.pop(table_key, None)

    if table_key not in st.session_state or len(st.session_state[table_key]) != 4:
        st.subheader("この卓の4人を選択（最初に1回だけ選択）")
        st.caption(
            "選んだ4人は保持され、その後の点数入力・保存はこの4人で進みます。"
        )
        chosen_four = st.multiselect(
            "打つ4人を選択（4人）",
            pool,
            max_selections=4,
            key=f"pick_four_{session_id}",
        )
        if len(chosen_four) == 4:
            if st.button(
                "この4人で開始する", type="primary", width="stretch"
            ):
                st.session_state[table_key] = list(chosen_four)
                st.session_state[last_applied_key] = None
                st.rerun()
        else:
            st.info(f"あと {4 - len(chosen_four)} 人選んでください")
        st.stop()

    players = st.session_state[table_key]

    # ウィジェット描画前にリセットフラグや卓変更の初期化を反映する
    should_reset_scores = st.session_state.pop(reset_scores_flag_key, False)
    if should_reset_scores or st.session_state.get(last_applied_key) != tuple(players):
        for p in players:
            st.session_state[f"score_100_{session_id}_{p}"] = 250
        st.session_state[last_applied_key] = tuple(players)

    top_info_col, top_btn_col, reset_btn_col = st.columns([3, 1, 1])
    with top_info_col:
        st.markdown(f"**現在の卓（4人）：** {' ／ '.join(players)}")
    with top_btn_col:
        if len(pool) > 4:
            if st.button("4人変更", width="stretch"):
                st.session_state.pop(table_key, None)
                st.session_state[last_applied_key] = None
                st.rerun()
    with reset_btn_col:
        if st.button("250に戻す", width="stretch"):
            st.session_state[reset_scores_flag_key] = True
            st.rerun()

    st.subheader("半荘結果")
    st.caption(
        f"100点単位で入力（250 ＝ 25,000点、合計 1000）／ ウマ: {DEFAULT_UMA} ／ 返し: {RETURN_SCORE} ／ 飛び: ±{TOBI_PENALTY}pt"
    )

    auto_last = st.checkbox(
        "最後の1人を合計1000になるよう自動計算する",
        value=True,
        key=f"auto_last_{session_id}",
    )

    for p in players:
        key = f"score_100_{session_id}_{p}"
        if key not in st.session_state:
            st.session_state[key] = 250

    scores_100 = {}
    if auto_last:
        first_three = players[:3]
        last_one = players[3]
        col1, col2 = st.columns(2)

        for i, p in enumerate(first_three):
            target_col = col1 if i % 2 == 0 else col2
            with target_col:
                val = st.number_input(
                    p,
                    min_value=-200,
                    max_value=2000,
                    step=1,
                    key=f"score_100_{session_id}_{p}",
                )
                scores_100[p] = val

        rem_100 = 1000 - sum(scores_100.values())
        scores_100[last_one] = rem_100

        with col2:
            st.metric(
                label=f"{last_one}（自動計算）",
                value=f"{rem_100}",
                delta=f"{rem_100 * 100:,} 点",
                delta_color="off",
            )

        if rem_100 < -100 or rem_100 > 1200:
            st.warning(
                f"{last_one} の自動計算値が {rem_100}（{rem_100 * 100:,}点）です。入力値を確認してください。"
            )
    else:
        col1, col2 = st.columns(2)
        for i, p in enumerate(players):
            target_col = col1 if i % 2 == 0 else col2
            with target_col:
                val = st.number_input(
                    p,
                    min_value=-200,
                    max_value=2000,
                    step=1,
                    key=f"score_100_{session_id}_{p}",
                )
                scores_100[p] = val

    scores = {p: v * 100 for p, v in scores_100.items()}
    total_100 = sum(scores_100.values())
    diff_100 = 1000 - total_100

    if total_100 == 1000:
        st.success(f"現在合計：{total_100}（100,000点 OK）")
    else:
        st.error(f"現在合計：{total_100}（1000まであと {diff_100:+d}）")

    tobi_players = [p for p, s in scores.items() if s < 0]
    attacker = None
    tobi_awarded_count = 0

    if tobi_players:
        st.warning(
            "、".join(f"{p}（{scores[p]:,}点）" for p in tobi_players)
            + " が箱下です"
        )
        candidates_attacker = [p for p in players if p not in tobi_players]
        if candidates_attacker:
            attacker = st.selectbox(
                "飛ばしたプレイヤー",
                candidates_attacker,
                key=f"tobi_attacker_{session_id}",
            )
            no_award_players = st.multiselect(
                "飛び賞がつかない箱下（ノーテン飛びなど）",
                tobi_players,
                default=[],
                key=f"tobi_no_award_{session_id}",
                help="ノーテンで飛んだ場合など、飛ばした側に飛び賞が入らない箱下を選択してください。",
            )
            tobi_awarded_count = sum(
                1 for p in tobi_players if p not in no_award_players
            )
            st.caption(
                f"飛び賞加算：{attacker} に +{TOBI_PENALTY * tobi_awarded_count}pt（対象 {tobi_awarded_count} / {len(tobi_players)} 人）"
            )

    sorted_players = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    rank_order = [p for p, _ in sorted_players]

    score_groups = {}
    for p, s in scores.items():
        score_groups.setdefault(s, []).append(p)

    for s, members in score_groups.items():
        if len(members) >= 2:
            st.warning(
                f"{s:,}点（{s // 100}）で同点があります。上位から順に選んでください。"
            )
            chosen_order = st.multiselect(
                f"{s:,}点の順位（上から順）",
                members,
                default=members,
                key=f"tie_order_{session_id}_{s}",
            )
            ordered_group = chosen_order + [
                m for m in members if m not in chosen_order
            ]
            indices = sorted(rank_order.index(m) for m in members)
            for idx, m in zip(indices, ordered_group):
                rank_order[idx] = m

    if sum(scores.values()) == 100000:
        preview_rows = calc_points(
            scores,
            rank_order,
            attacker,
            tobi_awarded_count=tobi_awarded_count,
        )
        with st.expander("計算プレビュー（順位・pt）", expanded=False):
            prev_df = pd.DataFrame(
                [
                    {
                        "順位": r["rank"],
                        "プレイヤー": r["player"],
                        "素点": f"{r['score']:,}",
                        "pt": f"{r['point']:+d}",
                    }
                    for r in preview_rows
                ]
            )
            st.dataframe(prev_df, hide_index=True, width="stretch")

    if st.button("半荘を保存", type="primary", width="stretch"):
        total = sum(scores.values())
        if total != 100000:
            st.error(f"合計点数が {total:,} 点です（100,000点にしてください）")
        else:
            game_id, round_no = create_game(session_id, book_target=active_book)
            results = calc_points(
                scores,
                rank_order,
                attacker,
                tobi_awarded_count=tobi_awarded_count,
            )
            save_game_results_batch(game_id, results, book_target=active_book)
            # ウィジェット描画後に score_100_* を直接代入せず、次回の描画前リセットフラグを立てる
            st.session_state[reset_scores_flag_key] = True
            clear_all_caches()
            set_flash("success", f"{round_no}回戦を保存しました")
            st.rerun()

    st.divider()
    st.subheader("成績表")

    rows = parse_session_results(all_data, session_id)
    if rows:
        df = pd.DataFrame(rows, columns=["回戦", "プレイヤー", "pt"])
        table = df.pivot(
            index="回戦", columns="プレイヤー", values="pt"
        ).fillna(0)
        table = table.astype(int)
        table.loc["合計"] = table.sum()
        st.dataframe(table, width="stretch")
    else:
        st.caption("まだ半荘結果がありません。")

    st.subheader("この対局日のトータル")
    totals = parse_daily_total(all_data, session_id)
    if totals:
        cols = st.columns(len(totals))
        for col, (player, pt) in zip(cols, totals):
            col.metric(player, f"{pt:+.0f}pt")

    st.divider()
    st.subheader("半荘削除")
    games = parse_games(all_data, session_id)
    if games:
        game_dict = {f"{round_no}回戦": gid for gid, round_no in games}
        target = st.selectbox(
            "削除する半荘",
            list(game_dict.keys()),
            key=f"del_game_select_{session_id}",
        )
        confirm_del = st.checkbox(
            "削除内容を確認しました", key="confirm_delete_game"
        )
        if st.button("削除実行", disabled=not confirm_del):
            delete_game(game_dict[target], book_target=active_book)
            clear_all_caches()
            st.session_state.pop("confirm_delete_game", None)
            set_flash("info", f"{target} を削除しました")
            st.rerun()


# ------------------------
# 和了登録
# ------------------------
elif page == "和了登録":
    st.header("和了登録")

    all_players = parse_players(all_data)
    if not all_players:
        st.warning("先にプレイヤーを登録してください")
        st.stop()

    session_id = None
    session_players = []
    if sessions:
        session_options = {"記録しない（通算扱い）": None} | {
            f"{d} (ID:{sid})": sid for sid, d in sessions
        }
        labels = list(session_options.keys())
        default_idx = (
            labels.index(default_session_label)
            if default_session_label in labels
            else 0
        )
        selected_ses_label = st.selectbox(
            "紐づける対局日",
            labels,
            index=default_idx,
            key="win_session_select",
        )
        session_id = session_options[selected_ses_label]
        if session_id is not None:
            session_players = parse_session_players(all_data, session_id)

    candidate_players = session_players if session_players else all_players

    if st.session_state.pending_win is not None:
        pending = st.session_state.pending_win
        st.warning("これでいいですか？内容を確認してください。")

        st.markdown(f"**和了者:** {pending['player']}")
        st.markdown(f"**手牌状態:** {pending['hand_type']}")
        if pending["win_type"] == "ツモ":
            st.markdown("**和了方法:** ツモ（自摸）")
        else:
            st.markdown(
                f"**和了方法:** ロン（放銃：**{pending['loser']}**）"
            )
        st.markdown(
            f"**符 / 翻数:** {pending.get('fu', 30)} 符 ／ {pending.get('han', 0)} 翻"
        )

        st.markdown("**選んだ役・ドラ:**")
        for yaku_name, cnt in pending["selected"].items():
            if yaku_name in SPECIAL_YAKU:
                st.write(f"- {yaku_name} × {cnt}")
            else:
                st.write(f"- {yaku_name}")

        col_ok, col_back = st.columns(2)
        with col_ok:
            if st.button(
                "はい、登録する",
                type="primary",
                width="stretch",
                disabled=st.session_state.submitting_win,
            ):
                st.session_state["confirm_win_requested"] = True
                st.rerun()

        with col_back:
            if st.button("修正する", width="stretch"):
                st.session_state.pending_win = None
                st.rerun()

    else:
        player = st.selectbox(
            "和了したプレイヤー", candidate_players, key="win_player_select"
        )

        col_wt, col_ht = st.columns(2)
        with col_wt:
            win_type = st.segmented_control(
                "和了方法",
                ["ツモ", "ロン"],
                default="ツモ",
                key="win_type_ctrl",
            )
            if not win_type:
                win_type = "ツモ"

        with col_ht:
            hand_type = st.segmented_control(
                "門前 / 鳴き",
                ["門前", "鳴き"],
                default="門前",
                key="hand_type_ctrl",
            )
            if not hand_type:
                hand_type = "門前"

        loser = None
        if win_type == "ロン":
            other_players = [p for p in candidate_players if p != player]
            if not other_players:
                st.error("放銃者を選択できる他のプレイヤーがいません")
            else:
                loser = st.segmented_control(
                    "放銃したプレイヤー",
                    other_players,
                    default=other_players[0],
                    key="win_loser_ctrl",
                )
                if not loser:
                    loser = other_players[0]

        st.divider()
        selected = {}

        st.subheader("ドラ（種類別に選択）")
        d_cols = st.columns(3)
        for col, d_name in zip(d_cols, DORA_YAKU):
            with col:
                d_checked = st.checkbox(d_name, key=f"dora_chk_{d_name}")
                if d_checked:
                    d_cnt = st.number_input(
                        f"{d_name}の数",
                        min_value=1,
                        max_value=20,
                        value=1,
                        step=1,
                        key=f"dora_cnt_{d_name}",
                    )
                    selected[d_name] = d_cnt

        st.divider()

        all_yaku_names = set(yaku_df["役名"].dropna().tolist())
        quick_names = [
            q
            for q in QUICK_YAKU_CANDIDATES
            if q in all_yaku_names and q not in DORA_YAKU
        ]

        if quick_names:
            st.subheader("よく使う役（クイック選択）")
            q_col1, q_col2 = st.columns(2)
            for i, name in enumerate(quick_names):
                target_col = q_col1 if i % 2 == 0 else q_col2
                q_key = f"quick_chk_{name}"
                checked = target_col.checkbox(name, key=q_key)
                if checked:
                    if name in SPECIAL_YAKU:
                        cnt = target_col.number_input(
                            f"{name}の数",
                            min_value=1,
                            max_value=20,
                            value=1,
                            step=1,
                            key=f"quick_cnt_{name}",
                        )
                        selected[name] = cnt
                    else:
                        selected[name] = 1

        st.subheader("カテゴリ別すべての役")
        categories = list(yaku_df["カテゴリ"].unique())
        excluded_from_cat = set(quick_names) | set(DORA_YAKU)

        for category in categories:
            target = yaku_df[
                (yaku_df["カテゴリ"] == category)
                & (~yaku_df["役名"].isin(excluded_from_cat))
            ]
            if target.empty:
                continue

            with st.expander(category, expanded=False):
                col1, col2 = st.columns(2)
                for i, (_, row) in enumerate(target.iterrows()):
                    name = row["役名"]
                    target_col = col1 if i % 2 == 0 else col2
                    chk_key = f"yaku_chk_{category}_{name}"
                    cnt_key = f"yaku_cnt_{category}_{name}"
                    checked = target_col.checkbox(name, key=chk_key)
                    if checked:
                        if name in SPECIAL_YAKU:
                            cnt = target_col.number_input(
                                f"{name}の数",
                                min_value=1,
                                max_value=20,
                                value=1,
                                step=1,
                                key=cnt_key,
                            )
                            selected[name] = cnt
                        else:
                            selected[name] = 1

        st.divider()
        st.subheader("符・翻数")

        fu_choice = st.segmented_control(
            "符",
            FU_PRESETS,
            default="30",
            key="win_fu_preset",
        )
        if not fu_choice:
            fu_choice = "30"

        if fu_choice == "その他":
            fu_val = int(
                st.number_input(
                    "符（手入力）",
                    min_value=20,
                    max_value=200,
                    value=60,
                    step=5,
                    key="win_fu_custom",
                )
            )
        else:
            fu_val = int(fu_choice)

        auto_han = calc_auto_han_from_master(
            yaku_df, selected, hand_type=hand_type
        )

        edit_han_manual = st.checkbox(
            "合計翻数を手入力で修正する",
            value=False,
            key="win_han_manual_chk",
            help="自動計算と異なる場合や、手動で合計を調整したい場合にチェックしてください。",
        )

        if edit_han_manual:
            han_val = int(
                st.number_input(
                    "合計翻数（手入力）",
                    min_value=1,
                    max_value=99,
                    value=max(1, auto_han),
                    step=1,
                    key="win_han_custom",
                )
            )
            st.caption(f"自動計算：{auto_han} 翻 → 修正後：{han_val} 翻")
        else:
            han_val = auto_han
            st.metric(
                label="翻数（自動計算）",
                value=f"{han_val} 翻",
                delta=f"{fu_val} 符 / {han_val} 翻",
                delta_color="off",
            )

        if selected:
            yaku_summary = "、".join(
                f"{k}×{v}" if k in SPECIAL_YAKU else k
                for k, v in selected.items()
            )
            detail_text = (
                "ツモ" if win_type == "ツモ" else f"ロン（放銃：{loser}）"
            )
            st.info(
                f"【{player} / {hand_type} / {detail_text} / {fu_val}符{han_val}翻】 {yaku_summary}"
            )

        if st.button(
            "和了登録へ進む", type="primary", width="stretch"
        ):
            non_dora_selected = [k for k in selected if k not in DORA_YAKU]
            if not selected:
                st.error("役を選択してください")
            elif not non_dora_selected:
                st.error("ドラ以外の役を1つ以上選択してください")
            elif win_type == "ロン" and not loser:
                st.error("放銃したプレイヤーを選択してください")
            else:
                st.session_state.pending_win = {
                    "player": player,
                    "win_type": win_type,
                    "hand_type": hand_type,
                    "loser": loser,
                    "selected": selected,
                    "session_id": session_id,
                    "fu": fu_val,
                    "han": han_val,
                }
                st.rerun()

    st.divider()
    st.subheader("直近の和了履歴（取り消し可）")

    f_col1, f_col2 = st.columns(2)
    with f_col1:
        hist_player = st.selectbox(
            "履歴絞り込み（プレイヤー）",
            ["全員"] + all_players,
            key="win_hist_player",
        )
    with f_col2:
        hist_type = st.selectbox(
            "履歴絞り込み（和了方法）",
            ["すべて", "ツモ", "ロン"],
            key="win_hist_type",
        )

    recent_wins = parse_recent_wins(
        all_data,
        limit=15,
        session_id=session_id,
        player=hist_player,
        win_type=hist_type,
    )
    if recent_wins:
        for w in recent_wins:
            y_text = "、".join(
                f"{yn}×{yc}" if yn in SPECIAL_YAKU else yn
                for yn, yc in w["yaku_list"]
            )
            method_text = (
                "ツモ"
                if w["win_type"] == "ツモ"
                else f"ロン（放銃：{w['loser']}）"
            )
            fu_han_parts = []
            if w.get("fu") is not None:
                fu_han_parts.append(f"{w['fu']}符")
            if w.get("han") is not None:
                fu_han_parts.append(f"{w['han']}翻")
            fu_han_str = f"（{' / '.join(fu_han_parts)}）" if fu_han_parts else ""

            c1, c2 = st.columns([4, 1])
            with c1:
                st.write(
                    f"**{w['player']}**（{w['hand_type']}・{method_text}）{fu_han_str} — {y_text}"
                )
                st.caption(w["timestamp"])
            with c2:
                if st.button("取消", key=f"del_win_{w['win_id']}"):
                    delete_win(w["win_id"], book_target=active_book)
                    clear_all_caches()
                    set_flash("info", f"{w['player']} の和了を取り消しました")
                    st.rerun()
    else:
        st.caption("該当する和了履歴はありません。")


# ------------------------
# 分析（対戦結果（ポイント）／和了・役分析）
# ------------------------
elif page == "分析":
    st.header("分析")

    players = parse_players(all_data)
    if not players:
        st.warning("プレイヤーが登録されていません。")
        st.stop()

    main_tab_results, main_tab_yaku = st.tabs(
        ["対戦結果（ポイント）", "和了・役分析"]
    )

    with main_tab_results:
        scope_options = ["全期間", "直近10半荘", "直近20半荘"] + [
            f"対局日: {d} (ID:{sid})" for sid, d in sessions
        ]
        selected_scope = st.selectbox(
            "集計対象（成績・推移・相性）",
            scope_options,
            key="results_scope_select",
        )

        allowed_gids = None
        selected_sid_for_trend = None
        include_daily_summary = False

        if selected_scope == "全期間":
            include_daily_summary = True
        elif selected_scope == "直近10半荘":
            allowed_gids = get_filtered_game_ids(all_data, recent_n_games=10)
        elif selected_scope == "直近20半荘":
            allowed_gids = get_filtered_game_ids(all_data, recent_n_games=20)
        elif selected_scope.startswith("対局日: "):
            matched_sid = next(
                (
                    sid
                    for sid, d in sessions
                    if f"対局日: {d} (ID:{sid})" == selected_scope
                ),
                None,
            )
            if matched_sid is not None:
                selected_sid_for_trend = matched_sid
                allowed_gids = get_filtered_game_ids(
                    all_data, session_id=matched_sid
                )

        st.subheader("対戦日別ポイント表")
        st.caption(
            "縦：対戦日 ／ 横：プレイヤー。対戦日の行をクリックすると、その日の半荘詳細が表示されます。"
        )

        all_date_strs = [
            r[1].strip()
            for r in all_data.get("sessions", [])[1:]
            if len(r) >= 2 and r[1].strip()
        ] + [
            r[0].strip()
            for r in all_data.get("daily_summaries", [])[1:]
            if len(r) >= 1 and r[0].strip()
        ]
        available_years = sorted(
            {d[:4] for d in all_date_strs if len(d) >= 4 and d[:4].isdigit()},
            reverse=True,
        )

        matrix_filter_mode = st.segmented_control(
            "対戦日別ポイント表の期間",
            ["全期間", "年指定", "期間指定"],
            default="全期間",
            key="daily_matrix_filter_mode",
        )
        if not matrix_filter_mode:
            matrix_filter_mode = "全期間"

        selected_matrix_year = None
        matrix_date_from = None
        matrix_date_to = None

        if matrix_filter_mode == "年指定":
            if available_years:
                selected_matrix_year = st.selectbox(
                    "対象年",
                    available_years,
                    key="daily_matrix_year",
                )
            else:
                st.caption("対象となる年データがありません。")
        elif matrix_filter_mode == "期間指定":
            p_col1, p_col2 = st.columns(2)
            with p_col1:
                d_from = st.date_input(
                    "開始日",
                    value=None,
                    key="daily_matrix_date_from",
                )
            with p_col2:
                d_to = st.date_input(
                    "終了日",
                    value=None,
                    key="daily_matrix_date_to",
                )
            if d_from:
                matrix_date_from = d_from.strftime("%Y-%m-%d")
            if d_to:
                matrix_date_to = d_to.strftime("%Y-%m-%d")

        matrix_df, session_id_by_label = parse_daily_point_matrix(
            all_data,
            players,
            allowed_game_ids=allowed_gids,
            year=selected_matrix_year,
            date_from=matrix_date_from,
            date_to=matrix_date_to,
        )

        if not matrix_df.empty:
            event = st.dataframe(
                matrix_df,
                width="stretch",
                on_select="rerun",
                selection_mode="single-row",
                key="daily_point_matrix_table",
            )

            selected_rows = (
                event.selection.rows if event and event.selection else []
            )
            if selected_rows:
                row_idx = selected_rows[0]
                clicked_label = matrix_df.index[row_idx]
                target_sids = session_id_by_label.get(clicked_label)

                if target_sids:
                    st.divider()
                    st.subheader(f"📋 {clicked_label} の半荘詳細（pt）")
                    detail_df = parse_games_detail_for_session_ids(
                        all_data, target_sids
                    )
                    if not detail_df.empty:
                        st.dataframe(detail_df, width="stretch")
                    else:
                        st.caption("この日の半荘データがありません。")
                else:
                    st.caption(
                        "「合計」行が選択されています。詳細を見たい対戦日の行をクリックしてください。"
                    )
        else:
            st.caption("指定条件に一致する対戦結果データがまだありません。")

        st.divider()
        st.subheader("全プレイヤー成績比較（順位分布・飛び・最高記録）")
        all_ext_stats = parse_all_player_stats_extended(
            all_data,
            players,
            allowed_game_ids=allowed_gids,
            include_daily_summary=include_daily_summary,
        )
        comp_rows = []
        for p in players:
            st_ext = all_ext_stats[p]
            g_cnt = st_ext["games"]
            comp_rows.append(
                {
                    "プレイヤー": p,
                    "半荘": g_cnt,
                    "累計pt": round(st_ext["total_pt"]),
                    "平均順位": (
                        round(st_ext["avg_rank"], 2) if g_cnt > 0 else 0.0
                    ),
                    "1着率(%)": (
                        round((st_ext["first_count"] / g_cnt * 100), 1)
                        if g_cnt > 0
                        else 0.0
                    ),
                    "4着率(%)": (
                        round((st_ext["fourth_count"] / g_cnt * 100), 1)
                        if g_cnt > 0
                        else 0.0
                    ),
                    "1/2/3/4着": f"{st_ext['first_count']}/{st_ext['second_count']}/{st_ext['third_count']}/{st_ext['fourth_count']}",
                    "飛び/飛ばし": f"{st_ext['tobi_count']}/{st_ext['tobashi_count']}",
                    "最高pt": round(st_ext["max_pt"]),
                    "最高素点": f"{st_ext['max_score']:,}",
                }
            )

        comp_df = pd.DataFrame(comp_rows).sort_values(
            by="累計pt", ascending=False
        )
        st.dataframe(comp_df, hide_index=True, width="stretch")

        if not comp_df.empty:
            st.subheader("累計ポイント棒グラフ")
            st.bar_chart(comp_df.set_index("プレイヤー")[["累計pt"]])

        st.subheader("半荘ごとの累計ポイント推移")
        trend_df = parse_cumulative_pt_trend(
            all_data,
            players,
            session_id=selected_sid_for_trend,
            allowed_game_ids=allowed_gids,
        )
        if not trend_df.empty and len(trend_df) > 1:
            st.line_chart(trend_df)
        else:
            st.caption("推移を表示するための半荘データがまだありません。")

        st.divider()
        st.subheader("対戦相性（同じ半荘でのポイント差：行 − 列）")
        st.caption(
            "プラスなら行のプレイヤーが列のプレイヤーより多くのptを獲得しています。"
        )
        diff_df, cnt_df = parse_head_to_head(
            all_data, players, allowed_game_ids=allowed_gids
        )
        if not diff_df.empty and cnt_df.values.sum() > 0:
            st.dataframe(diff_df, width="stretch")
            with st.expander("同卓半荘数マトリクス", expanded=False):
                st.dataframe(cnt_df, width="stretch")
        else:
            st.caption("相性データを表示するための半荘データがまだありません。")

        st.divider()
        st.subheader("🤖 AIで打ち方・勝率の傾向を分析")
        st.caption(
            "門前/鳴き・ツモ/ロン・ドラ平均・主な役などの打ち方指標と、1着率・平均順位・累計ptの傾向を分析します。"
        )

        style_summary_rows = build_style_win_summary(
            all_data,
            players,
            allowed_game_ids=allowed_gids,
            include_daily_summary=include_daily_summary,
        )

        with st.expander("AIに渡す集計データを確認", expanded=False):
            st.dataframe(
                pd.DataFrame(style_summary_rows),
                hide_index=True,
                width="stretch",
            )

        ai_result_key = f"ai_style_analysis_{active_book}_{selected_scope}"
        if st.button(
            "🤖 打ち方と勝率の傾向をAI分析する",
            type="primary",
            width="stretch",
            key="run_ai_style_analysis_btn",
        ):
            gemini_key = st.secrets.get("GEMINI_API_KEY", "")
            with st.spinner("打ち方と勝率の傾向を分析中..."):
                analysis_md, used_ai = analyze_play_style_with_ai(
                    style_summary_rows,
                    scope_label=selected_scope,
                    api_key=gemini_key,
                )
                st.session_state[ai_result_key] = (analysis_md, used_ai)

        if ai_result_key in st.session_state:
            saved_md, saved_used_ai = st.session_state[ai_result_key]
            if saved_used_ai:
                st.success(f"AI分析完了（対象: {selected_scope}）")
            st.markdown(saved_md)

    with main_tab_yaku:
        filter_options = {"全期間（通算）": None} | {
            f"{d} (ID:{sid})": sid for sid, d in sessions
        }
        selected_filter_label = st.selectbox(
            "集計対象（和了・役）", list(filter_options.keys())
        )
        filter_session_id = filter_options[selected_filter_label]

        sub_personal, sub_matrix, sub_manage = st.tabs(
            ["個人和了・役", "放銃相性・全体", "データ管理"]
        )

        with sub_personal:
            player = st.selectbox(
                "プレイヤー", players, key="yaku_analysis_player"
            )
            win_details = parse_win_detail_stats(
                all_data, player, session_id=filter_session_id
            )

            w1, w2, w3, w4 = st.columns(4)
            w1.metric("総和了数", win_details["total_wins"])
            w2.metric(
                "ツモ / ロン",
                f"{win_details['tsumo_count']} / {win_details['ron_count']}",
            )
            w3.metric("ツモ率", f"{win_details['tsumo_rate']:.1f}%")
            w4.metric("放銃回数", f"{win_details['deal_in_count']}回")

            m1, m2, m3 = st.columns(3)
            m1.metric("門前和了", f"{win_details['menzen_count']}回")
            m2.metric("鳴き和了", f"{win_details['furo_count']}回")
            m3.metric("鳴き率", f"{win_details['furo_rate']:.1f}%")

            if win_details["deal_in_by_winner"]:
                st.caption(
                    "放銃相手の内訳："
                    + "、".join(
                        f"{who}へ{cnt}回"
                        for who, cnt in win_details["deal_in_by_winner"]
                    )
                )

            st.divider()
            stats = parse_yaku_stats(
                all_data, player, session_id=filter_session_id
            )
            stats_dict = dict(stats)
            total_w = max(win_details["total_wins"], 1)

            st.subheader(f"{player} のドラ獲得内訳")
            d1, d2, d3 = st.columns(3)
            d1.metric(
                "ドラ",
                f"{stats_dict.get('ドラ', 0)}枚",
                delta=f"平均 {stats_dict.get('ドラ', 0) / total_w:.2f}枚/和了",
                delta_color="off",
            )
            d2.metric(
                "赤ドラ",
                f"{stats_dict.get('赤ドラ', 0)}枚",
                delta=f"平均 {stats_dict.get('赤ドラ', 0) / total_w:.2f}枚/和了",
                delta_color="off",
            )
            d3.metric(
                "裏ドラ",
                f"{stats_dict.get('裏ドラ', 0)}枚",
                delta=f"平均 {stats_dict.get('裏ドラ', 0) / total_w:.2f}枚/和了",
                delta_color="off",
            )

            st.subheader(f"{player} の役ランキング")
            if stats:
                yaku_table = pd.DataFrame(stats, columns=["役名", "回数/枚数"])
                st.dataframe(
                    yaku_table, hide_index=True, width="stretch"
                )
            else:
                st.caption("和了データがありません。")

        with sub_matrix:
            st.subheader("和了・鳴き・放銃の全体比較")
            y_comp_rows = []
            for p in players:
                wd = parse_win_detail_stats(
                    all_data, p, session_id=filter_session_id
                )
                y_comp_rows.append(
                    {
                        "プレイヤー": p,
                        "和了数": wd["total_wins"],
                        "ツモ": wd["tsumo_count"],
                        "ロン": wd["ron_count"],
                        "ツモ率(%)": round(wd["tsumo_rate"], 1),
                        "鳴き率(%)": round(wd["furo_rate"], 1),
                        "放銃数": wd["deal_in_count"],
                    }
                )
            y_comp_df = pd.DataFrame(y_comp_rows).sort_values(
                by="和了数", ascending=False
            )
            st.dataframe(y_comp_df, hide_index=True, width="stretch")

            st.divider()
            st.subheader("放銃相性マトリクス（誰が誰に振り込んだか）")
            st.caption("行（縦）：放銃した人 ／ 列（横）：和了した人")
            matrix_df_d = parse_deal_in_matrix(
                all_data, players, session_id=filter_session_id
            )
            if not matrix_df_d.empty and matrix_df_d["放銃合計"].sum() > 0:
                st.dataframe(matrix_df_d, width="stretch")
            else:
                st.caption("ロン和了のデータがまだありません。")

        with sub_manage:
            st.subheader("接続先スプレッドシートの選択")
            st.caption(
                f"現在接続中：**{active_book}**（サービスアカウントと共有されたスプレッドシートを選択またはURL/名前指定できます）"
            )

            available_books = list_available_spreadsheets()
            book_titles = [b["title"] for b in available_books]
            if DEFAULT_BOOK_NAME not in book_titles:
                book_titles = [DEFAULT_BOOK_NAME] + book_titles

            choice_options = book_titles + [
                "URLまたはスプレッドシート名を直接入力"
            ]
            current_choice = (
                active_book
                if active_book in book_titles
                else "URLまたはスプレッドシート名を直接入力"
            )
            selected_choice = st.selectbox(
                "スプレッドシートを選択",
                choice_options,
                index=choice_options.index(current_choice),
                key="manage_book_choice",
            )

            target_book_input = selected_choice
            if selected_choice == "URLまたはスプレッドシート名を直接入力":
                custom_val = st.text_input(
                    "スプレッドシート名 または URL",
                    value="" if active_book in book_titles else active_book,
                    placeholder="例：麻雀戦績DB_2026下期 または https://docs.google.com/spreadsheets/d/...",
                    key="manage_custom_book_input",
                )
                target_book_input = custom_val.strip()

            if st.button(
                "✅ このスプレッドシートに切り替える",
                type="primary",
                width="stretch",
            ):
                if not target_book_input:
                    st.error("スプレッドシート名またはURLを入力してください。")
                else:
                    try:
                        switched_data = fetch_all_sheets_data(target_book_input)
                        st.session_state.active_spreadsheet = target_book_input
                        st.session_state.last_good_all_data[target_book_input] = (
                            switched_data
                        )
                        for k in list(st.session_state.keys()):
                            if k.startswith("table_players_") or k.startswith(
                                "applied_table_"
                            ):
                                st.session_state.pop(k, None)
                        clear_all_caches()
                        set_flash(
                            "success",
                            f"接続先を「{target_book_input}」に切り替えました",
                        )
                        st.rerun()
                    except Exception as e:
                        st.error(
                            f"切り替えに失敗しました。共有権限やシート構成（8シート）を確認してください。\n詳細: {e}"
                        )

            st.divider()
            st.subheader("過去の日次合計pt（横並びExcel）を取り込む")
            st.caption(
                "1列目に日付、横列にプレイヤーごとの日次合計ptが並んだExcelを取り込み、日次ポイント表・累計に合算します。"
            )

            uploaded_excel = st.file_uploader(
                "日次合計ptのExcelファイルを選択（.xlsx / .xls）",
                type=["xlsx", "xls"],
                key="wide_daily_excel_uploader",
            )

            if uploaded_excel is not None:
                raw_bytes = uploaded_excel.getvalue()
                excel_book = pd.ExcelFile(io.BytesIO(raw_bytes))
                chosen_sheet = st.selectbox(
                    "取り込むシートを選択",
                    excel_book.sheet_names,
                    key="wide_daily_excel_sheet",
                )

                preview_df = pd.read_excel(
                    io.BytesIO(raw_bytes), sheet_name=chosen_sheet
                )
                st.dataframe(
                    preview_df.head(15), hide_index=True, width="stretch"
                )

                col_candidates = [str(c).strip() for c in preview_df.columns]
                selected_date_col = st.selectbox(
                    "日付が入っている列を選択",
                    col_candidates,
                    index=0,
                    key="wide_daily_date_col",
                )

                parsed_records, detected_players, detected_dates = (
                    parse_wide_daily_summary_excel(
                        raw_bytes,
                        sheet_name=chosen_sheet,
                        date_col=selected_date_col,
                    )
                )

                st.info(
                    f"検出日数：{len(detected_dates)}日 ／ プレイヤー列：{len(detected_players)}人（{', '.join(detected_players)}） ／ 保存対象レコード：{len(parsed_records)}件"
                )

                registered_set = set(players)
                unregistered = [
                    p for p in detected_players if p not in registered_set
                ]
                if unregistered:
                    st.warning(
                        "未登録のプレイヤー名が含まれています（先に「プレイヤー管理」へ追加すると成績表の列にも表示されます）："
                        + "、".join(unregistered)
                    )

                if parsed_records:
                    if st.button(
                        "📥 日次合計ptをスプレッドシートに反映する",
                        type="primary",
                        width="stretch",
                        key="save_wide_daily_summary_btn",
                    ):
                        save_daily_summaries_batch(
                            parsed_records,
                            source="excel_wide_import",
                            book_target=active_book,
                        )
                        clear_all_caches()
                        set_flash(
                            "success",
                            f"日次合計pt（{len(detected_dates)}日分・{len(parsed_records)}件）を反映しました",
                        )
                        st.rerun()
                else:
                    st.warning("有効な日付・ポイントデータが見つかりませんでした。")

            st.divider()
            st.subheader("バックアップ・最新化")
            st.caption(
                "全8シートのデータをExcel形式でダウンロードできます。"
            )
            excel_bytes = build_excel_backup(all_data)
            st.download_button(
                label="📥 全戦績データをExcelでダウンロード",
                data=excel_bytes,
                file_name=f"janpu_backup_{active_book}_{today_str}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch",
            )

            st.divider()
            if st.button(
                "🔄 スプレッドシートから最新データを再取得",
                width="stretch",
            ):
                clear_all_caches()
                set_flash("info", "最新データを読み込みました")
                st.rerun()