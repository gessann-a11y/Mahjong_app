import streamlit as st

from db_gsheet import *
from master_loader import load_yaku_master

from datetime import date

# 初期化
init_db()

yaku_df = load_yaku_master()


st.set_page_config(
    page_title="麻雀役分析",
    layout="centered"
)

st.title("🀄 麻雀役分析")

MENU_PAGES = [
    "プレイヤー管理",
    "対局日管理",
    "半荘登録",
    "和了登録",
    "分析"
]

# サイドバーではなく画面上部に横並びで表示（スマホでも画面を塞がない）
page = st.segmented_control(
    "メニュー",
    MENU_PAGES,
    default=MENU_PAGES[0]
)

if not page:
    page = MENU_PAGES[0]


# ------------------------
# プレイヤー管理
# ------------------------

if page == "プレイヤー管理":

    st.header("プレイヤー管理")

    player_name = st.text_input(
        "プレイヤー名"
    )

    if st.button("追加"):

        if player_name:

            add_player(player_name)

            st.success(
                "追加しました"
            )

    st.subheader(
        "登録済みプレイヤー"
    )

    for p in get_players():

        st.write(p)


# ------------------------
# 対局日管理
# ------------------------

elif page == "対局日管理":

    st.header("対局日管理")

    today = str(date.today())

    st.info(f"今日の対局日: {today}")

    create_session(today)

    sessions = get_sessions()

    if sessions:

        labels = {
            d: sid
            for sid, d in sessions
        }

        selected_date = st.selectbox(
            "対局日",
            list(labels.keys())
        )

        session_id = labels[
            selected_date
        ]

        players = get_players()

        members = st.multiselect(
            "参加者",
            players,
            default=get_session_players(
                session_id
            )
        )

        if st.button("参加者保存"):

            add_session_players(
                session_id,
                members
            )

            st.success(
                "保存しました"
            )


# ------------------------
# 半荘登録
# ------------------------

elif page == "半荘登録":

    sessions = get_sessions()

    if not sessions:

        st.warning(
            "先に対局日を作成してください"
        )

        st.stop()

    labels = {
        d: sid
        for sid, d in sessions
    }

    selected_date = st.selectbox(
        "対局日",
        list(labels.keys())
    )

    session_id = labels[
        selected_date
    ]

    players = get_session_players(
        session_id
    )

    if len(players) != 4:

        st.warning(
            "参加者を4人登録してください"
        )

        st.stop()

    st.subheader(
        "半荘結果"
    )

    scores = {}

    col1, col2 = st.columns(2)

    for i, p in enumerate(players):

        target_col = (
            col1 if i % 2 == 0
            else col2
        )

        with target_col:

            scores[p] = (
                st.number_input(
                    p,
                    min_value=-100,
                    value=250,
                    step=1,
                    key=f"score_{p}"
                )
                * 100
            )

    total_100 = sum(scores.values()) // 100

    if total_100 == 1000:
        st.success(f"現在合計：{total_100}")
    else:
        st.error(f"現在合計：{total_100}")

    tobi_player = None

    for player, score in scores.items():

        if score < 0:

            tobi_player = player
            break

    attacker = None

    if tobi_player:

        st.warning(
            f"{tobi_player} が箱下です"
        )

        attacker = st.selectbox(
            "飛ばしたプレイヤー",
            [
                p
                for p in players
                if p != tobi_player
            ]
        )

    rank_order = None

    sorted_players = sorted(
        scores.items(),
        key=lambda x: x[1],
        reverse=True
    )

    rank_order = [
        p[0]
        for p in sorted_players
    ]

    score_groups = {}

    for player, score in scores.items():

        score_groups.setdefault(
            score,
            []
        ).append(player)
        
    for score, members in score_groups.items():

        if len(members) == 2:

            st.warning(
                f"{score}点で同点があります"
            )

            upper = st.radio(
                f"{score}点の上位者",
                members,
                key=f"tie_{score}"
            )

            lower = [
                p
                for p in members
                if p != upper
            ][0]

            idx1 = rank_order.index(upper)
            idx2 = rank_order.index(lower)

            rank_order[idx1], rank_order[idx2] = (
                rank_order[idx2],
                rank_order[idx1]
            )

    if st.button("半荘保存"):

        total = sum(
            scores.values()
        )

        if total != 100000:

            st.error(
                f"合計点数が {total} 点です"
            )

        else:

            game_id, round_no = create_game(
                session_id
            )

            results = calc_points(
                scores,
                rank_order,
                attacker
            )
            
            for row in results:

                save_game_result(
                    game_id,
                    row["player"],
                    row["score"],
                    row["rank"],
                    row["point"]
                )

            st.success(
                f"{round_no}回戦を保存しました"
            )

            st.subheader(
                "今回の結果"
            )

            for row in results:

                st.write(
                    f"{row['rank']}位 "
                    f"{row['player']} "
                    f"{row['point']}pt"
                )

    st.divider()

    st.subheader("成績表")

    import pandas as pd

    rows = get_session_results(
        session_id
    )

    if rows:

        df = pd.DataFrame(
            rows,
            columns=[
                "回戦",
                "プレイヤー",
                "pt"
            ]
        )

        table = df.pivot(
            index="回戦",
            columns="プレイヤー",
            values="pt"
        )

        table = table.astype(int)

        table.loc["合計"] = table.sum()

        st.table(table)

    st.subheader(
        "今日のトータル"
    )

    totals = get_daily_total(
        session_id
    )

    for player, pt in totals:

        st.write(
            f"{player} : {pt:+.0f}pt"
        )


    st.divider()

    st.subheader("半荘削除")

    games = get_games(session_id)

    if games:

        game_dict = {
            f"{round_no}回戦": gid
            for gid, round_no in games
        }

        target = st.selectbox(
            "削除する半荘",
            list(game_dict.keys())
        )

        if st.button("削除実行"):

            delete_game(
                game_dict[target]
            )

            st.success(
                "削除しました"
            )

            st.rerun()
    

# ------------------------
# 和了登録
# ------------------------

elif page == "和了登録":

    st.header("和了登録")

    special_yaku = [
        "役牌",
        "ドラ",
        "赤ドラ",
        "裏ドラ"
    ]

    players = get_players()

    if not players:

        st.warning(
            "先にプレイヤーを登録してください"
        )

        st.stop()

    # 確認待ちデータ（未確認時は None）
    if "pending_win" not in st.session_state:
        st.session_state.pending_win = None

    # 確認画面の表示中
    if st.session_state.pending_win is not None:

        pending = st.session_state.pending_win

        st.warning("これでいいですか？内容を確認してください。")

        st.markdown(f"**プレイヤー:** {pending['player']}")

        st.markdown("**選んだ役:**")
        for yaku_name, cnt in pending["selected"].items():
            if yaku_name in special_yaku:
                st.write(f"- {yaku_name} × {cnt}")
            else:
                st.write(f"- {yaku_name}")

        col_ok, col_back = st.columns(2)

        with col_ok:
            if st.button("はい、登録する", type="primary", use_container_width=True):
                save_win(
                    pending["player"],
                    pending["selected"]
                )
                st.session_state.pending_win = None
                st.success("登録完了しました！")

        with col_back:
            if st.button("修正する", use_container_width=True):
                st.session_state.pending_win = None
                st.rerun()

    # 通常の入力画面
    else:

        player = st.selectbox(
            "プレイヤー",
            players
        )

        selected = {}

        for category in yaku_df["カテゴリ"].unique():

            st.subheader(category)

            target = yaku_df[
                yaku_df["カテゴリ"] == category
            ]

            col1, col2 = st.columns(2)

            for i, (_, row) in enumerate(
                target.iterrows()
            ):

                name = row["役名"]

                target_col = (
                    col1 if i % 2 == 0
                    else col2
                )

                checked = target_col.checkbox(
                    name,
                    key=f"{category}_{name}"
                )

                if checked:

                    if name in special_yaku:

                        cnt = target_col.number_input(
                            f"{name}の数",
                            min_value=1,
                            value=1,
                            step=1,
                            key=f"cnt_{name}"
                        )

                        selected[name] = cnt

                    else:

                        selected[name] = 1

        if st.button("和了登録", type="primary", use_container_width=True):

            if not selected:

                st.error(
                    "役を選択してください"
                )

            else:

                st.session_state.pending_win = {
                    "player": player,
                    "selected": selected
                }
                st.rerun()


# ------------------------
# 分析
# ------------------------

elif page == "分析":

    players = get_players()

    if not players:
        st.stop()

    player = st.selectbox(
        "プレイヤー",
        players
    )

    total_win = get_total_wins(
        player
    )

    game_stats = get_player_stats(
        player
    )

    game_count = game_stats[0] or 0
    avg_rank = game_stats[1] or 0
    top_count = game_stats[2] or 0
    last_count = game_stats[3] or 0
    total_point = game_stats[4] or 0

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "総和了数",
        total_win
    )

    col2.metric(
        "累計ポイント",
        f"{total_point:+.0f}"
    )

    col3.metric(
        "平均順位",
        f"{avg_rank:.2f}"
    )

    if game_count > 0:

        top_rate = (
            top_count
            / game_count
            * 100
        )

        last_rate = (
            last_count
            / game_count
            * 100
        )

    else:

        top_rate = 0
        last_rate = 0

    col4, col5 = st.columns(2)

    col4.metric(
        "トップ率",
        f"{top_rate:.1f}%"
    )

    col5.metric(
        "ラス率",
        f"{last_rate:.1f}%"
    )

    st.divider()

    st.subheader(
        f"{player}の役ランキング"
    )

    stats = get_yaku_stats(
        player
    )

    for yaku, count in stats:

        st.write(
            f"{yaku} : {count}回"
        )

    st.divider()

    st.subheader(
        "最近の半荘"
    )

    for row in get_game_history(
        player
    ):

        st.write(
            f"{row[2]}位 "
            f"{row[0]} "
            f"{row[1]}点 "
            f"{row[3]:+.0f}pt"
        )

