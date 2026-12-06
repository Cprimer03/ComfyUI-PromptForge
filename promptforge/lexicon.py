"""中英提示词词库：中文短语 → 英文 tag / 场景块，以及英文 tag 归桶。

设计原则：只做「认得出来」的映射，认不出来的中文原样记录在 notes 里，
英文 tag 一律保留（不丢信息），因为英文本身就是提示词。
"""

# ---------------------------------------------------------------- 场景预设
SCENES = {
    "greenhouse": dict(
        zh=["温室", "玻璃房", "花房", "植物园", "玻璃温室"],
        bg="greenhouse, glass roof, white flowers, plant pot, wooden bench, indoor",
        light="sunbeams through glass, dust motes, soft depth of field, serene mood, high-key daylight",
    ),
    "neon_rain": dict(
        zh=["雨夜", "霓虹街", "夜晚街道", "雨夜街道", "赛博街道", "霓虹", "街道夜景", "下雨的街"],
        bg="city street, night, rain, neon lights, wet street, puddle, shop window, crosswalk",
        light="rain droplets, reflections on ground, bokeh city lights, rim light from neon signs, melancholic mood, cyan and magenta palette",
    ),
    "ruins": dict(
        zh=["废墟", "工业废墟", "废弃工厂", "断壁残垣", "遗迹", "废土"],
        bg="ruined city, broken concrete, overgrown grass, collapsed building, rubble, abandoned",
        light="golden hour, long shadows, dust in the air, atmospheric perspective, nostalgic mood",
    ),
    "snowfield": dict(
        zh=["雪原", "雪地", "雪山", "雪景", "冰原", "雪"],
        bg="snowfield, distant mountains, bare trees, frozen lake, overcast sky",
        light="dusk, pink and blue gradient sky, falling snow, cold breath, soft rim light, quiet mood",
    ),
    "library": dict(
        zh=["图书馆", "书店", "书房", "书架"],
        bg="library, bookshelf, tall window, wooden table, sunlit floor",
        light="god rays, floating dust, warm afternoon light, cozy mood, shallow depth of field",
    ),
    "classroom": dict(
        zh=["教室", "学校", "课桌", "校园"],
        bg="classroom, school desks, blackboard, tall windows, afternoon",
        light="warm sunlight through windows, long shadows on floor, quiet nostalgic mood",
    ),
    "beach": dict(
        zh=["海滩", "海边", "沙滩", "海岸", "栈道", "木栈道", "木板路", "码头", "海"],
        bg="beach, ocean, sand, waves, shoreline",
        light="sunset glow, warm rim light, sea breeze, sparkling water, soft haze",
    ),
    "rooftop": dict(
        zh=["天台", "屋顶", "楼顶"],
        bg="rooftop, city skyline, railing, water tank, night sky",
        light="city lights bokeh, cool night air, rim light from below, blue hour",
    ),
    "forest": dict(
        zh=["森林", "树林", "竹林", "林间"],
        bg="forest, tall trees, mossy ground, ferns, dappled light",
        light="light rays through leaves, green ambient light, mist, tranquil mood",
    ),
    "bedroom": dict(
        zh=["卧室", "房间", "床边", "床上"],
        bg="bedroom, bed, curtain, soft rug, window",
        light="soft morning light through curtains, warm cozy tone, gentle shadows",
    ),
    "cafe": dict(
        zh=["咖啡店", "咖啡馆", "咖啡厅", "咖啡"],
        bg="cafe, wooden counter, window seat, coffee cups, warm interior",
        light="warm tungsten light, steam, soft window light, cozy ambience",
    ),
    "station": dict(
        zh=["车站", "地铁", "月台", "列车", "站台"],
        bg="train station platform, rails, signs, fluorescent lights, evening",
        light="cold fluorescent light, motion blur, urban dusk, cinematic",
    ),
    "flowerfield": dict(
        zh=["花田", "花海", "向日葵", "花丛"],
        bg="flower field, blooming flowers, distant hills, clear sky",
        light="bright daylight, warm sun, floating pollen, dreamy pastel palette",
    ),
    "shrine": dict(
        zh=["神社", "鸟居", "寺庙"],
        bg="shrine, torii gate, stone steps, lanterns, trees",
        light="dusk light, lantern glow, deep shadows, serene mood",
    ),
    "pool": dict(
        zh=["泳池", "游泳池", "水边", "泳池边"],
        bg="swimming pool, poolside, water surface, lounge chair",
        light="bright summer sunlight, caustics, sparkling water, high-key",
    ),
    "warehouse": dict(
        zh=["仓库", "厂房", "机库", "工厂"],
        bg="warehouse, metal shelves, concrete floor, industrial windows",
        light="harsh shafts of light, dust motes, cold industrial ambience",
    ),
    "studio_white": dict(
        zh=["白底", "影棚", "纯白背景", "棚拍", "白背景"],
        bg="white background, simple background, studio setup",
        light="high key, softbox lighting, bloom, soft shadows",
    ),
}

# ---------------------------------------------------------------- 中文短语表
POSE = {
    "坐着": "sitting", "坐": "sitting", "站着": "standing", "站": "standing",
    "躺着": "lying", "躺": "lying", "趴着": "on stomach", "趴": "on stomach",
    "跪着": "kneeling", "跪": "kneeling", "蹲着": "squatting", "蹲": "squatting",
    "走着": "walking", "走路": "walking", "行走": "walking", "走在": "walking",
    "跑": "running", "奔跑": "running",
    "直视镜头": "looking at viewer", "看着镜头": "looking at viewer", "面向镜头": "looking at viewer",
    "直视": "looking at viewer", "单手扶腰": "hand on own hip", "手扶腰": "hand on own hip",
    "手叉腰": "hand on own hip", "扶腰": "hand on own hip", "自信": "confident",
    "傲气": "confident", "傲娇": "tsundere", "冷艳": "cold expression",
    "海风吹发": "hair blowing, wind", "风吹发": "hair blowing",
    "跳": "jumping", "回眸": "looking back", "回头看": "looking back",
    "背对镜头": "from behind", "背面": "from behind", "侧身": "from side", "侧面": "from side",
    "看镜头": "looking at viewer", "看观众": "looking at viewer", "看向镜头": "looking at viewer",
    "闭眼": "closed eyes", "微笑": "smile", "大笑": "laughing", "害羞": "blush",
    "哭": "crying", "生气": "angry", "面无表情": "expressionless", "张嘴": "open mouth",
    "舔唇": "licking lips", "咬唇": "biting lip", "撩头发": "hand in own hair",
    "摸脸": "hand on own cheek", "手指抵唇": "finger to mouth", "比心": "heart hands",
    "抱膝": "hugging own legs", "一膝抬起": "one knee up", "翘腿": "crossed legs",
    "交叉腿": "crossed legs", "前倾": "leaning forward", "后仰": "leaning back",
    "抬头": "head up", "低头": "head down", "伸懒腰": "stretching",
    "自拍": "selfie", "睡觉": "sleeping", "洗澡": "bathing", "泡澡": "bathing",
    "牵手": "holding hands", "拥抱": "hug", "接吻": "kiss", "跳舞": "dancing",
    "撑伞": "holding umbrella", "举伞": "holding umbrella", "打伞": "holding umbrella",
    "撑着伞": "holding umbrella", "拿着伞": "holding umbrella", "举着伞": "holding umbrella",
    "撑着透明伞": "holding translucent umbrella", "撑透明伞": "holding translucent umbrella",
    "伸手": "reaching out", "伸手向前": "reaching out", "扶栏杆": "leaning on railing",
    "靠墙": "against wall", "坐在窗边": "sitting by window", "跪趴": "all fours",
    "张腿": "spread legs", "分开腿": "spread legs", "俯身": "bent over",
    "回头": "looking back", "侧头": "head tilt", "歪头": "head tilt",
}

CAMERA = {
    "特写": "close-up", "脸部特写": "face focus, close-up", "全身": "full body",
    "半身": "upper body", "上半身": "upper body", "低机位": "from below",
    "仰拍": "from below, low angle", "俯拍": "from above", "平视": "eye level",
    "广角": "wide angle", "长焦": "telephoto", "景深": "depth of field",
    "虚化": "blurry background", "背景虚化": "bokeh", "远景": "wide shot, scenery",
    "中景": "medium shot", "近景": "close shot", "主观视角": "pov",
    "过肩": "over the shoulder", "倾斜构图": "dutch angle", "对称构图": "symmetrical composition",
    "前景": "foreground", "前后景": "foreground and background", "大鞋": "foot focus",
}

CLOTHING = {
    "白裙": "white dress", "连衣裙": "dress", "长裙": "long skirt", "短裙": "miniskirt",
    "百褶裙": "pleated skirt", "校服": "school uniform", "水手服": "serafuku, sailor collar",
    "毛衣": "sweater", "针织衫": "knitwear", "开衫": "cardigan", "大衣": "coat",
    "风衣": "trench coat", "羽绒服": "down jacket", "连帽衫": "hoodie", "卫衣": "hoodie",
    "衬衫": "shirt", "白衬衫": "white shirt", "T恤": "t-shirt", "背心": "tank top",
    "吊带": "camisole", "泳装": "swimsuit", "比基尼": "bikini", "死库水": "school swimsuit",
    "一体式泳装": "one-piece swimsuit", "连体泳装": "one-piece swimsuit", "泳衣": "swimsuit",
    "身体完整覆盖": "fully covered", "简洁设计": "simple design, clean lines",
    "线条利落": "clean lines", "简约": "minimalist outfit",
    "婚纱": "wedding dress", "和服": "kimono", "浴衣": "yukata", "旗袍": "china dress",
    "女仆装": "maid outfit", "护士服": "nurse uniform", "西装": "suit", "制服": "uniform",
    "运动服": "tracksuit", "睡衣": "pajamas", "内衣": "lingerie", "蕾丝": "lace",
    "丝袜": "pantyhose", "黑丝": "black pantyhose", "白丝": "white pantyhose",
    "过膝袜": "thighhighs", "短袜": "socks", "赤脚": "barefoot", "光脚": "barefoot",
    "高跟鞋": "high heels", "靴子": "boots", "乐福鞋": "loafers", "运动鞋": "sneakers",
    "拖鞋": "slippers", "手套": "gloves", "斗篷": "cloak", "披风": "cape",
    "围裙": "apron", "领带": "necktie", "领结": "bowtie", "项圈": "choker",
    "发带": "hairband", "贝雷帽": "beret", "帽子": "hat", "蓝外套": "blue jacket",
    "白外套": "white coat", "夹克": "jacket", "牛仔": "denim", "露肩": "bare shoulders",
    "露背": "bare back", "全裸": "completely nude", "裸体": "nude",
}

APPEARANCE = {
    "白发": "white hair", "银发": "silver hair", "黑发": "black hair", "金发": "blonde hair",
    "棕发": "brown hair", "粉发": "pink hair", "蓝发": "blue hair", "红发": "red hair",
    "紫发": "purple hair", "绿发": "green hair", "短发": "short hair", "长发": "long hair",
    "中长发": "medium hair", "波波头": "bob cut", "双马尾": "twintails", "单马尾": "ponytail",
    "马尾": "ponytail", "卷发": "curly hair", "直发": "straight hair", "呆毛": "ahoge",
    "齐刘海": "blunt bangs", "空气刘海": "see-through bangs", "蓝眼": "blue eyes",
    "红眼": "red eyes", "金眼": "yellow eyes", "绿眼": "green eyes", "紫眼": "purple eyes",
    "异色瞳": "heterochromia", "星形瞳孔": "star-shaped pupils", "猫耳": "cat ears",
    "兽耳": "animal ears", "精灵耳": "elf ears", "角": "horns", "翅膀": "wings",
    "尾巴": "tail", "纹身": "tattoo", "雀斑": "freckles", "苍白": "pale skin",
    "小麦色": "tan skin", "巨乳": "large breasts", "贫乳": "small breasts",
    "长腿": "long legs", "细腰": "slim waist", "小个子": "petite", "高个子": "tall",
    "御姐": "mature female", "成熟": "mature female", "少女": "young woman",
    "眼镜": "glasses", "眼罩": "eyepatch", "耳环": "earrings", "项链": "necklace",
    "戒指": "ring", "发夹": "hair ornament", "星形发夹": "star hair ornament",
    "挑染": "streaked hair", "挑染发": "streaked hair", "渐变发": "gradient hair",
    "刘海": "bangs", "眼睫毛": "eyelashes", "睫毛": "eyelashes",
    "眼睛": "eyes", "眼": "eyes", "皮肤通透": "clear skin", "发丝清晰": "detailed hair",
}

LIGHT = {
    "逆光": "backlighting", "背光": "backlighting", "轮廓光": "rim light",
    "柔光": "soft lighting", "硬光": "hard lighting", "顶光": "top lighting",
    "侧光": "side lighting", "底光": "underlighting", "烛光": "candlelight",
    "月光": "moonlight", "阳光": "sunlight", "日光": "daylight", "黄昏": "golden hour, dusk",
    "日落": "sunset", "日出": "sunrise", "清晨": "early morning", "夜晚": "night",
    "午夜": "midnight", "霓虹光": "neon lights", "冷调": "cool color palette",
    "暖调": "warm color palette", "高调": "high-key", "低调": "low-key",
    "过曝": "overexposed", "暗调": "dark moody lighting", "丁达尔": "god rays",
    "光束": "light shafts", "体积光": "volumetric lighting", "电影光": "cinematic lighting",
    "闪光": "bloom", "泛光": "bloom", "阴影": "shadows", "雾气": "fog",
    "雨天": "rain", "下雪": "snowfall", "起雾": "mist", "花瓣飘落": "falling petals",
    "樱花": "cherry blossoms", "落叶": "falling leaves", "晚霞": "afterglow",
    "午后": "warm afternoon light", "下午": "afternoon", "正午": "midday light",
    "黎明": "dawn", "薄雾": "light mist",
}

PROPS = {
    "伞": "umbrella", "透明伞": "translucent umbrella", "猫": "cat", "黑猫": "black cat",
    "狗": "dog", "花": "flowers", "玫瑰": "rose", "白花": "white flowers", "花束": "bouquet",
    "书": "book", "手机": "phone", "相机": "camera", "耳机": "headphones", "剑": "sword",
    "枪": "gun", "烟": "cigarette", "面具": "mask", "蝴蝶": "butterflies",
    "灯笼": "lantern", "气球": "balloons", "蛋糕": "cake", "酒杯": "wine glass",
    "吉他": "guitar", "钢琴": "piano", "箱子": "box", "咖啡杯": "coffee cup",
    "星星": "stars", "雪花": "snowflakes", "雨滴": "rain droplets",
}

STYLE = {
    "厚涂": "thick painting, impasto brushwork", "赛璐璐": "cel shading",
    "水彩": "watercolor", "油画": "oil painting", "线稿": "lineart", "素描": "sketch",
    "像素": "pixel art", "写实": "semi-realistic", "半写实": "semi-realistic",
    "二次元": "anime", "国风": "chinese style", "赛博朋克": "cyberpunk",
    "蒸汽波": "vaporwave", "暗黑": "dark fantasy", "治愈": "healing atmosphere",
    "童话": "fairy tale", "电影感": "cinematic", "高细节": "highly detailed",
    "极简": "minimalist", "复古": "retro", "胶片": "film grain",
    "画师风格": "illustration",
    "动漫高清": "anime, highres", "高清": "highres", "细腻动漫cg": "detailed anime CG",
    "精致五官": "detailed face", "精致": "detailed", "通透": "clear",
    "夏日写真": "summer photo", "写真": "photo", "动漫": "anime",
}

COLORS = {
    "白色": "white", "黑色": "black", "蓝色": "blue", "红色": "red", "金色": "gold",
    "银色": "silver", "灰色": "grey", "粉色": "pink", "紫色": "purple",
    "绿色": "green", "棕色": "brown", "米色": "beige", "黄色": "yellow",
    "橙色": "orange", "青色": "cyan", "深蓝": "navy blue", "浅蓝": "light blue",
    "灰白": "grey", "黑白": "monochrome",
    # 单字颜色：中文口语常写「黑发红挑染」「红裙子」，靠最长匹配优先，不会抢掉「黑发」
    "红": "red", "蓝": "blue", "黑": "black", "白": "white", "金": "gold",
    "银": "silver", "灰": "grey", "粉": "pink", "紫": "purple", "绿": "green",
    "黄": "yellow", "青": "cyan", "棕": "brown",
}

STOP = set("""
她 的 在 上 下 里 中 一个 一张 一幅 请 帮我 画 生成 想要 要 是 和 与 还有 然后
有点 很 非常 背景 画面 场景 感觉 风格 出图 图 图片 照片 一张图 来 一张 个
角色 人物 这个 那个 样子 效果 看看 试试 帮我画 给我
看着 了 着 起来 让 把 被 就 都 也 还 又 再 更 最 比较 一点 一些
""".split())

NEGATIVE_PHRASES = {
    "不要文字": "text, watermark", "无文字": "text, watermark", "别画文字": "text, watermark",
    "不要水印": "watermark", "无水印": "watermark", "不要logo": "logo",
    "不要兽耳": "animal ears, cat ears, kemonomimi", "不要猫耳": "cat ears",
    "不要多余手指": "extra fingers, bad hands", "不要崩坏": "bad anatomy, deformed",
    "不要条纹": "stripes", "不要黑边": "letterbox, white border",
    # 用户直接在输入里列的负面词（写在正向段里也按负面处理）
    "畸形身体": "bad anatomy, deformed", "身体畸形": "bad anatomy", "畸形": "bad anatomy",
    "夸张胸部": "huge breasts, exaggerated proportions", "畸形胸部": "bad anatomy",
    "低画质": "low quality", "画质低": "low quality", "低分辨率": "lowres",
    "模糊": "blurry", "丑陋五官": "ugly face, bad face", "丑陋": "ugly face",
    "丑脸": "ugly face", "恐怖脸": "scary face", "恐怖": "horror",
    "水印": "watermark", "文字": "text", "标志": "logo", "签名": "signature",
    "多余手指": "extra fingers, bad hands", "变形": "deformed",
    "崩坏": "bad anatomy, deformed", "粗糙": "rough, low quality",
}

# 正向的成人向词：写在正向段就是要，写在反向段才是不要（见 planner._take）
NSFW_POS = {
    "裸露": "nude", "半裸": "topless", "露胸": "nipples", "露点": "nipples",
    "露乳": "nipples", "乳首": "nipples", "色情": "nsfw", "nsfw": "nsfw",
    "走光": "wardrobe malfunction", "性感": "sexy", "敏感部位": "exposed skin",
    "露出": "exposed skin", "情趣": "lingerie", "诱惑": "alluring",
}

# ---------------------------------------------------------------- 英文词表
QUALITY_TAGS = {
    "masterpiece", "best quality", "very aesthetic", "highres", "absurdres", "newest",
    "anime coloring", "soft shading", "delicate lines", "official art", "high quality",
    "highly detailed", "detailed", "8k", "4k", "score_9", "score_8_up", "aesthetic",
    "anime screenshot", "anime illustration", "crisp details", "clean lineart",
}

NEGATIVE_TAGS = {
    "worst quality", "low quality", "lowres", "blurry", "bad anatomy", "bad hands",
    "extra fingers", "missing fingers", "deformed", "watermark", "signature", "text",
    "logo", "jpeg artifacts", "monochrome", "greyscale", "grayscale", "3d", "realistic",
    "photo", "western", "censored", "bar censor", "username", "multiple views",
}

META_TAGS = {
    "1girl", "1boy", "solo", "female", "male", "commentary", "english text",
    "speech bubble", "comic", "multiple girls", "2girls", "highres", "absurdres",
    "artist name", "twitter username", "web address", "border", "white border",
    "letterbox", "signature", "watermark",
}


def _flatten(d):
    out = set()
    for v in d.values():
        if isinstance(v, str):
            for part in v.split(","):
                p = part.strip().lower()
                if p:
                    out.add(p)
        elif isinstance(v, (list, tuple, set)):
            out.update(str(x).lower() for x in v)
    return out


POSE_EN = _flatten(POSE) | {
    "sitting", "standing", "lying", "kneeling", "squatting", "walking", "running",
    "jumping", "looking back", "from behind", "from side", "looking at viewer",
    "closed eyes", "smile", "blush", "crying", "angry", "expressionless",
    "open mouth", "one knee up", "crossed legs", "leaning forward", "leaning back",
    "head tilt", "stretching", "selfie", "sleeping", "bathing", "hug", "kiss",
    "dancing", "holding umbrella", "reaching out", "against wall", "all fours",
    "spread legs", "bent over", "hand in own hair", "hand on own cheek",
    "finger to mouth", "heart hands", "hugging own legs", "sitting by window",
    "leaning on railing", "pov", "foot focus", "presenting foot",
}
CAMERA_EN = _flatten(CAMERA) | {
    "close-up", "face focus", "full body", "upper body", "from below", "low angle",
    "from above", "eye level", "wide angle", "telephoto", "depth of field", "bokeh",
    "wide shot", "medium shot", "close shot", "over the shoulder", "dutch angle",
    "symmetrical composition", "foreground", "scenery", "cowboy shot",
}
CLOTHING_EN = _flatten(CLOTHING) | {
    "dress", "skirt", "jacket", "coat", "shirt", "hoodie", "sweater", "uniform",
    "serafuku", "kimono", "yukata", "swimsuit", "bikini", "lingerie", "pantyhose",
    "thighhighs", "socks", "barefoot", "high heels", "boots", "loafers", "gloves",
    "ribbon", "collar", "choker", "necklace", "earrings", "hair ornament", "hat",
    "beret", "scarf", "apron", "cape", "cloak", "necktie", "bowtie", "lace",
    "pleated skirt", "miniskirt", "layered skirt", "hood down", "gold trim",
    "blue hooded jacket", "white dress", "white ribbon", "white kneehighs",
    "star print", "black loafers", "patent leather shoes", "white fingerless gloves",
    "blue ring", "blue nails", "thighband pantyhose", "china dress", "maid outfit",
}
APPEARANCE_EN = _flatten(APPEARANCE) | {
    "white hair", "silver hair", "black hair", "blonde hair", "brown hair", "pink hair",
    "blue hair", "red hair", "purple hair", "green hair", "short hair", "long hair",
    "bob cut", "twintails", "ponytail", "curly hair", "straight hair", "ahoge",
    "blunt bangs", "blue eyes", "red eyes", "yellow eyes", "green eyes",
    "purple eyes", "heterochromia", "star-shaped pupils", "cat ears", "animal ears",
    "elf ears", "horns", "wings", "tail", "tattoo", "freckles", "pale skin",
    "tan skin", "large breasts", "small breasts", "long legs", "slim waist",
    "petite", "mature female", "glasses", "eyepatch", "white eyelashes",
    "jitome", "closed mouth", "mole under eye",
}
LIGHT_EN = _flatten(LIGHT) | {
    "backlighting", "rim light", "soft lighting", "hard lighting", "top lighting",
    "side lighting", "underlighting", "candlelight", "moonlight", "sunlight",
    "daylight", "golden hour", "dusk", "sunset", "sunrise", "early morning", "night",
    "midnight", "neon lights", "cool color palette", "warm color palette", "high-key",
    "low-key", "overexposed", "dark moody lighting", "god rays", "light shafts",
    "volumetric lighting", "cinematic lighting", "bloom", "shadows", "fog", "rain",
    "snowfall", "mist", "falling petals", "cherry blossoms", "falling leaves",
    "afterglow", "cinematic", "soft bloom", "glowing soft light", "muted desaturated colors",
    "pale washed-out tones", "high-key lighting", "soft diffused lighting",
}
PROP_EN = _flatten(PROPS) | {
    "umbrella", "translucent umbrella", "cat", "dog", "flowers", "rose", "book",
    "phone", "camera", "headphones", "sword", "gun", "cigarette", "mask",
    "butterflies", "lantern", "balloons", "cake", "wine glass", "guitar", "piano",
    "coffee cup", "stars", "snowflakes", "rain droplets", "bouquet",
}
STYLE_EN = _flatten(STYLE) | {
    "thick painting", "impasto brushwork", "cel shading", "watercolor", "oil painting",
    "lineart", "sketch", "pixel art", "semi-realistic", "anime", "chinese style",
    "cyberpunk", "vaporwave", "dark fantasy", "cinematic", "minimalist", "retro",
    "film grain", "illustration", "soft cel shading", "skin shading", "subtle shading",
}
SCENE_EN = {
    "greenhouse", "city street", "night", "rain", "neon lights", "wet street",
    "puddle", "shop window", "crosswalk", "ruins", "ruined city", "broken concrete",
    "overgrown grass", "collapsed building", "rubble", "snowfield", "distant mountains",
    "bare trees", "frozen lake", "library", "bookshelf", "tall window", "wooden table",
    "classroom", "school desks", "blackboard", "beach", "ocean", "sand", "waves",
    "rooftop", "city skyline", "railing", "forest", "tall trees", "mossy ground",
    "bedroom", "bed", "curtain", "cafe", "wooden counter", "train station", "platform",
    "flower field", "blooming flowers", "shrine", "torii gate", "swimming pool",
    "warehouse", "metal shelves", "concrete floor", "white background",
    "simple background", "studio", "indoor", "outdoor", "scenery", "detailed background",
}

# 冲突表：用户给了左边，右边这些默认 tag 要去掉
CONFLICTS = {
    "long hair": {"short hair", "bob cut"},
    "short hair": {"long hair", "twintails", "ponytail"},
    "twintails": {"short hair", "bob cut"},
    "ponytail": {"twintails"},
    "black hair": {"white hair", "silver hair", "blonde hair", "blue hair", "pink hair"},
    "white hair": {"black hair", "blonde hair", "brown hair", "blue hair", "pink hair"},
    "red eyes": {"blue eyes", "green eyes", "yellow eyes", "purple eyes"},
    "blue eyes": {"red eyes", "green eyes", "yellow eyes", "purple eyes"},
    "barefoot": {"loafers", "high heels", "boots", "sneakers", "socks"},
    "glasses": set(),
    "completely nude": {"dress", "jacket", "skirt", "shirt", "pantyhose", "thighhighs"},
}

EN_SCENE_ALIAS = {
    "greenhouse": "greenhouse", "glass roof": "greenhouse",
    "street": "neon_rain", "city street": "neon_rain", "neon": "neon_rain",
    "crosswalk": "neon_rain", "alley": "neon_rain",
    "ruins": "ruins", "ruined": "ruins", "abandoned": "ruins", "industrial": "ruins",
    "snow": "snowfield", "snowfield": "snowfield", "snowy": "snowfield", "frozen": "snowfield",
    "library": "library", "bookshelf": "library",
    "classroom": "classroom", "school": "classroom",
    "beach": "beach", "ocean": "beach", "seaside": "beach", "shore": "beach",
    "rooftop": "rooftop", "roof": "rooftop",
    "forest": "forest", "woods": "forest",
    "bedroom": "bedroom", "bed": "bedroom",
    "cafe": "cafe", "coffee": "cafe",
    "station": "station", "platform": "station", "subway": "station", "train": "station",
    "flower field": "flowerfield", "flowers": "flowerfield",
    "shrine": "shrine", "torii": "shrine",
    "pool": "pool", "poolside": "pool",
    "warehouse": "warehouse", "factory": "warehouse",
    "white background": "studio_white", "studio": "studio_white",
}

# ---------------------------------------------------------------- 中文匹配器
# 常见角色别名：中文名不翻成 token 就整段被丢掉，出图自然「完全没按提示词」
CHARACTER_ALIAS = {
    "式波明日香": "asuka langley sohryu", "明日香": "asuka langley sohryu",
    "绫波丽": "rei ayanami", "凌波丽": "rei ayanami",
    "初音未来": "hatsune miku", "初音": "hatsune miku",
    "雷姆": "rem (re:zero)", "拉姆": "ram (re:zero)",
    "蒂法": "tifa lockhart", "爱丽丝": "aerith gainsborough", "尤娜": "yuna (ff10)",
    "芙莉莲": "frieren", "玛奇玛": "makima", "帕瓦": "power (chainsaw man)",
    "雷电将军": "raiden shogun", "胡桃": "hu tao", "甘雨": "ganyu",
    "刻晴": "keqing", "八重神子": "yae miko", "神里绫华": "kamisato ayaka",
    "钟离": "zhongli", "阿米娅": "amiya (arknights)", "斯卡蒂": "skadi (arknights)",
    "2b": "2b (nier:automata)", "尼尔机械纪元": "nier:automata",
}


def _build_phrase_table():
    table = []
    for key, sc in SCENES.items():
        for zh in sc["zh"]:
            table.append((zh, "scene", key))
    for zh, en in CHARACTER_ALIAS.items():
        table.append((zh, "character", en))
    for mapping, bucket in ((POSE, "pose"), (CAMERA, "camera"), (CLOTHING, "clothing"),
                            (APPEARANCE, "appearance"), (LIGHT, "light"),
                            (PROPS, "prop"), (STYLE, "style"), (COLORS, "color"),
                            (NSFW_POS, "nsfw"), (NEGATIVE_PHRASES, "negative")):
        for zh, en in mapping.items():
            table.append((zh, bucket, en))
    table.sort(key=lambda x: -len(x[0]))
    return table


PHRASE_TABLE = _build_phrase_table()


def match_zh(text):
    """在中文串里做最长匹配，返回 [(bucket, value)] 与未识别残片。

    颜色词会和后面的服装 / 外观词合并：白色 + 连衣裙 → white dress。
    """
    raw, leftover, i = [], [], 0
    while i < len(text):
        ch = text[i]
        if ch in STOP:
            i += 1
            continue
        hit = None
        for zh, bucket, val in PHRASE_TABLE:
            if text.startswith(zh, i):
                hit = (zh, bucket, val)
                break
        if hit:
            raw.append((hit[1], hit[2]))
            i += len(hit[0])
        else:
            leftover.append(ch)
            i += 1

    hits, i = [], 0
    while i < len(raw):
        bucket, val = raw[i]
        if bucket == "color" and i + 1 < len(raw) and raw[i + 1][0] in ("clothing", "appearance"):
            b2, v2 = raw[i + 1]
            hits.append((b2, f"{val} {v2}"))
            i += 2
            continue
        if bucket == "color":
            hits.append(("extra", val))
            i += 1
            continue
        hits.append((bucket, val))
        i += 1
    return hits, "".join(leftover).strip("，,。 的")


def split_top(text):
    """按顶层逗号切分，括号里的逗号不动（保住 (a, b:1.2) 这种权重组）。"""
    out, buf, depth = [], "", 0
    for ch in str(text):
        if ch in "([{":
            depth += 1
            buf += ch
        elif ch in ")]}":
            depth = max(0, depth - 1)
            buf += ch
        elif ch == "," and depth == 0:
            out.append(buf)
            buf = ""
        else:
            buf += ch
    out.append(buf)
    return [x.strip() for x in out if x.strip()]


def classify_tag(tag):
    """英文 tag / 短句 → [(bucket, 值)]，支持一句里同时带姿势和场景。"""
    t = tag.strip().lower().strip(",")
    if not t:
        return []
    if t in NEGATIVE_TAGS:
        return [("negative", tag)]
    if t.startswith("@") or t.startswith("by ") or t.startswith("artist:"):
        return [("artist", tag)]
    if t in QUALITY_TAGS:
        return [("style", tag)]
    if t in META_TAGS:
        return []
    if t in APPEARANCE_EN:
        return [("appearance", tag)]
    if t in CLOTHING_EN:
        return [("clothing", tag)]
    if t in CAMERA_EN:
        return [("camera", tag)]
    if t in POSE_EN:
        return [("pose", tag)]
    if t in LIGHT_EN:
        return [("light", tag)]
    if t in PROP_EN:
        return [("prop", tag)]
    if t in STYLE_EN:
        return [("style", tag)]
    if t in SCENE_EN:
        return [("scene", tag)]

    words = set(WORD_RE.findall(t))
    out = []
    if words & POSE_WORDS:
        out.append(("pose", _pose_phrase(tag)))
    if words & SCENE_WORDS:
        out.append(("scene", _scene_phrase(tag)))
    if words & CLOTHING_WORDS:
        out.append(("clothing", tag))
    if words & APPEARANCE_WORDS:
        out.append(("appearance", tag))
    if words & LIGHT_WORDS and not any(b in ("clothing", "appearance") for b, _ in out):
        out.append(("light", tag))
    return out or [("extra", tag)]


URL_RE = None
import re as _re  # noqa: E402

WORD_RE = _re.compile(r"[a-z0-9']+")

POSE_WORDS = {
    "sitting", "sits", "sat", "standing", "stands", "stood", "lying", "lies",
    "kneeling", "kneels", "squatting", "crouching", "walking", "walks", "running",
    "runs", "leaning", "leans", "jumping", "jumps", "dancing", "sleeping",
    "looking", "gazing", "holding", "holds", "reaching", "resting", "smiling",
    "waiting", "posing", "turning", "glancing",
}
SCENE_WORDS = {
    "rooftop", "street", "beach", "forest", "library", "snowfield", "ruins",
    "cafe", "classroom", "station", "shrine", "pool", "warehouse", "field",
    "city", "park", "room", "bedroom", "balcony", "alley", "desert", "lake",
    "river", "mountain", "garden", "greenhouse", "background", "scenery",
    "indoors", "outdoors", "sky", "platform", "crosswalk", "pavement",
    "window", "courtyard", "atrium", "corridor", "cabin", "temple",
}
CLOTHING_WORDS = {
    "coat", "dress", "skirt", "jacket", "shirt", "hoodie", "sweater", "uniform",
    "kimono", "yukata", "swimsuit", "bikini", "boots", "heels", "socks",
    "gloves", "scarf", "hat", "ribbon", "collar", "armor", "cape", "cloak",
    "shoes", "loafers", "pantyhose", "thighhighs", "apron", "suit", "blazer",
}
APPEARANCE_WORDS = {
    "hair", "eyes", "pupils", "breasts", "skin", "ears", "tail", "wings",
    "horns", "bangs", "freckles", "tattoo", "eyelashes",
}
LIGHT_WORDS = {
    "night", "dusk", "dawn", "sunset", "sunrise", "moonlight", "neon", "light",
    "lighting", "glow", "shadow", "shadows", "bloom", "rain", "snow", "fog",
    "mist", "cloudy", "overcast", "backlight", "backlighting", "rim",
}


def _strip_verbs(phrase, verbs):
    t = phrase.strip().lower()
    for v in verbs:
        t = _re.sub(rf"\b{v}\b\s*(on|in|at|by|near|under|over|behind)?\s*", "", t, count=1)
    t = _re.sub(r"^(on|in|at|by|near)\s+(the\s+)?", "", t)
    t = _re.sub(r"\s{2,}", " ", t).strip(" ,.")
    return t or phrase.strip().lower()


def _pose_phrase(phrase):
    t = phrase.strip().lower()
    return _re.split(r"\s+(?:on|in|at|by|near|under|behind|against)\s+", t, maxsplit=1)[0].strip(" ,.")


def _scene_phrase(phrase):
    return _strip_verbs(phrase, POSE_WORDS)
