"""Conservative allergen flags based on the names and ingredients on record."""

import re
from unicodedata import normalize


# GB 7718—2025, 4.12 and appendix D. The final two are additional app labels.
_ALIASES = {
    "麸质谷物": ("麸质", "谷蛋白", "小麦", "大麦", "黑麦", "燕麦", "斯佩耳特", "麦麸", "麦芽", "面筋", "gluten", "wheat", "rye", "barley", "oat", "oats", "spelt"),
    "甲壳类": ("甲壳类", "甲壳纲", "虾", "蟹", "shrimp", "prawn", "crab", "lobster"),
    "鱼类": ("鱼", "鱼类", "鱼露", "鳀鱼", "鲭鱼", "木鱼花", "三文鱼", "鲫鱼", "鲈鱼", "鲤鱼", "鳕鱼", "鲑鱼", "带鱼", "鳗鱼", "金枪鱼", "鱼肉", "鱼片", "fish"),
    "蛋类": ("蛋类", "鸡蛋", "鸭蛋", "鹅蛋", "鹌鹑蛋", "蛋清", "蛋黄", "全蛋", "皮蛋", "松花蛋", "咸蛋", "egg", "eggs"),
    "花生": ("花生", "落花生", "地豆", "peanut", "peanuts", "peanut butter"),
    "大豆": ("大豆", "黄豆", "黑大豆", "毛豆", "豆腐", "豆浆", "豆乳", "腐竹", "豆皮", "豆干", "豆豉", "soy", "soya", "soybean", "soybeans"),
    "乳及乳制品": (
        "乳制品", "乳及乳制品", "牛乳", "羊乳", "牛奶", "羊奶", "奶粉", "奶酪", "芝士", "干酪", "酸奶", "酸乳", "炼乳",
        "乳清", "乳粉", "乳脂", "乳糖", "酪蛋白", "黄油", "奶油", "乳蛋白", "milk", "whey", "casein", "butter", "cheese",
    ),
    "坚果": (
        "坚果", "核桃", "山核桃", "腰果", "榛子", "扁桃仁", "巴旦木", "开心果", "松子", "碧根果", "夏威夷果", "巴西坚果",
        "almond", "almonds", "walnut", "walnuts", "cashew", "cashews", "hazelnut", "hazelnuts", "pistachio", "pistachios", "tree nuts",
    ),
    "芝麻": ("芝麻", "胡麻籽", "胡麻油", "sesame", "tahini"),
    "软体动物": ("软体动物", "贝类", "牡蛎", "蚝汁", "扇贝", "干贝", "蛤蜊", "青口", "鲍鱼", "贻贝", "章鱼", "鱿鱼", "墨鱼", "海螺", "田螺", "文蛤", "蛏", "molluscs", "squid", "octopus", "oyster"),
}

_COMMON_FOODS = {
    "麸质谷物": ("小麦粉", "燕麦片"),
    "蛋类": ("蛋白粉（鸡蛋）", "蛋黄粉", "蛋清粉"),
    "花生": ("花生仁", "花生油", "花生酱", "花生碎"),
    "大豆": ("大豆油", "大豆卵磷脂", "豆腐干", "豆腐皮", "豆腐丝", "千张"),
    "乳及乳制品": ("全脂牛奶", "低脂牛奶", "脱脂牛奶", "低乳糖牛奶", "无乳糖牛奶", "纯牛奶", "淡奶油", "乳清蛋白", "脱脂奶粉"),
    "甲壳类": ("虾仁", "虾皮", "虾米", "虾酱", "龙虾", "小龙虾", "大闸蟹", "蟹肉"),
    "芝麻": ("黑芝麻", "白芝麻", "芝麻油", "芝麻酱", "芝麻籽"),
}

ALLERGENS = tuple(_ALIASES)

_POSSIBLE_ALIASES = {
    "麸质谷物": ("酱油", "生抽", "老抽", "豉油", "面粉", "面条", "荞麦面", "面包", "馒头", "面皮", "饺子皮", "面饼", "挂面", "油条", "蟹柳", "蟹棒"),
    "甲壳类": ("海鲜", "蟹柳", "蟹棒", "虾片"),
    "鱼类": ("海鲜", "蟹柳", "蟹棒", "鱼丸", "鱼豆腐", "鱼肉香肠"),
    "蛋类": ("蛋糕", "蛋挞", "蛋卷", "沙拉酱", "蛋黄酱", "美乃滋"),
    "花生": ("宫保鸡丁", "宫爆鸡丁", "口水鸡"),
    "大豆": ("酱油", "生抽", "老抽", "豉油", "味极鲜", "素鸡", "豆瓣酱", "豆豉酱"),
    "乳及乳制品": ("蛋糕", "奶茶", "牛油", "人造奶油", "植脂末", "奶精", "酸奶风味", "奶油风味"),
    "坚果": ("杏仁", "混合果仁", "果仁"),
    "芝麻": ("香油", "麻油", "口水鸡", "芝麻风味"),
    "软体动物": ("海鲜", "蚝油", "牡蛎风味"),
}

# Mask unrelated uses before checking either kind of evidence.
_UNRELATED_NAMES = re.compile(
    r"鱼腥草|海鲜菇|蟹味菇|蟹黄菇|虾夷(?=扇贝)|龙虾花|鸡蛋果|鸡蛋花|腰果形|核桃木|花生形|黑麦草|燕麦草|"
    r"土豆皮|(?:米|魔芋|红薯|神仙|绿豆)豆腐"
)
# Keep these terms available for possible matches, but mask them before
# matching direct ingredients. Preserve independent ingredients elsewhere.
_VARIABLE_NAMES = re.compile(
    r"鱼香|鱼(?=豉油)|(?<=[章鱿墨鲍乌])鱼|蛋白质|蛋白粉|蛋黄酱|"
    r"蟹柳|蟹棒|虾片|鱼丸|鱼豆腐|鱼肉香肠|日本豆腐|玉子豆腐|杏仁豆腐|"
    r"人造奶油|植物奶油|(?<=大豆)酸奶|(?<=燕麦)酸奶|(?<=椰子)酸奶|(?<=植物)酸奶|(?<=\boat) milk|(?<=\bsoy) milk|"
    r"(?<=\bcoconut) milk|(?<=\balmond) milk|(?<=大豆)卵磷脂"
)
_VARIABLE_PRODUCTS = {"玉子豆腐": {"蛋类"}, "日本豆腐": {"蛋类"}, "杏仁豆腐": {"乳及乳制品"}}
_LABEL_SCOPE = re.compile(
    r"(?P<possible>可能(?:含有?|带入)|可含有?|或含有?|不排除含有?|与含有?|与(?=[^,；;。]*(?:共用|同一生产线|同一车间))|"
    r"同线加工|同线生产|同一生产线上?(?:也|还)?(?:加工|生产)|"
    r"may contain|processed in (?:a |the )?same facility as)"
    r"|(?P<negative>不含有?|未添加|不添加|零添加|未使用|不使用|free from|does not contain)"
    r"|(?P<direct>配料(?:表)?\s*:|(?:本产品)?含有?|ingredients?\s*:|contains?\s*:?)"
)
_SENTENCES = re.compile(r"[。；;\r\n]+|(?<!\d)\.|\.(?!\d)")
_SIMPLE_COMPONENTS = re.compile(r"[、,()/与和及兼\s]+")
_UNSPECIFIED_LECITHIN = re.compile(r"(?<!大豆)(?<!葵花)(?<!葵花籽)(?<!向日葵)(?<!菜籽)卵磷脂")


def _alias_pattern(words):
    words = sorted(set(words), key=lambda word: (-len(word), word))
    alternatives = [rf"(?<![a-z]){re.escape(word)}(?![a-z])" if word.isascii() else re.escape(word) for word in words]
    return "|".join(alternatives)


_MATCH = {label: re.compile(_alias_pattern(words)) for label, words in _ALIASES.items()}
_HINT = {label: re.compile(_alias_pattern(words)) for label, words in _POSSIBLE_ALIASES.items()}
_DIRECT_NAMES = {word: label for label, words in _ALIASES.items() for word in words}
_DIRECT_NAMES.update({label: label for label in _ALIASES})
_DIRECT_NAMES.update({normalize("NFKC", word): label for label, words in _COMMON_FOODS.items() for word in words})
_DIRECT_NAMES.update({"乳": "乳及乳制品", "蛋": "蛋类"})
_INLINE_NEGATION = re.compile(r"无(?:" + _alias_pattern(_DIRECT_NAMES) + ")")
_FLAVORS = re.compile(r"(?:" + _alias_pattern(_DIRECT_NAMES) + r")(?:风味|口味|味)")


def _normalized(text):
    return normalize("NFKC", text).casefold().strip() if isinstance(text, str) else ""


def _ingredient_name(entry):
    if not isinstance(entry, dict):
        return _normalized(entry)
    food = entry.get("food")
    return _normalized(entry.get("name")) or (_normalized(food.get("name")) if isinstance(food, dict) else "")


def _collect(text, contains, possible):
    """Treat marketing flavor names and variable recipes as lower-confidence evidence."""
    text = _UNRELATED_NAMES.sub(" ", _INLINE_NEGATION.sub("", text))
    if text.strip() in {"蛋白粉", "蛋白质粉"}:
        possible.update(("蛋类", "大豆", "乳及乳制品"))
    if _UNSPECIFIED_LECITHIN.search(text):
        possible.update(("蛋类", "大豆"))
    for label, pattern in _HINT.items():
        if pattern.search(text):
            possible.add(label)
    for alias, labels in _VARIABLE_PRODUCTS.items():
        if alias in text:
            possible.update(labels)

    for match in _FLAVORS.finditer(text):
        possible.update(label for label, pattern in _MATCH.items() if pattern.search(match.group()))
    text = _FLAVORS.sub("", text)
    # The trailing character in these species names resembles the fish alias.
    if any(alias in text for alias in ("鲍鱼", "章鱼", "鱿鱼", "墨鱼")):
        contains.add("软体动物")
    text = _VARIABLE_NAMES.sub(" ", text)
    for label, pattern in _MATCH.items():
        if pattern.search(text):
            contains.add(label)
    contains.update(_DIRECT_NAMES[word] for word in _SIMPLE_COMPONENTS.split(text) if word in _DIRECT_NAMES)


def _classify_text(text, contains, possible, *, explicit):
    if not _LABEL_SCOPE.search(text):
        # A standalone ingredient name can be direct. Words in the title of a
        # dish alone can only suggest a recipe or a flavor.
        destination = contains if explicit or text in _DIRECT_NAMES else possible
        _collect(text, destination, possible)
        return
    for section in _SENTENCES.split(text):
        start = 0
        status = "direct" if explicit else "possible"
        for marker in _LABEL_SCOPE.finditer(section):
            if status != "negative":
                destination = contains if status == "direct" else possible
                _collect(section[start:marker.start()], destination, possible)
            status = marker.lastgroup
            start = marker.end()
        if status != "negative":
            destination = contains if status == "direct" else possible
            _collect(section[start:], destination, possible)


def classify_allergens(name: str, ingredients: list | None = None, *, recipe_reference: bool = False) -> dict:
    """Flag recorded ingredients and plausible matches, without verifying the meal.

    Reference recipes and automated estimates describe possible ingredients.
    ``unknown`` stays true because these inputs do not verify processing or
    cross-contact. An empty result never states an allergen is absent.
    """
    contains, possible = set(), set()
    for item in ingredients or ():
        _classify_text(_ingredient_name(item), contains, possible, explicit=True)
    _classify_text(_normalized(name), contains, possible, explicit=False)
    if recipe_reference:
        possible.update(contains)
        contains.clear()
    possible.difference_update(contains)
    return {
        "contains": [label for label in _ALIASES if label in contains],
        "possible": [label for label in _ALIASES if label in possible],
        "unknown": True,
        "note": "完整配料和交叉接触情况未核实。请以实际包装配料表或餐厅确认为准。",
    }
