#!/usr/bin/env python3
"""Safari 猎聘企业版「普通搜索」采卡器（全程 Safari，不调用 hlc/Chrome）。

背景：2026-12-27 用户要求惠集暖通岗「全部重来，全程用 Safari」。
本脚本只通过 AppleScript 驱动已登录的 Safari 窗口，复用 scripts/liepin_pace.py
的唯一权威节奏（5–15s／60s 滑窗 ≤10 次）与风控熔断，不绕过任何限制。

交互口径（2026-12-27 实测确认）：
  - 主关键词区 = 职类联想标签输入（input.ant-input.search-component-input[0]）：
    **自由文本不参与搜索**，必须粘贴短词唤起 `.search-component-suggest li`，
    点选精确标题生成 `.ant-tag-checkable-checked em` 标签后才真正触发 search-resumes
  - 中文输入走 pbcopy + Cmd+A / Cmd+V（System Events keystroke 中文会变拼音字母）
  - 筛选器 = .search-item 内 label.tag-item.click()，逐项点击、不可同帧批量
    （React 未重渲染会导致同帧批量点击互相覆盖，且每次点击都发一次 search-resumes）
  - 卡片句柄 = input[name=res_id_encode][value]

用法：
  python3 scripts/liepin_search_safari.py --round S1 --tag "暖通工程师" \
      --cities 深圳,东莞,惠州,河源 --years "3-5年" --edu 本科 \
      --out 案件/惠集_暖通岗_Safari实搜_2026-12-27.json --window 43492
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from liepin_pace import PaceGuard, RiskControlError  # noqa: E402

JS_FILE = "/tmp/liepin_search_safari.js"

JS_STATE = r"""
JSON.stringify((()=>{
  const kwEl=document.querySelectorAll("input.ant-input.search-component-input")[0];
  const groups={};
  document.querySelectorAll(".search-item").forEach(g=>{
    const t=g.querySelector(".search-item-title");
    if(t) groups[t.innerText.trim()]=[...g.querySelectorAll(".tag-item.selected")].map(x=>x.innerText.trim());
  });
  return {
    url:location.href, title:document.title,
    kw:kwEl?kwEl.value:"",
    tags:[...document.querySelectorAll(".ant-tag-checkable-checked em")].map(x=>x.innerText.trim()),
    num:(document.querySelector(".resume-num")||{}).innerText||"",
    groups:groups
  };
})())
"""

JS_CARDS = r"""
JSON.stringify([...document.querySelectorAll("input[name=res_id_encode]")].map(inp=>{
  let c=inp.closest("div[class]");
  for(let i=0;i<12&&c;i++){
    if(c.innerText.length>80 && c.querySelectorAll("input[name=res_id_encode]").length===1) break;
    c=c.parentElement;
  }
  return {res_id:inp.value, text:(c?c.innerText:"").replace(/\s*\n+\s*/g," | ").trim()};
}))
"""


class SafariSearch:
    def __init__(self, window_id: int, guard: PaceGuard):
        self.window_id = window_id
        self.guard = guard

    @staticmethod
    def _osa(code: str) -> str:
        r = subprocess.run(["osascript", "-e", code], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"osascript: {r.stderr.strip()}")
        return r.stdout.strip()

    def js(self, code: str) -> str:
        with open(JS_FILE, "w", encoding="utf-8") as f:
            f.write(code)
        return self._osa(
            f'tell application "Safari" to do JavaScript '
            f'(do shell script "cat {JS_FILE}") in tab 1 of window id {self.window_id}'
        )

    def state(self) -> dict:
        return json.loads(self.js(JS_STATE))

    def _check(self, label: str) -> None:
        s = self.state()
        self.guard.check_response(url=s["url"], title=s["title"], text=s["title"])
        err = self.js(
            'JSON.stringify({alert:document.body.innerText.indexOf("网络错误，请稍后重试")>=0,'
            'modal:[...document.querySelectorAll(".ant-modal")].map(e=>e.innerText.trim().slice(0,120))})'
        )
        e = json.loads(err)
        if e["alert"] or any(
            any(p in m for p in ("网络错误", "安全中心", "验证码", "账号行为异常", "请登录"))
            for m in e["modal"]
        ):
            self.guard.trip(f"搜索页异常弹窗/{label}: {e['modal'] or '网络错误，请稍后重试'}")

    def _wait_result(self, sec: float = 4.0) -> None:
        time.sleep(sec)
        self._check("after_request")

    def _request(self, label: str, settle: float = 4.0) -> None:
        """统一请求闸门：节奏 + 熔断检查。"""
        delay = self.guard.before_request()
        if delay > 1:
            print(f"    pace wait {delay:.1f}s ({label})", flush=True)
        self._wait_result(settle)

    def _focus_kw(self) -> None:
        self._osa(f'tell application "Safari" to activate')
        self._osa(f'tell application "Safari" to set current tab of window id {self.window_id} to tab 1 of window id {self.window_id}')
        self.js(
            'document.querySelectorAll("input.ant-input.search-component-input")[0].focus();'
            'document.querySelectorAll("input.ant-input.search-component-input")[0].select();'
        )
        time.sleep(0.25)
        self._osa('tell application "System Events" to keystroke "a" using command down')
        self._osa('tell application "System Events" to keystroke "v" using command down')
        time.sleep(1.2)  # 等待职类联想面板渲染

    def set_job_tag(self, text: str, replace: bool = True) -> None:
        """职类标签选择：清旧 tag（可选）→ 粘贴短词 → 点联想精确项 → 校验 tag。

        关键教训（2026-12-27）：Safari 普通搜索的关键词区是职类联想标签输入，
        自由文本即便点「搜 索」也不会参与 search-resumes；生效的是
        `.ant-tag-checkable-checked em`。因此必须点联想 li 且校验标签，
        绝不允许静默采同一批重复结果。
        """
        s = self.state()
        if text in s["tags"] and not replace:
            print(f"  job tag 已有: {text}", flush=True)
            return
        if replace:
            for old in s["tags"]:
                self.guard.before_request()
                r = self.js(
                    '(()=>{const c=document.querySelector(".antd-jobs-wrap-container .anticon-close");'
                    'if(!c)return "NO_CLOSE";c.click();return "OK";})()'
                )
                if r != "OK":
                    raise RuntimeError(f"清除旧标签 {old!r} 失败: {r}")
                self._wait_result(2.5)
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
        self._focus_kw()
        self.guard.before_request()
        code = (
            '(()=>{const li=[...document.querySelectorAll(".search-component-suggest li")]'
            '.find(e=>{const t=e.querySelector(".list-title");'
            'let info="";try{info=decodeURIComponent(e.getAttribute("data-info")||"")}catch(_){}'
            'return t&&t.innerText.trim()==='
            f'{json.dumps(text, ensure_ascii=False)}'
            '&&info.indexOf(' + json.dumps(f'"jobTitle":"{text}"', ensure_ascii=False) + ')>=0;});'
            'if(!li)return "NO_LI:" + [...document.querySelectorAll(".search-component-suggest li .list-title")].map(x=>x.innerText.trim()).join("/");'
            'li.click();return "OK";})()'
        )
        r = self.js(code)
        if r != "OK":
            raise RuntimeError(f"职类联想未命中 {text!r}: {r}")
        self._wait_result(4.0)
        tags = self.state()["tags"]
        if text not in tags:
            raise RuntimeError(f"职类标签校验失败：期望含 {text!r}，实际 {tags}")
        print(f"  job tag -> {text} | {self.state()['num']}", flush=True)

    def _group_sel(self, title: str) -> list[str]:
        return self.state()["groups"].get(title, [])

    def set_tags(self, title: str, wanted: list[str], clear_others: bool = False) -> None:
        cur = self._group_sel(title)
        if clear_others:
            remove = [x for x in cur if x not in wanted]
            if remove:
                self.guard.before_request()
                self._click_tag(title, remove[0])
                self._wait_result(2.5)
                cur = self._group_sel(title)
                remove = [x for x in cur if x not in wanted]
                if remove:
                    raise RuntimeError(f"筛选组 {title} 存在多项待清除 {remove}，请人工检查")
        for label in wanted:
            if label in self._group_sel(title):
                continue
            self.guard.before_request()
            self._click_tag(title, label)
            self._wait_result(2.5)
            print(f"  {title} += {label} | {self.state()['num']}", flush=True)

    def _click_tag(self, title: str, label: str) -> None:
        code = (
            '(()=>{const g=[...document.querySelectorAll(".search-item")]'
            f'.find(e=>e.querySelector(".search-item-title").innerText.trim()==={json.dumps(title, ensure_ascii=False)});'
            'if(!g) return "NO_GROUP";'
            'const t=[...g.querySelectorAll(".tag-item")]'
            f'.find(e=>e.innerText.trim()==={json.dumps(label, ensure_ascii=False)});'
            'if(!t) return "NO_TAG"; t.click(); return "OK";})()'
        )
        r = self.js(code)
        if r != "OK":
            raise RuntimeError(f"点选 {title}/{label} 失败: {r}")

    def clear_all(self) -> None:
        s = self.state()
        selected = sum(len(v) for k, v in s["groups"].items() if k != "统招要求：")
        if selected and s["kw"]:
            self.guard.before_request()
            self.js('(()=>{const e=[...document.querySelectorAll("*")].find(x=>x.children.length===0&&x.innerText.trim()==="清空筛选条件");if(e)e.click();return !!e;})()')
            self._wait_result(3.0)
            print(f"  清空筛选条件 | {self.state()['num']}", flush=True)

    def cards(self) -> list[dict]:
        return json.loads(self.js(JS_CARDS))


def run(args) -> dict:
    guard = PaceGuard()
    if guard.is_blocked():
        raise RiskControlError("节奏器处于熔断状态，请先人工验证并执行 python3 scripts/liepin_pace.py --clear")
    s = SafariSearch(args.window, guard)
    st = s.state()
    print(f"[start] round={args.round} before={st['num']} tags={st['tags']}", flush=True)

    if args.reset:
        s.clear_all()
    if args.tag:
        s.set_job_tag(args.tag, replace=not args.append_tag)
    if args.cities:
        s.set_tags("目前城市：", args.cities.split(","), clear_others=args.reset)
    if args.exp_cities:
        s.set_tags("期望城市：", args.exp_cities.split(","), clear_others=args.reset)
    if args.years:
        s.set_tags("工作年限：", [args.years], clear_others=args.reset)
    if args.edu:
        s.set_tags("教育经历：", [args.edu], clear_others=args.reset)

    cards = s.cards()
    st = s.state()
    rec = {
        "round": args.round,
        "tag": args.tag or st["tags"],
        "tags": st["tags"],
        "filters": st["groups"],
        "num_label": st["num"],
        "cards": cards,
        "ts": datetime.now().isoformat(timespec="seconds"),
    }
    print(f"[done] {args.round} num={st['num']} cards={len(cards)}", flush=True)

    data = {}
    if os.path.exists(args.out):
        with open(args.out, encoding="utf-8") as f:
            data = json.load(f)
    data[args.round] = rec
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return rec


def cli() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--round", required=True)
    p.add_argument("--tag", default="", help="职类联想标签精确标题，如 暖通工程师/暖通设计")
    p.add_argument("--append-tag", action="store_true", help="追加标签而不清除已有职类标签")
    p.add_argument("--cities", default="深圳,东莞,惠州,河源")
    p.add_argument("--exp-cities", default="")
    p.add_argument("--years", default="3-5年")
    p.add_argument("--edu", default="本科")
    p.add_argument("--window", type=int, default=43492)
    p.add_argument("--out", default="案件/惠集_暖通岗_Safari实搜_2026-12-27.json")
    p.add_argument("--reset", action="store_true", help="先清空筛选条件再设置")
    args = p.parse_args()
    try:
        run(args)
        return 0
    except (RiskControlError, RuntimeError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
