import streamlit as st
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from datetime import datetime

scope = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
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

def add_player(name):

    rows = players_ws.col_values(1)

    if name not in rows:

        players_ws.append_row(
            [name]
        )
        
def get_players():

    rows = players_ws.get_all_values()

    return [
        r[0]
        for r in rows[1:]
        if r
    ]

def get_next_session_id():

    rows = sessions_ws.get_all_values()

    if len(rows) <= 1:
        return 1

    return max(
        int(r[0])
        for r in rows[1:]
    ) + 1

def create_session(play_date):

    rows = sessions_ws.get_all_values()

    for r in rows[1:]:

        if r[1] == play_date:
            return

    sessions_ws.append_row(
        [
            get_next_session_id(),
            play_date
        ]
    )
    
def get_sessions():

    rows = sessions_ws.get_all_values()

    result = []

    for r in rows[1:]:

        result.append(
            (
                int(r[0]),
                r[1]
            )
        )

    return sorted(
        result,
        key=lambda x: x[1],
        reverse=True
    )

def add_session_players(
    session_id,
    players
):

    rows = session_players_ws.get_all_values()

    keep = [rows[0]]

    for r in rows[1:]:

        if int(r[0]) != session_id:

            keep.append(r)

    session_players_ws.clear()

    session_players_ws.append_rows(
        keep
    )

    for p in players:

        session_players_ws.append_row(
            [
                session_id,
                p
            ]
        )
        
def get_session_players(
    session_id
):

    rows = session_players_ws.get_all_values()

    return [

        r[1]

        for r in rows[1:]

        if int(r[0]) == session_id
    ]


def create_game(session_id):

    rows = games_ws.get_all_values()

    game_id = len(rows)

    round_no = len([
        r
        for r in rows[1:]
        if int(r[1]) == session_id
    ]) + 1

    games_ws.append_row(
        [
            game_id,
            session_id,
            round_no
        ]
    )

    return game_id, round_no
    
def save_game_result(
    game_id,
    player_name,
    score,
    rank,
    point
):

    game_results_ws.append_row(
        [
            game_id,
            player_name,
            score,
            rank,
            point
        ]
    )
    
def init_db():
    pass

def get_session_results(session_id):

    game_rows = games_ws.get_all_values()
    result_rows = game_results_ws.get_all_values()

    results = []

    for r in result_rows[1:]:

        game_id = int(r[0])

        round_no = None

        for g in game_rows[1:]:

            if int(g[0]) == game_id:

                round_no = int(g[2])

                if int(g[1]) == session_id:

                    results.append(
                        (
                            round_no,
                            r[1],
                            float(r[4])
                        )
                    )

                break

    return sorted(
        results,
        key=lambda x: x[0]
    )

def get_total_wins(player):

    rows = win_events_ws.get_all_values()

    count = 0

    for r in rows[1:]:

        if r[1] == player:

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
        
def calc_points(
    scores,
    rank_order=None,
    attacker=None
):

    UMA = [20, 10, -10, -20]

    if rank_order:

        items = [
            (player, scores[player])
            for player in rank_order
        ]

    else:

        items = sorted(
            scores.items(),
            key=lambda x: x[1],
            reverse=True
        )

    results = []

    total_other = 0

    for rank, (name, score) in enumerate(
        items,
        start=1
    ):

        if rank == 1:

            first_player = name
            first_score = score

            continue

        adjusted_score = (
            mahjong_round(score / 1000)
            * 1000
        )

        base = (
            adjusted_score - 30000
        ) / 1000

        point = (
            int(base)
            + UMA[rank - 1]
        )

        total_other += point

        results.append(
            {
                "player": name,
                "score": score,
                "rank": rank,
                "point": point
            }
        )

    first_point = -total_other

    results.append(
        {
            "player": first_player,
            "score": first_score,
            "rank": 1,
            "point": first_point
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

    results.sort(
        key=lambda x: x["rank"]
    )

    return results

def get_daily_total(session_id):

    game_rows = games_ws.get_all_values()
    result_rows = game_results_ws.get_all_values()

    game_ids = []

    for g in game_rows[1:]:

        if int(g[1]) == session_id:

            game_ids.append(int(g[0]))

    totals = {}

    for r in result_rows[1:]:

        game_id = int(r[0])

        if game_id in game_ids:

            player = r[1]

            point = float(r[4])

            totals[player] = totals.get(
                player,
                0
            ) + point

    return sorted(
        totals.items(),
        key=lambda x: x[1],
        reverse=True
    )
    
def save_win(player, yaku_data):

    rows = win_events_ws.get_all_values()

    win_id = len(rows)

    win_events_ws.append_row(
        [
            win_id,
            player,
            datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )
        ]
    )

    for yaku, cnt in yaku_data.items():

        win_yaku_ws.append_row(
            [
                win_id,
                yaku,
                cnt
            ]
        )
        
def get_player_stats(player):

    rows = game_results_ws.get_all_values()

    count = 0
    rank_sum = 0
    first_count = 0
    fourth_count = 0
    total_pt = 0

    for r in rows[1:]:

        if r[1] != player:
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

    avg_rank = 0

    if count > 0:

        avg_rank = rank_sum / count

    return (
        count,
        avg_rank,
        first_count,
        fourth_count,
        total_pt
    )
    
def get_yaku_stats(player):

    event_rows = win_events_ws.get_all_values()
    yaku_rows = win_yaku_ws.get_all_values()

    target_ids = []

    for r in event_rows[1:]:

        if r[1] == player:

            target_ids.append(r[0])

    result = {}

    for r in yaku_rows[1:]:

        if r[0] not in target_ids:
            continue

        result[r[1]] = (
            result.get(r[1], 0)
            + int(r[2])
        )

    return sorted(
        result.items(),
        key=lambda x: x[1],
        reverse=True
    )

def get_game_history(player):

    rows = game_results_ws.get_all_values()

    result = []

    for r in reversed(rows[1:]):

        if r[1] == player:

            result.append(
                (
                    r[1],
                    int(r[2]),
                    int(r[3]),
                    float(r[4])
                )
            )

    return result[:20]
    
def get_games(session_id):

    rows = games_ws.get_all_values()

    result = []

    for r in rows[1:]:

        if int(r[1]) == session_id:

            result.append(
                (
                    int(r[0]),  # game_id
                    int(r[2])   # round_no
                )
            )

    return sorted(
        result,
        key=lambda x: x[1]
    )
