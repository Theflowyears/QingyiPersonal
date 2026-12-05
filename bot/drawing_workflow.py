"""Research, generate and deliver a requested drawing through supplied channel callbacks."""
import asyncio
import re
import time


_SKIN_KW = re.compile(
    r"(婚纱|泳装|泳池|时装|礼服|圣诞|新年|春节|夏日|和风|洛丽塔|lo裙|燕尾|制服|旗袍|汉服"
    r"|女仆|兔女郎|魔法少女|机甲|暗夜|月光|繁花|远征|归乡|音律|孤星|遗尘|燃灰|锈锤)"
)

async def _draw_progress_tip(say, delay):
    """画太久主动开口：3 分钟还没出图就问一句「继续等还是换画师」。

    实测 flare 正常 90~140 秒出图；超过 180 秒基本就是排队卡住了。
    与其让人干等，不如把选择权交回去——但注意只是**问**，
    原任务不会被取消：先出的先发，后到的走回收器补发，两张都不丢。
    """
    try:
        await asyncio.sleep(delay)
        await say("这张有点慢了，都三分钟了。要继续等我这幅，"
                  "还是换个画师重画一张？说一声就行——不过这边出图了我还是会发的呐。")
    except asyncio.CancelledError:
        raise
    except Exception:
        pass


async def draw_with_research(prompt, group_id, user_id, is_private, *, say, send_image, budget, timeout):
    """画图新流程：先查资料 -> 简短汇报 -> 再生图（期间可被叫停）。"""
    import draw_flow
    import image_gen

    key = str(group_id) if group_id else ("p" + str(user_id))

    # 上一张还没画完又催「重新画一张」——两个任务都出图、两张都发，就是这次的事故。
    # 同群/同私聊只允许一个在画；新请求进来先把旧的取消掉（用户既然重提就是要新的）。
    try:
        import draw_flow as _df0
        if _df0.has_pending(key):
            _old_subject = _df0.mark_cancel(key)
            print("[绘图] 新请求挤掉旧任务：%s" % (_old_subject or "?"), flush=True)
            await asyncio.sleep(0.2)
    except Exception:
        pass

    draw_flow.gc()
    draw_flow.register(key, prompt)
    draw_flow.PENDING[key]['requester'] = str(user_id)
    try:
        # ① 认角色 + 判断是不是明日方舟
        import character_ref as cref
        names = []
        try:
            names = cref.extract_characters(prompt) or []
        except Exception:
            names = []
        subject = names[0] if names else ""
        ark = False
        try:
            ark = bool(cref.is_arknights(prompt))
        except Exception:
            ark = False

        # 【快路】flare 可用时直接生图，不做检索和长描述。
        # 之前每张图都要先让视觉模型写 9000+ token 的外貌描述，实测 58.5 秒，
        # 用户盯着日志四十秒看不到任何生图请求。flare 本身认得角色，
        # 参考图直接丢给 image_gen 用就行，描述这步纯属浪费。
        _fast = False
        try:
            _fast = bool(image_gen.flare_ready())
        except Exception:
            _fast = False

        # 检索限 20 秒：超了就拿现有结果直接画，不让她在那儿干等。
        draw_flow.stage(key, "search")
        print("[绘图] 开始检索 subject=%s ark=%s" % (subject or "(场景)", ark), flush=True)
        _t_res = time.time()
        try:
            _skin = ""
            try:
                _m = _SKIN_KW.search(prompt)
                if _m:
                    _skin = _m.group(1)
            except Exception:
                _skin = ""
            got = await asyncio.wait_for(
                draw_flow.gather(subject or "", full_text=prompt, ark=ark,
                                 budget=budget, skin_kw=_skin),
                timeout=timeout)
        except asyncio.TimeoutError:
            print("[绘图] 检索超时 %.0fs，直接画" % timeout, flush=True)
            got = {"ok": False, "desc": "", "source": "", "images": []}
        except Exception as _ge:
            print("[绘图] 检索异常 %s" % type(_ge).__name__, flush=True)
            got = {"ok": False, "desc": "", "source": "", "images": []}
        print("[绘图] 检索结束 %.1fs" % (time.time() - _t_res), flush=True)

        if draw_flow.cancelled(key):
            draw_flow.clear(key)
            print("[绘图] 检索阶段被叫停", flush=True)
            return

        if _fast:
            pass        # 快路不汇报，直接画
        elif not got.get("ok"):
            # 查不到就说一声，凭印象画
            pass        # 查不到就不吭声，直接画
            got = {"desc": "", "source": "", "images": []}
        else:
            # ③ 简短汇报（用户可据此喊停）
            report = draw_flow.build_report(subject, got.get("desc") or "", got.get("source") or "")
            await say(report)
            print("[绘图] 已汇报：%s" % report[:70], flush=True)
            draw_flow.log_draw(subject=subject or "", report=report,
                               desc=got.get("desc") or "",
                               source=got.get("source") or "",
                               images=len(got.get("images") or []),
                               ok=True, seconds=got.get("seconds") or 0)

        # ④ 组装最终提示词（详细描述优先）
        final_prompt = prompt
        if got.get("desc"):
            final_prompt = ("【外表特征 · 必须严格还原】" + got["desc"] + "\n\n画面内容：" + prompt)

        # 「画你自己 / 我和你吃饭」这类图，她的形象是唯一的——
        # 人设里那段蓝发示例角色女仆装必须原样带上，不然模型会自由发挥
        # （上次就画成福特机器人了）。查参考图那条路对"她自己"没意义，直接注入。
        try:
            _self_pat = re.compile(
                r"(你自己|你本人|你的画像|自画像|画(一张)?(个)?你(自己|本人)|"
                r"(我|咱|咱们|我们)(和|跟|同)你.{0,6}(合影|一起|吃饭|玩|拍|照|合照)|"
                + r"(画|来)(一?张)?.{0,4}(咱们|我们|我和你|你和我).{0,4}合[影照]|"
                + r"(咱们?|我们|我和你|你和我)[^。！？]{0,3}合[个]?影|"
                + r"合[个]?影[^。！？]{0,4}(画|来)一?[张点]?|"
                + r"你(长什么样|什么样子|的样子)|"
                # 「你和主人坐在一起吃饭」——她本人在画里的同行请求，主语是她自己
                + r"|你(和|跟|同)[^。！？]{1,12}(一起|坐着?|吃饭|玩|拍|照|坐|合影))")
            if _self_pat.search(prompt or "") or _self_pat.search(subject or ""):
                import whale_persona as _wp
                _look = _wp.APPEARANCE.replace("【你的形象 · 唯一版本，谁让你画\"你自己\"或\"我和你合影\"都按这个来】",
                                  "【画中角色「清漪」的固定形象 · 必须严格还原】")
                final_prompt = _look + "\n\n" + final_prompt
                print("[绘图] 已注入自我形象设定", flush=True)
        except Exception as _ap_e:
            print("[绘图] 形象注入失败 " + type(_ap_e).__name__, flush=True)

        if draw_flow.cancelled(key):
            draw_flow.clear(key)
            print("[绘图] 汇报后被叫停", flush=True)
            return

        draw_flow.stage(key, "drawing")
        _tip = asyncio.create_task(_draw_progress_tip(say, 180))
        _t_draw = time.time()

        # 迟到回调：flare 超时降级后原任务还在服务端跑，图最终出来时补发。
        # 前提是没有被新请求/喊停取消——key 还在 pending 且没标 cancel 才发。
        async def _late_send(path, url):
            try:
                import draw_flow as _df2
                if not _df2.has_pending(key) or _df2.cancelled(key):
                    print("[绘图] 迟到图已作废（被叫停或已被新图取代）", flush=True)
                    return
                ok = await send_image(path)
                if ok:
                    await say("喏，刚才那张磨磨蹭蹭的终于画完了，补上。")
                    print("[绘图] 迟到图已补发", flush=True)
            except Exception as _lse:
                print("[绘图] 迟到图发送失败 " + type(_lse).__name__, flush=True)

        try:
            res = await image_gen.generate(final_prompt, late_cb=_late_send,
                session='private:' + str(user_id) if is_private else 'group:' + str(group_id),
                visibility='private' if is_private else 'group')
        finally:
            _tip.cancel()
            print("[绘图] 生成阶段耗时 %.1fs" % (time.time() - _t_draw), flush=True)

        # ⑤ 出图后如果用户已经喊停，就丢掉不发
        if draw_flow.cancelled(key):
            draw_flow.clear(key)
            print("[绘图] 出图后被叫停，已丢弃", flush=True)
            return

        if not res.get("ok"):
            _kind = str(res.get("kind") or "")
            if _kind == "refused":
                # 被内容审核挡回来。不能沉默——先说一句，再换个稳妥角度重画一次。
                print("[绘图] 被拒，换稳妥角度重试", flush=True)
                await say("啧，这种我可不画——换个正经点的姿势，我给你画好看。")
                try:
                    import image_gen as _ig2
                    res = await image_gen.generate(_ig2.soften_prompt(prompt),
                        session='private:' + str(user_id) if is_private else 'group:' + str(group_id),
                        visibility='private' if is_private else 'group')
                except Exception:
                    res = {"ok": False, "kind": "refused"}
                if not res.get("ok"):
                    await say("还是不行。这张我就不画了，你换个别的。")
                    draw_flow.clear(key)
                    return
            else:
                await say("画砸了，" + str(res.get("error"))[:40] + "。我重试一次？")
                draw_flow.clear(key)
                return

        ok = await send_image(res.get("path"))
        if ok:
            print("[绘图] 已发送 " + str(res.get("path")), flush=True)
            draw_flow.log_draw(subject=subject or "",
                               desc=(got.get("desc") or "")[:400],
                               source=got.get("source") or "",
                               images=1, ok=True,
                               seconds=res.get("seconds") or 0)
        else:
            await say("画是画好了，可我传不上去呐。")
        draw_flow.clear(key)
    except Exception as e:
        import traceback as _tb
        print("[绘图] 流程异常 " + type(e).__name__ + ": " + str(e)[:120], flush=True)
        _tb.print_exc()
        # 异常也必须回一句，否则用户以为她装死
        try:
            await say("这次没画成，我这儿出了点岔子。等会儿再试？")
        except Exception:
            pass
        draw_flow.clear(key)
