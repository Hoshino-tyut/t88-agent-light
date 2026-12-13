"""Optional read-only import of the active T88 lighting preset."""

import os
import sqlite3

DB_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "T88 Driver Files", "db", "T88_data.db"
)

LIGHT_LABELS = {
    "0": "关闭背光",
    "521": "静态恒亮",
    "522": "单点亮",
    "523": "单熄灭",
    "524": "繁星点点",
    "525": "漫天飞雪",
    "526": "百花争艳",
    "527": "动态呼吸",
    "528": "光谱循环",
    "529": "彩泉涌动",
    "530": "多彩纵横",
    "531": "随波逐流",
    "532": "峰回路转",
    "533": "一触即发",
    "534": "一石二鸟",
    "535": "涟漪扩散",
    "536": "川流不息",
    "537": "重峦叠嶂",
    "538": "斜风细雨",
    "539": "来回穿梭",
    "540": "关闭背光",
    "541": "自定义",
}


def connect(path=None):
    path = path or DB_PATH
    if not os.path.exists(path):
        raise FileNotFoundError(f"找不到官方驱动数据库: {path}")
    con = sqlite3.connect("file:%s?mode=ro" % path.replace("\\", "/"), uri=True)
    con.row_factory = sqlite3.Row
    return con


def _decode_color(value):
    value = int(value or 0)
    return [value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF]


def light_row(row):
    item = dict(row)
    item["rgb"] = _decode_color(item.get("color_value"))
    item["label"] = LIGHT_LABELS.get(str(item.get("name", "")), f"灯效 {item.get('mode', '?')}")
    item["active"] = bool(item.get("status"))
    item["colorful"] = bool(item.get("colorful"))
    return item


def read_active_light(path=None):
    con = connect(path)
    try:
        has_profiles = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='t_profile_data'"
        ).fetchone()
        if has_profiles:
            row = con.execute(
                "SELECT l.* FROM t_light_data l JOIN t_profile_data p ON p.profile=l.profile "
                "WHERE p.status=1 AND l.status=1 ORDER BY l.profile,l.light_id LIMIT 1"
            ).fetchone()
        else:
            row = con.execute(
                "SELECT * FROM t_light_data WHERE status=1 ORDER BY light_id LIMIT 1"
            ).fetchone()
        return light_row(row) if row else None
    finally:
        con.close()
