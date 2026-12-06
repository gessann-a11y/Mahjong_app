from datetime import datetime
import io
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
]

scope = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


@st.cache_resource
def get_gspread_client():
    creds_dict = dict(st.secrets["gcp_service_account"])
    creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, scope)
    return gspread.authorize(creds)


def list_available_spreadsheets() -> list[dict]:
    """サービスアカウントからアクセス可能なスプレッドシート一覧を返す"""
    client = get_gspread_client()
    try:
        books = client.openall()
    except Exception:
        return []
    items = []
    for b in books:
        items.append(
            {
                "title": b.title,
                "id": b.id,
                "url": f"https://docs.google.com/spreadsheets/d/{b.id}",
            }
        )
    return items


def _extract_spreadsheet_id(target: str) -> str | None:
    if not target:
        return None
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", target.strip())
    if m:
        return m.group(1)
    return None


def open_target_book(book_target: str | None = None):
    client = get_gspread_client()
    target = (book_target or "").strip() or DEFAULT_BOOK_NAME
    sheet_id = _extract_spreadsheet_id(target)
    if sheet_id:
        return client.open_by_key(sheet_id)
    return client.open(target)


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


# ------------------------
# 全シート一括取得（API制限対策）
# ------------------------
def fetch_all_sheets_data(book_target: str | None = None):
    ws_map = get_worksheets(book_target)
    return {name: ws_map[name].get_all_values() for name in REQUIRED_SHEETS}


def build_excel_backup(all_data):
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
# 書き込み・削除系（book_target を受け取れるように拡張）
# ------------------------
def add_player(name, book_target: str | None = None):
    ws = get_worksheets(book_target)["players"]
    rows = ws.col_values(1)
    if name not in rows:
        ws.append_row([name])


def get_next_session_id(book_target: str | None = None):
    ws = get_worksheets(book_target)["sessions"]
    rows = ws.get_all_values()
    if len(rows) <= 1:
        return 1
    ids = [int(r[0]) for r in rows[1:] if r and r[0].isdigit()]
    return (max(ids) + 1) if ids else 1


def create_session(play_date, book_target: str | None = None):
    ws = get_worksheets(book_target)["sessions"]
    rows = ws.get_all_values()
    for r in rows[1:]:
        if len(r) >= 2 and r[1] == play_date:
            return
    ws.append_row([get_next_session_id(book_target), play_date])


def add_session_players(session_id, players, book_target: str | None = None):
    ws = get_worksheets(book_target)["session_players"]
    rows = ws.get_all_values()
    header = rows[0] if rows else ["session_id", "player"]
    keep = [header]

    for r in rows[1:]:
        if len(r) >= 2 and r[0] and int(r[0]) != session_id:
            keep.append(r)

    for p in players:
        keep.append([session_id, p])

    ws.clear()
    ws.append_rows(keep)


def get_next_game_id(book_target: str | None = None):
    ws = get_worksheets(book_target)["games"]
    rows = ws.get_all_values()
    if len(rows) <= 1:
        return 1
    ids = [int(r[0]) for r in rows[1:] if r and r[0].isdigit()]
    return (max(ids) + 1) if ids else 1


def create_game(session_id, book_target: str | None = None):
    ws = get_worksheets(book_target)["games"]
    rows = ws.get_all_values()
    game_id = get_next_game_id(book_target)
    round_no = (
        len(
            [
                r
                for r in rows[1:]
                if len(r) >= 2 and r[1] and int(r[1]) == session_id
            ]
        )
        + 1
    )
    ws.append_row([game_id, session_id, round_no])
    return game_id, round_no


def save_game_results_batch(game_id, results, book_target: str | None = None):
    ws = get_worksheets(book_target)["game_results"]
    rows = [
        [game_id, row["player"], row["score"], row["rank"], row["point"]]
        for row in results
    ]
    ws.append_rows(rows)


def delete_game(game_id, book_target: str | None = None):
    target_id = int(game_id)
    ws_map = get_worksheets(book_target)

    g_ws = ws_map["games"]
    g_rows = g_ws.get_all_values()
    if g_rows:
        g_header = g_rows[0]
        g_keep = [
            r
            for r in g_rows[1:]
            if not (r and r[0].isdigit() and int(r[0]) == target_id)
        ]
        g_ws.clear()
        g_ws.append_rows([g_header] + g_keep)

    r_ws = ws_map["game_results"]
    r_rows = r_ws.get_all_values()
    if r_rows:
        r_header = r_rows[0]
        r_keep = [
            r
            for r in r_rows[1:]
            if not (r and r[0].isdigit() and int(r[0]) == target_id)
        ]
        r_ws.clear()
        r_ws.append_rows([r_header] + r_keep)


def get_next_win_id(book_target: str | None = None):
    ws = get_worksheets(book_target)["win_events"]
    rows = ws.get_all_values()
    if len(rows) <= 1:
        return 1
    ids = [int(r[0]) for r in rows[1:] if r and r[0].isdigit()]
    return (max(ids) + 1) if ids else 1


def save_win(
    player,
    yaku_data,
    win_type="ツモ",
    loser=None,
    session_id=None,
    hand_type="門前",
    book_target: str | None = None,
):
    ws_map = get_worksheets(book_target)
    win_id = get_next_win_id(book_target)
    loser_value = loser if (win_type == "ロン" and loser) else ""
    sid_value = session_id if session_id is not None else ""
    hand_value = hand_type if hand_type in ("門前", "鳴き") else "門前"

    ws_map["win_events"].append_row(
        [
            win_id,
            player,
            now_jst_str(),
            win_type,
            loser_value,
            sid_value,
            hand_value,
        ]
    )

    if yaku_data:
        ws_map["win_yaku"].append_rows(
            [[win_id, yaku, cnt] for yaku, cnt in yaku_data.items()]
        )


def delete_win(win_id, book_target: str | None = None):
    target_id = str(win_id)
    ws_map = get_worksheets(book_target)

    e_ws = ws_map["win_events"]
    e_rows = e_ws.get_all_values()
    if e_rows:
        e_header = e_rows[0]
        e_keep = [r for r in e_rows[1:] if not (r and str(r[0]) == target_id)]
        e_ws.clear()
        e_ws.append_rows([e_header] + e_keep)

    y_ws = ws_map["win_yaku"]
    y_rows = y_ws.get_all_values()
    if y_rows:
        y_header = y_rows[0]
        y_keep = [r for r in y_rows[1:] if not (r and str(r[0]) == target_id)]
        y_ws.clear()
        y_ws.append_rows([y_header] + y_keep)


# ------------------------
# ポイント計算ロジック
# ------------------------
def mahjong_round(value):
    if value >= 0:
        integer = int(value)
        decimal = value - integer
        if decimal >= 0.6:
            return integer + 1
        return integer
    else:
        abs_value = abs(value)
        integer = int(abs_value)
        decimal = abs_value - integer
        if decimal >= 0.6:
            return -(integer + 1)
        return -integer


def calc_points(scores, rank_order=None, attacker=None, uma=None):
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

    tobi_player = None
    for row in results:
        if row["score"] < 0:
            row["point"] -= TOBI_PENALTY
            tobi_player = row["player"]

    if tobi_player and attacker:
        for row in results:
            if row["player"] == attacker:
                row["point"] += TOBI_PENALTY

    results.sort(key=lambda x: x["rank"])
    return results


# ------------------------
# メモリ上データからの抽出・分析関数
# ------------------------
def parse_players(all_data):
    rows = all_data.get("players", [])
    return [r[0] for r in rows[1:] if r and r[0]]


def parse_sessions(all_data):
    rows = all_data.get("sessions", [])
    result = []
    for r in rows[1:]:
        if len(r) >= 2 and r[0] and r[1]:
            result.append((int(r[0]), r[1]))
    return sorted(result, key=lambda x: (x[1], x[0]), reverse=True)


def parse_session_players(all_data, session_id):
    rows = all_data.get("session_players", [])
    return [
        r[1]
        for r in rows[1:]
        if len(r) >= 2 and r[0] and int(r[0]) == session_id
    ]


def parse_games(all_data, session_id):
    rows = all_data.get("games", [])
    result = []
    for r in rows[1:]:
        if len(r) >= 3 and r[0] and r[1] and r[2] and int(r[1]) == session_id:
            result.append((int(r[0]), int(r[2])))
    return sorted(result, key=lambda x: x[1])


def parse_session_results(all_data, session_id):
    game_rows = all_data.get("games", [])
    result_rows = all_data.get("game_results", [])

    session_game_round = {
        int(g[0]): int(g[2])
        for g in game_rows[1:]
        if len(g) >= 3 and g[0] and g[1] and int(g[1]) == session_id
    }

    results = []
    for r in result_rows[1:]:
        if len(r) >= 5 and r[0]:
            gid = int(r[0])
            if gid in session_game_round:
                results.append((session_game_round[gid], r[1], float(r[4])))

    return sorted(results, key=lambda x: x[0])


def parse_daily_total(all_data, session_id):
    game_rows = all_data.get("games", [])
    result_rows = all_data.get("game_results", [])

    game_ids = {
        int(g[0])
        for g in game_rows[1:]
        if len(g) >= 2 and g[0] and g[1] and int(g[1]) == session_id
    }

    totals = {}
    for r in result_rows[1:]:
        if len(r) >= 5 and r[0]:
            gid = int(r[0])
            if gid in game_ids:
                player = r[1]
                point = float(r[4])
                totals[player] = totals.get(player, 0) + point

    return sorted(totals.items(), key=lambda x: x[1], reverse=True)


def get_filtered_game_ids(
    all_data, session_id=None, recent_n_games=None, date_from=None, date_to=None
):
    game_rows = all_data.get("games", [])
    session_rows = all_data.get("sessions", [])

    sid_to_date = {
        int(s[0]): s[1] for s in session_rows[1:] if len(s) >= 2 and s[0] and s[1]
    }

    ordered = []
    for g in game_rows[1:]:
        if len(g) >= 3 and g[0] and g[1]:
            gid = int(g[0])
            sid = int(g[1])
            d_str = sid_to_date.get(sid, "")
            if session_id is not None and sid != session_id:
                continue
            if date_from and d_str and d_str < date_from:
                continue
            if date_to and d_str and d_str > date_to:
                continue
            ordered.append((gid, sid, int(g[2]), d_str))

    ordered.sort(key=lambda x: (x[3], x[1], x[2], x[0]))
    if recent_n_games and recent_n_games > 0:
        ordered = ordered[-recent_n_games:]
    return [item[0] for item in ordered]


def parse_daily_point_matrix(all_data, players, allowed_game_ids=None):
    session_rows = all_data.get("sessions", [])
    game_rows = all_data.get("games", [])
    result_rows = all_data.get("game_results", [])

    allowed_set = set(allowed_game_ids) if allowed_game_ids is not None else None

    sessions_by_date = {}
    for s in session_rows[1:]:
        if len(s) >= 2 and s[0] and s[1]:
            sid = int(s[0])
            d_str = s[1]
            sessions_by_date.setdefault(d_str, []).append(sid)

    game_to_sid = {}
    for g in game_rows[1:]:
        if len(g) >= 2 and g[0] and g[1]:
            gid = int(g[0])
            if allowed_set is None or gid in allowed_set:
                game_to_sid[gid] = int(g[1])

    pt_by_sid = {}
    for r in result_rows[1:]:
        if len(r) >= 5 and r[0]:
            gid = int(r[0])
            sid = game_to_sid.get(gid)
            if sid is not None:
                p = r[1]
                pt = float(r[4])
                pt_by_sid.setdefault(sid, {})
                pt_by_sid[sid][p] = pt_by_sid[sid].get(p, 0.0) + pt

    sorted_dates = sorted(sessions_by_date.keys(), reverse=True)
    records = []
    session_id_by_label = {}

    for d_str in sorted_dates:
        sids = sessions_by_date[d_str]
        if allowed_set is not None and not any(sid in pt_by_sid for sid in sids):
            continue
        label = d_str if len(sids) == 1 else f"{d_str} (計{len(sids)}枠)"
        session_id_by_label[label] = sids

        row_dict = {"対戦日": label}
        for p in players:
            val = sum(pt_by_sid.get(sid, {}).get(p, 0.0) for sid in sids)
            row_dict[p] = round(val)
        records.append(row_dict)

    if not records:
        return pd.DataFrame(), session_id_by_label

    df = pd.DataFrame(records).set_index("対戦日")
    df.loc["合計"] = df.sum().round().astype(int)
    return df, session_id_by_label


def parse_games_detail_for_session_ids(all_data, session_ids):
    sid_set = set(session_ids)
    game_rows = all_data.get("games", [])
    result_rows = all_data.get("game_results", [])

    game_info = {}
    for g in game_rows[1:]:
        if len(g) >= 3 and g[0] and g[1] and g[2]:
            sid = int(g[1])
            if sid in sid_set:
                game_info[int(g[0])] = (sid, int(g[2]))

    if not game_info:
        return pd.DataFrame()

    sorted_gids = sorted(
        game_info.keys(), key=lambda gid: (game_info[gid][0], game_info[gid][1])
    )
    gid_to_label = {}
    multi_session = len(sid_set) > 1
    for gid in sorted_gids:
        sid, round_no = game_info[gid]
        gid_to_label[gid] = (
            f"枠{sid}-{round_no}回戦" if multi_session else f"{round_no}回戦"
        )

    records = []
    player_order = []
    for r in result_rows[1:]:
        if len(r) >= 5 and r[0]:
            gid = int(r[0])
            if gid in gid_to_label:
                p = r[1]
                if p not in player_order:
                    player_order.append(p)
                records.append(
                    {
                        "回戦": gid_to_label[gid],
                        "プレイヤー": p,
                        "pt": round(float(r[4])),
                    }
                )

    if not records:
        return pd.DataFrame()

    df = pd.DataFrame(records)
    ordered_labels = [
        gid_to_label[gid]
        for gid in sorted_gids
        if gid
        in {
            int(r[0])
            for r in result_rows[1:]
            if len(r) >= 5 and r[0]
        }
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
        if len(r) >= 3 and r[0]:
            wid = str(r[0])
            yaku_by_win.setdefault(wid, []).append((r[1], int(r[2])))

    items = []
    for r in reversed(event_rows[1:]):
        if len(r) < 2 or not r[0]:
            continue
        wid = str(r[0])
        w_player = r[1]
        ts = r[2] if len(r) >= 3 else ""
        w_type = r[3] if len(r) >= 4 and r[3] else "ツモ"
        loser = r[4] if len(r) >= 5 and r[4] else ""
        row_sid = r[5] if len(r) >= 6 and r[5] else ""
        hand_type = r[6] if len(r) >= 7 and r[6] else "門前"

        if session_id is not None and str(row_sid) != str(session_id):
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
                "yaku_list": yaku_by_win.get(wid, []),
            }
        )
        if len(items) >= limit:
            break

    return items


def _session_game_id_set(all_data, session_id):
    game_rows = all_data.get("games", [])
    return {
        int(g[0])
        for g in game_rows[1:]
        if len(g) >= 2 and g[0] and g[1] and int(g[1]) == session_id
    }


def parse_player_stats_extended(all_data, player, allowed_game_ids=None):
    rows = all_data.get("game_results", [])
    allowed_set = set(allowed_game_ids) if allowed_game_ids is not None else None

    # 半荘ごとの飛ばし元特定用
    game_players = {}
    for r in rows[1:]:
        if len(r) >= 5 and r[0]:
            gid = int(r[0])
            if allowed_set is not None and gid not in allowed_set:
                continue
            game_players.setdefault(gid, []).append(
                (r[1], float(r[2]), int(r[3]), float(r[4]))
            )

    count = 0
    rank_sum = 0
    rank_counts = {1: 0, 2: 0, 3: 0, 4: 0}
    tobi_count = 0
    tobashi_count = 0
    total_pt = 0.0
    max_pt = None
    max_score = None

    for gid, entries in game_players.items():
        tobi_names = [p for p, sc, _, _ in entries if sc < 0]
        top_player = min(entries, key=lambda x: x[2])[0] if entries else None

        for p, sc, rk, pt in entries:
            if p != player:
                continue
            count += 1
            rank_sum += rk
            rank_counts[rk] = rank_counts.get(rk, 0) + 1
            total_pt += pt
            if max_pt is None or pt > max_pt:
                max_pt = pt
            if max_score is None or sc > max_score:
                max_score = sc
            if sc < 0:
                tobi_count += 1
            if tobi_names and top_player == player:
                tobashi_count += len(tobi_names)

    avg_rank = (rank_sum / count) if count > 0 else 0.0
    return {
        "games": count,
        "avg_rank": avg_rank,
        "first_count": rank_counts.get(1, 0),
        "second_count": rank_counts.get(2, 0),
        "third_count": rank_counts.get(3, 0),
        "fourth_count": rank_counts.get(4, 0),
        "total_pt": total_pt,
        "max_pt": max_pt if max_pt is not None else 0.0,
        "max_score": int(max_score) if max_score is not None else 0,
        "tobi_count": tobi_count,
        "tobashi_count": tobashi_count,
    }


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
        if len(r) >= 5 and r[0]:
            gid = int(r[0])
            if allowed_set is not None and gid not in allowed_set:
                continue
            by_game.setdefault(gid, {})[r[1]] = float(r[4])

    pt_diff_matrix = {a: {b: 0.0 for b in players} for a in players}
    match_cnt_matrix = {a: {b: 0 for b in players} for a in players}

    for gid, p_map in by_game.items():
        present = [p for p in players if p in p_map]
        for i, a in enumerate(present):
            for b in present[i + 1 :]:
                diff = p_map[a] - p_map[b]
                pt_diff_matrix[a][b] += diff
                pt_diff_matrix[b][a] -= diff
                match_cnt_matrix[a][b] += 1
                match_cnt_matrix[b][a] += 1

    diff_df = pd.DataFrame.from_dict(pt_diff_matrix, orient="index").round().astype(int)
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
            row_sid = r[5] if len(r) >= 6 else ""
            if str(row_sid) != str(session_id):
                continue

        winner = r[1]
        win_type = r[3] if len(r) >= 4 and r[3] else "ツモ"
        loser = r[4] if len(r) >= 5 and r[4] else ""
        hand_type = r[6] if len(r) >= 7 and r[6] else "門前"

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
        if len(r) >= 2 and r[1] == player:
            if session_id is not None:
                row_sid = r[5] if len(r) >= 6 else ""
                if str(row_sid) != str(session_id):
                    continue
            target_ids.add(str(r[0]))

    result = {}
    for r in yaku_rows[1:]:
        if len(r) < 3 or str(r[0]) not in target_ids:
            continue
        result[r[1]] = result.get(r[1], 0) + int(r[2])

    return sorted(result.items(), key=lambda x: x[1], reverse=True)


def parse_deal_in_matrix(all_data, players, session_id=None):
    event_rows = all_data.get("win_events", [])
    matrix = {loser: {winner: 0 for winner in players} for loser in players}

    for r in event_rows[1:]:
        if len(r) < 5:
            continue
        if session_id is not None:
            row_sid = r[5] if len(r) >= 6 else ""
            if str(row_sid) != str(session_id):
                continue

        winner = r[1]
        win_type = r[3] if r[3] else "ツモ"
        loser = r[4] if r[4] else ""

        if win_type == "ロン" and loser in matrix and winner in matrix[loser]:
            matrix[loser][winner] += 1

    df = pd.DataFrame.from_dict(matrix, orient="index")
    if not df.empty:
        df.index.name = "放銃者 \\ 和了者"
        df["放銃合計"] = df.sum(axis=1)
    return df


def parse_cumulative_pt_trend(all_data, players, session_id=None, allowed_game_ids=None):
    game_rows = all_data.get("games", [])
    result_rows = all_data.get("game_results", [])
    session_rows = all_data.get("sessions", [])

    allowed_set = set(allowed_game_ids) if allowed_game_ids is not None else None
    session_dates = {
        str(s[0]): s[1] for s in session_rows[1:] if len(s) >= 2 and s[0]
    }

    ordered_games = []
    for g in game_rows[1:]:
        if len(g) >= 3 and g[0] and g[1]:
            gid = int(g[0])
            sid = int(g[1])
            if allowed_set is not None and gid not in allowed_set:
                continue
            if session_id is not None and sid != session_id:
                continue
            d_str = session_dates.get(str(sid), "")
            ordered_games.append((gid, f"#{gid} ({d_str} {g[2]}R)"))

    ordered_games.sort(key=lambda x: x[0])
    if not ordered_games:
        return pd.DataFrame()

    pt_by_game = {}
    for r in result_rows[1:]:
        if len(r) >= 5 and r[0]:
            gid = int(r[0])
            pt_by_game.setdefault(gid, {})[r[1]] = float(r[4])

    running = {p: 0.0 for p in players}
    records = []
    labels = []

    labels.append("開始")
    records.append(dict(running))

    for gid, label in ordered_games:
        game_pts = pt_by_game.get(gid, {})
        for p in players:
            running[p] += game_pts.get(p, 0.0)
        labels.append(label)
        records.append(dict(running))

    return pd.DataFrame(records, index=labels)