import pandas as pd

from db_gsheet import (
    _normalize_excel_date,
    _safe_float,
    _safe_int,
    parse_daily_summary_by_date,
)

DORA_NAMES = {"ドラ", "赤ドラ", "裏ドラ"}


def _normalize_yaku_name(raw_name: str) -> str:
    clean = str(raw_name or "").strip()
    if not clean:
        return ""
    if clean in DORA_NAMES:
        return "ドラ"
    return clean


def _calc_streaks_from_ranks(ranks: list[int]) -> dict:
    current_win_streak = 0
    current_last_streak = 0
    max_win_streak = 0
    max_last_streak = 0

    run_win = 0
    run_last = 0
    for rk in ranks:
        if rk == 1:
            run_win += 1
            run_last = 0
            if run_win > max_win_streak:
                max_win_streak = run_win
        elif rk == 4:
            run_last += 1
            run_win = 0
            if run_last > max_last_streak:
                max_last_streak = run_last
        else:
            run_win = 0
            run_last = 0

    for rk in reversed(ranks):
        if rk == 1 and current_last_streak == 0:
            current_win_streak += 1
        else:
            break

    for rk in reversed(ranks):
        if rk == 4 and current_win_streak == 0:
            current_last_streak += 1
        else:
            break

    return {
        "current_win_streak": current_win_streak,
        "current_last_streak": current_last_streak,
        "max_win_streak": max_win_streak,
        "max_last_streak": max_last_streak,
    }


def _estimate_win_points(
    han: int | None, fu: int | None, win_type: str = "ツモ"
) -> int:
    if han is None or han <= 0:
        return 0
    if han >= 13:
        return 32000
    if han >= 11:
        return 24000
    if han >= 8:
        return 16000
    if han >= 6:
        return 12000
    if han == 5:
        return 8000

    fu_val = fu if (fu is not None and fu > 0) else 30
    base = fu_val * (2 ** (han + 2))
    if base >= 2000:
        return 8000
    rounded_base = ((base + 99) // 100) * 100
    if win_type == "ロン":
        return ((rounded_base * 4) + 99) // 100 * 100
    return ((rounded_base * 4) + 99) // 100 * 100


def _format_streak_label(streak_info: dict) -> str:
    cur_w = streak_info.get("current_win_streak", 0)
    cur_l = streak_info.get("current_last_streak", 0)
    max_w = streak_info.get("max_win_streak", 0)
    max_l = streak_info.get("max_last_streak", 0)

    parts = []
    if cur_w >= 2:
        parts.append(f"現在{cur_w}連勝中")
    elif cur_w == 1:
        parts.append("直近1着")
    elif cur_l >= 2:
        parts.append(f"現在{cur_l}連ラス中")
    elif cur_l == 1:
        parts.append("直近4着")
    else:
        parts.append("直近2〜3着")

    parts.append(f"最大{max_w}連勝/最大{max_l}連ラス")
    return "（" + "・".join(parts) + "）" if len(parts) > 1 else parts[0]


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

    yaku_by_win: dict[str, dict[str, int]] = {}
    for r in yaku_rows[1:]:
        if len(r) >= 3 and r[0].strip():
            wid = r[0].strip()
            y_name = _normalize_yaku_name(r[1])
            if not y_name:
                continue
            cnt = _safe_int(r[2], 1) or 1
            win_y_map = yaku_by_win.setdefault(wid, {})
            win_y_map[y_name] = win_y_map.get(y_name, 0) + cnt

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
                "yaku_list": list(yaku_by_win.get(wid, {}).items()),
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
    rows = all_data.get("game_results", [])
    game_rows = all_data.get("games", [])
    session_rows = all_data.get("sessions", [])
    allowed_set = set(allowed_game_ids) if allowed_game_ids is not None else None

    sid_to_date = {}
    for s in session_rows[1:]:
        if len(s) >= 2:
            sid = _safe_int(s[0])
            if sid is not None and s[1].strip():
                sid_to_date[sid] = s[1].strip()

    game_order_key: dict[int, tuple[str, int, int, int]] = {}
    for g in game_rows[1:]:
        if len(g) >= 3:
            gid = _safe_int(g[0])
            sid = _safe_int(g[1])
            rnd = _safe_int(g[2], 0)
            if gid is not None and sid is not None:
                d_str = sid_to_date.get(sid, "")
                game_order_key[gid] = (d_str, sid, rnd, gid)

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
            "_ranks_ordered": [],
        }
        for p in players
    }

    sorted_gids = sorted(
        game_players.keys(),
        key=lambda g_id: game_order_key.get(g_id, ("", 0, 0, g_id)),
    )

    for gid in sorted_gids:
        entries = game_players[gid]
        tobi_names = [p for p, sc, _, _ in entries if sc < 0]
        top_player = min(entries, key=lambda x: x[2])[0] if entries else None

        for p, sc, rk, pt in entries:
            if p not in stats_map:
                continue
            st_item = stats_map[p]
            st_item["games"] += 1
            st_item["rank_sum"] += rk
            st_item["_ranks_ordered"].append(rk)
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
        streaks = _calc_streaks_from_ranks(item["_ranks_ordered"])
        tobi_rate = (item["tobi_count"] / g_cnt * 100) if g_cnt > 0 else 0.0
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
            "tobi_rate": round(tobi_rate, 1),
            "tobashi_count": item["tobashi_count"],
            "current_win_streak": streaks["current_win_streak"],
            "current_last_streak": streaks["current_last_streak"],
            "max_win_streak": streaks["max_win_streak"],
            "max_last_streak": streaks["max_last_streak"],
            "streak_label": _format_streak_label(streaks),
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
    max_han = None
    best_hand_label = ""
    best_est_pts = 0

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
        fu_val = _safe_int(r[7]) if len(r) >= 8 else None
        han_val = _safe_int(r[8]) if len(r) >= 9 else None

        if winner == player:
            if win_type == "ロン":
                ron_count += 1
            else:
                tsumo_count += 1

            if hand_type == "鳴き":
                furo_count += 1
            else:
                menzen_count += 1

            if han_val is not None and han_val > 0:
                if max_han is None or han_val > max_han:
                    max_han = han_val
                est_pts = _estimate_win_points(han_val, fu_val, win_type)
                if est_pts > best_est_pts:
                    best_est_pts = est_pts
                    fu_txt = f"{fu_val}符" if fu_val else ""
                    best_hand_label = (
                        f"{han_val}翻{fu_txt}({est_pts:,}点相当)"
                        if fu_txt
                        else f"{han_val}翻({est_pts:,}点相当)"
                    )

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
        "max_han": max_han,
        "best_est_pts": best_est_pts,
        "best_hand_label": best_hand_label or "—",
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

    result: dict[str, int] = {}
    for r in yaku_rows[1:]:
        if len(r) < 3 or r[0].strip() not in target_ids:
            continue
        y_name = _normalize_yaku_name(r[1])
        cnt = _safe_int(r[2], 1)
        if y_name and cnt is not None:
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
            ordered_games.append((d_str, sid, rnd, gid, f"#{gid} ({d_str} {rnd}R)"))

    ordered_games.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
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

    active_players = [
        p
        for p in players
        if any(p in pt_by_game.get(item[3], {}) for item in ordered_games)
    ]
    target_players = active_players if active_players else list(players)

    running = {p: 0.0 for p in target_players}
    records = [dict(running)]
    labels = ["開始"]

    for _, _, _, gid, label in ordered_games:
        game_pts = pt_by_game.get(gid, {})
        for p in target_players:
            running[p] += game_pts.get(p, 0.0)
        labels.append(label)
        records.append(dict(running))

    df = pd.DataFrame(records, index=labels)
    df.index.name = "半荘"
    return df


def build_style_win_summary(
    all_data,
    players,
    allowed_game_ids=None,
    include_daily_summary: bool = False,
) -> list[dict]:
    ext_stats = parse_all_player_stats_extended(
        all_data,
        players,
        allowed_game_ids=allowed_game_ids,
        include_daily_summary=include_daily_summary,
    )

    summary_rows = []
    for p in players:
        st_item = ext_stats[p]
        g_cnt = st_item["games"]
        wd = parse_win_detail_stats(all_data, p)
        yaku_list = parse_yaku_stats(all_data, p)
        yaku_map = dict(yaku_list)

        total_wins = wd["total_wins"]
        denom = max(total_wins, 1)
        dora_total = yaku_map.get("ドラ", 0)
        top_yaku = [
            f"{name}({cnt})"
            for name, cnt in yaku_list
            if name not in DORA_NAMES and name != "ドラ"
        ][:5]

        summary_rows.append(
            {
                "プレイヤー": p,
                "半荘数": g_cnt,
                "累計pt": round(st_item["total_pt"]),
                "平均順位": round(st_item["avg_rank"], 2) if g_cnt > 0 else 0.0,
                "1着率%": (
                    round(st_item["first_count"] / g_cnt * 100, 1)
                    if g_cnt > 0
                    else 0.0
                ),
                "4着率%": (
                    round(st_item["fourth_count"] / g_cnt * 100, 1)
                    if g_cnt > 0
                    else 0.0
                ),
                "飛び率%": st_item["tobi_rate"],
                "飛び賞回数": st_item["tobashi_count"],
                "最高素点": st_item["max_score"],
                "最高打点": wd["best_hand_label"],
                "連勝・連ラス流れ": st_item["streak_label"],
                "和了数": total_wins,
                "ツモ率%": round(wd["tsumo_rate"], 1),
                "鳴き率%": round(wd["furo_rate"], 1),
                "放銃数": wd["deal_in_count"],
                "平均ドラ枚数": round(dora_total / denom, 2),
                "主な役": "、".join(top_yaku),
            }
        )

    return summary_rows


def build_pregame_preview_payload(
    all_data,
    players,
    selected_players,
    allowed_game_ids=None,
    include_daily_summary: bool = True,
) -> tuple[list[dict], dict]:
    target_players = [p for p in (selected_players or []) if p in players]
    if not target_players:
        target_players = list(players)

    style_rows = build_style_win_summary(
        all_data,
        target_players,
        allowed_game_ids=allowed_game_ids,
        include_daily_summary=include_daily_summary,
    )

    h2h_pairs: list[dict] = []
    diff_df, cnt_df = parse_head_to_head(
        all_data, target_players, allowed_game_ids=allowed_game_ids
    )
    if not diff_df.empty and not cnt_df.empty:
        for i, a in enumerate(target_players):
            for b in target_players[i + 1 :]:
                if a in diff_df.index and b in diff_df.columns:
                    diff_val = int(diff_df.loc[a, b])
                    match_cnt = (
                        int(cnt_df.loc[a, b])
                        if (a in cnt_df.index and b in cnt_df.columns)
                        else 0
                    )
                    if match_cnt > 0:
                        leader = a if diff_val >= 0 else b
                        h2h_pairs.append(
                            {
                                "組み合わせ": f"{a} vs {b}",
                                "同卓半荘数": match_cnt,
                                "ポイント差": abs(diff_val),
                                "リード側": leader,
                                "詳細": f"{a}から見て{diff_val:+d}pt",
                            }
                        )
        h2h_pairs.sort(key=lambda x: x["ポイント差"], reverse=True)

    highlights_summary = [
        {
            "プレイヤー": row["プレイヤー"],
            "連勝・連ラス流れ": row["連勝・連ラス流れ"],
            "最高打点": row["最高打点"],
            "最高素点": row["最高素点"],
            "飛び率%": row["飛び率%"],
            "飛び賞回数": row["飛び賞回数"],
        }
        for row in style_rows
    ]

    extra_context = {
        "参加メンバー": target_players,
        "対戦相性（上位）": h2h_pairs[:6],
        "流れ・打点・飛び指標": highlights_summary,
    }
    return style_rows, extra_context