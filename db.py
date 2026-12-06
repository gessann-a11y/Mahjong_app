import sqlite3

import math


DB_NAME = "data/mahjong.db"


def get_conn():
    return sqlite3.connect(DB_NAME)


def init_db():

    conn = get_conn()
    cur = conn.cursor()

    # プレイヤー

    cur.execute("""
    CREATE TABLE IF NOT EXISTS players(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE
    )
    """)

    # 和了

    cur.execute("""
    CREATE TABLE IF NOT EXISTS win_events(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        player_name TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS win_yaku(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        win_id INTEGER,
        yaku_name TEXT,
        count INTEGER DEFAULT 1
    )
    """)


    # 対局日

    cur.execute("""
    CREATE TABLE IF NOT EXISTS sessions(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        play_date TEXT UNIQUE
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS session_players(
        session_id INTEGER,
        player_name TEXT
    )
    """)

    # 半荘

    cur.execute("""
    CREATE TABLE IF NOT EXISTS games(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER,
        round_no INTEGER
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS game_results(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        game_id INTEGER,
        player_name TEXT,
        score INTEGER,
        rank INTEGER,
        point REAL
    )
    """)

    conn.commit()
    conn.close()

def add_player(name):

    conn = get_conn()

    try:
        conn.execute(
            "INSERT INTO players(name) VALUES(?)",
            (name,)
        )
        conn.commit()
    except:
        pass

    conn.close()


def get_players():

    conn = get_conn()

    rows = conn.execute(
        """
        SELECT name
        FROM players
        ORDER BY name
        """
    ).fetchall()

    conn.close()

    return [r[0] for r in rows]


def save_win(player, yaku_data):

    conn = get_conn()
    cur = conn.cursor()

    cur.execute(
        """
        INSERT INTO win_events(player_name)
        VALUES(?)
        """,
        (player,)
    )

    win_id = cur.lastrowid

    for yaku, cnt in yaku_data.items():

        cur.execute(
            """
            INSERT INTO win_yaku(
                win_id,
                yaku_name,
                count
            )
            VALUES(?,?,?)
            """,
            (
                win_id,
                yaku,
                cnt
            )
        )

    conn.commit()
    conn.close()



def get_yaku_stats(player):

    conn = get_conn()

    rows = conn.execute(
        """
        SELECT
            yaku_name,
            SUM(count)
        FROM win_yaku wy
        JOIN win_events we
        ON wy.win_id = we.id
        WHERE we.player_name = ?
        GROUP BY yaku_name
        ORDER BY SUM(count) DESC
        """,
        (player,)
    ).fetchall()

    conn.close()

    return rows


def get_total_wins(player):

    conn = get_conn()

    value = conn.execute(
        """
        SELECT COUNT(*)
        FROM win_events
        WHERE player_name = ?
        """,
        (player,)
    ).fetchone()[0]

    conn.close()

    return value



def create_session(play_date):

    conn = get_conn()

    cur = conn.cursor()

    cur.execute(
        """
        INSERT OR IGNORE INTO sessions(
            play_date
        )
        VALUES(?)
        """,
        (play_date,)
    )

    conn.commit()
    conn.close()


def get_sessions():

    conn = get_conn()

    rows = conn.execute(
        """
        SELECT id, play_date
        FROM sessions
        ORDER BY play_date DESC
        """
    ).fetchall()

    conn.close()

    return rows

def add_session_players(
    session_id,
    players
):

    conn = get_conn()

    conn.execute(
        """
        DELETE FROM session_players
        WHERE session_id=?
        """,
        (session_id,)
    )

    for p in players:

        conn.execute(
            """
            INSERT INTO session_players
            VALUES (?,?)
            """,
            (
                session_id,
                p
            )
        )

    conn.commit()
    conn.close()

def get_session_players(
    session_id
):

    conn = get_conn()

    rows = conn.execute(
        """
        SELECT player_name
        FROM session_players
        WHERE session_id=?
        """,
        (session_id,)
    ).fetchall()

    conn.close()

    return [r[0] for r in rows]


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

def create_game(session_id):

    conn = get_conn()

    cur = conn.cursor()

    current = conn.execute(
        """
        SELECT COALESCE(MAX(round_no),0)
        FROM games
        WHERE session_id=?
        """,
        (session_id,)
    ).fetchone()[0]

    round_no = current + 1

    cur.execute(
        """
        INSERT INTO games(
            session_id,
            round_no
        )
        VALUES(?,?)
        """,
        (
            session_id,
            round_no
        )
    )

    conn.commit()

    game_id = cur.lastrowid

    conn.close()

    return game_id, round_no

def save_game_result(
    game_id,
    player_name,
    score,
    rank,
    point
):

    conn = get_conn()

    conn.execute(
        """
        INSERT INTO game_results(
            game_id,
            player_name,
            score,
            rank,
            point
        )
        VALUES (?,?,?,?,?)
        """,
        (
            game_id,
            player_name,
            score,
            rank,
            point
        )
    )

    conn.commit()
    conn.close()

def calc_points(scores, rank_order=None, attacker=None):

    UMA = [20, 10, -10, -20]
    OKA = 20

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
        #箱下ならトビ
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

    conn = get_conn()

    rows = conn.execute(
        """
        SELECT
            player_name,
            SUM(point)
        FROM game_results gr
        JOIN games g
        ON gr.game_id = g.id
        WHERE g.session_id = ?
        GROUP BY player_name
        ORDER BY SUM(point) DESC
        """,
        (session_id,)
    ).fetchall()

    conn.close()

    return rows


def get_player_stats(player):

    conn = get_conn()

    rows = conn.execute(
        """
        SELECT
            COUNT(*),
            AVG(rank),
            SUM(
                CASE
                    WHEN rank = 1
                    THEN 1
                    ELSE 0
                END
            ),
            SUM(
                CASE
                    WHEN rank = 4
                    THEN 1
                    ELSE 0
                END
            ),
            SUM(point)
        FROM game_results
        WHERE player_name=?
        """,
        (player,)
    ).fetchone()

    conn.close()

    return rows

#半荘履歴

def get_game_history(player):

    conn = get_conn()

    rows = conn.execute(
        """
        SELECT
            player_name,
            score,
            rank,
            point
        FROM game_results
        WHERE player_name=?
        ORDER BY id DESC
        LIMIT 20
        """,
        (player,)
    ).fetchall()

    conn.close()

    return rows


def get_games(session_id):

    conn = get_conn()

    rows = conn.execute(
        """
        SELECT
            id,
            round_no
        FROM games
        WHERE session_id=?
        ORDER BY round_no DESC
        """,
        (session_id,)
    ).fetchall()

    conn.close()

    return rows

def delete_game(game_id):

    conn = get_conn()

    conn.execute(
        """
        DELETE FROM game_results
        WHERE game_id=?
        """,
        (game_id,)
    )

    conn.execute(
        """
        DELETE FROM games
        WHERE id=?
        """,
        (game_id,)
    )

    conn.commit()
    conn.close()
    

def get_session_results(session_id):

    conn = get_conn()

    rows = conn.execute(
        """
        SELECT
            g.round_no,
            gr.player_name,
            gr.point
        FROM game_results gr
        JOIN games g
        ON gr.game_id=g.id
        WHERE g.session_id=?
        ORDER BY g.round_no
        """,
        (session_id,)
    ).fetchall()

    conn.close()

    return rows