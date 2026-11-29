#!/usr/bin/env python3
"""Build the three existing first-comment macros and their safe retry monitor.

This only writes an importable file. It never opens Safari or executes a macro.
"""
import argparse
import json
import pathlib
import plistlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / 'mac/first-comment-safety.kmmacros'
GROUP_UID = '3FC07676-A34C-4728-8EBF-C32CB58D46C1'
MANUAL_UID = 'AD13716C-9E4B-4361-B2D7-BF3E6A63DCC4'
VIEW_UID = 'A03AFD47-59B7-45F0-9316-0C14C7AC1AC7'
SCHEDULED_UID = '8556E085-95FB-4DF1-A833-883FC5E8092D'
RETRY_UID = 'B7922802-75BF-4C92-9AF0-4E68BE018C49'
PUBLISH_UID = '92E4C6E1-AE62-4AFC-BB2B-D7F701C7DFE7'


def js_variable(name, source):
    lines = source.rstrip().splitlines()
    items = ', ¬\n'.join('  ' + json.dumps(line, ensure_ascii=False) for line in lines)
    return ('set jsLines to {¬\n' + items + '}\n'
            "set AppleScript's text item delimiters to (ASCII character 10)\n"
            'set ' + name + ' to jsLines as text\n'
            "set AppleScript's text item delimiters to \"\"\n")


def safari_wrapper(source):
    return js_variable('jsCode', source) + '''
if application "Safari" is not running then return "Safariの既存のnoteタブが必要です。"
tell application "Safari"
  repeat with aWindow in windows
    repeat with aTab in tabs of aWindow
      set tabURL to ""
      try
        set tabURL to (URL of aTab) as text
      end try
      if tabURL starts with "https://note.com/" or tabURL is "https://note.com" then
        return do JavaScript jsCode in aTab
      end if
    end repeat
  end repeat
end tell
return "Safariの既存のnoteタブが必要です。"
'''


def retry_wrapper(collector, retry):
    return js_variable('retryCode', retry) + js_variable('collectorCode', collector) + '''
if application "Safari" is not running then return "WAIT"
set shouldSync to false
tell application "Safari"
  repeat with aWindow in windows
    repeat with aTab in tabs of aWindow
      set tabURL to ""
      try
        set tabURL to (URL of aTab) as text
      end try
      if tabURL starts with "https://note.com/" or tabURL is "https://note.com" then
        set actionName to do JavaScript retryCode in aTab
        if actionName is "RESUME" then return do JavaScript collectorCode in aTab
        if actionName is "SYNC" then set shouldSync to true
        exit repeat
      end if
    end repeat
    if shouldSync then exit repeat
  end repeat
end tell
if shouldSync then
  tell application "Keyboard Maestro Engine" to do script "''' + PUBLISH_UID + '''"
  return "SYNC"
end if
return "WAIT"
'''


def macro(name, uid, source, triggers=None, visible=False):
    return {'Name': name, 'UID': uid, 'Triggers': triggers or [],
            'Actions': [{'MacroActionType': 'ExecuteAppleScript', 'UseText': True,
                         'Text': source, 'Path': '', 'DisplayKind': 'Window' if visible else 'None',
                         'TrimResults': True, 'TrimResultsNew': True,
                         'IncludeStdErr': False, 'HonourFailureSettings': True,
                         'TimeOutAbortsMacro': True, 'IncludedVariables': ['9999']}]}


def build():
    source = lambda name: (ROOT / 'scripts/mac' / name).read_text(encoding='utf-8')
    collector = source('first-comment-collector.js')
    viewer = source('first-comment-result.js')
    retry = source('first-comment-retry.js')
    macros = [
        macro('01｜シロクマ文芸部：更新を実行【v3】', MANUAL_UID, safari_wrapper(collector), visible=True),
        macro('02｜シロクマ文芸部：前回の結果を確認【v3】', VIEW_UID, safari_wrapper(viewer), visible=True),
        macro('03｜シロクマ文芸部：6時間ごとの定期更新【自動】', SCHEDULED_UID, safari_wrapper(collector),
              [{'MacroTriggerType': 'Cron', 'Cron': '0 0,6,12,18 * * *'}]),
        macro('04｜初コメント：保留再開・完了後同期【自動】', RETRY_UID, retry_wrapper(collector, retry),
              [{'MacroTriggerType': 'Cron', 'Cron': '* * * * *'}]),
    ]
    return plistlib.dumps([{'Name': 'シロクマ文芸部｜初コメント優遇（定期実行 v3）',
                           'UID': GROUP_UID, 'Activate': 'Normal', 'Macros': macros}],
                         fmt=plistlib.FMT_XML, sort_keys=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    payload = build()
    if args.check:
        if not OUT.is_file() or OUT.read_bytes() != payload:
            parser.exit(1, 'Generated Keyboard Maestro package is out of date.\n')
        print('Keyboard Maestro package matches the tested source.')
    else:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_bytes(payload)
        print(OUT)
