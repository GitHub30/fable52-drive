"""Street-name localisation: ja -> en / zh / ko / vi from hand-written kana readings."""
import re

READ = {
 "曽根崎通": "そねざき|どおり", "なにわ筋": "なにわ|すじ", "大阪市道九条梅田線": "くじょう うめだ|せん", "新御堂筋": "しんみどう|すじ",
 "市道梅田線": "うめだ|せん", "御堂筋": "みどう|すじ", "都島通": "みやこじま|どおり", "神明筋": "しんめい|すじ", "堂島上通": "どうじま かみ|どおり",
 "万歳橋筋": "まんざいばし|すじ", "四つ橋筋": "よつばし|すじ", "堂島中通": "どうじま なか|どおり", "堂島浜通": "どうじま はま|どおり",
 "堂島船大工通": "どうじま ふなだいく|どおり", "新地本通": "しんち ほん|どおり", "市道南北線": "なんぼく|せん", "扇町通": "おうぎまち|どおり",
 "助成橋筋": "じょせいばし|すじ", "太融寺表門筋": "たいゆうじ おもてもん|すじ", "寺町通": "てらまち|どおり", "露天神表門筋": "つゆのてんじん おもてもん|すじ",
 "永楽町通": "えいらくちょう|どおり", "大路治": "おおじじ|", "太融寺西門筋": "たいゆうじ にしもん|すじ", "堂島北町通": "どうじま きたまち|どおり",
 "永楽町北通": "えいらくちょう きた|どおり", "水晶橋筋": "すいしょうばし|すじ", "真砂町通": "まさごちょう|どおり", "露天神東門筋": "つゆのてんじん ひがしもん|すじ",
 "老松通り": "おいまつ|どおり", "老松通": "おいまつ|どおり", "堂島北通": "どうじま きた|どおり", "西筋": "にし|すじ", "大阪市道中津太子橋線": "なかつ たいしばし|せん",
 "銭観音筋": "ぜにかんのん|すじ", "中筋": "なか|すじ", "兎我野町通": "とがのちょう|どおり", "中崎町筋": "なかざきちょう|すじ",
 "絹笠町二番町通": "きぬがさちょう にばんちょう|どおり", "法心寺筋": "ほうしんじ|すじ", "法界寺筋": "ほうかいじ|すじ", "絹笠町筋": "きぬがさちょう|すじ",
 "稲荷山筋": "いなりやま|すじ", "十三筋": "じゅうそう|すじ", "西福寺筋": "さいふくじ|すじ", "長池筋": "ながいけ|すじ", "東筋": "ひがし|すじ",
 "絹笠町三番町通": "きぬがさちょう さんばんちょう|どおり", "大阪市道大阪環状線": "おおさか かんじょう|せん", "樋之筋": "ひの|すじ", "天満浜通": "てんま はま|どおり",
 "梅新南ランプ": "うめしん みなみ|らんぷ", "圓頓寺筋": "えんとんじ|すじ", "市道大阪駅北通線": "おおさかえき きたどおり|せん", "中央川庄筋": "ちゅうおう かわしょう|すじ",
 "上ノ口町筋": "かみのくちちょう|すじ", "東口女坂筋": "ひがしぐち おんなざか|すじ", "たぬき小路": "たぬき|こうじ", "西口筋": "にしぐち|すじ",
 "二重門筋": "にじゅうもん|すじ", "出入橋": "でいりばし|", "あみだ池筋": "あみだいけ|すじ", "扇町公園北通": "おうぎまちこうえんきた|どおり",
 "田蓑橋筋": "たみのばし|すじ", "栴檀木橋筋": "せんだんのきばし|すじ", "中之島通": "なかのしま|どおり", "若松町二番町通": "わかまつちょうにばんちょう|どおり",
 "若松町三番町通": "わかまつちょうさんばんちょう|どおり", "樋上町二番町通": "ひかみちょうにばんちょう|どおり", "与力町筋": "よりきまち|すじ",
 "東梅ヶ枝町筋": "ひがしうめがえちょう|すじ", "富田町筋": "とんだちょう|すじ", "九専寺筋": "きゅうせんじ|すじ", "白子島町通": "しらこじまちょう|どおり",
 "筑前蔵屋敷筋": "ちくぜんくらやしき|すじ", "肥後島町通": "ひごじまちょう|どおり", "上中之島町通": "かみなかのしまちょう|どおり", "築島町筋": "つきしまちょう|すじ",
 "木幡町筋": "こばたちょう|すじ", "南木幡町通": "みなみこばたちょう|どおり",
}
SPECIAL = {
 "国道176号": dict(en="National Route 176", zh="国道176号", ko="국도 176호선", vi="Quốc lộ 176"),
 "国道176号線": dict(en="National Route 176", zh="国道176号", ko="국도 176호선", vi="Quốc lộ 176"),
 "御堂筋": dict(en="Midosuji", zh="御堂筋", ko="미도스지", vi="Đại lộ Midosuji"),
 "新御堂筋": dict(en="Shin-Midosuji", zh="新御堂筋", ko="신미도스지", vi="Đại lộ Shin-Midosuji"),
}
ROMA = {"あ": "a", "い": "i", "う": "u", "え": "e", "お": "o", "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko", "さ": "sa", "し": "shi", "す": "su",
 "せ": "se", "そ": "so", "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to", "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no", "は": "ha",
 "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho", "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo", "や": "ya", "ゆ": "yu", "よ": "yo", "ら": "ra",
 "り": "ri", "る": "ru", "れ": "re", "ろ": "ro", "わ": "wa", "を": "o", "ん": "n", "が": "ga", "ぎ": "gi", "ぐ": "gu", "げ": "ge", "ご": "go", "ざ": "za",
 "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo", "だ": "da", "ぢ": "ji", "づ": "zu", "で": "de", "ど": "do", "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be",
 "ぼ": "bo", "ぱ": "pa", "ぴ": "pi", "ぷ": "pu", "ぺ": "pe", "ぽ": "po"}
YOON = {"ゃ": "a", "ゅ": "u", "ょ": "o"}

def syllables(kana):
    out = []; i = 0
    while i < len(kana):
        c = kana[i]
        if c == "っ": out.append("Q"); i += 1; continue
        if c == " ": out.append("-"); i += 1; continue
        r = ROMA[c]
        if i + 1 < len(kana) and kana[i + 1] in YOON:
            y = YOON[kana[i + 1]]
            r = (r[:-1] + y) if r in ("shi", "chi", "ji") else (r[:-1] + "y" + y)
            i += 1
        out.append(r); i += 1
    # long vowels: o+u -> o, u+u -> u, o+o -> o
    res = []; longed = False
    for s in out:
        if res and not longed and s == "u" and res[-1][-1] in "ou" and res[-1] not in ("Q", "-"): longed = True; continue
        if res and not longed and s == "o" and res[-1][-1] == "o" and res[-1] not in ("Q", "-"): longed = True; continue
        longed = False; res.append(s)
    return res

def romaji(kana):
    sy = syllables(kana); s = ""
    for i, x in enumerate(sy):
        if x == "-": s += "-"
        elif x == "Q":
            nxt = sy[i + 1] if i + 1 < len(sy) else ""; s += "t" if nxt.startswith("ch") else nxt[:1]
        elif x == "n" and i + 1 < len(sy) and sy[i + 1][0] in "bmp": s += "m"
        else: s += x
    return s

CHO = {"": 11, "k": 15, "g": 0, "s": 9, "sh": 9, "z": 12, "j": 12, "t": 16, "ch": 14, "ts": 10, "d": 3, "n": 2, "h": 18, "f": 18, "b": 7, "p": 17,
       "m": 6, "y": 11, "r": 5, "w": 11}
JUNG = {"a": 0, "i": 20, "u": 13, "e": 5, "o": 8, "ya": 2, "yu": 17, "yo": 12, "wa": 9}
def hangul(kana):
    sy = syllables(kana); out = []
    for i, x in enumerate(sy):
        if x == "-": out.append(" "); continue
        if x == "Q":
            if out: out[-1] = chr(ord(out[-1]) + 19)
            continue
        if x == "n":
            if out and out[-1] != ' ' and (ord(out[-1]) - 0xAC00) % 28 == 0: out[-1] = chr(ord(out[-1]) + 4)
            continue
        m = re.match(r"^(sh|ch|ts|[kgsztdnhfbpmyrwj]?)(y?[aiueo])$", x)
        c, v = m.group(1), m.group(2)
        if c == "y" or c == "w": v = c + v[-1]; c = ""
        if c in ("sh", "j", "ch") and v[0] != "y" and v in ("a", "u", "o"): v = "y" + v if c == "sh" else v
        if c == "ts" or (c in ("s", "z") and v == "u"): v = "eu" if False else v
        cho = CHO[c]
        if i == 0 or sy[i - 1] == '-':   # word-initial unvoiced stops are written lax in the official transcription
            cho = {15: 0, 16: 3, 14: 12}.get(cho, cho)
        jung = JUNG[v] if v in JUNG else JUNG[v[-1]]
        if (c in ("s", "z", "ts")) and v == "u": jung = 18      # ㅡ
        out.append(chr(0xAC00 + (cho * 21 + jung) * 28))
    return "".join(out)

ZH = {"曽": "曾", "線": "线", "島": "岛", "歳": "岁", "橋": "桥", "浜": "滨", "門": "门", "楽": "乐", "東": "东", "銭": "钱", "観": "观", "兎": "兔", "絹": "绢",
      "稲": "稻", "長": "长", "満": "满", "圓": "圆", "頓": "顿", "駅": "站", "環": "环", "ノ": "之", "り": "", "つ": "", "屋": "屋", "敷": "敷", "蔵": "藏",
      "專": "专", "専": "专", "与": "与", "枝": "枝", "ヶ": "之", "築": "筑", "幡": "幡", "園": "园", "状": "状", "栴": "栴", "檀": "檀"}
ZHW = {"なにわ": "浪速", "たぬき": "狸", "ランプ": "匝道", "あみだ": "阿弥陀"}
SUF = {"すじ": ("-suji", "스지"), "どおり": ("-dori", "도리"), "せん": (" Line", "선"), "こうじ": ("-koji", "코지"), "らんぷ": (" Ramp", " 램프"), "": ("", "")}

LEARNT = set()   # READ entries taken from OSM (their English comes from name:en where there is one)
OSMN = {}    # name -> {"hira", "en", "ko", "zh"} learnt from the OSM tags of the named ways

def _kata2hira(s):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)

def learn(ways):
    """Picks up readings (name:ja-Hira) and translations (name:en/ko/zh) of street names from OSM ways."""
    for w in ways:
        t = w.get("tags", {}); n = t.get("name")
        if not n or "highway" not in t: continue
        e = OSMN.setdefault(n, {})
        for k, kk in (("name:ja-Hira", "hira"), ("name:ja_kana", "hira"), ("name:en", "en"), ("name:ko", "ko"), ("name:zh", "zh")):
            if t.get(k) and kk not in e: e[kk] = t[k]
    for n, e in OSMN.items():
        if n in READ or "hira" not in e: continue
        h = _kata2hira(e["hira"]).replace("　", " ").strip()
        for suf in ("すじ", "どおり", "とおり", "せん", "こうじ"):
            if h.endswith(suf) and len(h) > len(suf):
                h = h[:-len(suf)].rstrip() + "|" + ("どおり" if suf == "とおり" else suf); break
        else:
            h = h + "|"
        base = h.split("|")[0]
        try:
            if base and all(c in ROMA or c in YOON or c in "っ " for c in base) and base[0] in ROMA:
                syllables(base); hangul(base); READ[n] = h; LEARNT.add(n)
        except Exception:
            pass

def clean_en(en):
    """'Honmachi Dori Street' -> 'Honmachi-dori', 'Tenjinbashi Suji Street' -> 'Tenjinbashi-suji'."""
    en = re.sub(r"\s+(Dori|Doori|Suji)(\s+Street)?$", lambda m: "-" + m.group(1).lower().replace("doori", "dori"), en.strip())
    return en

def localise(ja):
    if not ja: return ""
    if ja in SPECIAL: return dict(ja=ja, **SPECIAL[ja])
    zh = ja
    for k, v in ZHW.items(): zh = zh.replace(k, v)
    zh = "".join(ZH.get(c, c) for c in zh)
    o = OSMN.get(ja, {})
    if o.get("zh"): zh = o["zh"]
    if ja not in READ:
        en = o.get("en", ja)
        return dict(ja=ja, en=en, zh=zh, ko=o.get("ko", en), vi=("Đường " + en) if en != ja else ja)
    if ja in LEARNT and o.get("en"):
        b, suf = READ[ja].split("|")
        en = clean_en(o["en"]); ko = o.get("ko") or hangul(b) + SUF[suf][1]
        return dict(ja=ja, en=en, zh=zh, ko=ko, vi="Đường " + en)
    base, suf = READ[ja].split("|")
    r = romaji(base); en_s, ko_s = SUF[suf]
    r = "-".join(w.capitalize() for w in r.split("-")); en = r + en_s
    return dict(ja=ja, en=en, zh=zh, ko=hangul(base) + ko_s, vi="Đường " + en if suf != "らんぷ" else "Dốc " + r)

if __name__ == "__main__":
    for n in list(READ)[:70] + list(SPECIAL): print(localise(n))
