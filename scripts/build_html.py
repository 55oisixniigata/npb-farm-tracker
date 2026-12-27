#!/usr/bin/env python3
"""
年ごとのデータの内容を確認するだけ（index.htmlは触らない）
"""

import json
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent


def main():
    for path in sorted(REPO_ROOT.glob('data*.json')):
        with open(path, encoding='utf-8') as f:
            sidecar = json.load(f)
        games = sidecar.get('games', [])
        latest = max(g['date'] for g in games) if games else '—'
        print(f"✅ {path.name} 確認: {len(games)}試合 / {sidecar.get('version', '—')} / 最終{latest}")


if __name__ == '__main__':
    main()
