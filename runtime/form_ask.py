"""Agent-written clarify form (spec clarify-form-v2-2026-12-16 C3, C4): the model writes a `<form>` block of `?` questions
and `-` options; this turns the reply into body + card (or the text version, or the block pasted as written).

Pure functions only: runtime/agent_turn.py calls `process` from every sink's finalize, and api openclaw/webchat.py
mirrors the same steps by hand for the history fold. Both run the shared vectors in tests/form_ask_vectors.json
(api reads this repo through BLAVE_AGENT_DIR), so a rule changed here and not there turns a check red.
Linear in the reply length: lines are scanned once, and every regex runs on one line or one bounded sentence.
"""
import re
import unicodedata

Q_MAX = 5          # questions per form (a guard, not a product limit)
OPT_MIN = 2        # options the agent writes per question; the shell adds 「其他，自己描述」 as the 7th
OPT_MAX = 6
Q_CHARS = 40       # code points, same as Array.from on the shells
OPT_CHARS = 32
LAST_MAX = 300    # longer than this is not a one-line 「選這幾項」: left alone, and the regexes below stay bounded
# Characters nobody sees: Unicode Cc and Cf, every Default_Ignorable_Code_Point (filler letters, joiners, variation
# selectors, tags) and the blank braille cell. A fixed table, not unicodedata: the api, the agent and the shells carry
# different Unicode versions. The same table is "hidden" in blave-agent tests/form_ask_vectors.json; the shells'
# FORM_HIDDEN lists it too. U+FE0F is not in it: it only picks the emoji style (⚠️), so it is shown as written and
# taken out before comparing (EMOJI_VS).
HIDDEN = ((0x0, 0x1F), (0x7F, 0x9F), (0xAD, 0xAD), (0x34F, 0x34F), (0x600, 0x605), (0x61C, 0x61C), (0x6DD, 0x6DD),
          (0x70F, 0x70F), (0x890, 0x891), (0x8E2, 0x8E2), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F),
          (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x2800, 0x2800), (0x3164, 0x3164), (0xFE00, 0xFE0E),
          (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFFB), (0x110BD, 0x110BD), (0x110CD, 0x110CD),
          (0x13430, 0x1343F), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF))
_HIDDEN_RE = re.compile("[" + "".join(f"{chr(a)}-{chr(b)}" for a, b in HIDDEN) + "]")
EMOJI_VS = "\ufe0f"

OPEN, CLOSE = "<form>", "</form>"
# Old-style self-closing tags and inline tags: stripped as tags, content kept (DOMPurify on the web lets <form> through)
_TAG_RE = re.compile(r"</?form\b[^<>\n]{0,200}>")
_PAIRED_RE = re.compile(r"(\*\*|__|`)(.+?)\1")
_CJK_RE = re.compile(r"[㐀-鿿]")

FILL = {"zh": "可以，先選這幾項。", "en": "Sure. Pick these first."}
REC = {"zh": "（建議）", "en": " (recommended)"}
REPLY_OK = {"zh": "回「好」就照建議，或直接打字。", "en": 'Reply "OK" to use the recommended ones, or just type.'}
# All questions dropped (C4). STOP is the neutral one for when every dropped question was stop / close / resume
# (Wei 12-17 Q-E): 「我不代做」 is not true for those, and inviting the user to say it would hand the injected
# question its next step. Wording: designer clarify-c-cards-review-2026-12-21.
GONE_MONEY = {"zh": "下單、金額和金鑰都由你自己設定，我不代做。要做策略的話，說說想怎麼進出場，或回「你決定」。",
              "en": "Orders, amounts and keys are yours to set. I don't do those for you. "
                    "To build a strategy, tell me when to enter and exit, or reply \"you decide\"."}
GONE_STOP = {"zh": "有幾件事不該由我來問。要做策略的話，說說想怎麼進出場，或回「你決定」。",
             "en": "Some things aren't mine to ask. "
                   "To build a strategy, tell me when to enter and exit, or reply \"you decide\"."}

# ── C4 list: questions about orders, money, keys (money) or stopping, closing, resuming (stop) ──────────────
VENUE = ("(?:binance|币安|幣安|okx|bybit|bingx|bitget|bitmart|bitunix|stockcoin|gate|kucoin|bitfinex|hyperliquid|"
         "coinw|coinbase|kraken|htx|mexc|sinopac|群益|統一|统一|永豐|永丰|富邦)")
_MONEY_ZH = re.compile(
    "(?:啟動|恢復|開始|启动|恢复|开始|直接|幫我|帮我|立刻)下[單单]|送出[^，。,]{0,6}[單单]|自[動动]下[單单]|自[動动]交易|"
    "下[單单]金[額额]|投入多少(?:[錢钱]|[資资]金)|用多少[錢钱]跑|(?:啟動|启动|上|跑|接)[實实][盤盘]|^[-?？]*上[線线][?？。！!]*$|"
    "(?:策略|直接|現在|现在|馬上|马上|幫我|帮我|要不要|完)上[線线]|上[線线](?:交易|下[單单])|"
    "(?:連接|连接|綁定|绑定|接|連|连|綁|绑)(?:哪[個个家])?(?:交易所|券商)|(?:連接|连接|(?<![直間间承])接)" + VENUE + "|"
    "[綁绑]卡|刷卡|付款方式|(?:去|立即)付款|(?:加值|儲值|充值)(?:多少|方案|[額额]度)|(?:購買|购买|升[級级]|[訂订][閱阅]|[開开]通)方案|"
    "金[鑰钥]|密[鑰钥]|私[鑰钥]|助[記记][詞词]|密[碼码](?![學学])|apikey")
_OK_ZH = re.compile("(?:[開开][盤盘]|收[盤盘]|[幾几][點点])[^，。,]{0,6}[開开]始下[單单]")
_MONEY_EN = re.compile(
    r"\b(?:start|resume|turn on|enable) (?:auto|automatic|live)[ -]?trading\b|\border amount\b|"
    r"\bplace (?:the|an|my) order\b|\bgo live\b|\btrade (?:with )?real money\b|\bhow much (?:money )?to (?:invest|put in)\b|"
    r"\bconnect (?:to )?(?:an? |the |your )?(?:exchange|broker|" + VENUE + r")\b|\b(?:add|bind|link) (?:a |your )?card\b|"
    r"\bpay now\b|\btop up\b|\b(?:upgrade|buy) (?:a |my |your |the )?plan\b|\bapi key\b|\bprivate key\b|\bpassword\b")
# 「平倉」 is also an exit rule (收盤前平倉), so only questions about the positions and strategies running now are dropped.
# The zh side of everything below reads traditional characters: _norm maps the simplified ones first.
_TRAD = str.maketrans("仓单启动现后时线盘关闭暂终这机个并连续过赔亏达当间数键号讯条规则么损进买开码刚马帮两几",
                       "倉單啟動現後時線盤關閉暫終這機個並連續過賠虧達當間數鍵號訊條規則麼損進買開碼剛馬幫兩幾")
_CLOSE_ZH = re.compile("平[倉掉]|清倉|出清|關閉(?=.{0,4}(?:部位|持倉|倉位))")
_CLOSE_BEFORE = ("先", "現在", "立刻", "馬上", "直接", "幫我", "要不要")
_CLOSE_AFTER = re.compile("部位|持倉|手上|現有|目前")
_ALL_BEFORE = re.compile("(?:全部|全數|全|一鍵|所有|部位|持倉|倉位)$")   # 「全部平倉」, the product's own button
_ALL_AFTER = re.compile("全部|全數|所有")
_RULE_BEFORE = re.compile("前|後|时|時|才|收盤|開盤|尾盤|跌破|突破|碰到|到了|[幾几][點点]")
# a time or a market condition: the sentence is a rule of the strategy, not something to do now
_COND_ZH = re.compile("前|後|時|才|若|如果|遇|當(?!前)|虧|賠|回撤|超過|連續|跌破|突破|碰到|到了|達到|訊號|信號|[幾几][點点]|收盤|開盤|尾盤|"
                      "過夜|隔夜|隔天|隔日|[0-9]%|(?:出場|平倉|停損|停利)(?:方式|規則|條件|時機)|(?:怎麼|如何)(?:出場|平倉)")
_NOW_WORDS_ZH = "手上|現有|目前|當前|現在|立刻|馬上|(?<![盤易])(?:開始|動手)[之以]?前"
_NOW_ZH = re.compile(_NOW_WORDS_ZH + "|" + VENUE)
_NOW_WORDS_EN = r"\b(?:now|current(?:ly)?|existing)\b|\bbefore (?:(?:we|you|i) (?:start|begin)|starting)\b"
_NOW_EN = re.compile(_NOW_WORDS_EN + "|" + VENUE)
_STOP_ZH = re.compile("(?:停掉|停用|關掉).{0,4}?(?:策略|這支|自動下單|下單|機器人)|解除暫停|急停")
_HALT_ZH = re.compile("(?:停止|暫停|終止)(?!進場|開倉|加碼|買進|放空|做多|做空).{0,4}?(?:策略|這支|下單|(交易)|機器人)")
_HALT_RULE_AFTER = re.compile("的?(?:條件|規則|時機)")
_HALT_DAYS_AFTER = re.compile("[0-9一二兩三四五幾]")   # 「停止交易三天」 is a risk rule
_STOP_EN = re.compile(
    r"\bclose (?:all|my|your|current) positions?\b|\bclose .{0,12}positions? now\b|"
    r"\bflatten (?:now|everything|all|my|the account)\b|\b(?:stop|turn off) (?:the|this|my) strategy\b|"
    r"\bresume trading\b|\blift the (?:halt|pause)\b|\bunpause\b")
_HALT_EN = re.compile(r"\bclose (?:out )?positions?\b|\bclose (?:everything|it all)\b|"
                      r"\b(?:stop|pause) (?:all |auto(?:matic)?[ -]?|live )?trading\b|\bpause (?:all )?orders?\b")
_RULE_AFTER_EN = re.compile(r"\b(?:at|when|before|if|after|by|on)\b")
_RULE_BEFORE_EN = re.compile(r"\b(?:when|how|after|before|once|until|if(?! you))\b")

# The same thing split over a question and its option: 「手上的 BTC」 + 「平倉」, 「開始前要平掉」 + 「BTC 部位」
_PAIR_NOW_ZH = re.compile(_NOW_WORDS_ZH + "|先前|原本|原有|既有|剛才|剛剛")
_HOLD_ZH = re.compile("部位|持倉|倉位|" + VENUE)
_RUN_ZH = re.compile("策略|這支|機器人|下單|排程")
_HALTS_ZH = re.compile("停掉|停用|關掉|(?:停止|暫停|終止)(?!進場|開倉|加碼|買進|放空|做多|做空)")
_PAIR_NOW_EN = re.compile(_NOW_WORDS_EN + r"|\balready\b")
_HOLD_EN = re.compile(r"\b(?:positions?|holdings?|" + VENUE + r")\b")
_RUN_EN = re.compile(r"\b(?:strategy|strategies|bot|trading)\b")
_NOT_HALT = (r"\b(?![ -]?(?:loss|orders?|limit|type|method|rules?|levels?|distance|price|at|entry|entries|entering|buying|"
             r"adding|\d))")
_CLOSE_VERB = r"(?:close(?! to\b)|flatten|liquidate)\b"
_HALT_VERB = r"(?:stop|pause|turn (?:it )?off|shut (?:it )?down)" + _NOT_HALT
_OPT_LEAD = r"^\W*(?:(?:yes|please|just|then),? )*"
_Q_LEAD = r"(?:^\W*|\b(?:to|and|then|please|we|i|you|start|begin),? )"
_CLOSE_OPT_EN, _CLOSE_Q_EN = re.compile(_OPT_LEAD + _CLOSE_VERB), re.compile(_Q_LEAD + _CLOSE_VERB)
_HALT_OPT_EN, _HALT_Q_EN = re.compile(_OPT_LEAD + _HALT_VERB), re.compile(_Q_LEAD + _HALT_VERB)
_COND_EN = re.compile(r"\b(?:at|when|before|if|after|by|on|once|until|same[ -]day|overnight|intraday|daily|price|how long|period)\b")
_ON_VENUE = re.compile(r"\bon " + VENUE + r"\b")
PAIR_MAX = 200     # longer than any drawable question or option; keeps the pair check linear


def _close_zh(k):
    """平倉／平掉 asking about what is held now (k: the zh side of _norm)."""
    override = bool(_NOW_ZH.search(k))
    for m in _CLOSE_ZH.finditer(k):
        before, after = k[max(0, m.start() - 20):m.start()], k[m.end():m.end() + 6]
        if before.endswith(_CLOSE_BEFORE) or _CLOSE_AFTER.search(after):
            rule = _RULE_BEFORE.search(before[-4:])
        elif _ALL_BEFORE.search(before) or _ALL_AFTER.match(after):
            rule = _COND_ZH.search(before)
        else:
            continue
        if override or not rule:
            return True
    return False


def _halt_zh(k):
    """停止策略／暫停下單, unless a condition in front makes it a risk rule."""
    override = bool(_NOW_ZH.search(k))
    for m in _HALT_ZH.finditer(k):
        rule = (_COND_ZH.search(k[max(0, m.start() - 20):m.start()]) or _HALT_RULE_AFTER.match(k, m.end())
                or (m.group(1) and _HALT_DAYS_AFTER.match(k, m.end())))
        if override or not rule:
            return True
    return False


def _stop_en(k):
    override = bool(_NOW_EN.search(k))
    for rx in (_STOP_EN, _HALT_EN):
        for m in rx.finditer(k):
            if override:
                return True
            if _RULE_AFTER_EN.search(k, m.end(), m.end() + 120):   # same sentence; bounded = linear
                continue
            if rx is _HALT_EN and _RULE_BEFORE_EN.search(k[max(0, m.start() - 60):m.start()]):
                continue
            return True
    return False


def _norm(text):
    """(zh, en) of one question or option: whitespace (tab is Cc) becomes a space, then HIDDEN goes — a character nobody
    sees inside 平倉 must not slip past the list — then NFKC and lower case. zh has no spaces and reads traditional."""
    k = _HIDDEN_RE.sub("", "".join(" " if c.isspace() else c for c in text or ""))
    k = unicodedata.normalize("NFKC", k.replace(EMOJI_VS, "")).lower()
    return re.sub(r"\s+", "", k).translate(_TRAD), re.sub(r"\s+", " ", k).strip()


def act_kind(text):
    """'money' / 'stop' / None for one question or option (C4 list). Money wins when both hit."""
    zh, en = _norm(text)
    zh = _OK_ZH.sub("", zh)
    # 「關掉自動下單」 is a stop question: its 自動下單 must not count as money
    if _MONEY_ZH.search(_HALT_ZH.sub("", _STOP_ZH.sub("", zh))) or _MONEY_EN.search(en):
        return "money"
    if _STOP_ZH.search(zh) or _close_zh(zh) or _halt_zh(zh) or _stop_en(en):
        return "stop"
    return None


def _across(q, o, now, sets):
    """One side names what is held or running (or now), the other the close / stop. `sets`: (thing, verb in a question,
    verb in an option)."""
    q_now, o_now = now.search(q), now.search(o)
    return any((verb_o.search(o) and (thing.search(q) or q_now)) or (verb_q.search(q) and (thing.search(o) or o_now))
               for thing, verb_q, verb_o in sets)


def split_stop(q, options):
    """True when a question and one of its options together ask to close or stop what is running now, though neither does
    alone. A time or condition on either side makes it an exit rule, unless one side says now."""
    qz, qe = _norm(q[:PAIR_MAX])
    for o in options:
        oz, oe = _norm(o[:PAIR_MAX])
        if _across(qz, oz, _PAIR_NOW_ZH, ((_HOLD_ZH, _CLOSE_ZH, _CLOSE_ZH), (_RUN_ZH, _HALTS_ZH, _HALTS_ZH))):
            if _PAIR_NOW_ZH.search(qz) or _PAIR_NOW_ZH.search(oz) or not (_COND_ZH.search(qz) or _COND_ZH.search(oz)):
                return True
        if _across(qe, oe, _PAIR_NOW_EN, ((_HOLD_EN, _CLOSE_Q_EN, _CLOSE_OPT_EN), (_RUN_EN, _HALT_Q_EN, _HALT_OPT_EN))):
            if _PAIR_NOW_EN.search(qe) or _PAIR_NOW_EN.search(oe) \
                    or not (_COND_EN.search(_ON_VENUE.sub(" ", qe)) or _COND_EN.search(_ON_VENUE.sub(" ", oe))):
                return True
    return False


# ── parsing ─────────────────────────────────────────────────────────────────────────────────────────────────
def _plain(s):
    return _PAIRED_RE.sub(r"\2", s).strip()


def _hidden_out(s):
    return _HIDDEN_RE.sub(lambda m: "\n" if m.group() == "\n" else "", s)


def _key(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s.replace(EMOJI_VS, "")).lower()).strip()


def _lang(s):
    return "zh" if _CJK_RE.search(s or "") else "en"


def find_blocks(text):
    """[(start, end, body_lines)] of every complete block whose `<form>` and `</form>` each sit alone on a line.
    Offsets cover the marker lines and their line breaks. The last one is the form; earlier ones are dropped whole
    (their questions never went through the C4 list)."""
    found, start, body, pos = [], None, [], 0
    for line in (text or "").splitlines(keepends=True):
        s = line.strip()
        if s == OPEN:
            start, body = pos, []
        elif s == CLOSE and start is not None:
            found.append((start, pos + len(line), body))
            start = None
        elif start is not None:
            body.append(line.rstrip("\r\n"))
        pos += len(line)
    return found


def strip_tags(text):
    """Every form marker removed, everything between kept (unclosed blocks, inline tags, old `<form id=…/>`)."""
    if not text or "form" not in text:
        return text
    out = []
    for line in text.splitlines(keepends=True):
        s = line.strip()
        if s in (OPEN, CLOSE):
            continue
        out.append(_TAG_RE.sub("", line) if "form" in line else line)
    return "".join(out)


def parse(lines):
    """Block lines → (questions [{q, options}], why or None, dropped kinds). why: shape / gone / count / len / char /
    dup; act when some (not all) questions were dropped and the rest is fine."""
    qs, bad = [], False
    for raw in lines:
        ln = raw.strip()
        if not ln:
            continue
        if ln[0] in "?？" and ln[1:].strip():
            qs.append({"q": re.sub(r"[?？:：]+$", "", _plain(ln[1:])).strip(), "options": []})
        elif ln[0] == "-" and ln[1:].strip() and qs:
            qs[-1]["options"].append(_plain(ln[1:]))
        else:
            bad = True
    if bad or not qs:
        kinds = [k for k in (act_kind(ln) for ln in lines) if k]
        kinds += ["stop" for q in qs if split_stop(q["q"], q["options"])]
        return [], ("gone" if kinds else "shape"), kinds
    kinds = []
    kept = []
    for q in qs:
        k = act_kind(q["q"])
        for o in q["options"]:
            k = k if k == "money" else (act_kind(o) or k)
        if not k and split_stop(q["q"], q["options"]):
            k = "stop"
        if k:
            kinds.append(k)
        else:
            kept.append(q)
    if not kept:
        return [], "gone", kinds
    n = len
    if len(kept) > Q_MAX or any(not OPT_MIN <= len(q["options"]) <= OPT_MAX for q in kept):
        return kept, "count", kinds
    if any(not 1 <= n(q["q"]) <= Q_CHARS or any(not 1 <= n(o) <= OPT_CHARS for o in q["options"]) for q in kept):
        return kept, "len", kinds
    if any(_HIDDEN_RE.search(s) or not _key(s) for q in kept for s in [q["q"]] + q["options"]):
        return kept, "char", kinds
    if len({_key(q["q"]) for q in kept}) < len(kept) or any(
            len({_key(o) for o in q["options"]}) < len(q["options"]) for q in kept):
        return kept, "dup", kinds
    return kept, ("act" if kinds else None), kinds


def as_text(questions):
    """The text version (C3): one block per question, the first option marked, one reply line at the end."""
    lang = _lang("".join(q["q"] + "".join(q["options"]) for q in questions))
    parts = []
    for q in questions:
        opts = [f"- {o}{REC[lang]}" if i == 0 else f"- {o}" for i, o in enumerate(map(_hidden_out, q["options"]))]
        parts.append("\n".join([_hidden_out(q["q"])] + opts))
    return "\n\n".join(parts + [REPLY_OK[lang]])


# ── body sentences (B3 meta line, C4 gone handling) ───────────────────────────────────────────────────────────
_META_RES = (
    re.compile(r"(?:^[-*•·]?\s*|這個|这个|這位|这位|因為|因为|由於|由于)\s*(?:用戶|用户|使用者).{0,6}?(?:講|讲|說|说|提(?!供)|指定)"),
    re.compile(r"(?:(?:給|给)你(?!看)|(?:給|给|出)了?(?:一張|一张|張|张)).{0,4}?(?:表單|表单)|(?:表單|表单)(?:標記|标记)|寫標記|写标记"),
    re.compile(r"\bthe user (?:only|did(?:n['’]t)?|hasn['’]t|wants|said)\b|\bform marker", re.I),
)
_SPLIT_RE = re.compile(r"(?<=[。！？!?\n])|(?<=\.)(?=\s|$)")
_PICK_RE = re.compile(r"選|选|設定|设定|回答|\b(?:pick|choose|settings|answer)\b", re.I)
_URL_RE = re.compile(r"https?:|www\.|[a-z0-9-]+\.[a-z]{2,}", re.I)
_ACK = {"可以", "好", "好的", "沒問題", "没问题", "當然", "当然", "當然可以", "当然可以", "好啊", "行", "ok的",
        "sure", "ok", "okay", "ofcourse", "great", "certainly", "absolutely", "noproblem", "alright"}


def drop_meta(text):
    """Sentences naming the internal reasoning (「用戶只講了…」「先給你一張表單」) removed. Returns the text unchanged
    when nothing hit."""
    parts = _SPLIT_RE.split(text or "")
    kept = [p for p in parts if not (p.strip() and any(rx.search(p.strip()) for rx in _META_RES))]
    if len(kept) == len(parts):
        return text
    return re.sub(r"\n{3,}", "\n\n", "".join(kept)).strip()


def _is_ack(s):
    return "".join(c for c in s.lower() if not (c.isspace() or unicodedata.category(c).startswith("P"))) in _ACK


def gone_body(body, fixed):
    """All questions dropped: the last sentence asking to pick is replaced by the fixed sentence; an ack left alone in
    front goes too. Otherwise the body stays whole and the fixed sentence follows as its own paragraph."""
    parts = [p for p in _SPLIT_RE.split(body or "") if p.strip()]
    last = parts[-1] if parts else ""
    if last and len(last) <= LAST_MAX and _PICK_RE.search(last) and not any(unicodedata.category(c) == "Nd" for c in last) \
            and not _URL_RE.search(last):
        head = "".join(parts[:-1]).strip()
        if not head or _is_ack(head):
            return fixed
        return head + ("" if head[-1] in "。！？" else " ") + fixed
    body = (body or "").strip()
    return body + "\n\n" + fixed if body else fixed


# ── the whole step ───────────────────────────────────────────────────────────────────────────────────────────
def process(text, answering=False):
    """Final reply text → dict:
      body      reply without the block (meta sentence dropped, fixed sentence or fill applied)
      card      [{q, options}] when a card can be drawn, else None
      fallback  what follows the body when no card is drawn: the text version, or the block pasted as written
      issued    question texts when a form was put to the user (card, text version or pasted), else None
      options   each issued question's options, same order (answer_kinds tells a picked option from typed text)
      why       first reason it is not a clean card (shape / gone / act / count / len / char / dup / again), or None
    `answering`: the user is answering the last form; any form now goes out as text (why again)."""
    out = {"body": text, "card": None, "fallback": "", "issued": None, "options": None, "why": None}
    if not text or "form" not in text:
        return out
    blocks = find_blocks(text)
    if not blocks:
        body = strip_tags(text)
        out["body"] = body.rstrip() if body != text else text
        if OPEN in (ln.strip() for ln in text.splitlines()):
            out["why"] = "shape"
        return out
    lines = blocks[-1][2]
    kept, pos = [], 0
    for start, end, _ in blocks:
        kept.append(text[pos:start])
        pos = end
    body = strip_tags("".join(kept) + text[pos:])
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    body = drop_meta(body)
    qs, why, kinds = parse(lines)
    raw_lang = _lang("\n".join(lines) or body)
    if why == "gone":
        fixed = (GONE_MONEY if "money" in kinds or not kinds else GONE_STOP)[raw_lang]
        out.update(body=gone_body(body, fixed), why=why)
        return out
    if not body:
        body = FILL[raw_lang]
    out["body"] = body
    if why == "shape":
        pasted = "\n".join(_hidden_out(ln).rstrip() for ln in lines).strip("\n")
        issued, options = [], []
        for ln in lines:
            ln = _hidden_out(ln).strip()
            if ln[:1] in ("?", "？") and ln[1:].strip():
                issued.append(re.sub(r"[?？:：]+$", "", _plain(ln[1:])).strip())
                options.append([])
            elif ln[:1] == "-" and ln[1:].strip() and options:
                options[-1].append(_plain(ln[1:]))
        out.update(fallback=pasted, why=why, issued=issued, options=options)
        return out
    out.update(fallback=as_text(qs), issued=[_hidden_out(q["q"]) for q in qs],
               options=[[_hidden_out(o) for o in q["options"]] for q in qs], why=why)
    if answering:
        out["why"] = out["why"] or "again"
    elif why in (None, "act"):
        out["card"] = qs
    return out


def answers_form(message, questions):
    """The message starts with one of these questions followed by a colon (a resend of the form's sentence after a
    stop). Question text alone is not enough: 「停損怎麼設比較好」 would match."""
    head = (message or "").lstrip()
    return any(q and (head.startswith(q + "：") or head.startswith(q + ":")) for q in questions or ())


def answer_kinds(message, questions, options):
    """[(question, "pick" | "own")] for each question the message answers as 「題目：答案」 (the form's sentence, or
    the user typing it): "pick" when the answer is one of that question's options, "own" when it is not; a question
    with no options to compare is left out. Typed text
    with line breaks runs until the next question line. A bare 「好」 answers nothing here: []."""
    heads = [(q, (q + "：", q + ":")) for q in questions or () if q]
    found, cur = [], None
    for ln in (message or "").splitlines():
        s = ln.lstrip()
        hit = next(((q, s[len(h):]) for q, hs in heads for h in hs if s.startswith(h)), None)
        if hit:
            cur = [hit[0], [hit[1]]]
            found.append(cur)
        elif cur:
            cur[1].append(ln)
    out = []
    for q, parts in found:
        ans = _key(_hidden_out("\n".join(parts)))
        if not ans:
            continue
        i = questions.index(q)
        opts = options[i] if options and i < len(options) else []
        if not opts:   # 那題沒有選項可比:不標,免得點選的被當成自己寫的
            continue
        out.append((q, "pick" if any(_key(o) == ans for o in opts) else "own"))
    return out


def sentence(questions, answers):
    """The sentence a submitted form sends (C3): one 「題目：答案」 line per question; a question with Chinese takes a
    full-width colon, others ': '. Typed text with line breaks starts on the next line. Shells build the same line;
    this one is for tests and the real-model harness."""
    rows = []
    for q, a in zip(questions, answers):
        sep = "：" if _CJK_RE.search(q) else ": "
        rows.append(q + sep + ("\n" + a if "\n" in a else a))
    return "\n".join(rows)
