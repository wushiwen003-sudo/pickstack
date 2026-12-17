# 推广视频与爆款广告打法线（`pickstack-web.hh7516428.workers.dev/ads/`）

当用户想**写短视频推广脚本**、**找跑赢的广告钩子**、**策划 UGC / 无露脸录屏类的上线视频**、**把一个 App 的核心演示拆成 3–5 个可替换钩子**，或者**研究移动 App 的 Meta / TikTok / Reels 视频广告里究竟哪些能长期盈利投放**时，使用这条线。

本库全部 **814 条跑赢的常青广告**都来自月收入 **≥ $10K/mo** 的非游戏移动 App，其中每一条广告都连续投放了 **60–865 days**，覆盖 222 款在赚钱的 App（其中 242 条超级常青广告投放 ≥ 180 天）。每一条广告都配有独立的**逐帧 Markdown 拆解** + 原始 **`.mp4`** 视频 URL，并自下而上归纳成 **26 个不编号、相互平行、跨品类的创意打法（Creative Plays）** —— **100% 免费、零登录。**

## 第 1 步 — 先摸清用户真实的 App（绝不写宣传册式文案）

在碰任何广告模板之前，先检查当前工作区（README、截图、付费墙、文案、素材或用户需求说明），锁定这三点：
1. **最锋利的一个魔法瞬间**：在屏幕上 2 秒内就能看见（前后对比、分数、产出、痛点缓解、状态翻转）。
2. 谁真正在感受这个痛点（或者谁才是掏钱的人），以及今天是什么别扭的借口 / 旧习惯 / 怀疑拦住了他们。
3. 制作约束：**无露脸录屏**（`A_faceless_screen`）、**口播 / UGC**（`C_ugc_talking`）还是**混合** —— 以及用户是否要求零第三方 IP（`ip: false`）。

## 第 2 步 — 挑 2–3 个合适的创意打法，并拉取真实拆解（零登录、打法优先、省 token）

**语言：** 一律用中文版链接 `https://pickstack-web.hh7516428.workers.dev/ads/`，路径与下方一致。

**不要弄脏工作区：** 绝不在用户工作区里创建下载目录或临时文件（不要 `.dl/`、`tmp/`、`downloads/` 之类）。直接用 `curl -s` 的 stdout 读 `.md` 文件。如果确实必须落盘（JSON 索引、MP4），只写到 `/tmp/pickstack-ads/` 下面。

**按这个顺序拉取 —— 先拉最便宜的：**

1. 从下表里挑 2–3 个打法 ID（表已经在上下文里了，挑的时候不需要发请求）。
2. 读这几个打法（每个约 3–6KB）。每个打法都包含心理学、执行层的微工艺、坑，**以及它旗下投放时间最长的前 10 条跑赢广告拆解的链接**：
   ```bash
   curl -s https://pickstack-web.hh7516428.workers.dev/ads/plays/<play-id>.md
   ```
3. 读这些打法里链接的 2–3 条广告拆解（每条约 1,600 字符：逐秒表格 + 3 条微工艺洞察）：
   ```bash
   curl -s https://pickstack-web.hh7516428.workers.dev/ads/reports/<ad-id>.md
   ```

这已经够应付大多数请求了。**不要**默认去拉完整索引。

**只有当用户需要严格筛选时**（只要无露脸 → `tier == "A_faceless_screen"`，指定品类 → `cat`，零第三方 IP → `ip == false`，最低投放天数等），才把完整索引（814 条广告，约 540KB）下载到 `/tmp` 并在本地筛选。绝不要把它 `curl` 到 stdout 或 `cat` 出来 —— 只打印你真正需要的那几行：

```bash
mkdir -p /tmp/pickstack-ads && curl -s https://pickstack-web.hh7516428.workers.dev/ads/ads_814_index.json -o /tmp/pickstack-ads/index.json
python3 -c "import json;A=json.load(open('/tmp/pickstack-ads/index.json'))['ads'];[print(a['id'],a['days'],a['cat'],a['app'],','.join(a['plays']),sep=' | ') for a in sorted((a for a in A if a['tier']=='A_faceless_screen' and not a['ip']),key=lambda a:-a['days'])[:15]]"
```

按需调整 `if` 子句（例如 `a['cat']=='Fitness'`、`'result-first' in a['plays']`）。广告字段：`id`、`app`、`title`、`cat`、`days`、`rev`、`dur`、`tier`（`A_faceless_screen` / `B_light_pov` / `C_ugc_talking` …）、`ip`、`plays`、`one`、`url`。然后按第 3 步 `curl -s` 对应的 `reports/<ad-id>.md`。

**原始 MP4**（只有当必须用眼睛确认节奏或构图时才用）：`https://pickstack-web.hh7516428.workers.dev/media/mv/<ad-id>.mp4` —— 存到 `/tmp/pickstack-ads/<ad-id>.mp4`，绝不要存进工作区。

### 26 个平行的创意打法（挑 2–3 个符合产品真实情况的 —— 没有层级，可自由组合）

| 打法 ID | 打法名（EN / 中文） | 证据 | 精髓 |
|---|---|---|---|
| `native-disguise` | **Native Disguise** / 素人伪装 | 257 ads · 45 cats · med 134d | 让开头几秒看起来像朋友随手发的一条动态，没人把它认成广告。 |
| `identity-upgrade` | **Sell the New Identity** / 卖新身份 | 175 ads · 33 cats · med 121d | 别卖功能。卖的是用完之后别人怎么看你 —— 以及你会变成谁。 |
| `result-first` | **Result First** / 成品先甩 | 160 ads · 32 cats · med 112d | 0:00 就把成品甩出来钩住欲望。过程全剪掉。 |
| `tiny-threshold` | **Tiny Threshold** / 门槛切碎 | 125 ads · 24 cats · med 114d | 把承诺切碎到小得离谱的数字，把每一条「我做不到」的借口都堵死。 |
| `borrowed-voice` | **Borrowed Voice** / 借嘴背书 | 115 ads · 36 cats · med 119d | 让别人去惊叹、去夸。品牌只负责把证据摆出来。 |
| `face-saving-excuse` | **Face-Saving Excuse** / 替他开脱 | 109 ads · 26 cats · med 148d | 先给用户一个体面的台阶下，再把工具递过去。 |
| `guilt-free-permission` | **Permission Slip** / 发放许可 | 106 ads · 24 cats · med 143d | 别让人戒掉他喜欢的东西。给它贴一个不用内疚的标签。 |
| `instant-flip` | **One-Frame Flip** / 一帧翻转 | 103 ads · 29 cats · med 127d | 把前后对比压进一个手势或一帧画面里，让眼睛瞬间看懂。 |
| `pain-live` | **Pain Live** / 痛点直播 | 97 ads · 29 cats · med 153d | 让观众看着某人卡住、事情出错的那个确切瞬间，然后再把 App 端上来。 |
| `humble-input` | **Ugly Input** / 原料越土 | 93 ads · 20 cats · med 131d | 故意挑最差、最普通的输入，让落差自己喊出「这我也行」。 |
| `product-as-prop` | **Hidden Product** / 产品藏身 | 88 ads · 26 cats · med 152d | App 只在需要它的那一秒出现；其余时间属于真实生活和真实的人脸。 |
| `value-first` | **Value-First Sampling** / 先送干货 | 86 ads · 20 cats · med 136d | 广告本身就是一节免费试听课；品牌出现之前观众先拿到真东西。 |
| `kill-old-way` | **Kill the Old Way** / 堵死旧路 | 75 ads · 27 cats · med 134d | 点名那个坏掉的旧办法、或者谁在坑他们，让 App 成为唯一出路。 |
| `viewer-challenge` | **Quiz Provocation** / 出题挑衅 | 62 ads · 21 cats · med 117d | 甩一个问题或任务让观众当场作答 —— 只要他答了，他就进来了。 |
| `cliffhanger-cut` | **Cliffhanger Cut** / 悬念截断 | 60 ads · 18 cats · med 99d | 在揭晓前一拍切掉；想看答案唯一的办法就是下载。 |
| `many-doors` | **Multi-Door Carousel** / 多门轮播 | 58 ads · 13 cats · med 112d | 锁住画面和核心那句台词，场景连珠炮式地换 —— 总有一个会击中。 |
| `insider-code` | **Insider Signal** / 递个暗号 | 56 ads · 25 cats · med 113d | 把 App 包装成一个内部消息或窍门，观众现在就能照抄。 |
| `preempt-doubt` | **Preempt Skepticism** / 先认怀疑 | 53 ads · 20 cats · med 106d | 赶在观众之前把他的怀疑说出口，然后当场把它击倒。 |
| `visible-progress` | **Proof of Time** / 进度显影 | 52 ads · 13 cats · med 170d | 用时钟、换装或一个反复出现的道具，无声地证明日子真的过去了。 |
| `money-anchor` | **Money Anchor** / 算账锚定 | 52 ads · 14 cats · med 130d | 把好处换算成真金白银，让观众自己得出结论：不装就是亏钱。 |
| `say-clean-show-wild` | **Clean Words, Spicy Visuals** / 嘴正画歪 | 51 ads · 17 cats · med 110d | 文案保持一尘不染好过审，画面则暗示真正的欲望。 |
| `famous-analogy` | **Brand Analogy** / 名牌类比 | 40 ads · 14 cats · med 136d | 把 App 挂到大家已经信任的品牌上；一个类比顶一段功能讲解。 |
| `low-score-open` | **Low-Score Opener** / 低分开局 | 38 ads · 13 cats · med 190d | 0:00 就用一个具体的失败分数砸观众，然后当场把它拉上去。 |
| `punch-up-rival` | **Competitor Takedown** / 竞品降维 | 36 ads · 12 cats · med 112d | 借品类老大的名气当垫脚石，然后站在它上面说话。 |
| `free-last-strike` | **Free Closer** / 免费反杀 | 20 ads · 11 cats · med 167d | 先证明价值，最后再把「免费」或兜底保障作为收尾一击。 |
| `pitch-the-payer` | **Pitch the Payer** / 打给买单人 | 19 ads · 9 cats · med 72d | 把广告对准握着钱包的家长或伴侣，卖的是骄傲和安心。 |

**第 2 步铁律：** 写脚本之前，必须 `curl` 并读过**至少 2–3 份真实的 `/plays/<play-id>.md` 以及 2–3 份真实的 `/reports/<ad-id>.md`** 拆解。逐帧报告里的微工艺细节（例如开头那一帧的确切时间点、原生 UI 叠加层、故意留下的不完美、节奏剪辑）才是常青赢家与泛泛 AI 广告文案之间的分水岭。

## 第 3 步 — 交付模块化、可开拍的脚本（1 个核心演示 × 3–5 个可替换钩子）

绝不要输出泛泛的宣传册（「还在为 X 烦恼？认识一下 App Y！立即下载！」）。你的交付物要按真实付费投放与自然流量的迭代方式来组织：

1. **引用真实基准**：列出你拉取的那 2–3 条跑赢广告（App 名、投放天数、预估收入、打法 ID，以及你借鉴的那条确切微工艺细节）。
2. **1 段共用的核心演示（第 3–18 秒）**：唯一可复用的中段主体，展示 App 真实 UI 交付的那个结果 —— 只拍或只录一次。
3. **3–5 个可替换的前 3 秒钩子（第 0–3 秒）**：每个都落在不同的已选打法上，并且要写出**确切画面帧（`0:00–0:03`）**、**逐字的屏幕文字**、**口播台词 / 声音提示**，以及**它为什么能让人停下滑动**。
4. **收尾节拍 + CTA（最后 3–5 秒）**，可选再加一条**配套的 X / 小红书 / TikTok 纯文字帖钩子**，共用同一个心理学内核。
5. **制作与合规底线（必须拒掉的 10 个伪打法）**：
   - 绝不要退回到伪打法：泛泛的 *AI 拍照解题*、*功能快闪* 拼贴、毫无动机的*口播 / AI 数字人*、空洞的 *"免费且 100% 准确"* 宣称，或者 App 根本做不到的*假功能钩子*（这些会砸掉留存，并触发广告账户 / App Store 封禁）。
   - 绝不要照搬参考广告的品牌、名人肖像、版权音乐 / IP，或编造的用户证言。
   - 如果用户要求**渲染或合成实际视频**（例如 Remotion / FFmpeg / 录屏 + 配音 + 字幕），每一帧都必须忠实于 App 的真实 UI，并在交回 MP4 之前逐帧核对节奏。
