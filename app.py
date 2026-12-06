from datetime import date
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

DORA_YAKU = ["ドラ", "赤ドラ", "裏ドラ"]
SPECIAL_YAKU = ["役牌", "ドラ", "赤ドラ", "裏ドラ"]
QUICK_YAKU_CANDIDATES = [
    "立直",
    "リーチ",
    "門前清自摸和",
    "ツモ",
    "断么九",
    "タンヤオ",
    "平和",
    "ピンフ",
    "役牌",
    "ドラ",
    "赤ドラ",
    "裏ドラ",
]


# ------------------------
# 一括キャッシュ・通知ヘルパー
# ------------------------
@st.cache_data(ttl=120)
def cached_yaku_master():
    return load_yaku_master()


@st.cache_data(ttl=60)
def cached_all_data():
    """全シートのデータを1回のバッチ読み込みでキャッシュ"""
    return fetch_all_sheets_data()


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


yaku_df = cached_yaku_master()
all_data = cached_all_data()

# 画面上部に横並びメニュー（スマホでも画面を塞がない）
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

    today = str(date.today())
    st.info(f"今日の対局日: {today}")

    if st.button("今日の対局日を作成 / 更新", use_container_width=True):
        create_session(today)
        clear_all_caches()
        set_flash("success", f"{today} の対局日を用意しました")
        st.rerun()

    sessions = parse_sessions(all_data)
    if sessions:
        session_options = {f"{d} (ID:{sid})": sid for sid, d in sessions}
        selected_label = st.selectbox("対局日を選択", list(session_options.keys()))
        session_id = session_options[selected_label]

        players = parse_players(all_data)
        current_members = parse_session_players(all_data, session_id)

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
    sessions = parse_sessions(all_data)
    if not sessions:
        st.warning("先に対局日を作成してください")
        st.stop()

    session_options = {f"{d} (ID:{sid})": sid for sid, d in sessions}
    selected_label = st.selectbox("対局日", list(session_options.keys()))
    session_id = session_options[selected_label]

    players = parse_session_players(all_data, session_id)
    if len(players) != 4:
        st.warning("「対局日管理」で参加者を4人登録してください")
        st.stop()

    st.subheader("半荘結果")
    st.caption(
        f"100点単位で入力（250 ＝ 25,000点、合計 1000）／ ウマ: {DEFAULT_UMA} ／ 返し: {RETURN_SCORE} ／ 飛び: ±{TOBI_PENALTY}pt"
    )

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

        if rem_100 < -100 or rem_100 > 1200:
            st.warning(
                f"{last_one} の自動計算値が {rem_100}（{rem_100 * 100:,}点）です。入力値を確認してください。"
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
        st.warning(f"{tobi_player} が箱下（{scores[tobi_player]:,}点）です")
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
            st.warning(f"{s:,}点（{s // 100}）で同点があります。上位から順に選んでください。")
            chosen_order = st.multiselect(
                f"{s:,}点の順位（上から順）",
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
            st.error(f"合計点数が {total:,} 点です（100,000点にしてください）")
        else:
            game_id, round_no = create_game(session_id)
            results = calc_points(scores, rank_order, attacker)
            save_game_results_batch(game_id, results)
            clear_all_caches()
            set_flash("success", f"{round_no}回戦を保存しました")
            st.rerun()

    st.divider()
    st.subheader("成績表")

    rows = parse_session_results(all_data, session_id)
    if rows:
        df = pd.DataFrame(rows, columns=["回戦", "プレイヤー", "pt"])
        table = df.pivot(index="回戦", columns="プレイヤー", values="pt").fillna(0)
        table = table.astype(int)
        table.loc["合計"] = table.sum()
        st.dataframe(table, use_container_width=True)
    else:
        st.caption("まだ半荘結果がありません。")

    st.subheader("今日のトータル")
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
        target = st.selectbox("削除する半荘", list(game_dict.keys()))
        confirm_del = st.checkbox("削除内容を確認しました", key="confirm_delete_game")
        if st.button("削除実行", disabled=not confirm_del):
            delete_game(game_dict[target])
            clear_all_caches()
            st.session_state.confirm_delete_game = False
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

    sessions = parse_sessions(all_data)
    session_id = None
    session_players = []
    if sessions:
        session_options = {"記録しない（通算扱い）": None} | {
            f"{d} (ID:{sid})": sid for sid, d in sessions
        }
        selected_ses_label = st.selectbox("紐づける対局日", list(session_options.keys()))
        session_id = session_options[selected_ses_label]
        if session_id is not None:
            session_players = parse_session_players(all_data, session_id)

    candidate_players = session_players if len(session_players) == 4 else all_players

    if "pending_win" not in st.session_state:
        st.session_state.pending_win = None
    if "submitting_win" not in st.session_state:
        st.session_state.submitting_win = False

    # --- 確認画面 ---
    if st.session_state.pending_win is not None:
        pending = st.session_state.pending_win
        st.warning("これでいいですか？内容を確認してください。")

        st.markdown(f"**和了者:** {pending['player']}")
        st.markdown(f"**手牌状態:** {pending['hand_type']}")
        if pending["win_type"] == "ツモ":
            st.markdown("**和了方法:** ツモ（自摸）")
        else:
            st.markdown(f"**和了方法:** ロン（放銃：**{pending['loser']}**）")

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
                use_container_width=True,
                disabled=st.session_state.submitting_win,
            ):
                st.session_state.submitting_win = True
                try:
                    save_win(
                        pending["player"],
                        pending["selected"],
                        win_type=pending["win_type"],
                        loser=pending["loser"],
                        session_id=pending["session_id"],
                        hand_type=pending["hand_type"],
                    )
                    clear_all_caches()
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
                    st.session_state.pending_win = None
                    set_flash("success", "和了を登録しました！")
                finally:
                    st.session_state.submitting_win = False
                st.rerun()

        with col_back:
            if st.button("修正する", use_container_width=True):
                st.session_state.pending_win = None
                st.rerun()

    # --- 入力画面 ---
    else:
        player = st.selectbox("和了したプレイヤー", candidate_players)

        col_wt, col_ht = st.columns(2)
        with col_wt:
            win_type = st.segmented_control(
                "和了方法",
                ["ツモ", "ロン"],
                default="ツモ",
            )
            if not win_type:
                win_type = "ツモ"

        with col_ht:
            hand_type = st.segmented_control(
                "門前 / 鳴き",
                ["門前", "鳴き"],
                default="門前",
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
                    "放銃したプレイヤー（残り3人）",
                    other_players,
                    default=other_players[0],
                )
                if not loser:
                    loser = other_players[0]

        st.divider()
        selected = {}

        # --- ドラ・赤ドラ・裏ドラ専用エリア（必ず3種類識別して選べる） ---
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

        # --- よく使う役（ドラ系は上の専用枠に分離） ---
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
                    checked = target_col.checkbox(name, key=chk_key)
                    if checked:
                        if name in SPECIAL_YAKU:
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
                f"{k}×{v}" if k in SPECIAL_YAKU else k for k, v in selected.items()
            )
            detail_text = "ツモ" if win_type == "ツモ" else f"ロン（放銃：{loser}）"
            st.info(f"【{player} / {hand_type} / {detail_text}】 {yaku_summary}")

        if st.button("和了登録へ進む", type="primary", use_container_width=True):
            # ドラのみでの和了を防止（役が1つ以上選ばれているか確認）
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
                }
                st.rerun()

    # --- 直近の和了一覧＆取り消し ---
    st.divider()
    st.subheader("直近の和了履歴（取り消し可）")
    recent_wins = parse_recent_wins(all_data, limit=10, session_id=session_id)
    if recent_wins:
        for w in recent_wins:
            y_text = "、".join(
                f"{yn}×{yc}" if yn in SPECIAL_YAKU else yn for yn, yc in w["yaku_list"]
            )
            method_text = (
                "ツモ" if w["win_type"] == "ツモ" else f"ロン（放銃：{w['loser']}）"
            )
            c1, c2 = st.columns([4, 1])
            with c1:
                st.write(
                    f"**{w['player']}**（{w['hand_type']}・{method_text}）— {y_text}"
                )
                st.caption(w["timestamp"])
            with c2:
                if st.button("取消", key=f"del_win_{w['win_id']}"):
                    delete_win(w["win_id"])
                    clear_all_caches()
                    set_flash("info", f"{w['player']} の和了を取り消しました")
                    st.rerun()
    else:
        st.caption("該当する和了履歴はありません。")


# ------------------------
# 分析
# ------------------------
elif page == "分析":
    st.header("分析")

    players = parse_players(all_data)
    if not players:
        st.warning("プレイヤーが登録されていません。")
        st.stop()

    sessions = parse_sessions(all_data)
    filter_options = {"全期間（通算）": None} | {
        f"{d} (ID:{sid})": sid for sid, d in sessions
    }
    selected_filter_label = st.selectbox("集計対象", list(filter_options.keys()))
    filter_session_id = filter_options[selected_filter_label]

    tab_personal, tab_compare, tab_trend_matrix, tab_backup = st.tabs(
        ["個人分析", "全プレイヤー比較", "推移・放銃相性", "データ管理"]
    )

    # --- タブ1: 個人分析 ---
    with tab_personal:
        player = st.selectbox("プレイヤー", players, key="analysis_player")

        game_stats = parse_player_stats(all_data, player, session_id=filter_session_id)
        win_details = parse_win_detail_stats(all_data, player, session_id=filter_session_id)

        game_count = game_stats[0] or 0
        avg_rank = game_stats[1] or 0
        top_count = game_stats[2] or 0
        last_count = game_stats[3] or 0
        total_point = game_stats[4] or 0

        col1, col2, col3 = st.columns(3)
        col1.metric("半荘数", game_count)
        col2.metric("累計ポイント", f"{total_point:+.0f}")
        col3.metric("平均順位", f"{avg_rank:.2f}")

        if game_count > 0:
            top_rate = (top_count / game_count) * 100
            last_rate = (last_count / game_count) * 100
        else:
            top_rate = 0.0
            last_rate = 0.0

        col4, col5, col6 = st.columns(3)
        col4.metric("トップ率", f"{top_rate:.1f}%")
        col5.metric("ラス率", f"{last_rate:.1f}%")
        col6.metric("総和了数", win_details["total_wins"])

        st.subheader("和了・手牌・放銃の内訳")
        w1, w2, w3, w4 = st.columns(4)
        w1.metric("ツモ / ロン", f"{win_details['tsumo_count']} / {win_details['ron_count']}")
        w2.metric("ツモ率", f"{win_details['tsumo_rate']:.1f}%")
        w3.metric("門前 / 鳴き", f"{win_details['menzen_count']} / {win_details['furo_count']}")
        w4.metric("鳴き率 / 放銃", f"{win_details['furo_rate']:.1f}% / {win_details['deal_in_count']}回")

        if win_details["deal_in_by_winner"]:
            st.caption(
                "放銃相手の内訳："
                + "、".join(
                    f"{who}へ{cnt}回" for who, cnt in win_details["deal_in_by_winner"]
                )
            )

        st.divider()
        stats = parse_yaku_stats(all_data, player, session_id=filter_session_id)
        stats_dict = dict(stats)

        st.subheader(f"{player} のドラ獲得内訳")
        d1, d2, d3 = st.columns(3)
        d1.metric("ドラ", f"{stats_dict.get('ドラ', 0)}枚")
        d2.metric("赤ドラ", f"{stats_dict.get('赤ドラ', 0)}枚")
        d3.metric("裏ドラ", f"{stats_dict.get('裏ドラ', 0)}枚")

        st.subheader(f"{player} の役ランキング")
        if stats:
            yaku_table = pd.DataFrame(stats, columns=["役名", "回数/枚数"])
            st.dataframe(yaku_table, hide_index=True, use_container_width=True)
        else:
            st.caption("和了データがありません。")

        st.divider()
        st.subheader("最近の半荘")
        history = parse_game_history(
            all_data, player, session_id=filter_session_id, limit=20
        )
        if history:
            hist_table = pd.DataFrame(history, columns=["対局/回戦", "素点", "順位", "pt"])
            st.dataframe(hist_table, hide_index=True, use_container_width=True)
        else:
            st.caption("半荘履歴がありません。")

    # --- タブ2: 全プレイヤー比較 ---
    with tab_compare:
        st.subheader("全プレイヤー横並び比較")
        comp_rows = []
        for p in players:
            g_cnt, a_rnk, t_cnt, l_cnt, tot_pt = parse_player_stats(
                all_data, p, session_id=filter_session_id
            )
            w_det = parse_win_detail_stats(all_data, p, session_id=filter_session_id)
            comp_rows.append(
                {
                    "プレイヤー": p,
                    "半荘": g_cnt,
                    "累計pt": round(tot_pt),
                    "平均順位": round(a_rnk, 2) if g_cnt > 0 else 0.0,
                    "トップ率(%)": round((t_cnt / g_cnt * 100), 1) if g_cnt > 0 else 0.0,
                    "ラス率(%)": round((l_cnt / g_cnt * 100), 1) if g_cnt > 0 else 0.0,
                    "和了": w_det["total_wins"],
                    "ツモ率(%)": round(w_det["tsumo_rate"], 1),
                    "鳴き率(%)": round(w_det["furo_rate"], 1),
                    "放銃": w_det["deal_in_count"],
                }
            )

        comp_df = pd.DataFrame(comp_rows).sort_values(by="累計pt", ascending=False)
        st.dataframe(comp_df, hide_index=True, use_container_width=True)

        if not comp_df.empty:
            st.subheader("累計ポイント比較")
            chart_df = comp_df.set_index("プレイヤー")[["累計pt"]]
            st.bar_chart(chart_df)

    # --- タブ3: 累計pt推移・放銃相性マトリクス ---
    with tab_trend_matrix:
        st.subheader("累計ポイント推移")
        trend_df = parse_cumulative_pt_trend(
            all_data, players, session_id=filter_session_id
        )
        if not trend_df.empty and len(trend_df) > 1:
            st.line_chart(trend_df)
        else:
            st.caption("推移を表示するための半荘データがまだありません。")

        st.divider()
        st.subheader("放銃相性マトリクス（誰が誰に振り込んだか）")
        st.caption("行（縦）：放銃した人 ／ 列（横）：和了した人")
        matrix_df = parse_deal_in_matrix(
            all_data, players, session_id=filter_session_id
        )
        if not matrix_df.empty and matrix_df["放銃合計"].sum() > 0:
            st.dataframe(matrix_df, use_container_width=True)
        else:
            st.caption("ロン和了のデータがまだありません。")

    # --- タブ4: バックアップ・手動更新 ---
    with tab_backup:
        st.subheader("データのバックアップ・最新化")
        st.caption("全7シート（プレイヤー・対局・半荘結果・和了・役履歴）をExcel形式でダウンロードできます。")

        excel_bytes = build_excel_backup(all_data)
        st.download_button(
            label="📥 全戦績データをExcelでダウンロード",
            data=excel_bytes,
            file_name=f"mahjong_backup_{date.today()}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )

        st.divider()
        if st.button("🔄 スプレッドシートから最新データを再取得", use_container_width=True):
            clear_all_caches()
            set_flash("info", "最新データを読み込みました")
            st.rerun()