# -*- coding: utf-8 -*-
"""
《夺黑心》桌面版 · 非遗滚灯竞技原型
ruleset_id = duolan-v0.1  （与 index.html、balance-check.py 同一套参数）

运行： python duolan_app.py
依赖： pygame-ce（启动.bat 会自动检查并安装）
"""
import hashlib
import json
import math
import os
import random
import shutil
import subprocess
import sys
import threading
import urllib.request
from array import array

import pygame

# ---- Windows 原生按键读取 ----
# pygame.key.get_pressed() 依赖窗口焦点；窗口一旦失焦（比如被控制台抢走），
# 键盘就完全没反应。这里用 GetAsyncKeyState 直接读物理按键，绕开焦点问题。
HAS_RAW = False
_user32 = None
try:
    import ctypes
    _user32 = ctypes.windll.user32
    HAS_RAW = True
except Exception:
    HAS_RAW = False

# 自动化测试时用这个开关关掉物理键盘读取，避免真人按键干扰断言
if os.environ.get("DUOLAN_NOKEYS") == "1":
    HAS_RAW = False

VK = {
    "w": 0x57, "a": 0x41, "s": 0x53, "d": 0x44,
    "shift": 0x10, "slash": 0xBF, "rctrl": 0xA3,
    # 小键盘 1：NumLock 开时是 VK_NUMPAD1(0x61)，关时退化成 VK_END(0x23)，两个都认
    "numpad1": 0x61, "end": 0x23,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "esc": 0x1B, "enter": 0x0D, "space": 0x20, "2": 0x32,
    "m": 0x4D, "r": 0x52, "f1": 0x70, "u": 0x55,
}


def key_down(name):
    if not HAS_RAW:
        return False

    vk = VK.get(name)
    if not vk:
        return False
    try:
        return bool(_user32.GetAsyncKeyState(vk) & 0x8000)
    except Exception:
        return False

RULESET = "duolan-v0.1"

# ---------- 自动更新 ----------
# 更新源就是 GitHub 上这个公开仓库：启动时读 version.json，比本地 APP_VERSION 新，
# 就在开始页挂一行提示，按 U 拉最新的 duolan_app.py，校验 sha256 后替换并重启。
APP_VERSION = "0.1.1"
UPDATE_REPO = "pxz127/duheixin"
UPDATE_BRANCH = "main"
UPDATE_FILE = "duolan_app.py"
UPDATE_VJSON = "version.json"

UPD = {
    "state": "idle",      # idle | checking | found | downloading | ready | latest | error
    "version": "",
    "notes": "",
    "kind": "code",
    "sha256": "",
    "size": 0,
    "prog": 0.0,
    "err": "",
    "new_path": "",
}


def _self_path():
    for p in (sys.argv[0] if sys.argv else "", globals().get("__file__", "")):
        if p:
            q = os.path.abspath(p)
            if os.path.exists(q):
                return q
    return os.path.abspath(globals().get("__file__", "duolan_app.py"))


def _http(url, timeout=4.0, headers=None):
    h = {"User-Agent": "duolan-updater/1.0"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _unpack(payload):
    """contents API 默认给 base64 包装；raw 那条直接给文件字节。"""
    if not payload or payload[:1] != b"{":
        return payload
    try:
        obj = json.loads(payload.decode("utf-8", "replace"))
    except Exception:
        return payload
    if isinstance(obj, dict) and obj.get("encoding") == "base64" and obj.get("content"):
        import base64
        return base64.b64decode(obj["content"])
    return payload


def fetch_repo_file(path, timeout=4.0):
    """按 raw -> api raw -> api json 三条通道依次试；国内哪条通就走哪条。"""
    api = "https://api.github.com/repos/%s/contents/%s?ref=%s" % (UPDATE_REPO, path, UPDATE_BRANCH)
    cands = [
        ("https://raw.githubusercontent.com/%s/%s/%s" % (UPDATE_REPO, UPDATE_BRANCH, path), None),
        (api, {"Accept": "application/vnd.github.raw"}),
        (api, {"Accept": "application/vnd.github+json"}),
    ]
    last = ""
    for url, hdr in cands:
        try:
            return _unpack(_http(url, timeout, hdr))
        except Exception as ex:
            last = str(ex)[:120]
    raise RuntimeError(last or "全部通道不可用")


def vtuple(s):
    out = []
    for part in str(s).strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits) if digits and len(digits) < 6 else 0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])


def check_update():
    UPD["state"] = "checking"
    UPD["err"] = ""
    try:
        meta = json.loads(fetch_repo_file(UPDATE_VJSON, 3.5).decode("utf-8", "replace"))
    except Exception as ex:
        UPD["state"] = "error"
        UPD["err"] = str(ex)[:160]
        return
    ver = str(meta.get("version", "")).strip()
    UPD["version"] = ver
    UPD["notes"] = str(meta.get("notes", ""))[:90]
    UPD["kind"] = str(meta.get("kind", "code"))
    UPD["sha256"] = str(meta.get("sha256", "")).lower()
    try:
        UPD["size"] = int(meta.get("size", 0))
    except Exception:
        UPD["size"] = 0
    if ver and vtuple(ver) > vtuple(APP_VERSION):
        UPD["state"] = "found"
    else:
        UPD["state"] = "latest"


def download_update():
    UPD["state"] = "downloading"
    try:
        data = fetch_repo_file(UPDATE_FILE, 8.0)
    except Exception as ex:
        UPD["state"] = "error"
        UPD["err"] = str(ex)[:160]
        return
    if not data or b"APP_VERSION" not in data:
        UPD["state"] = "error"
        UPD["err"] = "下载内容不像主程序"
        return
    want = UPD.get("sha256") or ""
    if want and hashlib.sha256(data).hexdigest() != want:
        UPD["state"] = "error"
        UPD["err"] = "sha256 校验不符"
        return
    path = os.path.join(os.path.dirname(_self_path()), "duolan_app.new.py")
    try:
        with open(path, "wb") as fh:
            fh.write(data)
    except Exception as ex:
        UPD["state"] = "error"
        UPD["err"] = str(ex)[:160]
        return
    UPD["new_path"] = path
    UPD["prog"] = 1.0
    UPD["state"] = "ready"


def apply_update(restart=True):
    """用下好的 .new.py 顶掉正在跑的脚本，留一份 .bak 好回退。"""
    new_path = UPD.get("new_path") or ""
    if not new_path or not os.path.exists(new_path):
        return False
    dst = _self_path()
    try:
        shutil.copy2(dst, dst + ".bak")
        os.replace(new_path, dst)
    except Exception as ex:
        UPD["err"] = str(ex)[:160]
        return False
    if restart:
        try:
            exe = getattr(sys, "executable", "")
            if exe:
                subprocess.Popen([exe, dst], cwd=os.path.dirname(dst), close_fds=True)
        except Exception:
            pass
    return True


CFG = dict(
    ped_radius=64,
    ped_l=(180, 450),
    ped_r=(1420, 450),
    lantern_spawn=(800, 450),
    start_l=(320, 450),
    start_r=(1280, 450),

    player_r=18,
    lantern_r=30,
    v_empty=230.0,
    v_carry=90.0,
    v_carry_exh=0.55,
    dash_dur=0.30,
    dash_mul=2.10,
    dash_cd=1.10,
    dash_cost=22.0,
    dash_min_sta=12.0,

    sta_max=100.0,
    sta_idle=26.0,
    sta_walk=7.0,
    sta_carry=7.0,
    sta_hit_taken=10.0,
    sta_hit_give=8.0,
    sta_contest_lose=12.0,
    sta_rear_hit=12.0,
    exh_time=2.2,
    exh_recover=45.0,

    fire_max=100.0,
    fire_start=100.0,
    fire_carry=4.0,
    fire_dash=14.0,
    fire_still=5.0,
    fire_hit=22.0,
    fire_rear=16.0,
    fire_drop=18.0,
    fire_roll=5.0,
    fire_dim=25.0,
    rear_push=130.0,

    relight_time=1.5,
    relight_to=60.0,
    relight_range=55.0,
    adopt_time=3.0,
    adopt_fire_min=40.0,
    round_time=90.0,
    knock=260.0,
    stun=0.5,
    hit_cd=0.4,
    grab_range=54.0,

    pillars=[(660, 300, 46), (940, 300, 36), (660, 600, 36), (940, 600, 46)],
)

W, H = 1600, 900
SCREEN_W, SCREEN_H = 1440, 810

COL_PAPER = (232, 223, 200)
FIG_S = 72
COL_DIM = (162, 147, 122)
COL_RED = (217, 86, 62)
COL_WHITE = (207, 216, 206)
COL_FIRE = (255, 207, 138)

FONT_SERIF_CANDIDATES = ["C:/Windows/Fonts/simsun.ttc", "C:/Windows/Fonts/msyhbd.ttc"]
FONT_SANS_CANDIDATES = ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"]


def pick_font(cands):
    import os
    for p in cands:
        if os.path.exists(p):
            return p
    return None


class Fonts:
    def __init__(self):
        self.serif_path = pick_font(FONT_SERIF_CANDIDATES)
        self.sans_path = pick_font(FONT_SANS_CANDIDATES)
        self.cache = {}

    def get(self, size, serif=False):
        key = (size, serif)
        if key not in self.cache:
            path = self.serif_path if serif else self.sans_path
            if path:
                f = pygame.font.Font(path, size)
            else:
                f = pygame.font.SysFont("simsun" if serif else "sans", size)
            self.cache[key] = f
        return self.cache[key]

    def render(self, text, size, color, serif=False):
        return self.get(size, serif).render(text, True, color)


def clamp(v, a, b):
    return a if v < a else (b if v > b else v)


def dist(ax, ay, bx, by):
    return math.hypot(ax - bx, ay - by)


def norm_len(x, y):
    d = math.hypot(x, y)
    return (x / d, y / d) if d > 1e-9 else (0.0, 0.0)


class Player:
    __slots__ = ("team", "x", "y", "vx", "vy", "kx", "ky", "r", "stamina",
                 "exhausted", "dash_t", "dash_cd", "stun", "hit_cd", "grab_cd",
                 "holding", "dirx", "diry", "ix", "iy", "dash_in", "ai")

    def __init__(self, team):
        st = CFG["start_l"] if team == 1 else CFG["start_r"]
        self.team = team
        self.x, self.y = float(st[0]), float(st[1])
        self.vx = self.vy = self.kx = self.ky = 0.0
        self.r = CFG["player_r"]
        self.stamina = CFG["sta_max"]
        self.exhausted = 0.0
        self.dash_t = self.dash_cd = self.stun = self.hit_cd = self.grab_cd = 0.0
        self.holding = False
        self.dirx = 1.0 if team == 1 else -1.0
        self.diry = 0.0
        self.ix = self.iy = 0.0
        self.dash_in = False
        self.ai = {"t": 0.0, "mode": "idle", "tx": 800.0, "ty": 450.0, "want": False}


class Lantern:
    __slots__ = ("x", "y", "vx", "vy", "r", "fire", "held", "spin", "relight_t", "adopt", "adopt_side")

    def __init__(self):
        self.x, self.y = float(CFG["lantern_spawn"][0]), float(CFG["lantern_spawn"][1])
        self.vx = self.vy = 0.0
        self.r = CFG["lantern_r"]
        self.fire = CFG["fire_start"]
        self.held = None
        self.spin = 0.0
        self.relight_t = 0.0
        self.adopt = 0.0
        self.adopt_side = 0


class Game:
    def __init__(self, mode="ai"):
        self.mode = mode
        self.phase = "idle"
        self.countdown = 2.6
        self.time = CFG["round_time"]
        self.tick = 0
        self.shake = 0.0
        self.particles = []
        self.events = []
        self.debug = False
        self.p1 = Player(1)
        self.p2 = Player(2)
        self.lantern = Lantern()
        self.winner = 0
        self.reason = ""
        self.result_stats = {}
        self.stats = self.blank_stats()
        self.sfx_queue = []
        self.embers = []

    @staticmethod
    def blank_stats():
        return {"contests": 0, "hits": 0, "rear": 0, "drops": 0,
                "extinguishes": 0, "relights": 0, "carryTime": 0.0}

    # ---------- 局生命周期 ----------
    def start(self, mode=None):
        if mode:
            self.mode = mode
        self.phase = "ready"
        self.countdown = 2.6
        self.time = CFG["round_time"]
        self.tick = 0
        self.shake = 0.0
        self.particles = []
        self.embers = []
        self.events = []
        self.p1 = Player(1)
        self.p2 = Player(2)
        self.lantern = Lantern()
        self.winner = 0
        self.reason = ""
        self.stats = self.blank_stats()

    def log(self, txt):
        self.events.append((round(CFG["round_time"] - self.time, 1), txt))
        if len(self.events) > 40:
            self.events.pop(0)

    def sfx(self, kind):
        self.sfx_queue.append(kind)

    # ---------- 主循环 ----------
    def update(self, dt):
        self.tick += 1
        self.shake = max(0.0, self.shake - dt * 26.0)
        self.update_particles(dt)

        if self.phase in ("idle", "over"):
            return

        if self.phase == "ready":
            self.countdown -= dt
            if self.countdown <= 0:
                self.phase = "play"
                self.log("开局")
            return

        self.time -= dt
        if self.time <= 0:
            self.time = 0
            self.finish_by_distance()
            return

        if self.mode == "ai":
            ai = self.p2.ai
            ai["t"] -= dt
            if ai["t"] <= 0:
                ai["t"] = 0.22
                self.ai_think(self.p2, self.p1)
            self.ai_steer(self.p2)
        for p in (self.p1, self.p2):
            p.ix, p.iy, p.dash_in = self.input_of(p)

        self.apply_move(self.p1, dt)
        self.apply_move(self.p2, dt)
        self.collide_static(self.p1)
        self.collide_static(self.p2)
        self.separate_players()
        self.check_hit(self.p1, self.p2)
        self.check_hit(self.p2, self.p1)
        self.update_lantern(dt)
        self.spawn_embers()
        self.try_grab()
        self.update_relight(dt)
        self.update_adopt(dt)
        if self.lantern.held is not None:
            self.stats["carryTime"] += dt

    def input_of(self, p):
        if p is self.p2 and self.mode == "ai":
            return p.ix, p.iy, p.dash_in
        if HAS_RAW:
            if p.team == 1:
                x = (1 if key_down("d") else 0) - (1 if key_down("a") else 0)
                y = (1 if key_down("s") else 0) - (1 if key_down("w") else 0)
                dash = key_down("shift")
            else:
                x = (1 if key_down("right") else 0) - (1 if key_down("left") else 0)
                y = (1 if key_down("down") else 0) - (1 if key_down("up") else 0)
                dash = key_down("rctrl") or key_down("slash") or key_down("numpad1") or key_down("end")
        else:
            keys = pygame.key.get_pressed()
            if p.team == 1:
                x = (1 if keys[pygame.K_d] else 0) - (1 if keys[pygame.K_a] else 0)
                y = (1 if keys[pygame.K_s] else 0) - (1 if keys[pygame.K_w] else 0)
                dash = keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT]
            else:
                x = (1 if keys[pygame.K_RIGHT] else 0) - (1 if keys[pygame.K_LEFT] else 0)
                y = (1 if keys[pygame.K_DOWN] else 0) - (1 if keys[pygame.K_UP] else 0)
                dash = keys[pygame.K_RCTRL] or keys[pygame.K_SLASH] or keys[pygame.K_KP1] or keys[pygame.K_END]
        if x == 0 and y == 0:
            return 0.0, 0.0, dash
        nx, ny = norm_len(float(x), float(y))
        return nx, ny, dash

    def apply_move(self, p, dt):
        p.dash_cd = max(0.0, p.dash_cd - dt)
        p.stun = max(0.0, p.stun - dt)
        p.hit_cd = max(0.0, p.hit_cd - dt)
        p.grab_cd = max(0.0, p.grab_cd - dt)

        if p.exhausted > 0:
            p.exhausted -= dt
            if p.exhausted <= 0:
                p.exhausted = 0.0
                p.stamina = max(p.stamina, CFG["exh_recover"])

        speed = CFG["v_carry"] if p.holding else CFG["v_empty"]
        if p.exhausted > 0:
            speed *= CFG["v_carry_exh"]

        can_dash = (p.dash_cd <= 0 and p.exhausted <= 0 and p.stun <= 0
                    and p.stamina >= CFG["dash_min_sta"])
        if p.dash_in and can_dash:
            p.dash_t = CFG["dash_dur"]
            p.dash_cd = CFG["dash_cd"]
            p.stamina -= CFG["dash_cost"]
        if p.dash_t > 0:
            p.dash_t = max(0.0, p.dash_t - dt)
        if p.dash_t > 0:
            speed *= CFG["dash_mul"]

        dvx = dvy = 0.0
        if p.stun <= 0:
            dvx = p.ix * speed
            dvy = p.iy * speed
        k = min(1.0, 16.0 * dt)
        p.vx += (dvx - p.vx) * k
        p.vy += (dvy - p.vy) * k

        p.x += (p.vx + p.kx) * dt
        p.y += (p.vy + p.ky) * dt
        kd = min(1.0, 7.0 * dt)
        p.kx -= p.kx * kd
        p.ky -= p.ky * kd

        sp = math.hypot(p.vx, p.vy)
        if sp > 30:
            p.dirx, p.diry = p.vx / sp, p.vy / sp

        moving = math.hypot(p.ix, p.iy) > 0.01
        if p.holding:
            p.stamina -= CFG["sta_carry"] * dt
        elif p.stun > 0 or not moving:
            p.stamina += CFG["sta_idle"] * dt
        else:
            p.stamina += CFG["sta_walk"] * dt

        p.stamina = clamp(p.stamina, 0.0, CFG["sta_max"])
        if p.stamina <= 0 and p.exhausted <= 0:
            p.exhausted = CFG["exh_time"]
            self.log(("赤方" if p.team == 1 else "白方") + " 力竭")

    def collide_static(self, p):
        p.x = clamp(p.x, p.r + 20, W - p.r - 20)
        p.y = clamp(p.y, p.r + 20, H - p.r - 20)
        for ox, oy, orr in CFG["pillars"]:
            dx, dy = p.x - ox, p.y - oy
            d = math.hypot(dx, dy)
            mind = orr + p.r
            if 0.001 < d < mind:
                p.x = ox + dx / d * mind
                p.y = oy + dy / d * mind
                p.vx *= 0.4
                p.vy *= 0.4

    def separate_players(self):
        a, b = self.p1, self.p2
        dx, dy = b.x - a.x, b.y - a.y
        d = math.hypot(dx, dy)
        mind = a.r + b.r
        if 0.001 < d < mind:
            push = (mind - d) / 2.0
            nx, ny = dx / d, dy / d
            a.x -= nx * push
            a.y -= ny * push
            b.x += nx * push
            b.y += ny * push

    def check_hit(self, att, deff):
        if att.dash_t <= 0 or att.hit_cd > 0:
            return
        if dist(att.x, att.y, deff.x, deff.y) > att.r + deff.r + 6:
            return
        ux, uy = norm_len(deff.x - att.x, deff.y - att.y)
        rear = (ux * deff.dirx + uy * deff.diry) > 0.35

        att.dash_t = 0.0
        att.hit_cd = CFG["hit_cd"]
        att.stamina = max(0.0, att.stamina - CFG["sta_hit_give"])

        if rear and deff.holding:
            deff.stamina = max(0.0, deff.stamina - CFG["sta_rear_hit"])
            deff.kx += deff.dirx * CFG["rear_push"]
            deff.ky += deff.diry * CFG["rear_push"]
            self.lantern.fire = max(0.0, self.lantern.fire - CFG["fire_rear"])
            self.shake = 5.0
            self.spark((att.x + deff.x) / 2, (att.y + deff.y) / 2, 6, (201, 162, 92), 160)
            self.sfx("hit")
            self.stats["rear"] += 1
            self.log("追尾 · 灯未脱手（火 %d）" % round(self.lantern.fire))
            return

        deff.stun = CFG["stun"]
        deff.kx = ux * CFG["knock"]
        deff.ky = uy * CFG["knock"]
        deff.stamina = max(0.0, deff.stamina - CFG["sta_hit_taken"])
        deff.grab_cd = 0.6
        if deff.holding:
            self.drop_lantern(deff, "hit")
        self.shake = 9.0
        self.stats["hits"] += 1
        self.spark((att.x + deff.x) / 2, (att.y + deff.y) / 2, 10, (224, 176, 112), 220)
        self.sfx("hit")
        self.log(("赤方" if att.team == 1 else "白方") + " 正面撞脱")

    def drop_lantern(self, p, why):
        L = self.lantern
        if L.held != p.team:
            return
        L.held = None
        L.x = p.x + p.dirx * (p.r + L.r - 8)
        L.y = p.y + p.diry * (p.r + L.r - 8)
        L.vx = (p.vx + p.kx) * 0.55
        L.vy = (p.vy + p.ky) * 0.55
        p.holding = False
        p.grab_cd = 0.45
        if why == "hit":
            L.fire = max(0.0, L.fire - CFG["fire_hit"])
        elif why == "drop":
            L.fire = max(0.0, L.fire - CFG["fire_drop"])
        if why != "rest":
            self.stats["drops"] += 1
            self.spark(L.x, L.y, 8, (201, 162, 92), 150)
            self.sfx("drop")
            self.log(("赤方" if p.team == 1 else "白方") +
                     (" 被撞脱手" if why == "hit" else " 放手"))

    def update_lantern(self, dt):
        L = self.lantern
        if L.held is not None:
            p = self.p1 if L.held == 1 else self.p2
            L.x = clamp(p.x + p.dirx * (p.r + L.r - 10), L.r + 26, W - L.r - 26)
            L.y = clamp(p.y + p.diry * (p.r + L.r - 10), L.r + 26, H - L.r - 26)
            L.vx, L.vy = p.vx, p.vy
            sp = math.hypot(p.vx, p.vy)
            L.spin += sp * dt / L.r
            if sp > 12:
                L.fire -= (CFG["fire_dash"] if p.dash_t > 0 else CFG["fire_carry"]) * dt
            else:
                L.fire += CFG["fire_still"] * dt
            L.fire = clamp(L.fire, 0.0, CFG["fire_max"])
            if L.fire <= 0:
                L.held = None
                p.holding = False
                p.grab_cd = 0.5
                L.vx = L.vy = 0.0
                self.stats["extinguishes"] += 1
                self.log("灯熄灭")
                self.spark(L.x, L.y, 12, (139, 122, 82), 120)
            return

        sp = math.hypot(L.vx, L.vy)
        if sp > 0.001:
            nxt = max(0.0, sp - 240.0 * dt)
            L.vx *= nxt / sp
            L.vy *= nxt / sp
            L.x += L.vx * dt
            L.y += L.vy * dt
            L.spin += sp * dt / L.r
            if sp > 40:
                L.fire -= CFG["fire_roll"] * dt
            if L.x < L.r + 26 or L.x > W - L.r - 26:
                L.x = clamp(L.x, L.r + 26, W - L.r - 26)
                L.vx *= -0.55
            if L.y < L.r + 26 or L.y > H - L.r - 26:
                L.y = clamp(L.y, L.r + 26, H - L.r - 26)
                L.vy *= -0.55
            for ox, oy, orr in CFG["pillars"]:
                dx, dy = L.x - ox, L.y - oy
                d = math.hypot(dx, dy)
                mind = orr + L.r
                if 0.001 < d < mind:
                    L.x = ox + dx / d * mind
                    L.y = oy + dy / d * mind
                    vn = (L.vx * dx / d + L.vy * dy / d)
                    L.vx -= 2 * vn * dx / d * 0.6
                    L.vy -= 2 * vn * dy / d * 0.6
                    self.spark(L.x, L.y, 4, (185, 161, 111), 90)
        L.fire = clamp(L.fire, 0.0, CFG["fire_max"])

    def give_lantern(self, p):
        L = self.lantern
        L.held = p.team
        p.holding = True
        L.vx = L.vy = 0.0
        L.relight_t = 0.0
        p.grab_cd = 0.35
        self.spark(L.x, L.y, 7, (230, 201, 138), 130)
        self.sfx("grab")
        self.log(("赤方" if p.team == 1 else "白方") + " 得灯")

    def try_grab(self):
        L = self.lantern
        if L.held is not None or L.fire <= 0:
            return
        cands = [p for p in (self.p1, self.p2)
                 if p.grab_cd <= 0 and p.stun <= 0
                 and dist(p.x, p.y, L.x, L.y) <= CFG["grab_range"]]
        if len(cands) == 1:
            self.give_lantern(cands[0])
        elif len(cands) == 2:
            a, b = cands
            win, lose = a, b
            if b.stamina > a.stamina:
                win, lose = b, a
            elif a.stamina == b.stamina and dist(b.x, b.y, L.x, L.y) < dist(a.x, a.y, L.x, L.y):
                win, lose = b, a
            nx, ny = norm_len(lose.x - L.x, lose.y - L.y)
            lose.kx = nx * 200
            lose.ky = ny * 200
            lose.stamina = max(0.0, lose.stamina - CFG["sta_contest_lose"])
            lose.grab_cd = 0.55
            lose.stun = 0.22
            self.stats["contests"] += 1
            self.give_lantern(win)
            self.spark(L.x, L.y, 12, (230, 201, 138), 180)
            self.log("争抢 · " + ("赤方" if win.team == 1 else "白方") + "得手")

    def update_relight(self, dt):
        L = self.lantern
        if L.fire > 0 or L.held is not None:
            L.relight_t = 0.0
            return
        qualified = any(
            dist(p.x, p.y, L.x, L.y) < CFG["relight_range"]
            and math.hypot(p.vx, p.vy) < 34 and p.stun <= 0
            for p in (self.p1, self.p2))
        if not qualified:
            L.relight_t = 0.0
            return
        L.relight_t += dt
        if L.relight_t >= CFG["relight_time"]:
            L.fire = CFG["relight_to"]
            L.relight_t = 0.0
            self.stats["relights"] += 1
            self.spark(L.x, L.y, 16, (255, 207, 138), 120)
            self.sfx("relight")
            self.log("续火")

    def update_adopt(self, dt):
        L = self.lantern
        side = 0
        if dist(L.x, L.y, *CFG["ped_l"]) < CFG["ped_radius"]:
            side = 1
        elif dist(L.x, L.y, *CFG["ped_r"]) < CFG["ped_radius"]:
            side = 2
        opp_holds = side and L.held == (3 - side)
        if side and L.fire > CFG["adopt_fire_min"] and not opp_holds:
            if L.adopt_side != side:
                L.adopt_side = side
                L.adopt = 0.0
            L.adopt += dt
            if L.adopt >= CFG["adopt_time"]:
                self.end_round(side, "黑心灯落座 · 火未灭")
        else:
            L.adopt = 0.0
            L.adopt_side = 0

    def finish_by_distance(self):
        L = self.lantern
        d1 = dist(L.x, L.y, *CFG["ped_l"])
        d2 = dist(L.x, L.y, *CFG["ped_r"])
        if abs(d1 - d2) < 80:
            self.end_round(0, "时间到 · 灯位相近，判和")
        else:
            self.end_round(1 if d1 < d2 else 2, "时间到 · 按灯位距离判定")

    def end_round(self, winner, reason):
        if self.phase == "over":
            return
        self.phase = "over"
        self.winner = winner
        self.reason = reason
        self.result_stats = dict(self.stats)
        self.result_stats["used"] = round(CFG["round_time"] - self.time, 1)
        self.sfx("win")
        self.log("结束 · " + ("和" if winner == 0 else ("赤胜" if winner == 1 else "白胜")))

    def spark(self, x, y, n, color, speed):
        for _ in range(n):
            a = random.random() * math.tau
            v = (0.4 + random.random() * 0.6) * speed
            self.particles.append([x, y, math.cos(a) * v, math.sin(a) * v,
                                   0.35 + random.random() * 0.4, 0.75, color,
                                   1.0 + random.random() * 1.6])

    def update_particles(self, dt):
        for q in self.particles:
            q[4] -= dt
            q[0] += q[2] * dt
            q[1] += q[3] * dt
            q[2] *= 1 - min(1.0, 4 * dt)
            q[3] *= 1 - min(1.0, 4 * dt)
        self.particles = [q for q in self.particles if q[4] > 0]

        for e in self.embers:
            e[4] -= dt
            e[0] += e[2] * dt
            e[1] += e[3] * dt
            e[3] += 46.0 * dt          # 上浮逐渐减速
            e[2] += (random.random() - 0.5) * 26.0 * dt
        self.embers = [e for e in self.embers if e[4] > 0]

    def spawn_embers(self):
        """火芯往上飘的碎火星，纯装饰，不影响任何数值"""
        L = self.lantern
        if L.fire <= 0 or len(self.embers) > 34:
            return
        if self.tick % max(1, int(5 - L.fire / CFG["fire_max"] * 3)) != 0:
            return
        self.embers.append([
            L.x + (random.random() - 0.5) * L.r * 1.3,
            L.y + (random.random() - 0.5) * L.r * 1.3,
            (random.random() - 0.5) * 30.0,
            -(30.0 + random.random() * 52.0),
            0.55 + random.random() * 0.65,
            1.25 + random.random() * 0.55,
        ])

    # ---------- AI ----------
    def own_ped(self, team):
        return CFG["ped_l"] if team == 1 else CFG["ped_r"]

    def ai_think(self, p, opp):
        L = self.lantern
        ai = p.ai
        my = self.own_ped(p.team)
        d_l = dist(p.x, p.y, L.x, L.y)
        d_opp = dist(opp.x, opp.y, L.x, L.y)
        dp = dist(p.x, p.y, opp.x, opp.y)

        if ai["mode"] == "rest" and not p.holding and p.stamina < 62:
            return

        if L.held == p.team:
            ai["mode"] = "carry"
            ai["tx"], ai["ty"] = float(my[0]), float(my[1])
            ai["want"] = False
            if p.stamina < 24 and dp > 290 and dist(p.x, p.y, my[0], my[1]) > 220:
                ai["mode"] = "rest"
                ai["tx"], ai["ty"] = p.x, p.y
        elif L.held == opp.team:
            vx, vy = opp.dirx, opp.diry
            ahead = (p.x - opp.x) * vx + (p.y - opp.y) * vy
            if ahead > 20 and dp < 320:
                ai["mode"] = "front"
                ai["tx"], ai["ty"] = opp.x, opp.y
                ai["want"] = dp < 200 and p.stamina > 30 and not p.holding
            else:
                ai["mode"] = "flank"
                lat = 1 if ((p.x - opp.x) * (-vy) + (p.y - opp.y) * vx) >= 0 else -1
                ai["tx"] = clamp(opp.x + vx * 170 - vy * lat * 70, 70, W - 70)
                ai["ty"] = clamp(opp.y + vy * 170 + vx * lat * 70, 70, H - 70)
                ai["want"] = dp > 230 and p.stamina > 45 and not p.holding
        elif L.fire <= 0:
            ai["mode"] = "relight" if d_l < d_opp + 140 else "block"
            if ai["mode"] == "relight":
                ai["tx"], ai["ty"] = L.x, L.y
            else:
                ai["tx"] = L.x + (my[0] - L.x) * 0.3
                ai["ty"] = L.y + (my[1] - L.y) * 0.3
            ai["want"] = False
        else:
            ai["mode"] = "grab" if d_l <= d_opp + 90 else "cut"
            if ai["mode"] == "grab":
                ai["tx"], ai["ty"] = L.x, L.y
            else:
                ai["tx"], ai["ty"] = (L.x + opp.x) / 2, (L.y + opp.y) / 2
            ai["want"] = d_l < d_opp - 40 and d_l > 110 and p.stamina > 42

    def ai_steer(self, p):
        ai = p.ai
        if ai["mode"] == "rest":
            if p.holding:
                self.drop_lantern(p, "rest")
            p.ix = p.iy = 0.0
            p.dash_in = False
            return
        dx, dy = ai["tx"] - p.x, ai["ty"] - p.y
        d = math.hypot(dx, dy) or 1.0
        if ai["mode"] == "relight" and d < 46:
            p.ix = p.iy = 0.0
            p.dash_in = False
            return
        nx, ny = dx / d, dy / d
        for ox, oy, orr in CFG["pillars"]:
            odx, ody = ox - p.x, oy - p.y
            od = math.hypot(odx, ody)
            near = orr + p.r + 78
            if 1 < od < near:
                wgt = (near - od) / near
                cross = nx * (ody / od) - ny * (odx / od)
                sign = 1 if cross >= 0 else -1
                nx += (-(ody / od) * sign) * wgt * 1.15
                ny += ((odx / od) * sign) * wgt * 1.15
        nx, ny = norm_len(nx, ny)
        p.ix, p.iy = nx, ny
        p.dash_in = bool(ai["want"])


# ============================================================
# 渲染与界面
# ============================================================
class Renderer:
    def __init__(self, fonts):
        self.fonts = fonts
        self.text_cache = {}
        self.bg = self.make_bg()
        self.glow = self.make_glow()
        self.sphere_base = self.make_sphere()
        self.lpool = self.make_lpool()
        self.ember_base = self.make_ember()
        self.fig_cache = {}

    # ---------- 预生成 ----------
    def make_bg(self):
        """深色宣纸底：墨底 + 水痕晕染 + 纸纤维 + 场地纹 + 印章"""
        s = pygame.Surface((W, H))
        s.fill((18, 15, 12))
        rnd = random.Random(20261202)

        # 中心暖光
        for r in range(760, 0, -10):
            k = 1 - r / 760.0
            col = (int(21 + 15 * k * k), int(17 + 11 * k * k), int(13 + 8 * k * k))
            pygame.draw.circle(s, col, (W // 2, H // 2), r)

        # 水墨晕染：软边圆斑
        wash = pygame.Surface((W, H), pygame.SRCALPHA)
        for _ in range(14):
            cx = rnd.randrange(-80, W + 80)
            cy = rnd.randrange(-60, H + 60)
            rr = rnd.randrange(150, 430)
            a0 = rnd.randrange(9, 20)
            for i in range(9):
                f = i / 8.0
                pygame.draw.circle(wash, (0, 0, 0, int(a0 * (1 - f))),
                                   (cx, cy), int(rr * (1 - 0.72 * f)))
        s.blit(wash, (0, 0))

        # 纸纤维：短笔触
        for _ in range(2200):
            x = rnd.randrange(W)
            y = rnd.randrange(H)
            ln = rnd.randrange(6, 24)
            ang = rnd.uniform(-0.09, 0.09) if rnd.random() < 0.78 else rnd.uniform(1.42, 1.72)
            v = rnd.randrange(26, 52)
            pygame.draw.aaline(s, (v, int(v * 0.93), int(v * 0.83)),
                               (x, y), (x + math.cos(ang) * ln, y + math.sin(ang) * ln))

        # 细颗粒
        for _ in range(26000):
            x = rnd.randrange(W)
            y = rnd.randrange(H)
            v = rnd.randrange(20, 58)
            s.set_at((x, y), (v, int(v * 0.92), int(v * 0.82)))

        self.paint_court(s)
        self.paint_vignette(s)
        return s

    def paint_court(self, s):
        """场地：双环边界 + 刻度 + 中线 + 海水纹 + 压角印章"""
        cx, cy = W // 2, H // 2
        pygame.draw.circle(s, (54, 47, 36), (cx, cy), 438, 1)
        pygame.draw.circle(s, (40, 34, 27), (cx, cy), 447, 1)
        for i in range(24):
            ang = i * math.tau / 24
            x1 = cx + math.cos(ang) * 440
            y1 = cy + math.sin(ang) * 440
            x2 = cx + math.cos(ang) * 453
            y2 = cy + math.sin(ang) * 453
            pygame.draw.line(s, (46, 40, 31), (x1, y1), (x2, y2), 1)

        # 中线（虚线）
        for y in range(70, H - 70, 26):
            pygame.draw.line(s, (44, 38, 29), (cx, y), (cx, y + 14), 1)

        # 场心的竹编席：同心虚环 + 放射经线
        for i, rr in enumerate((70, 118, 168, 222)):
            dash = 0.055 if i % 2 == 0 else 0.03
            a = 0.0
            while a < math.tau:
                a2 = min(a + dash, math.tau)
                pts = [(cx + math.cos(t) * rr, cy + math.sin(t) * rr)
                       for t in (a, (a + a2) / 2, a2)]
                pygame.draw.lines(s, (52, 43, 31), False, pts, 1)
                a += dash * 2.1
        for i in range(16):
            ang = i * math.tau / 16 + 0.1
            x1 = cx + math.cos(ang) * 74
            y1 = cy + math.sin(ang) * 74
            x2 = cx + math.cos(ang) * 218
            y2 = cy + math.sin(ang) * 218
            pygame.draw.line(s, (46, 38, 27), (x1, y1), (x2, y2), 1)

        # 海水纹
        for row in range(2):
            yy = H - 26 + row * 12
            col = (38, 33, 25) if row == 0 else (31, 27, 21)
            pts = []
            for x in range(0, W + 8, 8):
                pts.append((x, yy + math.sin(x / 34.0 + row * 1.3) * 4.5))
            pygame.draw.lines(s, col, False, pts, 1)

        # 压角印章
        seal = pygame.Rect(1492, 780, 58, 58)
        pygame.draw.rect(s, (150, 62, 48), seal, 2)
        pygame.draw.rect(s, (96, 38, 28), seal.inflate(-10, -10), 1)
        self.text(s, "滚", 16, (158, 66, 50), (1522, 786), serif=True, align="center")
        self.text(s, "灯", 16, (158, 66, 50), (1522, 812), serif=True, align="center")

    def paint_vignette(self, s):
        small = pygame.Surface((400, 225), pygame.SRCALPHA)
        cx, cy = 200, 112
        maxr = 252
        for r in range(maxr, 0, -6):
            a = int(112 * (r / maxr) ** 2)
            pygame.draw.circle(small, (0, 0, 0, a), (cx, cy), r)
        s.blit(pygame.transform.smoothscale(small, (W, H)), (0, 0))

    def make_lpool(self):
        # 画成正圆的径向光，blit 时再压扁，避免出现"横向条痕"
        n = 480
        s = pygame.Surface((n, n))
        s.fill((0, 0, 0))
        c = n // 2
        for i in range(72):
            g = i / 72.0               # 0 = 最外圈，1 = 最内圈
            col = (int(78 * g ** 1.8), int(50 * g ** 2.4), int(26 * g ** 3.5))
            pygame.draw.circle(s, col, (c, c), int(c * (1 - g * 0.985)) + 1)
        return s

    def make_ember(self):
        s = pygame.Surface((24, 24))
        s.fill((0, 0, 0))
        for r in range(12, 0, -1):
            k = 1 - r / 12.0
            c = (int(255 * k ** 2), int(172 * k ** 3), int(92 * k ** 4))
            pygame.draw.circle(s, c, (12, 12), r)
        return s

    def make_glow(self):
        size = 320
        s = pygame.Surface((size, size))
        s.fill((0, 0, 0))
        cx = cy = size // 2
        for r in range(cx, 0, -2):
            k = (1 - r / cx) ** 2.2
            col = (int(255 * k), int(198 * k), int(138 * k))
            pygame.draw.circle(s, col, (cx, cy), r)
        return s

    def make_sphere(self):
        r = 90  # 3 倍，缩放后抗锯齿
        size = r * 2 + 6
        s = pygame.Surface((size, size), pygame.SRCALPHA)
        c = size // 2
        col = (223, 207, 166, 245)
        pygame.draw.circle(s, col, (c, c), r, 3)
        for k in (0.95, 0.78, 0.55, 0.28):
            w = int(r * k)
            rect_h = pygame.Rect(c - r, c - w, r * 2, w * 2)
            pygame.draw.ellipse(s, col, rect_h, 3)
            rect_v = pygame.Rect(c - w, c - r, w * 2, r * 2)
            pygame.draw.ellipse(s, col, rect_v, 3)
        return s

    # ---------- 文本 ----------
    def text(self, surf, s, size, color, pos, serif=False, align="left", alpha=255):
        key = (s, size, color, serif)
        if key not in self.text_cache:
            self.text_cache[key] = self.fonts.render(s, size, color, serif)
        img = self.text_cache[key]
        if alpha < 255:
            img = img.copy()
            img.set_alpha(alpha)
        rect = img.get_rect()
        if align == "center":
            rect.center = pos
        elif align == "right":
            rect.topright = pos
        else:
            rect.topleft = pos
        surf.blit(img, rect)
        return rect

    # ---------- 场景 ----------
    def draw_arena(self, surf, g):
        surf.blit(self.bg, (0, 0))
        L = g.lantern

        # 灯光在地面上的投影
        if L.fire > 0:
            frac = L.fire / CFG["fire_max"]
            pw = int(640 * (0.40 + frac * 0.60))
            ph = int(pw * 0.50)
            pool = pygame.transform.smoothscale(self.lpool, (pw, ph))
            surf.blit(pool, (L.x - pw // 2, L.y - ph // 2 + 26), special_flags=pygame.BLEND_ADD)

        # 木桩
        for ox, oy, orr in CFG["pillars"]:
            pygame.draw.ellipse(surf, (10, 8, 6),
                                pygame.Rect(int(ox - orr - 5), int(oy + orr - 10), orr * 2 + 10, 24))
            pygame.draw.circle(surf, (37, 31, 24), (ox, oy), orr)
            pygame.draw.circle(surf, (88, 79, 63), (ox, oy), orr, 1)
            pygame.draw.circle(surf, (57, 50, 39), (ox, oy), int(orr * 0.74), 1)
            for k in (-0.34, 0.0, 0.34):
                pygame.draw.line(surf, (30, 25, 19),
                                 (ox - orr * 0.46, oy + k * orr),
                                 (ox + orr * 0.46, oy + k * orr), 1)

        self.draw_pedestal(surf, CFG["ped_l"], 1, "赤·灯座")
        self.draw_pedestal(surf, CFG["ped_r"], 2, "白·灯座")
        self.draw_adopt(surf, g)

        if g.lantern.held is None:
            self.draw_lantern(surf, g)
        self.draw_embers(surf, g)
        for p in (g.p1, g.p2):
            self.draw_player(surf, p)
        if g.lantern.held is not None:
            # 持灯时灯画在人身上层：身子在后、球在前，手再压在球面上
            self.draw_lantern(surf, g)
            self.draw_grip(surf, g)
        self.draw_particles(surf, g)

    def draw_grip(self, surf, g):
        L = g.lantern
        p = g.p1 if L.held == 1 else g.p2
        col = COL_RED if p.team == 1 else COL_WHITE
        phi = math.atan2(p.diry, p.dirx)
        ux, uy = math.cos(phi), math.sin(phi)
        nx, ny = -uy, ux
        if math.hypot(L.x - p.x, L.y - p.y) > L.r + 40:
            return   # 球被边界钳住离人太远，就不硬画胳膊
        for sgn in (-1, 1):
            hx = L.x - ux * (L.r * 0.52) + nx * (L.r * 0.44) * sgn
            hy = L.y - uy * (L.r * 0.52) + ny * (L.r * 0.44) * sgn
            sx = p.x + nx * 9 * sgn + ux * 2
            sy = p.y - 8 + ny * 9 * sgn + uy * 2
            # 球被边界钳住时才可能出现远距离，胳膊长度限死
            dx, dy = hx - sx, hy - sy
            d = math.hypot(dx, dy)
            if d > 44:
                hx, hy = sx + dx / d * 44, sy + dy / d * 44
            # 胳膊压在球面上，才读得出是"抱"
            pygame.draw.line(surf, col, (sx, sy), (hx, hy), 4)
            pygame.draw.circle(surf, (216, 186, 146), (int(hx), int(hy)), 3.8)
            pygame.draw.circle(surf, (12, 10, 8), (int(hx), int(hy)), 3.8, 1)

    def draw_pedestal(self, surf, ped, team, label):
        cache = getattr(self, "_ped_cache", None)
        if cache is None:
            cache = self._ped_cache = {}
        if team not in cache:
            cache[team] = self._make_pedestal(team)
        img, c = cache[team]
        surf.blit(img, (int(ped[0] - c), int(ped[1] - c)))
        self.text(surf, label, 14, COL_RED if team == 1 else COL_WHITE,
                  (ped[0], ped[1] + CFG["ped_radius"] + 24), align="center", alpha=150)

    def _make_pedestal(self, team):
        col = COL_RED if team == 1 else COL_WHITE
        rad = CFG["ped_radius"]
        size = rad * 2 + 100
        c = size // 2
        img = pygame.Surface((size, size), pygame.SRCALPHA)
        rnd = random.Random(900 + team)

        # 接地影
        sh = pygame.Surface((int(rad * 2.7), int(rad * 1.15)), pygame.SRCALPHA)
        pygame.draw.ellipse(sh, (5, 4, 3, 118), sh.get_rect())
        img.blit(sh, (c - int(rad * 1.35) + 5, c - int(rad * 0.57) + 13))

        # 石墩：下沉的一圈做出厚度，再由上沿收进来
        pygame.draw.circle(img, (33, 28, 22, 250), (c, c + 9), rad + 12)
        pygame.draw.circle(img, (17, 14, 11), (c, c + 9), rad + 12, 2)
        pygame.draw.circle(img, (74, 63, 47, 252), (c - 1, c), rad + 6)
        pygame.draw.circle(img, (26, 22, 17), (c - 1, c), rad + 6, 2)
        # 石面上的斑驳
        for i in range(70):
            a = rnd.uniform(0, math.tau)
            rr = rnd.uniform(rad * 0.72, rad + 3)
            x, y = c - 1 + math.cos(a) * rr, c + math.sin(a) * rr
            t = rnd.choice(((70, 58, 43, 120), (118, 102, 78, 110)))
            pygame.draw.circle(img, t, (int(x), int(y)), rnd.choice((1, 1, 2)))

        # 竹编盘
        mcx, mcy, mr = c - 1, c, rad - 7
        pygame.draw.circle(img, (127, 105, 72, 246), (mcx, mcy), mr)
        for i in range(24):
            a = math.tau * i / 24
            pygame.draw.line(img, (170, 140, 96, 96), (mcx, mcy),
                             (mcx + math.cos(a) * mr, mcy + math.sin(a) * mr), 2)
        for k in (0.32, 0.58, 0.84):
            rr = mr * k
            pygame.draw.circle(img, (168, 138, 94, 78), (mcx, mcy), int(rr), 1)
        # 竹篾的反光只给左上一条弧
        pygame.draw.arc(img, (188, 156, 104, 70),
                        pygame.Rect(mcx - mr, mcy - mr, mr * 2, mr * 2),
                        math.radians(160), math.radians(250), 5)
        pygame.draw.circle(img, (124, 101, 68, 255), (mcx, mcy), mr, 2)

        # 队色绸带（平滑圆环，不抖动）
        band = pygame.Surface((size, size), pygame.SRCALPHA)
        pygame.draw.circle(band, (*col, 205), (mcx, mcy), rad - 3, 6)
        pygame.draw.circle(band, (*col, 80), (mcx, mcy), rad - 9, 2)
        pygame.draw.circle(band, (18, 15, 12, 130), (mcx, mcy), rad + 4, 1)
        img.blit(band, (0, 0))

        # 四枚铜钉
        for i in range(4):
            a = math.pi / 4 + math.tau * i / 4
            x, y = mcx + math.cos(a) * (rad - 21), mcy + math.sin(a) * (rad - 21)
            pygame.draw.circle(img, (198, 170, 124, 235), (int(x), int(y)), 4)
            pygame.draw.circle(img, (34, 28, 20, 190), (int(x), int(y)), 4, 1)
            pygame.draw.circle(img, (236, 214, 170, 150), (int(x) - 1, int(y) - 1), 1)

        # 中央纸牌：写队名
        pygame.draw.circle(img, (210, 195, 167, 236), (mcx, mcy), 21)
        pygame.draw.circle(img, (36, 30, 23, 225), (mcx, mcy), 21, 2)
        pygame.draw.circle(img, (*col, 120), (mcx, mcy), 17, 1)
        self.text(img, "赤" if team == 1 else "白", 23, (54, 43, 32),
                  (mcx, mcy + 1), align="center", serif=True, alpha=240)

        # 斜上高光
        hl = pygame.Surface((size, size), pygame.SRCALPHA)
        pygame.draw.arc(hl, (255, 246, 220, 46),
                        pygame.Rect(mcx - rad + 3, mcy - rad + 3, (rad - 3) * 2, (rad - 3) * 2),
                        math.radians(152), math.radians(248), 3)
        img.blit(hl, (0, 0))
        return img, c


    def draw_adopt(self, surf, g):
        L = g.lantern
        if not L.adopt_side or L.adopt <= 0:
            return
        ped = CFG["ped_l"] if L.adopt_side == 1 else CFG["ped_r"]
        col = COL_RED if L.adopt_side == 1 else COL_WHITE
        frac = min(1.0, L.adopt / CFG["adopt_time"])
        pts = []
        steps = max(2, int(72 * frac))
        for i in range(steps + 1):
            a = -math.pi / 2 + math.tau * frac * i / steps
            pts.append((ped[0] + math.cos(a) * (CFG["ped_radius"] + 20),
                        ped[1] + math.sin(a) * (CFG["ped_radius"] + 20)))
        if len(pts) > 1:
            pygame.draw.lines(surf, col, False, pts, 5)

    def draw_lantern(self, surf, g):
        L = g.lantern
        lit = L.fire > 0
        frac = L.fire / CFG["fire_max"]
        flick = 1.0
        if lit and L.fire < CFG["fire_dim"]:
            flick = 0.55 + 0.45 * abs(math.sin(g.tick / 7.0 + random.random() * 0.6))

        if lit:
            size = int(230 * (0.55 + frac * 0.7))
            gl = pygame.transform.smoothscale(self.glow, (size, size))
            gl.set_alpha(int(150 * frac * flick))
            surf.blit(gl, (L.x - size // 2, L.y - size // 2), special_flags=pygame.BLEND_ADD)

        ang = math.degrees(L.spin)
        scale = (L.r * 2.0) / 180.0
        if lit:
            img = pygame.transform.rotozoom(self.sphere_base, ang, scale)
        else:
            img = pygame.transform.rotozoom(self.sphere_base, ang, scale)
            img = img.copy()
            img.fill((110, 110, 110, 255), special_flags=pygame.BLEND_RGBA_MULT)
        surf.blit(img, img.get_rect(center=(L.x, L.y)))

        if lit:
            rr = int(5 + 3 * frac + (random.random() * 2 if frac < CFG["fire_dim"] / CFG["fire_max"] else 0))
            core = pygame.Surface((rr * 2 + 2, rr * 2 + 2), pygame.SRCALPHA)
            pygame.draw.circle(core, (255, 240, 200, 235), (rr + 1, rr + 1), rr)
            pygame.draw.circle(core, (255, 190, 110, 120), (rr + 1, rr + 1), rr + 2, 2)
            surf.blit(core, (L.x - rr - 1, L.y - rr - 1))

        # 火焰环
        col = COL_FIRE if lit else (107, 92, 68)
        self.arc(surf, L.x, L.y, L.r + 11, frac, col, 2)
        if not lit and L.relight_t > 0:
            self.arc(surf, L.x, L.y, L.r + 18, L.relight_t / CFG["relight_time"], COL_PAPER, 3)

    def arc(self, surf, x, y, radius, frac, col, width):
        if frac <= 0:
            return
        steps = max(2, int(80 * frac))
        pts = []
        for i in range(steps + 1):
            a = -math.pi / 2 + math.tau * frac * i / steps
            pts.append((x + math.cos(a) * radius, y + math.sin(a) * radius))
        pygame.draw.lines(surf, col, False, pts, width)

    # ---------- 小人 ----------
    def make_figure(self, team, pose):
        """立姿小人：短打上衣、纸色腰带、灯笼裤、绑腿、头巾。不做旋转，朝向另画。"""
        s = pygame.Surface((FIG_S, FIG_S + 8), pygame.SRCALPHA)
        cx, cy = FIG_S // 2, FIG_S // 2 + 4
        col = COL_RED if team == 1 else COL_WHITE
        pants = (34, 29, 23) if team == 1 else (40, 37, 32)
        ink = (12, 10, 8)
        skin = (216, 186, 146)
        paper = (236, 226, 202)
        lean = -3 if pose == "carry" else (3 if pose == "dash" else 0)

        # 灯笼裤 + 绑腿 + 布鞋
        spread = 7 if pose == "carry" else (6 if pose == "dash" else 4)
        for sgn in (-1, 1):
            x1 = cx + sgn * 4
            x2 = cx + sgn * spread
            pygame.draw.polygon(s, pants, [(x1 - 4, cy + 6), (x1 + 4, cy + 6),
                                           (x2 + 3, cy + 24), (x2 - 3, cy + 24)])
            pygame.draw.line(s, paper, (x2 - 3, cy + 21), (x2 + 3, cy + 21), 2)
            pygame.draw.ellipse(s, (24, 20, 16),
                                pygame.Rect(int(x2) - 5, cy + 24, 11, 5))

        # 短打上衣
        top = [(cx - 9 + lean, cy - 12), (cx + 9 + lean, cy - 12),
               (cx + 7, cy + 5), (cx - 7, cy + 5)]
        pygame.draw.polygon(s, col, top)
        pygame.draw.polygon(s, ink, top, 1)
        # 衣襟
        pygame.draw.line(s, ink, (cx + lean, cy - 10), (cx + 1, cy + 3), 1)
        # 腰带
        pygame.draw.rect(s, paper, pygame.Rect(cx - 7, cy + 1, 14, 3))
        pygame.draw.line(s, ink, (cx - 7, cy + 4), (cx + 7, cy + 4), 1)
        # 背后的一点红绸
        pygame.draw.line(s, COL_RED, (cx - 6, cy + 5), (cx - 8, cy + 9), 2)

        # 脖子 + 头
        pygame.draw.line(s, skin, (cx + lean * 0.6, cy - 12), (cx + lean, cy - 15), 3)
        pygame.draw.circle(s, skin, (cx + lean, cy - 16.5), 6.6)
        pygame.draw.circle(s, ink, (cx + lean, cy - 16.5), 6.6, 1)
        # 头巾：绕头一圈的布带
        pygame.draw.arc(s, col, pygame.Rect(int(cx + lean - 6.6), int(cy - 23),
                                            13, 13), 0.1, math.pi - 0.1, 3)
        # 头巾的结，垂在脑后
        pygame.draw.line(s, COL_RED, (cx + lean - 5.6, cy - 20.5), (cx + lean - 9, cy - 17), 2)
        pygame.draw.line(s, COL_RED, (cx + lean - 5.6, cy - 20.5), (cx + lean - 9.5, cy - 13.5), 2)
        return s

    def figure(self, team, pose):
        key = (team, pose)
        if key not in self.fig_cache:
            base = self.make_figure(team, pose)
            w, h = base.get_size()
            self.fig_cache[key] = pygame.transform.rotozoom(base, 0, 1.34)
        return self.fig_cache[key]

    def draw_player(self, surf, p):
        col = COL_RED if p.team == 1 else COL_WHITE
        x = p.x + ((random.random() - 0.5) * 2.2 if p.exhausted > 0 else 0.0)
        y = p.y

        # 影子
        pygame.draw.ellipse(surf, (9, 7, 5),
                            pygame.Rect(int(x) - 18, int(y) + 17, 36, 12))

        # 冲刺拖影
        if p.dash_t > 0:
            tr = pygame.Surface((p.r * 2 + 14, p.r * 2 + 14), pygame.SRCALPHA)
            c0 = tr.get_width() // 2
            for gi, ga in ((11, 62), (21, 38), (31, 18)):
                pygame.draw.circle(tr, (*col, ga),
                                   (int(c0 - p.dirx * gi), int(c0 - p.diry * gi)), p.r, 2)
            surf.blit(tr, (int(x - c0), int(y - c0 - 8)))

        pose = "carry" if p.holding else ("dash" if p.dash_t > 0 else "idle")
        img = self.figure(p.team, pose)
        surf.blit(img, img.get_rect(center=(int(x), int(y) - 6)))

        # 手臂：按朝向画在屏幕空间
        phi = math.atan2(p.diry, p.dirx)
        ux, uy = math.cos(phi), math.sin(phi)
        nx, ny = -uy, ux
        if pose == "carry":
            reach, side = 21, 13
        elif pose == "dash":
            reach, side = 7, 12
        else:
            reach, side = 13, 7
        for sgn in (-1, 1):
            sx = x + sgn * 9
            sy = y - 8
            hx = sx + ux * reach + nx * side * sgn
            hy = sy + uy * reach + ny * side * sgn
            mx, my = (sx + hx) / 2 + nx * 2.2 * sgn, (sy + hy) / 2 + ny * 2.2 * sgn
            pygame.draw.line(surf, col, (sx, sy), (mx, my), 3)
            pygame.draw.line(surf, col, (mx, my), (hx, hy), 3)
            pygame.draw.circle(surf, (216, 186, 146), (int(hx), int(hy)), 2.6)
            pygame.draw.circle(surf, (12, 10, 8), (int(hx), int(hy)), 2.6, 1)

        # 地面朝向箭头
        ax, ay = x + ux * 24, y + 20 + uy * 8
        nx2, ny2 = -uy, ux
        pygame.draw.lines(surf, (*col, 110), False,
                          [(ax - nx2 * 5 - ux * 6, ay - ny2 * 5 - uy * 3),
                           (ax, ay),
                           (ax + nx2 * 5 - ux * 6, ay + ny2 * 5 - uy * 3)], 1)

        # 力气看顶部/角落的竹节条，脚下不再画圈，画面干净些

        if p.stun > 0:
            for i in range(8):
                a1 = i * math.tau / 8 + 0.2
                a2 = a1 + 0.36
                pygame.draw.arc(surf, COL_DIM,
                                pygame.Rect(int(x - p.r - 12), int(y - p.r - 12),
                                            (p.r + 12) * 2, (p.r + 12) * 2), a1, a2, 2)

    def draw_embers(self, surf, g):
        for e in g.embers:
            a = max(0.0, e[4] / e[5])
            sz = int(9 + 10 * a)
            if sz < 3:
                continue
            img = pygame.transform.smoothscale(self.ember_base, (sz, sz))
            surf.blit(img, (int(e[0] - sz / 2), int(e[1] - sz / 2),
                            ), special_flags=pygame.BLEND_ADD)

    def draw_particles(self, surf, g):
        for q in g.particles:
            a = max(0.0, q[4] / q[5])
            r = max(1, int(q[7]))
            ps = pygame.Surface((r * 2 + 2, r * 2 + 2), pygame.SRCALPHA)
            pygame.draw.circle(ps, (*q[6], int(255 * a)), (r + 1, r + 1), r)
            surf.blit(ps, (q[0] - r - 1, q[1] - r - 1))

    # ---------- HUD ----------
    def seg_bar(self, surf, x, y, n, filled, w, h, gap, col, right=False):
        """竹节式分段条：filled 段实心，其余描边"""
        for i in range(n):
            sx = (x - (i + 1) * (w + gap)) if right else (x + i * (w + gap))
            r = pygame.Rect(int(sx), int(y), w, h)
            if i < filled:
                pygame.draw.rect(surf, col, r)
            else:
                pygame.draw.rect(surf, (58, 51, 40), r, 1)

    def draw_hud(self, surf, g):
        L = g.lantern

        # 计时牌
        plate = pygame.Surface((214, 96), pygame.SRCALPHA)
        plate.fill((9, 7, 5, 148))
        surf.blit(plate, (W // 2 - 107, 14))
        pygame.draw.line(surf, (62, 55, 43), (W // 2 - 107, 14), (W // 2 + 107, 14), 1)
        pygame.draw.line(surf, (36, 31, 25), (W // 2 - 107, 109), (W // 2 + 107, 109), 1)

        hot = g.time <= 10
        self.text(surf, str(max(0, int(math.ceil(g.time)))), 41,
                  COL_RED if hot else COL_PAPER, (W // 2, 22), serif=True, align="center")
        self.seg_bar(surf, W // 2 - 89, 78, 18,
                     int(18 * g.time / CFG["round_time"]), 7, 4, 3,
                     COL_RED if hot else (148, 134, 110))

        # 火
        nf = int(math.ceil(L.fire / CFG["fire_max"] * 10))
        fire_dim_now = L.fire <= CFG["fire_dim"]
        fire_col = (198, 116, 70) if fire_dim_now else COL_FIRE
        self.text(surf, "火", 15, fire_col, (W // 2 - 96, 121), serif=True, alpha=215)
        for i in range(10):
            r = pygame.Rect(W // 2 - 74 + i * 15, 124, 11, 7)
            if i < nf:
                pygame.draw.rect(surf, fire_col, r)
            else:
                pygame.draw.rect(surf, (58, 51, 40), r, 1)
        self.text(surf, "%d" % round(L.fire), 13, COL_DIM,
                  (W // 2 + 96, 120), align="right", alpha=185)

        # 队名牌与力气竹节
        for p in (g.p1, g.p2):
            col = COL_RED if p.team == 1 else COL_WHITE
            left = p.team == 1
            x = 46 if left else W - 46
            al = "left" if left else "right"
            self.text(surf, "赤方" if left else "白方", 17, col,
                      (x, 22), serif=True, align=al, alpha=228)
            self.text(surf, "力 %d" % round(p.stamina), 12, COL_DIM,
                      (x, 50), align=al, alpha=185)
            self.seg_bar(surf, x, 72, 10,
                         int(math.ceil(p.stamina / CFG["sta_max"] * 10)), 12, 7, 3,
                         COL_DIM if p.exhausted > 0 else col, right=not left)
            if p.holding:
                pygame.draw.circle(surf, COL_FIRE, (int(x + (16 if left else -16)), 31), 4)

        # 提示
        tip = ""
        if L.fire <= 0:
            tip = "灯已熄灭 · 站定不动 %.1f 秒续火" % CFG["relight_time"]
        elif L.adopt > 0:
            tip = "%s方落座中 · %.1f 秒" % ("赤" if L.adopt_side == 1 else "白",
                                          CFG["adopt_time"] - L.adopt)
        elif g.mode == "ai" and L.held == 2:
            behind = ((g.p1.x - g.p2.x) * g.p2.dirx + (g.p1.y - g.p2.y) * g.p2.diry) < 0.0
            tip = "你在灯后 · 背后撞不掉灯，绕到前方再撞" if behind else "你在灯前 · 冲刺撞他，灯就脱手"
        elif L.held == 1 and g.p1.stamina < 32:
            tip = "力气将尽 · 放手可回力气，但灯会落地"
        elif L.fire <= CFG["fire_dim"] and L.held is not None:
            tip = "火弱 · 再撞一次就熄"
        if tip:
            self.text(surf, tip, 17, COL_RED if L.fire <= 0 else COL_DIM,
                      (W // 2, H - 108), align="center", alpha=205)

        if g.phase == "play" and (CFG["round_time"] - g.time) < 8:
            hint = "左：WASD + Shift     右：方向键 + 右Ctrl / 小键盘1" if g.mode == "pvp" else "WASD 移动 · Shift 冲刺 · 放手才回力气"
            self.text(surf, hint, 14, COL_DIM, (W // 2, H - 64), align="center",
                      alpha=int(130 * max(0.0, 1 - (CFG["round_time"] - g.time) / 8)))

        if g.phase == "ready":
            n = str(max(1, int(math.ceil(g.countdown))))
            self.text(surf, n, 96, COL_PAPER, (W // 2, H // 2 - 40), serif=True, align="center", alpha=220)
            self.text(surf, "灯不离手 · 火不倾灭", 14, COL_DIM, (W // 2, H // 2 + 40), align="center", alpha=140)

    def draw_debug(self, surf, g):
        panel = pygame.Surface((400, 300), pygame.SRCALPHA)
        panel.fill((8, 6, 5, 225))
        surf.blit(panel, (24, 130))
        pygame.draw.rect(surf, (58, 52, 42), pygame.Rect(24, 130, 400, 300), 1)
        L = g.lantern
        lines = [
            "ruleset " + RULESET,
            "phase %s  t=%.1f" % (g.phase, g.time),
            "P1 sta=%.0f exh=%.1f hold=%s" % (g.p1.stamina, g.p1.exhausted, g.p1.holding),
            "P2 sta=%.0f mode=%s" % (g.p2.stamina, g.p2.ai["mode"] if g.mode == "ai" else "human"),
            "L fire=%.0f held=%s adopt=%.2f" % (L.fire, L.held, L.adopt),
            "L pos=%d,%d relight=%.2f" % (L.x, L.y, L.relight_t),
            "hits=%d rear=%d contests=%d drops=%d" % (g.stats["hits"], g.stats["rear"],
                                                       g.stats["contests"], g.stats["drops"]),
            "carry=%.1fs ext=%d relight=%d" % (g.stats["carryTime"], g.stats["extinguishes"],
                                               g.stats["relights"]),
            "--- 事件 ---",
        ] + ["%ss %s" % (e[0], e[1]) for e in g.events[-9:]]
        for i, s in enumerate(lines):
            self.text(surf, s, 13, COL_PAPER, (36, 142 + i * 18), alpha=225)
        pygame.draw.circle(surf, (70, 110, 130), (int(L.x), int(L.y)), int(CFG["grab_range"]), 1)


class App:
    def __init__(self):
        pygame.init()
        pygame.display.set_caption("夺黑心 · 非遗滚灯竞技原型")
        try:
            ip = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "夺黑心_icon.png")
            if os.path.exists(ip):
                pygame.display.set_icon(pygame.image.load(ip))
        except Exception:
            pass
        self.screen = pygame.display.set_mode((SCREEN_W, SCREEN_H))
        self.world = pygame.Surface((W, H))
        self.clock = pygame.time.Clock()
        self.fonts = Fonts()
        self.r = Renderer(self.fonts)
        self.game = Game("ai")
        self.scene = "boot"           # boot | start | play | end
        self.boot_t = 0.0
        self.boot_guard = 0.0
        self.boot_hit = False
        self.boot_lantern = Lantern()
        self.muted = False
        self.debug = False
        self.sounds = self.init_audio()
        self.buttons = []
        self.hover = -1
        self.running = True
        self.raw_prev = {}
        self.diag_frames = 0
        self.focus_window()
        # 后台悄悄问一次有没有新版本，别卡启动
        try:
            threading.Thread(target=check_update, daemon=True).start()
        except Exception:
            pass

    def focus_window(self):
        if not HAS_RAW:
            return
        try:
            hwnd = pygame.display.get_wm_info().get("window")
            if hwnd:
                _user32.ShowWindow(hwnd, 5)
                _user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def init_audio(self):
        try:
            pygame.mixer.init(44100, -16, 1, 512)
        except Exception:
            return None
        snd = {}
        try:
            snd["hit"] = self.tone(150, 60, 0.16, 0.22, "sq")
            snd["grab"] = self.tone(420, 300, 0.13, 0.12, "tri")
            snd["drop"] = self.tone(220, 110, 0.25, 0.15, "sine")
            snd["relight"] = self.tone(300, 520, 0.34, 0.13, "tri")
            snd["win"] = self.tone(330, 560, 0.9, 0.16, "sine")
            snd["boot"] = self.tone(140, 82, 0.26, 0.20, "sine")
        except Exception:
            return None
        return snd

    @staticmethod
    def tone(f0, f1, dur, vol, wave):
        sr = 44100
        n = int(sr * dur)
        buf = array("h")
        for i in range(n):
            k = i / max(1, n - 1)
            f = f0 + (f1 - f0) * k
            ph = math.tau * (f0 * (i / sr) + 0.5 * (f1 - f0) * (i / sr) ** 2 / dur)
            s = (1.0 if math.sin(ph) > 0 else -1.0) if wave == "sq" else math.sin(ph)
            env = (1 - k) ** 2
            buf.append(int(max(-1.0, min(1.0, s * vol * env)) * 32767))
        return pygame.mixer.Sound(buffer=buf.tobytes())

    def play_sfx(self, kind):
        if self.muted or not self.sounds or kind not in self.sounds:
            return
        try:
            self.sounds[kind].play()
        except Exception:
            pass

    # ---------- 开场动画 ----------
    BOOT_LEN = 3.05
    BOOT_ROLL = 1.42

    def end_boot(self):
        self.scene = "start"
        self.boot_guard = 0.45
        self.buttons = []

    def draw_boot(self):
        w = self.world
        r = self.r
        t = self.boot_t
        w.blit(r.bg, (0, 0))
        veil = pygame.Surface((W, H), pygame.SRCALPHA)
        veil.fill((6, 5, 4, 188))
        w.blit(veil, (0, 0))

        gy = 646
        # 1) 灯从左滚进来：滚多少，外壳转多少
        p = min(1.0, t / self.BOOT_ROLL)
        e = 1 - (1 - p) ** 3
        px = -70 + 870 * e
        pr = 52
        py = gy - pr - 4
        if p < 1.0:
            py -= 4 * abs(math.sin(p * math.pi * 2.2))
        else:
            # 落地后余震
            py += math.sin((t - self.BOOT_ROLL) * 16) * 2.4 * max(0.0, 1 - (t - self.BOOT_ROLL) / 0.45)

        # 地面线给灯留出落点，别从灯身上穿过去
        pygame.draw.line(w, (42, 35, 26), (300, gy), (int(px) - 96, gy), 1)
        pygame.draw.line(w, (42, 35, 26), (int(px) + 96, gy), (1300, gy), 1)

        # 接地影
        sh = pygame.Surface((int(pr * 2.6), int(pr * 0.9)), pygame.SRCALPHA)
        pygame.draw.ellipse(sh, (6, 5, 4, 190),
                            pygame.Rect(0, 0, sh.get_width(), sh.get_height()))
        w.blit(sh, (int(px - pr * 1.3), int(gy - pr * 0.34)))
        L = self.boot_lantern
        L.x, L.y, L.r, L.fire = px, py, pr, 96
        L.spin = -(px + 70) / pr
        old = self.game.lantern
        self.game.lantern = L
        r.draw_lantern(w, self.game)
        self.game.lantern = old

        # 落地扬尘
        if p < 1.0:
            for k in range(5):
                d = (k + 1) * 0.34
                dx = px - d * pr * 2.4
                py2 = gy - 3 - abs(math.sin(t * 9 + k)) * 4
                pygame.draw.line(w, (48, 40, 29), (dx, py2), (dx - 6, py2 - 3), 1)

        # 烛火与轴心：外壳怎么滚，这一竖始终直立
        lx, ly = int(px), int(py)
        pygame.draw.circle(w, (255, 238, 200), (lx, ly), 4)
        core = pygame.Surface((28, 40), pygame.SRCALPHA)
        pygame.draw.line(core, (255, 206, 150), (14, 18), (14, 25), 2)
        pygame.draw.line(core, (255, 188, 120), (14, 18), (11, 12), 1)
        pygame.draw.line(core, (255, 188, 120), (14, 18), (17, 11), 1)
        w.blit(core, (lx - 14, ly - 20))

        # 2) 落地：地面一圈扩散 + 一记闷响
        it = t - self.BOOT_ROLL
        if it > 0:
            if not self.boot_hit:
                self.boot_hit = True
                self.play_sfx("boot")
            k = min(1.0, it / 0.62)
            ring = pygame.Surface((420, 120), pygame.SRCALPHA)
            a = int(165 * (1 - k))
            rw = int(30 + 170 * k)
            pygame.draw.ellipse(ring, (214, 158, 100, a),
                                pygame.Rect(210 - rw, 60 - rw // 5, rw * 2, rw * 2 // 5), 2)
            w.blit(ring, (int(px) - 210, gy - 60))
            # 落地时的几缕浮土
            if k < 0.5:
                for j in range(7):
                    ang = -math.pi * (0.15 + 0.7 * (j / 6.0))
                    ln = int(18 + 26 * k)
                    x1 = px + math.cos(ang) * (pr - 6)
                    y1 = gy - 4 + math.sin(ang) * 5
                    x2 = x1 + math.cos(ang) * ln * 0.7
                    y2 = y1 - ln * 0.42
                    pygame.draw.line(w, (62, 52, 38), (x1, y1), (x2, y2), 1)

        # 3) 标题从左往右写出
        tt = t - self.BOOT_ROLL - 0.16
        if tt > 0:
            prog = min(1.0, tt / 0.46)
            x0 = 800 - 156
            cut = x0 + int(330 * prog) + 8
            oc = w.get_clip()
            w.set_clip(pygame.Rect(0, 0, cut, H))
            r.text(w, "夺", 92, COL_PAPER, (x0, 296), serif=True)
            r.text(w, "黑心", 92, COL_RED, (x0 + 104, 296), serif=True)
            w.set_clip(oc)

        # 4) 副标题与横线
        if tt > 0.34:
            k = min(1.0, (tt - 0.34) / 0.34)
            line_w = int(268 * k)
            pygame.draw.line(w, (66, 56, 42), (800 - line_w // 2, 414),
                             (800 + line_w // 2, 414), 1)
            r.text(w, "非遗滚灯 · 竞技原型", 19, (176, 160, 132),
                   (800, 438), align="center", serif=True, alpha=int(210 * k))

        if tt > 0.62:
            k = min(1.0, (tt - 0.62) / 0.3)
            r.text(w, "竹篾十二根 · 外滚内立 · 烛火不灭", 13, (152, 134, 108),
                   (800, 736), align="center", alpha=int(180 * k))
            r.text(w, "任意键 / 点击 跳过", 12, (120, 106, 84),
                   (W - 34, H - 26), align="right", alpha=int(150 * k))

        # 5) 收尾淡出
        left = self.BOOT_LEN - t
        if left < 0.34:
            fade = pygame.Surface((W, H), pygame.SRCALPHA)
            fade.fill((4, 3, 2, int(255 * (1 - max(0.0, left) / 0.34))))
            w.blit(fade, (0, 0))

    # ---------- 界面 ----------
    def draw_start(self):
        w = self.world
        w.blit(self.r.bg, (0, 0))

        veil = pygame.Surface((W, H), pygame.SRCALPHA)
        veil.fill((6, 5, 4, 176))
        w.blit(veil, (0, 0))

        # 右侧一颗静置的灯，作开场的意象
        ghost = Lantern()
        ghost.x, ghost.y = 1150, 386
        ghost.r = 56
        ghost.fire = 88
        ghost.spin = pygame.time.get_ticks() / 4200.0
        old = self.game.lantern
        self.game.lantern = ghost
        self.r.draw_lantern(w, self.game)
        self.game.lantern = old
        self.r.text(w, "黑心灯 · 武灯", 16, (238, 226, 202), (1150, 500), align="center")
        self.r.text(w, "竹篾十二根，内外两球", 13, (168, 152, 126), (1150, 526), align="center")
        self.r.text(w, "球怎么滚，烛火不灭", 13, (168, 152, 126), (1150, 546), align="center")
        self.r.text(w, "九套二十七式 · 夺灯者武功最高", 12, (134, 120, 98), (1150, 572), align="center")

        self.r.text(w, "非遗滚灯 · 竞技原型 · RULESET " + RULESET, 14, (150, 136, 112), (140, 132))
        self.r.text(w, "夺", 96, COL_PAPER, (136, 168), serif=True)
        self.r.text(w, "黑心", 96, COL_RED, (248, 168), serif=True)
        self.r.text(w, "夺到黑心灯的村坊，武功最高", 18, (176, 160, 134), (142, 286), serif=True)

        pygame.draw.line(w, (52, 46, 37), (140, 336), (900, 336), 1)

        rules = [
            ("一", "场上只有一颗黑心灯（武灯，百余斤）。把它推回自家灯座，", "在光圈里稳住 3 秒即胜。"),
            ("二", "持灯时力气持续流失，只能靠放手站定回复；但放手后灯落在", "地上，谁都能抢。"),
            ("三", "灯不能熄。火低于 25 开始变暗，归零则灯灭，须有人站在旁", "边不动 1.5 秒续火。"),
            ("四", "冲刺撞到持灯者，灯会脱手掉火；但从背后撞不掉灯，只会", "把他推向灯座。"),
        ]
        y = 366
        for num, s1, s2 in rules:
            self.r.text(w, num, 20, COL_PAPER, (146, y), serif=True)
            self.r.text(w, s1, 18, (201, 191, 166), (188, y), alpha=225)
            self.r.text(w, s2, 18, (201, 191, 166), (188, y + 28), alpha=225)
            y += 70

        self.r.text(w, "W A S D 移动    Shift 冲刺        方向键移动 + 右Ctrl 或 小键盘1 冲刺（双人）        R 重开   F1 调试   M 静音   Esc 退出",
                      15, COL_DIM, (146, 664), alpha=180)

        self.buttons = []
        self.button(w, pygame.Rect(146, 720, 226, 56), "开始 · 对 AI", "start_ai", solid=True)
        self.button(w, pygame.Rect(392, 720, 200, 56), "双人同屏", "start_pvp")
        self.r.text(w, "90 秒一局 · 桌面直接运行", 13, (110, 100, 82), (146, 792), alpha=150)
        self.draw_update_badge(w)

    def draw_update_badge(self, w):
        """开始页右下角的一块小牌：常显版本号，有新版本时压一行红字。"""
        st = UPD["state"]
        box = pygame.Rect(1064, 716, 356, 72)
        panel = pygame.Surface(box.size, pygame.SRCALPHA)
        panel.fill((10, 8, 6, 152))
        w.blit(panel, box.topleft)
        pygame.draw.rect(w, (56, 48, 37), box, 1)

        self.r.text(w, "v" + APP_VERSION, 15, (168, 150, 124), (box.x + 16, box.y + 24), serif=True, alpha=215)
        self.r.text(w, "RULESET " + RULESET, 10, (104, 92, 74), (box.x + 16, box.y + 48), alpha=150)

        if st == "found":
            head = "新版 " + UPD["version"] + " · 按 U 更新"
            col = COL_RED
            tail = (UPD["notes"] or "")[:26]
        elif st == "downloading":
            head, col, tail = "正在下载新版本…", (206, 182, 142), ""
        elif st == "ready":
            head, col, tail = "已下载 · 按 U 重启生效", COL_RED, ""
        elif st == "latest":
            head, col, tail = "已是最新", (140, 126, 104), ""
        elif st == "checking":
            head, col, tail = "检查中…", (126, 114, 94), ""
        elif st == "error":
            head, col, tail = "更新源暂不可达", (122, 110, 92), ""
        else:
            head, col, tail = "", (140, 126, 104), ""

        if head:
            self.r.text(w, head, 14, col, (box.right - 16, box.y + 20), align="right", alpha=232)
        if tail:
            self.r.text(w, tail, 11, (146, 130, 106), (box.right - 16, box.y + 44), align="right", alpha=180)

    def button(self, w, rect, label, action, solid=False):
        hovered = rect.collidepoint(self.mouse_world())
        if solid:
            bg = (224, 106, 78) if hovered else (201, 82, 58)
            pygame.draw.rect(w, bg, rect)
            col = (18, 15, 10)
        else:
            if hovered:
                pygame.draw.rect(w, (52, 34, 26), rect)
            pygame.draw.rect(w, (224, 106, 78) if hovered else (86, 78, 63), rect, 1)
            col = COL_PAPER
        self.r.text(w, label, 18, col, rect.center, align="center")
        self.buttons.append((rect, action))

    def draw_end(self):
        w = self.world
        self.r.draw_arena(w, self.game)
        veil = pygame.Surface((W, H), pygame.SRCALPHA)
        veil.fill((6, 5, 4, 190))
        w.blit(veil, (0, 0))

        # 右侧署名
        self.r.text(w, "非遗滚灯 · 夺黑心", 13, (110, 96, 78), (1460, 84), align="right", alpha=150)
        self.r.text(w, "RULESET " + RULESET, 12, (92, 82, 66), (1460, 106), align="right", alpha=130)

        panel = pygame.Surface((560, 224), pygame.SRCALPHA)
        panel.fill((9, 7, 5, 232))
        w.blit(panel, (108, 296))
        pygame.draw.rect(w, (44, 39, 31), pygame.Rect(108, 296, 560, 224), 1)
        g = self.game
        title = "和" if g.winner == 0 else ("赤 胜" if g.winner == 1 else "白 胜")
        col = COL_DIM if g.winner == 0 else (COL_RED if g.winner == 1 else COL_WHITE)
        self.r.text(w, g.reason, 14, COL_DIM, (146, 150), alpha=200)
        self.r.text(w, title, 68, col, (140, 182), serif=True)

        st = g.result_stats
        rows = [
            ("用时", "%.1f 秒" % st.get("used", 0)),
            ("争抢", "%d 次" % st.get("contests", 0)),
            ("撞脱 / 追尾", "%d / %d" % (st.get("hits", 0), st.get("rear", 0))),
            ("脱手", "%d 次" % st.get("drops", 0)),
            ("熄灭 / 续火", "%d / %d" % (st.get("extinguishes", 0), st.get("relights", 0))),
            ("持灯总时长", "%.1f 秒" % st.get("carryTime", 0)),
        ]
        y = 320
        for k, v in rows:
            self.r.text(w, k, 17, COL_DIM, (146, y), alpha=210)
            self.r.text(w, v, 17, COL_PAPER, (330, y), serif=True)
            y += 34

        self.buttons = []
        self.button(w, pygame.Rect(146, 620, 200, 56), "再来一局", "again", solid=True)
        self.button(w, pygame.Rect(368, 620, 190, 56), "返回规则", "back")
        self.button(w, pygame.Rect(580, 620, 150, 56), "退出", "quit")

    def mouse_world(self):
        mx, my = pygame.mouse.get_pos()
        return (mx / (SCREEN_W / W), my / (SCREEN_H / H))

    # ---------- 事件 ----------
    def handle(self, e):
        if e.type == pygame.QUIT:
            self.running = False
        elif self.scene == "boot":
            # 开场动画：按任意键 / 点一下，直接跳过
            if e.type in (pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN):
                self.end_boot()
        elif e.type == pygame.KEYDOWN:
            # 有原生按键读取时，键盘事件只作参考，避免一个动作触发两次
            if HAS_RAW:
                return
            if e.key == pygame.K_ESCAPE:
                self.running = False
            elif e.key == pygame.K_r and self.scene == "play":
                self.game.start(self.game.mode)
            elif e.key == pygame.K_F1:
                self.debug = not self.debug
            elif e.key == pygame.K_m:
                self.muted = not self.muted
            elif e.key in (pygame.K_RETURN, pygame.K_SPACE) and self.scene == "start":
                self.do("start_ai")
            elif e.key == pygame.K_2 and self.scene == "start":
                self.do("start_pvp")
            elif e.key == pygame.K_u and self.scene == "start":
                self.request_update()
            elif e.key in (pygame.K_RETURN, pygame.K_SPACE) and self.scene == "end":
                self.do("again")
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            for rect, action in self.buttons:
                if rect.collidepoint(self.mouse_world()):
                    self.do(action)
                    break

    def raw_edges(self):
        for name in ("esc", "m", "r", "f1", "enter", "space", "2", "u"):
            down = key_down(name)
            if down and not self.raw_prev.get(name, False) and self.boot_guard <= 0:
                self.on_raw(name)
            self.raw_prev[name] = down

    def request_update(self):
        st = UPD["state"]
        if st in ("found",):
            UPD["state"] = "downloading"
            threading.Thread(target=download_update, daemon=True).start()
        elif st == "ready":
            if apply_update(restart=True):
                self.running = False
        else:
            threading.Thread(target=check_update, daemon=True).start()

    def on_raw(self, name):
        if name == "esc":
            self.running = False
        elif name == "m":
            self.muted = not self.muted
        elif name == "f1":
            self.debug = not self.debug
        elif name == "u" and self.scene == "start":
            self.request_update()
        elif name == "r" and self.scene == "play":
            self.game.start(self.game.mode)
        elif name == "2" and self.scene == "start":
            self.do("start_pvp")
        elif name in ("enter", "space"):
            if self.scene == "start":
                self.do("start_ai")
            elif self.scene == "end":
                self.do("again")

    def do(self, action):
        if action in ("start_ai", "start_pvp"):
            self.game.start("ai" if action == "start_ai" else "pvp")
            self.scene = "play"
        elif action == "again":
            self.game.start(self.game.mode)
            self.scene = "play"
        elif action == "back":
            self.scene = "start"
            self.game.phase = "idle"
        elif action == "quit":
            self.running = False

    # ---------- 主循环 ----------
    def run(self):
        acc = 0.0
        step = 1.0 / 60
        last_scene = None
        while self.running:
            dt_ms = self.clock.tick(60)
            real = min(0.25, dt_ms / 1000.0)
            for e in pygame.event.get():
                self.handle(e)
            if HAS_RAW:
                self.raw_edges()

            acc += real
            if self.boot_guard > 0:
                self.boot_guard -= real
            if self.scene == "boot":
                self.boot_t += real
                if self.boot_t >= self.BOOT_LEN:
                    self.end_boot()
            steps = 0
            while acc >= step and steps < 5:
                if self.scene == "play":
                    self.game.update(step)
                    if self.game.phase == "over":
                        self.scene = "end"
                acc -= step
                steps += 1
            if acc > step * 5:
                acc = 0.0

            if os.environ.get("DUOLAN_DIAG") == "1":
                self.diag_frames += 1
                if self.diag_frames % 10 == 0:
                    try:
                        with open(os.path.join(os.getcwd(), "诊断.log"), "a", encoding="utf-8") as fh:
                            fh.write("f=%d scene=%s phase=%s p1=%.0f,%.0f ix=%.2f iy=%.2f d1=%.2f p2=%.0f,%.0f ix2=%.2f d2=%.2f\n" % (
                                self.diag_frames, self.scene, self.game.phase,
                                self.game.p1.x, self.game.p1.y,
                                self.game.p1.ix, self.game.p1.iy, self.game.p1.dash_t,
                                self.game.p2.x, self.game.p2.y, self.game.p2.ix, self.game.p2.dash_t))
                    except Exception:
                        pass

            # 音效
            while self.game.sfx_queue:
                self.play_sfx(self.game.sfx_queue.pop(0))

            if self.scene == "boot":
                self.draw_boot()
            elif self.scene == "start":
                self.draw_start()
            elif self.scene == "play":
                self.r.draw_arena(self.world, self.game)
                self.r.draw_hud(self.world, self.game)
                if self.debug:
                    self.r.draw_debug(self.world, self.game)
            else:
                self.draw_end()

            pygame.transform.smoothscale(self.world, (SCREEN_W, SCREEN_H), self.screen)
            pygame.display.flip()
        # 退出时若新版已下好，顺手换掉，下次启动直接生效
        if UPD["state"] == "ready":
            apply_update(restart=False)
        pygame.quit()


def main():
    try:
        app = App()
        app.run()
    except Exception:
        import traceback
        import datetime
        tb = traceback.format_exc()
        log = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "运行时错误.txt")
        try:
            with open(log, "w", encoding="utf-8") as fh:
                fh.write(datetime.datetime.now().isoformat() + "\n" + tb)
        except Exception:
            pass
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, tb[-700:], "夺黑心 · 启动失败（详情见 运行时错误.txt）", 0x10)
        except Exception:
            pass


if __name__ == "__main__":
    main()

