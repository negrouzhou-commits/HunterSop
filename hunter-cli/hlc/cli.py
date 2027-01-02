"""命令入口：hlc login | search | resume | sniff | risk | quit"""

import argparse
import json
import re
import sys

from . import __version__, risk
from . import activity
from . import browser as browser_mod
from . import config
from . import daemon as daemon_mod
from . import greet as greet_mod
from . import login as login_mod
from . import resume as resume_mod
from . import search as search_mod
from . import sniff as sniff_mod


def _parse_kv(pairs):
    out = {}
    for p in pairs or []:
        if "=" in p:
            k, v = p.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _emit(data: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif data.get("ok"):
        msg = data.get("message") or data.get("hint") or "完成"
        print(f"✓ {msg}")
        if data.get("count_api") is not None:
            print(f"  来源={data.get('source')}  接口命中={data.get('count_api')}  DOM卡片={data.get('count_dom')}")
    else:
        print(f"✗ {data.get('error') or data.get('message') or '失败'}")
        sys.exit(1)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hlc", description="Hunter CLI — 猎头端平台自动化（liepin / linkedin 双平台，反检测、配置驱动）")
    ap.add_argument("--version", action="version", version=f"hlc v{__version__}")
    # 双平台路由（2026-12-31 方案阶段一①）：默认 liepin，存量命令零改动兼容
    ap.add_argument("--platform", default="liepin", choices=["liepin", "linkedin"],
                    help="平台路由：liepin（默认）/ linkedin；state/profile/config 按平台分账")
    sub = ap.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=False, help="JSON 输出（AI Agent 友好）")

    sub.add_parser("login", help="登录猎头端（已登录则复用）", parents=[common])
    p_search = sub.add_parser("search", help="搜索人才", parents=[common])
    p_search.add_argument("keyword", nargs="?", default=None, help="搜索关键词（单次），如：嵌入式 CNC；批量用 --kws")
    p_search.add_argument("--kws", action="append", default=None, metavar="关键词组",
                          help="批量关键词，可重复：--kws '合规风控 私募' --kws '风控 私募股权'；一条命令连跑，筛选器共享，结果各自存 _lists/")
    p_search.add_argument("--company", action="append", default=None, metavar="公司名",
                          help="公司定向搜索：走「公司名称」搜索框，多公司一次搜（空格分隔）：--company 深南电路 --company 胜宏科技；"
                               "可与关键词/--kws 组合（公司框+关键词框+点「搜索」按钮，一次请求），"
                               "如：hlc search \"渠道\" --company 海康威视 --company 大华股份 --company 宇视科技 --pages 3")
    p_search.add_argument("--job", action="append", default=None, metavar="职位词",
                          help="职位名称框搜索（按工作经历职位字段匹配，比关键词全文匹配精准）：如 --job 渠道总监；"
                               "可重复多词（多 tag 一次请求，OR 命中，2026-12-25 新增）："
                               "--job 社群运营 --job 用户运营 --job 社媒运营；"
                               "可与 --company 组合（公司框+职位框一次请求）；可与位置关键词/--match 组合成三框搜索（2026-12-26 新增）；"
                               "联想下拉取平台标准 title")
    p_search.add_argument("--range", default=None, choices=["all", "present", "past"], metavar="范围",
                          help="职位名称框匹配范围：all=全部职位（任意一段经历）/ present=目前职位（只匹配最近一段）/ "
                               "past=过往职位（第 2 段及以后）；仅与 --job 搭配有效（2026-12-25 新增）；"
                               "对 --job 的全部职位词生效")
    p_search.add_argument("--match", default="all", choices=["all", "any"], metavar="匹配逻辑",
                          help="关键词框匹配逻辑：all=包含全部关键词（默认，AND）/ any=包含任意关键词（OR，2026-12-25 新增）；"
                               "仅对关键词框有效（位置参数/--kws）；与 --job 同用时作用于位置关键词框（2026-12-26 新增）；⚠️ --job 与 --kws 同用时 --kws 被忽略（职位框模式只接受位置关键词）")
    p_search.add_argument("--city", default=None, help="筛选器：目前城市，多选逗号分隔（如：成都,重庆,绵阳 → 一次搜索覆盖多城）")
    p_search.add_argument("--years", default=None, help="筛选器：工作年限（如：5-10年）")
    p_search.add_argument("--edu", default=None, help="筛选器：教育经历（如：本科）")
    p_search.add_argument("--pages", type=int, default=1,
                          help="翻页抓取页数（默认 1 页=30 卡；目标公司/大厂命中常超 30 卡，建议 --pages 2~3；每多翻一页计入每日量控）")
    p_search.add_argument("--filter", action="append", default=None, metavar="标签=值",
                          help="通用筛选器，可重复：如 --filter '期望城市=深圳' --filter '统招/非统招=统招'；值支持逗号多选；标签以结果页 .search-item-title 文本为准")
    p_search.add_argument("--keep-open", action="store_true", default=False,
                          help="结果页抓完不关闭（留作人工复看/勾筛选器的工作台；默认关闭防标签页堆积）")
    p_search.add_argument("--force", action="store_true", default=False,
                          help="越过每日搜索上限强行继续（2026-12-19 实测当日 51 次触发账号异常告警，默认超限即硬停）")
    p_resume = sub.add_parser("resume", help="读取简历详情页文本（常驻模式下页面保持打开 + 驻留滚动拟真）", parents=[common])
    p_resume.add_argument("target", nargs="+",
                          help="语义地址（首选）：姓名 公司 等关键词，如 `hlc resume 毛 九洲君合`——"
                          "hlc 从底稿唯一命中后自动解析编号（Agent 命令行零随机字符）。"
                          "也接受完整 URL（人类后门，编号走闸门）")
    p_resume.add_argument("--force", action="store_true", default=False,
                          help="越过细抓节奏限制（冷却/每日上限/最小间隔）强行继续，风险自负")
    p_resume.add_argument("--api", action="store_true", default=False,
                          help="API 模式：直接调 resume-view 接口拿 JSON（不开页面、零渲染），风控面最小；"
                               "需要常驻浏览器（hlc daemon start），失败自动回退页面模式")
    p_resume.add_argument("--allow-unknown-rid", action="store_true", default=False,
                          help="跳过「编号必须在底稿/档案中」闸门——仅限插件/人工通道的新编号；"
                          "手抄必错（4 起事故实证），默认拒收")
    p_closetab = sub.add_parser("closetab", help="按 res_id 关闭常驻浏览器里的简历标签页（评分不过线清场）", parents=[common])
    sub.add_parser("tabs", help="枚举常驻浏览器已开标签页（零平台访问零配额；批量开页前先查防重复烧配额）", parents=[common])
    p_closetab.add_argument("res_ids", nargs="+", help="search 结果里的 resume_id，可多个")
    p_greet = sub.add_parser("greet", help="打开候选人沟通框（默认只填不发，发送键留给人）", parents=[common])
    p_greet.add_argument("target", nargs="+",
                         help="语义地址（姓名 公司，如 `hlc greet 刘 泸州金宸`）或裸 resume_id（人类后门）")
    p_greet.add_argument("--message", default=None, help="自定义招呼语（默认只开框不填）")
    p_greet.add_argument("--wait", type=int, default=300, help="等待人工发送的秒数")
    p_greet.add_argument("--allow-unknown-rid", action="store_true", default=False,
                         help="跳过「编号必须在底稿中」闸门（同 resume；仅限插件/人工通道新编号）")
    p_greet.add_argument("--force", action="store_true", default=False,
                          help="越过打招呼节奏限制（冷却/每日上限/最小间隔）强行继续，风险自负")
    p_sniff = sub.add_parser("sniff", help="监听页面接口（逆向辅助）", parents=[common])
    p_sniff.add_argument("--url", default=None)
    p_sniff.add_argument("--duration", type=int, default=60)
    # ---- LinkedIn 子命令（2026-12-31 阶段一；需 --platform linkedin 或独立默认走 linkedin）----
    p_lsearch = sub.add_parser("l-search", help="LinkedIn 人搜（等价 --platform linkedin search）", parents=[common])
    p_lsearch.add_argument("keyword", help="搜索关键词（必填；公司/城市是 facet 不是搜索词）")
    p_lsearch.add_argument("--city", default=None,
                           help="城市 facet：明文名须已在 config/hlinkedin.json geo_urns 建映射（LinkedIn 只认数字 URN，明文被静默忽略——发现 4）")
    p_lsearch.add_argument("--company", default=None,
                           help="现公司 facet：同上走 company_urns 映射")
    p_lsearch.add_argument("--network", default=None,
                           help="人脉度数 facet：F(一度)/S(二度)/O(三度+)，逗号多选，如 F,S（发现 5）")
    p_lsearch.add_argument("--years", default=None,
                           help="工作年限筛选器（如：5-10年）；⚠️ LinkedIn 免费版无直接年龄筛选器，此参数需 Sales Navigator 或待实测")
    p_lsearch.add_argument("--seniority", default=None,
                           help="职级筛选器（Entry/Associate/Senior/Director/Executive）；需 Sales Navigator")
    p_lsearch.add_argument("--function", default=None,
                           help="职能筛选器（如 Engineering/Marketing/Sales）；需 Sales Navigator")
    p_lsearch.add_argument("--past-company", default=None,
                           help="过往公司 facet：同 company_urns 映射")
    p_lsearch.add_argument("--school", default=None,
                           help="学校 facet：同 company_urns 映射（需在 config/hlinkedin.json school_urns 建映射）")
    p_lsearch.add_argument("--industry", default=None,
                           help="行业 facet：同 company_urns 映射（需在 config/hlinkedin.json industry_urns 建映射）")
    p_lsearch.add_argument("--job", default=None,
                           help="职位名称筛选（当前/过往职位包含该关键词）")
    p_lsearch.add_argument("--match", default="natural", choices=["natural", "boolean"],
                           help="搜索模式：natural（自然语言，空格分隔 AND）/ boolean（支持 AND/OR/NOT/引号短语）")
    p_lsearch.add_argument("--pages", type=int, default=1,
                           help="翻页页数（默认 1 页=10 卡；count_dom≥10 或 hint_pages 提示未尽必须 --pages 2~3，硬闸门同猎聘）")
    p_lsearch.add_argument("--keep-open", action="store_true", default=False,
                           help="结果页抓完不关闭（人工复看工作台）")
    p_lsearch.add_argument("--force", action="store_true", default=False,
                           help="越过节奏/上限强行继续，风险自负")
    p_lprofile = sub.add_parser("l-profile", help="LinkedIn 个人页细抓（等价 --platform linkedin profile）", parents=[common])
    p_lprofile.add_argument("ref", help="语义地址（姓名 公司，如 `hlc l-profile 盖春峰 京东安联`）、"
                            "个人页 URL 或裸 slug（后两者为人类后门，slug 走闸门）")
    p_lprofile.add_argument("--force", action="store_true", default=False,
                            help="越过细抓节奏限制强行继续，风险自负")
    p_lprofile.add_argument("--allow-unknown-rid", action="store_true", default=False,
                            help="跳过「slug 必须在底稿中」闸门——错 slug 会静默抓错人，默认拒收")
    p_lgreet = sub.add_parser("l-greet", help="LinkedIn 打招呼（默认只填不发；--send 由 agent 代发，2027-01-02 用户授权）",
                              parents=[common])
    p_lgreet.add_argument("ref", help="语义地址（姓名 公司）、个人页 URL 或裸 slug（人类后门）")
    p_lgreet.add_argument("--message", default=None, help="自定义招呼语（默认只开框不填）")
    p_lgreet.add_argument("--wait", type=int, default=300, help="等待人工发送的秒数")
    p_lgreet.add_argument("--send", action="store_true", default=False,
                          help="UI 按钮路径代发（填入校验不过=拒绝发送不空发）")
    p_lgreet.add_argument("--api-send", action="store_true", default=False,
                          help="Voyager API 直发邀请+备注——**默认禁用**，仅用户明确指令"
                               "（2027-01-02 风控裁定：绕过 UI 节奏，暴露面更大；备注配额 ~3/月）")
    p_lgreet.add_argument("--force", action="store_true", default=False,
                          help="越过打招呼节奏限制强行继续，风险自负")
    p_lgreet.add_argument("--allow-unknown-rid", action="store_true", default=False,
                          help="跳过「slug 必须在底稿中」闸门（同 l-profile）")
    p_lconnect = sub.add_parser("l-connect", help="LinkedIn 浏览器裸邀（不发备注不烧月配额；纯元素点击，API 冻结）",
                                parents=[common])
    p_lconnect.add_argument("ref", help="语义地址（姓名 公司）、个人页 URL 或裸 slug")
    p_lconnect.add_argument("--force", action="store_true", default=False,
                            help="越过打招呼节奏限制强行继续，风险自负")
    p_lconnect.add_argument("--allow-unknown-rid", action="store_true", default=False,
                            help="跳过「slug 必须在底稿中」闸门（同 l-profile）")
    p_risk = sub.add_parser("risk", help="查看/清除本地风控停止记录", parents=[common])
    p_risk.add_argument("--clear", action="store_true")
    p_risk.add_argument("--confirm-agent-flag", action="store_true",
                        help="账号级 Agent 标记的人工确认解除（需配合 --clear）")
    p_budget = sub.add_parser("budget", help="查看/设置当日预算档位（爬坡 20/30/40/50/120；150=硬顶档仅用户明示授权）", parents=[common])
    p_budget.add_argument("tier", nargs="?", type=int, default=None, choices=[20, 30, 40, 50, 120, 150],
                          help="省略=只查看；给 20/30/40/50/120/150=设置当前档位")
    p_budget.add_argument("--note", default="", help="升档备注（哪个案子的批量需求）")
    p_act = sub.add_parser("activity", help="报数：今日已用 N/当档 M（#9 教训①执行前报数）", parents=[common])
    p_act.add_argument("--manual", type=int, default=None, metavar="N",
                       help="记账 N 次人工/插件用量（真人浏览+Hunter Capture 抓取），堵报数低估")
    p_daemon = sub.add_parser("daemon", help="常驻浏览器管理：start/stop/status/restart", parents=[common])
    p_daemon.add_argument("action", nargs="?", default="status",
                          choices=["start", "stop", "status", "restart"],
                          help="start=拉起常驻 Chrome（CDP 复用）；stop=关闭；status=查看；restart=重启")
    sub.add_parser("quit", help="兼容命令：浏览器已常驻时等效 hlc daemon stop", parents=[common])

    args = ap.parse_args(argv)
    try:
        # 平台路由：--platform 全局参数 + l-* 前缀命令隐含 linkedin
        if args.cmd.startswith("l-"):
            config.set_platform("linkedin")
        else:
            config.set_platform(args.platform)
        if args.cmd == "login":
            _emit(login_mod.run_login(), args.json)
        elif args.cmd == "search":
            results = []
            # 公司定向：所有公司名合并成一次搜索（搜索公司框支持多公司，一次塞多家）
            companies = None
            if args.company:
                companies = []
                for c in args.company:
                    companies.extend([p.strip() for p in re.split(r"[,，、]", c) if p.strip()])
                if not companies:
                    _emit({"ok": False, "error": "--company 为空"}, args.json)
                    return 1
            kws = args.kws or ([args.keyword] if args.keyword else None)
            # 职位词多值：可重复 --job / 逗号顿号分隔，全部合成多 tag 一次请求（OR 命中）
            jobs = None
            if args.job:
                jobs = []
                for j in args.job:
                    jobs.extend([p.strip() for p in re.split(r"[,，、]", j) if p.strip()])
                if not jobs:
                    _emit({"ok": False, "error": "--job 为空"}, args.json)
                    return 1
            # 四种模式：纯关键词 / 纯公司 / 公司+关键词组合 / 职位名称框（--job，可再组 --company）
            if not companies and not kws and not jobs:
                _emit({"ok": False, "error": "缺少搜索词：位置参数/--kws 给关键词，或 --company 给公司名，或 --job 给职位词"}, args.json)
                return 1
            if jobs:  # --job 模式独立成一次搜索（不与 --kws 批混跑；位置关键词进关键词框）
                if args.kws:
                    print("⚠️ --kws 与 --job 同用时忽略 --kws（职位框模式只接受位置关键词）", file=sys.stderr)
                r = search_mod.run_search(args.keyword, args.city, args.years, args.edu,
                                          pages=args.pages, extra_filters=_parse_kv(args.filter),
                                          force=args.force, keep_open=args.keep_open,
                                          company=companies or None,
                                          job=jobs, job_range=args.range, match=args.match)
                _emit(r, args.json)
                return 0 if r.get("ok") else 1
            if companies and not kws:
                kws = [None]
            for kw in kws:
                r = search_mod.run_search(kw, args.city, args.years, args.edu,
                                           pages=args.pages, extra_filters=_parse_kv(args.filter),
                                           force=args.force, keep_open=args.keep_open,
                                           company=companies, match=args.match)
                results.append(r)
                if not r.get("ok"):
                    label = kw or "、".join(companies or [])
                    print(f"『{label}』失败，批量剩余 {len(kws) - len(results)} 组不再执行（避免对着风控墙继续撞）",
                          file=sys.stderr)
                    break
            if args.json:
                print(json.dumps(results if len(results) > 1 else results[0], ensure_ascii=False, indent=2))
            else:
                for r in results:
                    _emit(r, False)
        elif args.cmd == "resume":
            _emit(resume_mod.run_resume(" ".join(args.target), force=args.force, use_api=args.api,
                               allow_unknown_rid=args.allow_unknown_rid), args.json)
        elif args.cmd == "tabs":
            _emit({"ok": True, "tabs": browser_mod.list_tabs()}, args.json)
        elif args.cmd == "closetab":
            closed = browser_mod.close_tabs(args.res_ids)
            _emit({"ok": True,
                   "message": f"已关闭 {len(closed)} 个标签页",
                   "closed": closed,
                   "not_found": [r for r in args.res_ids if r not in closed]}, args.json)
        elif args.cmd == "greet":
            _emit(greet_mod.run_greet(" ".join(args.target), args.message, args.wait, force=args.force,
                               allow_unknown_rid=args.allow_unknown_rid), args.json)
        elif args.cmd == "sniff":
            _emit(sniff_mod.run_sniff(args.url, args.duration), args.json)
        elif args.cmd == "l-search":
            from . import linkedin as linkedin_mod
            r = linkedin_mod.run_search(args.keyword, city=args.city, company=args.company,
                                        network=args.network, years=args.years,
                                        seniority=args.seniority, function=args.function,
                                        past_company=args.past_company,
                                        school=args.school, industry=args.industry,
                                        job=args.job,
                                        match_mode=args.match,
                                        pages=args.pages,
                                        force=args.force, keep_open=args.keep_open)
            _emit(r, args.json)
            return 0 if r.get("ok") else 1
        elif args.cmd == "l-profile":
            from . import linkedin as linkedin_mod
            _emit(linkedin_mod.run_profile(args.ref, force=args.force,
                                     allow_unknown_rid=args.allow_unknown_rid), args.json)
        elif args.cmd == "l-greet":
            from . import l_greet as l_greet_mod
            _emit(l_greet_mod.run_greet(args.ref, args.message, args.wait, force=args.force,
                                   allow_unknown_rid=getattr(args, 'allow_unknown_rid', False),
                                   send=getattr(args, "send", False),
                                   api_send=getattr(args, "api_send", False)), args.json)
        elif args.cmd == "l-connect":
            from . import l_greet as l_greet_mod
            _emit(l_greet_mod.run_connect_bare(args.ref, force=args.force,
                                          allow_unknown_rid=getattr(args, "allow_unknown_rid", False)), args.json)
        elif args.cmd == "risk":
            if args.clear:
                _emit(risk.clear(confirm_agent_flag=getattr(args, "confirm_agent_flag", False)), args.json)
            else:
                print(json.dumps(risk.status(), ensure_ascii=False, indent=2))
        elif args.cmd == "budget":
            if args.tier is not None:
                _emit(activity.set_budget(args.tier, note=args.note), args.json)
            else:
                _emit({"ok": True, "tier": activity.budget(),
                       "effective_cap": activity.effective_cap(),
                       "summary": activity.summary()}, args.json)
        elif args.cmd == "activity":
            if args.manual is not None:
                if args.manual < 0:
                    _emit({"ok": False, "error": "--manual 不能为负"}, args.json)
                    return 1
                activity.bump("manual", args.manual)
                _emit({"ok": True, "message": f"已记账人工/插件用量 +{args.manual}",
                       "summary": activity.summary()}, args.json)
            else:
                _emit({"ok": True, "report": activity.report(), "summary": activity.summary()}, args.json)
        elif args.cmd == "daemon":
            if args.action == "start":
                _emit(daemon_mod.start(), args.json)
            elif args.action == "stop":
                _emit(daemon_mod.stop(), args.json)
            elif args.action == "restart":
                _emit(daemon_mod.restart(), args.json)
            else:
                print(json.dumps(daemon_mod.status(), ensure_ascii=False, indent=2))
        elif args.cmd == "quit":
            cur = daemon_mod.status()
            if cur.get("running"):
                _emit(daemon_mod.stop(), args.json)
            else:
                _emit({"ok": True, "message": "无常驻浏览器在运行；临时模式每条命令自动关闭，登录态保留在 state/profile/"}, args.json)
    except risk.RiskBlocked as e:
        _emit({"ok": False, "error": str(e)}, args.json)
        return 2
    except Exception as e:  # noqa: BLE001
        _emit({"ok": False, "error": f"{type(e).__name__}: {e}"}, args.json)
        return 1
    return 0
