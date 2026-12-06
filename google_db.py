import gspread
from oauth2client.service_account import ServiceAccountCredentials

scope = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

creds = ServiceAccountCredentials.from_json_keyfile_name(
    "google_key.json",
    scope
)

client = gspread.authorize(creds)

sheet = client.open("麻雀戦績DB")

players_sheet = sheet.worksheet("players")

# 1行追加
players_sheet.append_row(
    ["山田テスト"]
)

print(
    players_sheet.get_all_values()
)