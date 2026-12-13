import io

import altair as alt
import pandas as pd
import streamlit as st


def render_analysis_page(ctx: dict):
    active_book = ctx["active_book"]
    today_str = ctx["today_str"]
    sessions = ctx["sessions"]
    all_data = ctx["all_data"]
    default_book_name = ctx["default_book_name"]
    analyze_play_style_with_ai = ctx["analyze_play_style_with_ai"]
    clear_sheets_except_header = ctx["clear_sheets_except_header"]
    compute_form_streaks_and_mvp = ctx["compute_form_streaks_and_mvp"]
    extract_high_score_wins = ctx["extract_high_score_wins"]
    build_session_review_payload = ctx["build_session_review_payload"]
    list_available_spreadsheets = ctx["list_available_spreadsheets"]
    fetch_all_sheets_data = ctx["fetch_all_sheets_data"]
    parse_wide_daily_summary_excel = ctx["parse_wide_daily_summary_excel"]
    save_daily_summaries_batch = ctx["save_daily_summaries_batch"]
    build_excel_backup = ctx["build_excel_backup"]
    parse_players = ctx["parse_players"]
    get_filtered_game_ids = ctx["get_filtered_game_ids"]
    parse_daily_point_matrix = ctx["parse_daily_point_matrix"]
    parse_games_detail_for_session_ids = ctx["parse_games_detail_for_session_ids"]
    parse_all_player_stats_extended = ctx["parse_all_player_stats_extended"]
    parse_cumulative_pt_trend = ctx["parse_cumulative_pt_trend"]
    parse_head_to_head = ctx["parse_head_to_head"]
    build_style_win_summary = ctx["build_style_win_summary"]
    parse_win_detail_stats = ctx["parse_win_detail_stats"]
    parse_yaku_stats = ctx["parse_yaku_stats"]
    parse_deal_in_matrix = ctx["parse_deal_in_matrix"]
    clear_all_caches = ctx["clear_all_caches"]
    set_flash = ctx["set_flash"]

    st.header("闘牌データ分析")

    players = parse_players(all_data)
    if not players:
        st.warning("プレイヤーが登録されていません。")
        st.stop()

    main_tab_results, main_tab_yaku, main_tab_manage = st.tabs(
        ["対戦結果（ポイント）", "和了・役分析", "データ管理"]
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

        st.subheader("🔥 直近調子・連勝/連敗・月間MVP")
        form_info = compute_form_streaks_and_mvp(all_data, players, recent_n=5)
        if form_info["mvp_player"]:
            mvp_p = form_info["mvp_player"]
            mvp_m = form_info["mvp_month"]
            mvp_pt = form_info["mvp_pt"]
            mvp_firsts = form_info["mvp_firsts"]
            st.success(
                f"🏆 **月間MVP（{mvp_m}）：{mvp_p}**（月間 {mvp_pt:+.0f}pt ／ 1着 {mvp_firsts}回）"
            )
        else:
            st.caption("月間MVPを表示するための半荘データがまだありません。")

        form_df = pd.DataFrame(form_info["table_rows"])
        if not form_df.empty:
            st.dataframe(form_df, hide_index=True, width="stretch")

        st.divider()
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
            x_order = [str(idx) for idx in trend_df.index]
            plot_source = trend_df.copy()
            plot_source.index = pd.Index(x_order, name="半荘")
            melted = (
                plot_source.reset_index()
                .melt(id_vars="半荘", var_name="プレイヤー", value_name="累計pt")
            )
            melted["半荘"] = melted["半荘"].astype(str)
            melted["プレイヤー"] = melted["プレイヤー"].astype(str)

            chart = (
                alt.Chart(melted)
                .mark_line(point=True)
                .encode(
                    x=alt.X(
                        "半荘:N",
                        sort=x_order,
                        title="半荘",
                        axis=alt.Axis(labelAngle=-45),
                    ),
                    y=alt.Y("累計pt:Q", title="累計pt"),
                    color=alt.Color("プレイヤー:N", title="プレイヤー"),
                    tooltip=["半荘:N", "プレイヤー:N", "累計pt:Q"],
                )
                .properties(height=320)
                .interactive()
            )
            st.altair_chart(chart, use_container_width=True)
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
        st.subheader("🤖 AI分析（打ち方傾向・対局日振り返り）")

        ai_mode_choice = st.segmented_control(
            "AI分析モード",
            ["打ち方・勝率の傾向", "対局日の振り返り"],
            default="打ち方・勝率の傾向",
            key="ai_analysis_mode_ctrl",
        )
        if not ai_mode_choice:
            ai_mode_choice = "打ち方・勝率の傾向"

        if ai_mode_choice == "対局日の振り返り":
            if sessions:
                session_map = {f"{d} (ID:{sid})": sid for sid, d in sessions}
                target_day_label = st.selectbox(
                    "振り返る対局日を選択",
                    list(session_map.keys()),
                    key="ai_review_session_select",
                )
                target_sid = session_map[target_day_label]
                review_rows, review_extra = build_session_review_payload(
                    all_data, players, target_sid, target_day_label
                )
                with st.expander("AIに渡す対局日データを確認", expanded=False):
                    st.dataframe(
                        pd.DataFrame(review_rows),
                        hide_index=True,
                        width="stretch",
                    )

                ai_result_key = (
                    f"ai_session_review_{active_book}_{target_day_label}"
                )
                if st.button(
                    "📝 この対局日の振り返りレポートをAI作成",
                    type="primary",
                    width="stretch",
                    key="run_ai_session_review_btn",
                ):
                    gemini_key = st.secrets.get("GEMINI_API_KEY", "")
                    with st.spinner("対局日の振り返りレポートを作成中..."):
                        analysis_md, used_ai = analyze_play_style_with_ai(
                            review_rows,
                            scope_label=target_day_label,
                            api_key=gemini_key,
                            mode="session_review",
                            extra_context=review_extra,
                        )
                        st.session_state[ai_result_key] = (analysis_md, used_ai)

                if ai_result_key in st.session_state:
                    saved_md, saved_used_ai = st.session_state[ai_result_key]
                    if saved_used_ai:
                        st.success(f"対局日振り返り完了（{target_day_label}）")
                    st.markdown(saved_md)
            else:
                st.caption("振り返り対象の対局日がまだありません。")
        else:
            st.caption(
                "門前/鳴き・ツモ/ロン・ドラ平均などの打ち方指標と、1着率・平均順位・累計ptの傾向を分析します。"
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

            ai_result_key = (
                f"ai_style_analysis_{active_book}_{selected_scope}"
            )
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
                        mode="style",
                    )
                    st.session_state[ai_result_key] = (analysis_md, used_ai)

            if ai_result_key in st.session_state:
                saved_md, saved_used_ai = st.session_state[ai_result_key]
                if saved_used_ai:
                    st.success(f"AI分析完了（対象: {selected_scope}）")
                st.markdown(saved_md)

    with main_tab_yaku:
        st.subheader("✨ 役満・高打点ハイライト（満貫以上 / 5翻〜）")
        high_wins = extract_high_score_wins(all_data, min_han=5)
        if high_wins:
            st.dataframe(
                pd.DataFrame(high_wins), hide_index=True, width="stretch"
            )
        else:
            st.caption(
                "5翻（満貫）以上または役満の和了データがまだありません。"
            )

        st.divider()
        filter_options = {"全期間（通算）": None} | {
            f"{d} (ID:{sid})": sid for sid, d in sessions
        }
        selected_filter_label = st.selectbox(
            "集計対象（和了・役）", list(filter_options.keys())
        )
        filter_session_id = filter_options[selected_filter_label]

        sub_personal, sub_matrix = st.tabs(
            ["個人和了・役", "放銃相性・全体"]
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

    with main_tab_manage:
        st.subheader("接続先スプレッドシートの選択")
        st.caption(
            f"現在接続中：**{active_book}**（Googleドライブでコピー・作成したブックをサービスアカウントと共有し、こちらから切り替えられます）"
        )

        available_books = list_available_spreadsheets()
        book_titles = [b["title"] for b in available_books]
        if default_book_name not in book_titles:
            book_titles = [default_book_name] + book_titles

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
                placeholder="例：麻雀戦績DB_2027年1月 または https://docs.google.com/spreadsheets/d/...",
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
        st.subheader("🧹 1行目だけ残してデータクリア（管理者パスワード限定）")
        st.caption(
            "コピー作成した新しいブックに切り替えたあと、2行目以降の過去データだけをまとめて消去するときに使います。"
        )
        st.warning(
            f"⚠️ 対象：**{active_book}** の全シート（1行目の見出しは残ります）。元に戻せないため、必ず今クリアしたいブックに切り替わっているか確認してください。"
        )

        admin_pw_secret = str(
            st.secrets.get("ADMIN_CLEAR_PASSWORD", "")
        ).strip()
        if not admin_pw_secret:
            st.error(
                "安全のため、`st.secrets[\"ADMIN_CLEAR_PASSWORD\"]` が設定されるまでクリア機能は無効化されています。"
            )
        else:
            entered_pw = st.text_input(
                "管理者パスワード",
                type="password",
                key="clear_book_admin_password",
            )
            confirm_clear_all = st.checkbox(
                f"「{active_book}」の2行目以降をクリアすることを確認しました",
                key="confirm_clear_book_data",
            )
            is_pw_matched = entered_pw == admin_pw_secret

            if st.button(
                "🧹 1行目を除いてデータをクリアする",
                type="secondary",
                width="stretch",
                disabled=not (confirm_clear_all and is_pw_matched),
                key="clear_book_except_header_btn",
            ):
                try:
                    with st.spinner("2行目以降をクリア中..."):
                        cleared = clear_sheets_except_header(active_book)
                        st.session_state.pop("confirm_clear_book_data", None)
                        st.session_state.pop(
                            "clear_book_admin_password", None
                        )
                        clear_all_caches()
                        set_flash(
                            "success",
                            f"「{active_book}」の1行目を残してクリアしました（対象: {', '.join(cleared)}）",
                        )
                        st.rerun()
                except Exception as clear_err:
                    st.error(f"クリア処理に失敗しました。\n詳細: {clear_err}")

            if confirm_clear_all and not is_pw_matched:
                st.caption(
                    "※ 管理者パスワードが一致すると実行ボタンが有効になります。"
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
                    "未登録のプレイヤー名が含まれています（先に「雀士登録」へ追加すると成績表の列にも表示されます）："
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