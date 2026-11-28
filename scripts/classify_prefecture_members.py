#!/usr/bin/env python3
"""Match public atlas creators against the room's private, complete membership roster."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from sync_prefecture_atlas import TAG, write_atomic

ENDPOINT = 'https://shirokuma-writing-room.komakikosuke.chatgpt.site/api/atlas/membership'
HANDLE = re.compile(r'^[A-Za-z0-9_-]{2,100}$')


def request_json(request):
    request.add_header('User-Agent', 'ShirokumaAtlasMembership/1.0')
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def classify_members(document, request=request_json, environ=None):
    if document.get('version') != 1 or document.get('tag') != TAG or document.get('sample') or document.get('purpose') or document.get('previewOnly') or not isinstance(document.get('articles'), list):
        raise ValueError('通常の掲載データを指定してください')
    handles = set()
    for article in document['articles']:
        handle = article.get('author', {}).get('handle', '')
        if not isinstance(handle, str) or not HANDLE.fullmatch(handle):
            raise ValueError('クリエイターIDが不正です')
        handles.add(handle.lower())
    handles = sorted(handles)
    env = os.environ if environ is None else environ
    url, token = env.get('ACTIONS_ID_TOKEN_REQUEST_URL'), env.get('ACTIONS_ID_TOKEN_REQUEST_TOKEN')
    if not url or not token:
        raise ValueError('GitHub Actionsの会員判定用認証が必要です')
    identity = request(Request(url + ('&' if '?' in url else '?') + urlencode({'audience': ENDPOINT}), headers={'Authorization': 'Bearer ' + token}))
    result = request(Request(ENDPOINT, data=json.dumps({'version': 1, 'handles': handles}).encode(), method='POST',
                             headers={'Authorization': 'Bearer ' + identity['value'], 'Content-Type': 'application/json'}))
    if result.get('version') != 1 or result.get('complete') is not True or not isinstance(result.get('creators'), list):
        raise ValueError('会員判定が完了していません')
    flags = {}
    for row in result['creators']:
        handle = row.get('handle')
        if handle not in handles or handle in flags or type(row.get('isMember')) is not bool:
            raise ValueError('会員判定と対象クリエイターが一致しません')
        flags[handle] = row['isMember']
    source = result.get('source', {})
    if len(flags) != len(handles) or not isinstance(source.get('snapshotId'), str) or type(source.get('capturedAt')) is not int:
        raise ValueError('会員判定の完全性を確認できません')
    checked = result.get('checkedAt', '')
    if not isinstance(checked, str) or not checked.endswith('Z'):
        raise ValueError('会員判定の日時が不正です')
    dt.datetime.fromisoformat(checked.replace('Z', '+00:00'))
    output = {**document, 'articles': [{**a, 'isMember': flags[a['author']['handle'].lower()]} for a in document['articles']],
              'membership': {'status': 'ok', 'checkedAt': checked, 'source': source}}
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=Path('data/prefecture-atlas.json'))
    args = parser.parse_args()
    try:
        result = classify_members(json.loads(args.input.read_text()))
        write_atomic(args.input, result)
    except Exception as error:
        # Never print tokens, private roster contents, or provider response bodies.
        parser.exit(2, '会員判定を更新できませんでした（' + type(error).__name__ + '）。掲載データはコミットしません。\n')
    print(json.dumps({'classifiedArticles': len(result['articles']), 'memberArticles': sum(a['isMember'] for a in result['articles']), 'membership': result['membership']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
