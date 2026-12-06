from datetime import date
import inspect
import pandas as pd
import streamlit as st

from db_gsheet import *
from master_loader import load_yaku_master

# 初期化
init_db()

st.set_page_config(
    page_title="麻雀役分析",
    layout="centered",
)

st.title("🀄 麻雀役分析")

MENU_PAGES = [
    "プレイヤー管理",
    "対局日管理",
    "半荘登録",
    "和了登録",
    "分析",
]


# ------------------------
# キャッシュ・通知ヘルパー
# ------------------------
@st.cache_data(ttl=60)
def cached_yaku_master():
    return load_yaku_master()


@st.cache_data(ttl=30)
def cached_players():
    return get_players()


@st.cache_data(ttl=30)
def cached_sessions():
    return get_sessions()


@st.cache_data(ttl=15)
def cached_session_players(session_id):
    return get_session_players(session_id)


@st.cache_data(ttl=15)
def cached_session_results(session_id):
    return get_session_results(session_id)


@st.cache_data(ttl=15)
def cached_daily_total(session_id):
    return get_daily_total(session_id)


@st.cache_data(ttl=15)
def cached_games(session_id):
    return get_games(session_id)


def clear_all_caches():
    st.cache_data.clear()


def set_flash(level, msg):
    st.session_state.flash = (level, msg)


def show_flash():
    if "flash" in st.session_state and st.session_state.flash:
        level, msg = st.session_state.flash
        if level == "success":
            st.success(msg)
        elif level == "warning":
            st.warning(msg)
        elif level == "error":
            st.error(msg)
        else:
            st.info(msg)
        st.session_state.flash = None


def call_save_win(player, selected, win_type="ツモ", loser=None):
    """db_gsheet.save_win の引数定義に合わせて安全に呼び出す"""
    sig = inspect.signature(save_win)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())

    kwargs = {}
    if has_var_kw or "win_type" in params:
        kwargs["win_type"] = win_type
    if has_var_kw or "loser" in params:
        kwargs["loser"] = loser

    return save_win(player, selected, **kwargs)


yaku_df = cached_yaku_master()

# サイドバーではなく画面上部に横並びで表示（スマホでも画面を塞がない）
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
        submitted = st.form_submit_button("追加", type="primary", use_container_width=True)
        if submitted:
            name_clean = player_name.strip()
            if not name_clean:
                st.error("プレイヤー名を入力してください")
            else:
                add_player(name_clean)
                clear_all_caches()
                set_flash("success", f"「{name_clean}」を追加しました")
                st.rerun()

    st.subheader("登録済みプレイヤー")
    players = cached_players()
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

    today = str(date.today())
    st.info(f"今日の対局日: {today}")

    if st.button("今日の対局日を作成 / 更新", use_container_width=True):
        create_session(today)
        clear_all_caches()
        set_flash("success", f"{today} の対局日を用意しました")
        st.rerun()

    sessions = cached_sessions()
    if sessions:
        session_options = {f"{d} (ID:{sid})": sid for sid, d in sessions}
        selected_label = st.selectbox("対局日を選択", list(session_options.keys()))
        session_id = session_options[selected_label]

        players = cached_players()
        current_members = cached_session_players(session_id)

        if not players:
            st.warning("先に「プレイヤー管理」からプレイヤーを登録してください")
        else:
            members = st.multiselect(
                "参加者（4人推奨）",
                players,
                default=[m for m in current_members if m in players],
            )
            if len(members) != 4:
                st.caption(f"現在 {len(members)} 人選択中（半荘登録には4人必要です）")

            if st.button("参加者を保存", type="primary", use_container_width=True):
                add_session_players(session_id, members)
                clear_all_caches()
                set_flash("success", "参加者を保存しました")
                st.rerun()
    else:
        st.caption("対局日がまだありません。上のボタンから作成してください。")


# ------------------------
# 半荘登録
# ------------------------
elif page == "半荘登録":
    sessions = cached_sessions()
    if not sessions:
        st.warning("先に対局日を作成してください")
        st.stop()

    session_options = {f"{d} (ID:{sid})": sid for sid, d in sessions}
    selected_label = st.selectbox("対局日", list(session_options.keys()))
    session_id = session_options[selected_label]

    players = cached_session_players(session_id)
    if len(players) != 4:
        st.warning("「対局日管理」で参加者を4人登録してください")
        st.stop()

    st.subheader("半荘結果")
    st.caption("100点単位で入力します（例：250 ＝ 25,000点、合計 1000 で 100,000点）")

    auto_last = st.checkbox("最後の1人を合計1000になるよう自動計算する", value=True)

    for p in players:
        key = f"score_100_{session_id}_{p}"
        if key not in st.session_state:
            st.session_state[key] = 250

    if auto_last:
        first_three = players[:3]
        last_one = players[3]
        col1, col2 = st.columns(2)

        for i, p in enumerate(first_three):
            target_col = col1 if i % 2 == 0 else col2
            with target_col:
                st.number_input(
                    p,
                    min_value=-200,
                    max_value=2000,
                    step=1,
                    key=f"score_100_{session_id}_{p}",
                )

        rem_100 = 1000 - sum(
            st.session_state[f"score_100_{session_id}_{p}"] for p in first_three
        )
        st.session_state[f"score_100_{session_id}_{last_one}"] = rem_100

        with col2:
            st.metric(
                label=f"{last_one}（自動計算）",
                value=f"{rem_100}",
                delta=f"{rem_100 * 100:,} 点",
                delta_color="off",
            )
    else:
        col1, col2 = st.columns(2)
        for i, p in enumerate(players):
            target_col = col1 if i % 2 == 0 else col2
            with target_col:
                st.number_input(
                    p,
                    min_value=-200,
                    max_value=2000,
                    step=1,
                    key=f"score_100_{session_id}_{p}",
                )

    scores_100 = {
        p: st.session_state[f"score_100_{session_id}_{p}"] for p in players
    }
    scores = {p: v * 100 for p, v in scores_100.items()}
    total_100 = sum(scores_100.values())
    diff_100 = 1000 - total_100

    if total_100 == 1000:
        st.success(f"現在合計：{total_100}（100,000点 OK）")
    else:
        st.error(f"現在合計：{total_100}（1000まであと {diff_100:+d}）")

    # 箱下判定
    tobi_player = next((p for p, s in scores.items() if s < 0), None)
    attacker = None
    if tobi_player:
        st.warning(f"{tobi_player} が箱下（{scores[tobi_player]}点）です")
        attacker = st.selectbox(
            "飛ばしたプレイヤー",
            [p for p in players if p != tobi_player],
        )

    # 順位確定（同点はグループ内だけ選択で並び替え）
    sorted_players = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    rank_order = [p for p, _ in sorted_players]

    score_groups = {}
    for p, s in scores.items():
        score_groups.setdefault(s, []).append(p)

    for s, members in score_groups.items():
        if len(members) >= 2:
            st.warning(f"{s}点（{s // 100}）で同点があります。上位から順に選んでください。")
            chosen_order = st.multiselect(
                f"{s}点の順位（上から順）",
                members,
                default=members,
                key=f"tie_order_{session_id}_{s}",
            )
            ordered_group = chosen_order + [m for m in members if m not in chosen_order]
            indices = sorted(rank_order.index(m) for m in members)
            for idx, m in zip(indices, ordered_group):
                rank_order[idx] = m

    if st.button("半荘を保存", type="primary", use_container_width=True):
        total = sum(scores.values())
        if total != 100000:
            st.error(f"合計点数が {total} 点です（100,000点にしてください）")
        else:
            game_id, round_no = create_game(session_id)
            results = calc_points(scores, rank_order, attacker)
            for row in results:
                save_game_result(
                    game_id,
                    row["player"],
                    row["score"],
                    row["rank"],
                    row["point"],
                )
            clear_all_caches()
            set_flash("success", f"{round_no}回戦を保存しました")
            st.rerun()

    st.divider()
    st.subheader("成績表")

    rows = cached_session_results(session_id)
    if rows:
        df = pd.DataFrame(rows, columns=["回戦", "プレイヤー", "pt"])
        table = df.pivot(index="回戦", columns="プレイヤー", values="pt").fillna(0)
        table = table.astype(int)
        table.loc["合計"] = table.sum()
        st.dataframe(table, use_container_width=True)
    else:
        st.caption("まだ半荘結果がありません。")

    st.subheader("今日のトータル")
    totals = cached_daily_total(session_id)
    if totals:
        cols = st.columns(len(totals))
        for col, (player, pt) in zip(cols, totals):
            col.metric(player, f"{pt:+.0f}pt")

    st.divider()
    st.subheader("半荘削除")
    games = cached_games(session_id)
    if games:
        game_dict = {f"{round_no}回戦": gid for gid, round_no in games}
        target = st.selectbox("削除する半荘", list(game_dict.keys()))
        confirm_del = st.checkbox("削除内容を確認しました", key="confirm_delete_game")
        if st.button("削除実行", disabled=not confirm_del):
            delete_game(game_dict[target])
            clear_all_caches()
            set_flash("info", f"{target} を削除しました")
            st.rerun()


# ------------------------
# 和了登録
# ------------------------
elif page == "和了登録":
    st.header("和了登録")

    special_yaku = ["役牌", "ドラ", "赤ドラ", "裏ドラ"]
    all_players = cached_players()

    if not all_players:
        st.warning("先にプレイヤーを登録してください")
        st.stop()

    # 対局日が登録されていれば、最新の対局日のメンバー（4人）を優先候補にする
    sessions = cached_sessions()
    session_players = []
    if sessions:
        latest_session_id = sessions[0][0]
        session_players = cached_session_players(latest_session_id)

    candidate_players = session_players if len(session_players) == 4 else all_players

    if "pending_win" not in st.session_state:
        st.session_state.pending_win = None

    # --- 確認画面 ---
    if st.session_state.pending_win is not None:
        pending = st.session_state.pending_win
        st.warning("これでいいですか？内容を確認してください。")

        st.markdown(f"**和了者:** {pending['player']}")
        if pending["win_type"] == "ツモ":
            st.markdown("**和了方法:** ツモ（自摸）")
        else:
            st.markdown(f"**和了方法:** ロン（放銃：**{pending['loser']}**）")

        st.markdown("**選んだ役:**")
        for yaku_name, cnt in pending["selected"].items():
            if yaku_name in special_yaku:
                st.write(f"- {yaku_name} × {cnt}")
            else:
                st.write(f"- {yaku_name}")

        col_ok, col_back = st.columns(2)
        with col_ok:
            if st.button("はい、登録する", type="primary", use_container_width=True):
                call_save_win(
                    pending["player"],
                    pending["selected"],
                    win_type=pending["win_type"],
                    loser=pending["loser"],
                )
                clear_all_caches()
                for k in list(st.session_state.keys()):
                    if k.startswith("yaku_chk_"):
                        st.session_state[k] = False
                    elif k.startswith("yaku_cnt_"):
                        st.session_state[k] = 1
                st.session_state.pending_win = None
                set_flash("success", "和了を登録しました！")
                st.rerun()

        with col_back:
            if st.button("修正する", use_container_width=True):
                st.session_state.pending_win = None
                st.rerun()

    # --- 入力画面 ---
    else:
        player = st.selectbox("和了したプレイヤー", candidate_players)

        # デフォルトは「ツモ」
        win_type = st.segmented_control(
            "和了方法",
            ["ツモ", "ロン"],
            default="ツモ",
        )
        if not win_type:
            win_type = "ツモ"

        loser = None
        if win_type == "ロン":
            other_players = [p for p in candidate_players if p != player]
            if not other_players:
                st.error("放銃者を選択できる他のプレイヤーがいません")
            else:
                loser = st.segmented_control(
                    "放銃したプレイヤー（残り3人）",
                    other_players,
                    default=other_players[0],
                )
                if not loser:
                    loser = other_players[0]

        st.divider()
        selected = {}

        categories = list(yaku_df["カテゴリ"].unique())
        for idx_cat, category in enumerate(categories):
            with st.expander(category, expanded=(idx_cat == 0)):
                target = yaku_df[yaku_df["カテゴリ"] == category]
                col1, col2 = st.columns(2)
                for i, (_, row) in enumerate(target.iterrows()):
                    name = row["役名"]
                    target_col = col1 if i % 2 == 0 else col2
                    chk_key = f"yaku_chk_{category}_{name}"
                    checked = target_col.checkbox(name, key=chk_key)
                    if checked:
                        if name in special_yaku:
                            cnt = target_col.number_input(
                                f"{name}の数",
                                min_value=1,
                                value=1,
                                step=1,
                                key=f"yaku_cnt_{name}",
                            )
                            selected[name] = cnt
                        else:
                            selected[name] = 1

        if selected:
            yaku_summary = "、".join(
                f"{k}×{v}" if k in special_yaku else k for k, v in selected.items()
            )
            detail_text = "ツモ" if win_type == "ツモ" else f"ロン（放銃：{loser}）"
            st.info(f"【{player} / {detail_text}】 {yaku_summary}")

        if st.button("和了登録へ進む", type="primary", use_container_width=True):
            if not selected:
                st.error("役を選択してください")
            elif win_type == "ロン" and not loser:
                st.error("放銃したプレイヤーを選択してください")
            else:
                st.session_state.pending_win = {
                    "player": player,
                    "win_type": win_type,
                    "loser": loser,
                    "selected": selected,
                }
                st.rerun()


# ------------------------
# 分析
# ------------------------
elif page == "分析":
    players = cached_players()
    if not players:
        st.stop()

    player = st.selectbox("プレイヤー", players)

    total_win = get_total_wins(player)
    game_stats = get_player_stats(player)

    game_count = game_stats[0] or 0
    avg_rank = game_stats[1] or 0
    top_count = game_stats[2] or 0
    last_count = game_stats[3] or 0
    total_point = game_stats[4] or 0

    col1, col2, col3 = st.columns(3)
    col1.metric("総和了数", total_win)
    col2.metric("累計ポイント", f"{total_point:+.0f}")
    col3.metric("平均順位", f"{avg_rank:.2f}")

    if game_count > 0:
        top_rate = (top_count / game_count) * 100
        last_rate = (last_count / game_count) * 100
    else:
        top_rate = 0
        last_rate = 0

    col4, col5 = st.columns(2)
    col4.metric("トップ率", f"{top_rate:.1f}%")
    col5.metric("ラス率", f"{last_rate:.1f}%")

    st.divider()
    st.subheader(f"{player} の役ランキング")
    stats = get_yaku_stats(player)
    if stats:
        yaku_table = pd.DataFrame(stats, columns=["役名", "回数"])
        st.dataframe(yaku_table, hide_index=True, use_container_width=True)
    else:
        st.caption("和了データがありません。")

    st.divider()
    st.subheader("最近の半荘")
    history = get_game_history(player)
    if history:
        hist_table = pd.DataFrame(history, columns=["日付/回戦", "素点", "順位", "pt"])
        st.dataframe(hist_table, hide_index=True, use_container_width=True)
    else:
        st.caption("半荘履歴がありません。")