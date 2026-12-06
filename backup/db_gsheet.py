from datetime import datetime
import gspread
from oauth2client.service_account import ServiceAccountCredentials
import streamlit as st

scope = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# google_key.json の代わりに Streamlit の Secrets から読み込む
creds_dict = dict(st.secrets["gcp_service_account"])
creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, scope)

client = gspread.authorize(creds)

book = client.open("麻雀戦績DB")

players_ws = book.worksheet("players")
sessions_ws = book.worksheet("sessions")
session_players_ws = book.worksheet("session_players")
games_ws = book.worksheet("games")
game_results_ws = book.worksheet("game_results")
win_events_ws = book.worksheet("win_events")
win_yaku_ws = book.worksheet("win_yaku")


def init_db():
    pass


def add_player(name):
    rows = players_ws.col_values(1)
    if name not in rows:
        players_ws.append_row([name])


def get_players():
    rows = players_ws.get_all_values()
    return [r[0] for r in rows[1:] if r and r[0]]


def get_next_session_id():
    rows = sessions_ws.get_all_values()
    if len(rows) <= 1:
        return 1
    ids = [int(r[0]) for r in rows[1:] if r and r[0].isdigit()]
    return (max(ids) + 1) if ids else 1


def create_session(play_date):
    rows = sessions_ws.get_all_values()
    for r in rows[1:]:
        if len(r) >= 2 and r[1] == play_date:
            return
    sessions_ws.append_row([get_next_session_id(), play_date])


def get_sessions():
    rows = sessions_ws.get_all_values()
    result = []
    for r in rows[1:]:
        if len(r) >= 2 and r[0] and r[1]:
            result.append((int(r[0]), r[1]))
    return sorted(result, key=lambda x: x[1], reverse=True)


def add_session_players(session_id, players):
    rows = session_players_ws.get_all_values()
    header = rows[0] if rows else ["session_id", "player"]
    keep = [header]

    for r in rows[1:]:
        if len(r) >= 2 and r[0] and int(r[0]) != session_id:
            keep.append(r)

    session_players_ws.clear()
    session_players_ws.append_rows(keep)

    if players:
        session_players_ws.append_rows([[session_id, p] for p in players])


def get_session_players(session_id):
    rows = session_players_ws.get_all_values()
    return [
        r[1]
        for r in rows[1:]
        if len(r) >= 2 and r[0] and int(r[0]) == session_id
    ]


def get_next_game_id():
    rows = games_ws.get_all_values()
    if len(rows) <= 1:
        return 1
    ids = [int(r[0]) for r in rows[1:] if r and r[0].isdigit()]
    return (max(ids) + 1) if ids else 1


def create_game(session_id):
    rows = games_ws.get_all_values()
    game_id = get_next_game_id()
    round_no = (
        len([r for r in rows[1:] if len(r) >= 2 and r[1] and int(r[1]) == session_id])
        + 1
    )
    games_ws.append_row([game_id, session_id, round_no])
    return game_id, round_no


def save_game_result(game_id, player_name, score, rank, point):
    game_results_ws.append_row([game_id, player_name, score, rank, point])


def delete_game(game_id):
    target_id = int(game_id)

    # games シートから削除
    g_rows = games_ws.get_all_values()
    if g_rows:
        g_header = g_rows[0]
        g_keep = [
            r
            for r in g_rows[1:]
            if not (r and r[0].isdigit() and int(r[0]) == target_id)
        ]
        games_ws.clear()
        games_ws.append_rows([g_header] + g_keep)

    # game_results シートから削除
    r_rows = game_results_ws.get_all_values()
    if r_rows:
        r_header = r_rows[0]
        r_keep = [
            r
            for r in r_rows[1:]
            if not (r and r[0].isdigit() and int(r[0]) == target_id)
        ]
        game_results_ws.clear()
        game_results_ws.append_rows([r_header] + r_keep)


def get_session_results(session_id):
    game_rows = games_ws.get_all_values()
    result_rows = game_results_ws.get_all_values()

    session_game_round = {}
    for g in game_rows[1:]:
        if len(g) >= 3 and g[0] and g[1] and int(g[1]) == session_id:
            session_game_round[int(g[0])] = int(g[2])

    results = []
    for r in result_rows[1:]:
        if len(r) >= 5 and r[0]:
            gid = int(r[0])
            if gid in session_game_round:
                results.append((session_game_round[gid], r[1], float(r[4])))

    return sorted(results, key=lambda x: x[0])


def get_total_wins(player):
    rows = win_events_ws.get_all_values()
    count = 0
    for r in rows[1:]:
        if len(r) >= 2 and r[1] == player:
            count += 1
    return count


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


def calc_points(scores, rank_order=None, attacker=None):
    UMA = [20, 10, -10, -20]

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
        base = (adjusted_score - 30000) / 1000
        point = int(base) + UMA[rank - 1]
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
            row["point"] -= 10
            tobi_player = row["player"]

    if tobi_player and attacker:
        for row in results:
            if row["player"] == attacker:
                row["point"] += 10

    results.sort(key=lambda x: x["rank"])
    return results


def get_daily_total(session_id):
    game_rows = games_ws.get_all_values()
    result_rows = game_results_ws.get_all_values()

    game_ids = [
        int(g[0])
        for g in game_rows[1:]
        if len(g) >= 2 and g[0] and g[1] and int(g[1]) == session_id
    ]

    totals = {}
    for r in result_rows[1:]:
        if len(r) >= 5 and r[0]:
            gid = int(r[0])
            if gid in game_ids:
                player = r[1]
                point = float(r[4])
                totals[player] = totals.get(player, 0) + point

    return sorted(totals.items(), key=lambda x: x[1], reverse=True)


def get_next_win_id():
    rows = win_events_ws.get_all_values()
    if len(rows) <= 1:
        return 1
    ids = [int(r[0]) for r in rows[1:] if r and r[0].isdigit()]
    return (max(ids) + 1) if ids else 1


def save_win(player, yaku_data, win_type="ツモ", loser=None):
    win_id = get_next_win_id()
    loser_value = loser if (win_type == "ロン" and loser) else ""

    win_events_ws.append_row(
        [
            win_id,
            player,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            win_type,
            loser_value,
        ]
    )

    for yaku, cnt in yaku_data.items():
        win_yaku_ws.append_row([win_id, yaku, cnt])


def get_player_stats(player):
    rows = game_results_ws.get_all_values()

    count = 0
    rank_sum = 0
    first_count = 0
    fourth_count = 0
    total_pt = 0

    for r in rows[1:]:
        if len(r) < 5 or r[1] != player:
            continue

        count += 1
        rank = int(r[3])
        pt = float(r[4])

        rank_sum += rank
        total_pt += pt

        if rank == 1:
            first_count += 1
        if rank == 4:
            fourth_count += 1

    avg_rank = (rank_sum / count) if count > 0 else 0

    return (count, avg_rank, first_count, fourth_count, total_pt)


def get_yaku_stats(player):
    event_rows = win_events_ws.get_all_values()
    yaku_rows = win_yaku_ws.get_all_values()

    target_ids = {
        r[0] for r in event_rows[1:] if len(r) >= 2 and r[1] == player
    }

    result = {}
    for r in yaku_rows[1:]:
        if len(r) < 3 or r[0] not in target_ids:
            continue
        result[r[1]] = result.get(r[1], 0) + int(r[2])

    return sorted(result.items(), key=lambda x: x[1], reverse=True)


def get_game_history(player):
    rows = game_results_ws.get_all_values()

    result = []
    for r in reversed(rows[1:]):
        if len(r) >= 5 and r[1] == player:
            result.append((r[1], int(r[2]), int(r[3]), float(r[4])))

    return result[:20]


def get_games(session_id):
    rows = games_ws.get_all_values()

    result = []
    for r in rows[1:]:
        if len(r) >= 3 and r[0] and r[1] and r[2] and int(r[1]) == session_id:
            result.append((int(r[0]), int(r[2])))

    return sorted(result, key=lambda x: x[1])