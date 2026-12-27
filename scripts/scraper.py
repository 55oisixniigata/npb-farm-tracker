#!/usr/bin/env python3
"""
NPBファーム集客トラッカー 自動更新スクレイパー
Cloudflare Worker経由でNPB公式から観客数を取得する
"""

import csv
import html
import json
import os
import re
import sys
import time
import unicodedata
from datetime import date, timedelta
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).parent.parent
# 年ごとの設定（開幕日、データの保存先、祝日）。年を足すときはこのファイルに書き足す
SEASONS_FILE = REPO_ROOT / "seasons.json"

# 公式の掲載が遅れた試合を拾うため、直近の何日分を毎回見直すか
RECHECK_DAYS = 7

# Cloudflare WorkerのURL
WORKER_URL = "https://npb-farm-scraper.wsss716.workers.dev"

TEAM_MAP = {
    '千葉ロッテマリーンズ': 'ロッテ', '北海道日本ハムファイターズ': '日本ハム',
    '東北楽天ゴールデンイーグルス': '楽天', '福岡ソフトバンクホークス': 'ソフトバンク',
    '埼玉西武ライオンズ': '西武', 'オリックス・バファローズ': 'オリックス',
    '読売ジャイアンツ': '巨人', '東京ヤクルトスワローズ': 'ヤクルト',
    '横浜DeNAベイスターズ': 'DeNA', '阪神タイガース': '阪神',
    '広島東洋カープ': '広島', '中日ドラゴンズ': '中日',
    'オイシックス新潟アルビレックスBC': 'オイシックス', 'ハヤテベンチャーズ静岡': 'ハヤテ',
    '東北楽天': '楽天', '埼玉西武': '西武', '千葉ロッテ': 'ロッテ',
    '北海道日本ハム': '日本ハム', '福岡ソフトバンク': 'ソフトバンク',
    '横浜DeNA': 'DeNA', '読売': '巨人', '東京ヤクルト': 'ヤクルト',
    'オイシックス新潟': 'オイシックス', 'ハヤテ静岡': 'ハヤテ',
    '広島東洋': '広島', 'オリックス': 'オリックス', '中日': '中日',
}

def norm(name):
    name = name.strip()
    return TEAM_MAP.get(name, name)

def current_season(today):
    """昨日までに開幕しているシーズンのうち、いちばん新しいもの"""
    with open(SEASONS_FILE, encoding='utf-8') as f:
        seasons = json.load(f)
    yesterday = (today - timedelta(days=1)).isoformat()
    return max((s for s in seasons if s['start'] <= yesterday), key=lambda s: s['year'])

def load_data(season):
    path = REPO_ROOT / season['data']
    if path.exists():
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    return {"version": f"{season['year']}-v0", "games": []}

def save_data(season, sidecar):
    # 最初の試合が入るまでは、空のファイルを作らない（サイトに年のボタンを出さないため）
    if not sidecar['games']:
        return
    with open(REPO_ROOT / season['data'], 'w', encoding='utf-8') as f:
        json.dump(sidecar, f, ensure_ascii=False, separators=(',', ':'))

def save_oisix_csv(season, games):
    """オイシックスのホーム試合のみをCSVに出力する（集客管理シートのIMPORTDATA用）"""
    if not games:
        return
    rows = [
        g for g in games
        if g.get('home') == 'オイシックス' and g.get('audience') is not None
    ]
    rows.sort(key=lambda g: g['date'])
    with open(REPO_ROOT / season['oisix_csv'], 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['date', 'away', 'audience'])
        for g in rows:
            writer.writerow([g['date'], g['away'], g['audience']])

def get_target_dates(season, games, today):
    first = date.fromisoformat(season['start'])
    last = min(today - timedelta(days=1), date.fromisoformat(season['end']))
    start = first
    if games:
        latest = date.fromisoformat(max(g['date'] for g in games))
        recheck = today - timedelta(days=RECHECK_DAYS)
        start = max(first, min(latest + timedelta(days=1), recheck))
    return [(start + timedelta(days=i)).isoformat() for i in range((last - start).days + 1)]

def fetch_games_for_date(date_str):
    """Cloudflare Worker経由でNPBから試合データを取得"""
    try:
        res = requests.get(f"{WORKER_URL}/?date={date_str}", timeout=30)
        if res.status_code != 200:
            print(f"  {date_str}: Worker エラー {res.status_code}")
            return []
        data = res.json()
        games = data.get('games', [])
        print(f"  {date_str}: {len(games)}試合取得")
        return games
    except Exception as e:
        print(f"  {date_str}: エラー {e}")
        return []

# NPB公式の試合ページのURLに使われる球団の記号
TEAM_CODES = {
    'g': '巨人', 't': '阪神', 'd': '中日', 'c': '広島', 's': 'ヤクルト', 'db': 'DeNA',
    'h': 'ソフトバンク', 'f': '日本ハム', 'b': 'オリックス', 'm': 'ロッテ', 'e': '楽天', 'l': '西武',
    'a': 'オイシックス', 'v': 'ハヤテ',
}

def parse_venues(page):
    """NPB公式の月別日程ページから {(日付, ホーム球団): 球場} を取り出す"""
    venues = {}
    for row in re.findall(r'<tr\b.*?</tr>', page, re.S):
        link = re.search(r'/scores_farm/(\d{4})/(\d\d)(\d\d)/([a-z]+)-[a-z]+-\d+', row)
        if not link or link[4] not in TEAM_CODES:
            continue
        for cell in re.findall(r'<td\b.*?</td>', row, re.S):
            text = html.unescape(re.sub(r'<[^>]+>', ' ', cell))
            # 球場と開始時間が同じ欄に入っている（例：東京ドーム 18:00）
            m = re.fullmatch(r'\s*(\D.*?)\s*\d{1,2}:\d\d\s*', text, re.S)
            if m:
                name = re.sub(r'\s+', '', re.sub(r'[Ａ-Ｚａ-ｚ０-９]+', lambda x: unicodedata.normalize('NFKC', x[0]), m[1]))
                venues[f'{link[1]}-{link[2]}-{link[3]}', TEAM_CODES[link[4]]] = name
                break
    return venues

def fill_venues(games):
    """球場がまだ入っていない試合に球場を足す。取れなくても入場者数の更新は続ける"""
    missing = [g for g in games if not g.get('venue')]
    for month in sorted({g['date'][:7] for g in missing}):
        year, mm = month.split('-')
        try:
            res = requests.get(f'https://npb.jp/farm/{year}/schedule_{mm}_detail.html', timeout=30)
            res.raise_for_status()
            res.encoding = 'utf-8'
            venues = parse_venues(res.text)
        except Exception as e:
            print(f'  球場 {month}: エラー {e}')
            continue
        todo = [g for g in missing if g['date'].startswith(month)]
        for g in todo:
            venue = venues.get((g['date'], g['home']))
            if venue:
                g['venue'] = venue
        print(f"  球場 {month}: {sum(1 for g in todo if g.get('venue'))}/{len(todo)}試合に追加")
        time.sleep(0.5)

def next_version(season, current):
    m = re.search(r'v(\d+)$', current)
    n = int(m.group(1)) if m else 0
    return f"{season['year']}-v{n + 1}"

def main():
    print("=== NPBファーム集客トラッカー 自動更新 ===")

    today = date.today()
    season = current_season(today)
    print(f"シーズン: {season['year']}年（{season['data']}）")
    sidecar = load_data(season)
    games = sidecar.get('games', [])
    existing_ids = {g['id'] for g in games}

    target_dates = get_target_dates(season, games, today)
    if not target_dates:
        fill_venues(games)
        sidecar['updated_at'] = today.isoformat()
        save_data(season, sidecar)
        save_oisix_csv(season, games)
        print("✅ すでに最新です（追加データなし）")
        sys.exit(0)

    print(f"取得対象: {target_dates[0]} 〜 {target_dates[-1]} ({len(target_dates)}日分)")

    new_games = []
    for d in target_dates:
        fetched = fetch_games_for_date(d)
        for g in fetched:
            # 別の年の試合が混ざらないようにする
            if g['id'] in existing_ids or not season['start'] <= g['date'] <= season['end']:
                continue
            # チーム名を正規化
            g['home'] = norm(g['home'])
            g['away'] = norm(g['away'])
            new_games.append(g)
            existing_ids.add(g['id'])
            print(f"  ✅ {g['date']} {g['home']} vs {g['away']} {g['audience']:,}人")
        time.sleep(0.5)

    if not new_games:
        fill_venues(games)
        sidecar['updated_at'] = today.isoformat()
        save_data(season, sidecar)
        save_oisix_csv(season, games)
        print("⚠️  新規データなし（試合なし、または雨天中止）")
        sys.exit(0)

    all_games = games + new_games
    all_games.sort(key=lambda x: (x['date'], x['id']))
    fill_venues(all_games)

    new_version = next_version(season, sidecar.get('version', ''))
    sidecar['version'] = new_version
    sidecar['updated_at'] = today.isoformat()  # ← これを追加
    sidecar['games'] = all_games
    save_data(season, sidecar)
    save_oisix_csv(season, all_games)
    send_slack(season, new_games, all_games, os.environ.get('SLACK_WEBHOOK_URL', ''))

    print(f"\n✅ 更新完了: +{len(new_games)}試合 / 累計{len(all_games)}試合 / {new_version}")

    from collections import defaultdict
    stats = defaultdict(lambda: {'total': 0, 'count': 0})
    for g in all_games:
        stats[g['home']]['total'] += g['audience']
        stats[g['home']]['count'] += 1

    print("\n=== ホーム観客動員数ランキング ===")
    for i, (team, s) in enumerate(sorted(stats.items(), key=lambda x: -x[1]['total']), 1):
        avg = round(s['total'] / s['count'])
        medal = ['🥇', '🥈', '🥉'][i - 1] if i <= 3 else f'{i}.'
        print(f"{medal} {team}: {s['total']:,}人 ({s['count']}試合 / avg {avg:,}人)")

def send_slack(season, new_games, all_games, webhook_url):
    if not webhook_url:
        return
    
    from collections import defaultdict
    stats = defaultdict(lambda: {'total': 0, 'count': 0})
    for g in all_games:
        stats[g['home']]['total'] += g['audience']
        stats[g['home']]['count'] += 1
    
    sorted_stats = sorted(stats.items(), key=lambda x: -x[1]['total'])
    
    start_date = min(g['date'] for g in all_games)
    end_date = max(g['date'] for g in all_games)
    
    medals = ['🥇', '🥈', '🥉']
    ranking_lines = []
    for i, (team, s) in enumerate(sorted_stats):
        avg = round(s['total'] / s['count'])
        medal = medals[i] if i < 3 else f'{i+1}.'
        ranking_lines.append(f'{medal}　{team}：{s["total"]:,}人　（avg {avg:,}人）')
    
    text = (
        f'📣 *NPBファーム集客トラッカー{season["year"]} 更新*\n'
        f'📅 {start_date}〜{end_date}　／　📊 +{len(new_games)}試合（累計 {len(all_games)}試合）\n\n'
        f'━━━━━━━━━━━━━━━━━━━━━━\n'
        f'🏆 ホーム観客動員数ランキング\n'
        f'━━━━━━━━━━━━━━━━━━━━━━\n'
        + '\n'.join(ranking_lines) + '\n\n'
        f'🔗 https://55oisixniigata.github.io/npb-farm-tracker/'
    )
    
    import urllib.request
    import json as _json
    payload = _json.dumps({'text': text}).encode('utf-8')
    req = urllib.request.Request(webhook_url, data=payload, headers={'Content-Type': 'application/json'})
    urllib.request.urlopen(req, timeout=10)
    print('✅ Slack通知送信完了')

if __name__ == '__main__':
    main()
