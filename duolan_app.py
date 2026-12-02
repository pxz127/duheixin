# -*- coding: utf-8 -*-
"""
《舞火夺灯》桌面版 · 非遗滚灯竞技 v0.3.0
ruleset_id = duolan-v0.3  （顶灯姿态、抛灯与接灯、火的语义、起灯教学、
                         太平灯改名、J 键冲刺、行楷开屏、火盆与灯座小样片）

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
import webbrowser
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
    "w": 0x57, "a": 0x41, "s": 0x53, "d": 0x44, "j": 0x4A,
    "shift": 0x10, "slash": 0xBF, "rctrl": 0xA3,
    # 小键盘 1：NumLock 开时是 VK_NUMPAD1(0x61)，关时退化成 VK_END(0x23)，两个都认
    "numpad1": 0x61, "end": 0x23,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "esc": 0x1B, "enter": 0x0D, "space": 0x20, "1": 0x31, "2": 0x32, "3": 0x33,
    "m": 0x4D, "r": 0x52, "f1": 0x70, "u": 0x55, "v": 0x56,
}

# 开始页那块小样片点开之后跳的地方：央视网《朝闻天下》的非遗滚灯报道，
# 备选是 B 站上一支讲滚灯"滚而不灭"的科普短片。
VIDEO_URL = "https://tv.cctv.cn/2025/01/31/VIDEVMdR5vbPqrritIe6IHL0250131.shtml"
VIDEO_URL_ALT = "https://www.bilibili.com/video/BV1AAtHebE2R/"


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

RULESET = "duolan-v0.3"

# ---------- 自动更新 ----------
# 更新源就是 GitHub 上这个公开仓库：启动时读 version.json，比本地 APP_VERSION 新，
# 就在开始页挂一行提示，按 U 拉最新的 duolan_app.py，校验 sha256 后替换并重启。
APP_VERSION = "0.3.0"
EXPERIMENT = False           # 正式版：启动自检更新，按 U 可手动拉新版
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

    player_r=19,
    lantern_r=40,
    v_empty=230.0,
    v_carry=90.0,
    v_carry_exh=0.55,
    dash_dur=0.30,
    dash_mul=2.10,
    dash_cd=1.10,
    dash_cost=22.0,
    dash_min_sta=12.0,

    # 顶灯：转向有惯性，头顶重物拐不了急弯
    head_h=134.0,
    turn_empty=16.0,
    turn_carry=7.5,

    # 抛灯：持灯按冲刺 = 把灯抡出去（不是冲刺）
    throw_mul=1.55,
    throw_min=430.0,      # 顶灯抛出去大约 260px：三步远，能直接扔进自家灯座
    flight_t=0.60,
    flight_h=64.0,
    safe_t=0.40,          # 落地后这么久之内不能被人捡走（躲开自己的灯）
    smash_r=44.0,
    smash_sta=12.0,
    smash_stun=0.34,
    smash_fire=8.0,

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
    fire_carry=0.0,        # 火不因跑动而灭
    fire_dash=0.0,
    fire_still=0.0,
    fire_hit=18.0,
    fire_rear=16.0,
    fire_drop=18.0,
    fire_roll=0.0,         # 火不因滚动而灭
    fire_dim=25.0,
    rear_push=130.0,

    # 火的语义：只有摔、砸才掉；灯落地静止会自己回火到 80
    ground_regen=8.0,
    ground_cap=80.0,
    # 死灯：抱起来跑两步就复燃，不再罚站
    relight_run=2.0,
    relight_speed=70.0,
    relight_time=1.5,      # 保留键位兼容，实际不再使用
    relight_to=60.0,
    relight_range=55.0,
    adopt_time=3.0,
    adopt_fire_min=40.0,
    round_time=60.0,       # 一局压到 60 秒：对抗次数密度提上来
    # 抛出去的灯，落地前最后 0.38 秒能被别人接走（抛的人自己接不到）
    catch_t=0.38,
    catch_r=58.0,
    # 火弱就抛不远：火烧得旺才抡得动，火就不再是纯装饰
    throw_fire_min=0.55,
    throw_fire_ref=70.0,
    knock=260.0,
    stun=0.5,
    hit_cd=0.4,
    grab_range=54.0,

    pillars=[(660, 300, 46), (940, 300, 36), (660, 600, 36), (940, 600, 46)],
    # 场上的火盆：只烧不动地方，管气氛
    braziers=[(430, 176), (1170, 176), (430, 724), (1170, 724)],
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
FONT_BRUSH_CANDIDATES = ["C:/Windows/Fonts/STXINGKA.TTF", "C:/Windows/Fonts/STKAITI.TTF",
                         "C:/Windows/Fonts/SIMLI.TTF"]
FONT_OSD_CANDIDATES = ["C:/Windows/Fonts/STZHONGS.TTF", "C:/Windows/Fonts/simsun.ttc"]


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
        self.brush_path = pick_font(FONT_BRUSH_CANDIDATES)
        self.osd_path = pick_font(FONT_OSD_CANDIDATES)
        self.cache = {}

    def get(self, size, serif=False, brush=False):
        key = (size, serif, brush)
        if key not in self.cache:
            if brush:
                path = self.brush_path or self.serif_path
            else:
                path = self.serif_path if serif else self.sans_path
            if path:
                f = pygame.font.Font(path, size)
            else:
                f = pygame.font.SysFont("simsun" if serif else "sans", size)
            self.cache[key] = f
        return self.cache[key]

    def render(self, text, size, color, serif=False, brush=False):
        return self.get(size, serif, brush).render(text, True, color)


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
    __slots__ = ("x", "y", "vx", "vy", "r", "fire", "held", "spin", "relight_t",
                 "adopt", "adopt_side", "air_t", "air_h", "no_grab_t", "run_t", "by")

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
        self.air_t = 0.0        # >0 表示还在空中飞
        self.air_h = 0.0        # 视觉抬升高度
        self.no_grab_t = 0.0    # 落地后短暂谁也捡不走
        self.run_t = 0.0        # 死灯被抱着跑的复燃进度
        self.by = 0             # 最后是谁抛的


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
        self.trial_step = 0        # 起灯模式的教学进度：0 顶灯 / 1 抛灯 / 2 接灯 / 3 进座
        self.trial_thrown = False
        self.trial_done = False

    @staticmethod
    def blank_stats():
        return {"contests": 0, "hits": 0, "rear": 0, "drops": 0, "catches": 0,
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
        self.trial_step = 0        # 起灯模式的教学进度：0 顶灯 / 1 抛灯 / 2 接灯 / 3 进座
        self.trial_thrown = False
        self.trial_done = False
        if self.mode == "trial":
            # 起灯：没有对手，灯摆在场地中间，人就站在灯的右手边
            self.lantern.x, self.lantern.y = float(W) / 2, float(H) / 2
            self.p1.x, self.p1.y = float(W) / 2 + 210, float(H) / 2
            self.p1.dirx, self.p1.diry = 1.0, 0.0
            self.p2.x, self.p2.y = -600.0, -600.0
            self.countdown = 1.2
            self.time = 999.0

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

        if self.mode == "trial":
            # 起灯：只有一个人、一颗灯，不计时也不分胜负
            p = self.p1
            p.ix, p.iy, p.dash_in = self.input_of(p)
            self.apply_move(p, dt)
            self.collide_static(p)
            self.update_lantern(dt)
            self.spawn_embers()
            self.try_grab()
            self.update_adopt(dt)
            self.update_trial(dt)
            if self.lantern.held is not None:
                self.stats["carryTime"] += dt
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
                dash = key_down("shift") or key_down("j")
            else:
                x = (1 if key_down("right") else 0) - (1 if key_down("left") else 0)
                y = (1 if key_down("down") else 0) - (1 if key_down("up") else 0)
                dash = key_down("rctrl") or key_down("slash") or key_down("numpad1") or key_down("end")
        else:
            keys = pygame.key.get_pressed()
            if p.team == 1:
                x = (1 if keys[pygame.K_d] else 0) - (1 if keys[pygame.K_a] else 0)
                y = (1 if keys[pygame.K_s] else 0) - (1 if keys[pygame.K_w] else 0)
                dash = keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT] or keys[pygame.K_j]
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
            if p.holding:
                # 头顶着百斤灯，冲不起来。这一下按下去是"抛灯"。
                if self.throw_lantern(p):
                    p.dash_cd = 0.55
            else:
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
        k = min(1.0, (CFG["turn_carry"] if p.holding else CFG["turn_empty"]) * dt)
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
        L.by = 0
        L.air_t = 0.0
        L.air_h = 0.0
        L.no_grab_t = 0.0
        L.x = p.x + p.dirx * (p.r + 8)
        L.y = p.y - CFG["head_h"] * 0.62 + p.diry * (p.r + 8)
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
        if L.no_grab_t > 0:
            L.no_grab_t = max(0.0, L.no_grab_t - dt)

        if L.held is not None:
            p = self.p1 if L.held == 1 else self.p2
            # 顶在头上
            L.x = clamp(p.x, L.r + 26, W - L.r - 26)
            L.y = clamp(p.y - CFG["head_h"], L.r + 26, H - L.r - 26)
            L.vx, L.vy = p.vx, p.vy
            L.air_t = 0.0
            L.air_h = 0.0
            sp = math.hypot(p.vx, p.vy)
            L.spin += sp * dt / L.r
            # 火不因跑动、滚动而灭 —— 只有摔了、被撞了才灭
            if L.fire <= 0:
                if sp > CFG["relight_speed"]:
                    L.run_t += dt
                    if L.run_t >= CFG["relight_run"]:
                        L.run_t = 0.0
                        L.fire = CFG["relight_to"]
                        self.stats["relights"] += 1
                        self.sfx("relight")
                        self.spark(L.x, L.y, 14, (255, 207, 138), 130)
                        self.log("死灯复燃")
                else:
                    L.run_t = max(0.0, L.run_t - dt * 0.6)
            return

        if L.air_t > 0:
            # 在空中：越过柱子，不减速，落地才算数
            L.air_t = max(0.0, L.air_t - dt)
            L.x += L.vx * dt
            L.y += L.vy * dt
            L.spin += math.hypot(L.vx, L.vy) * dt / L.r
            q = min(1.0, 1.0 - L.air_t / CFG["flight_t"])
            L.air_h = math.sin(math.pi * q) * CFG["flight_h"]
            # 落地前的最后一小段是"可接窗口"：站到落点上就能把灯接走
            if L.air_t <= CFG["catch_t"] and L.air_t > 0 and self.catch_check(L):
                return
            if L.air_t <= 0:
                L.air_h = 0.0
                L.x = clamp(L.x, L.r + 26, W - L.r - 26)
                L.y = clamp(L.y, L.r + 26, H - L.r - 26)
                self.on_lantern_land(L)
            return

        sp = math.hypot(L.vx, L.vy)
        if sp > 0.001:
            nxt = max(0.0, sp - 240.0 * dt)
            L.vx *= nxt / sp
            L.vy *= nxt / sp
            L.x += L.vx * dt
            L.y += L.vy * dt
            L.spin += sp * dt / L.r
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
        # 灯躺在地上会自己缓过来一点
        if sp < 30 and L.fire > 0 and L.fire < CFG["ground_cap"]:
            L.fire = min(CFG["ground_cap"], L.fire + CFG["ground_regen"] * dt)
        L.fire = clamp(L.fire, 0.0, CFG["fire_max"])

    def catch_check(self, L):
        """飞行末段：站在落点圈里的人可以把灯接走。抛的人自己接不到。
        接灯是滚灯的看家本事，所以给它一个好用的判定圈。"""
        gx = clamp(L.x + L.vx * L.air_t, L.r + 26, W - L.r - 26)
        gy = clamp(L.y + L.vy * L.air_t, L.r + 26, H - L.r - 26)
        for p in (self.p1, self.p2):
            if p.team == L.by or p.holding or p.stun > 0 or p.grab_cd > 0:
                continue
            # 接灯是主动动作：得在可接窗口里按冲刺迎上去。
            # 站在圈里干等不算接，那一下会挨砸 —— 于是"接还是躲"成了真选择。
            if not (p.dash_in or p.dash_t > 0.0):
                continue
            if math.hypot(p.x - gx, p.y - gy) > CFG["catch_r"]:
                continue
            L.x, L.y = clamp(p.x, L.r + 26, W - L.r - 26), clamp(p.y - 40, L.r + 26, H - L.r - 26)
            L.vx = L.vy = 0.0
            L.air_t = 0.0
            L.air_h = 0.0
            self.give_lantern(p)
            self.stats["catches"] += 1
            self.spark(p.x, p.y - 40, 12, (255, 226, 170), 170)
            self.sfx("relight")
            self.log(("赤方" if p.team == 1 else "白方") + " 接住飞灯")
            return True
        return False

    def throw_lantern(self, p, dx=None, dy=None, power=None):
        """把头顶的灯抡出去。方向优先用输入方向，速度吃当前跑速。"""
        L = self.lantern
        if L.held != p.team:
            return False
        if dx is None or dy is None:
            if math.hypot(p.ix, p.iy) > 0.01:
                dx, dy = p.ix, p.iy
            else:
                dx, dy = p.dirx, p.diry
        dx, dy = norm_len(dx, dy)
        sp = math.hypot(p.vx, p.vy)
        speed = power if power else max(CFG["throw_min"], sp * CFG["throw_mul"])
        if not power:
            # 火越弱抛得越近：想远射进门，得先把火养起来
            fk = min(1.0, max(0.0, self.lantern.fire) / CFG["throw_fire_ref"])
            speed *= CFG["throw_fire_min"] + (1.0 - CFG["throw_fire_min"]) * fk
        L.held = None
        p.holding = False
        p.grab_cd = 0.0 if self.mode == "trial" else 0.55
        L.by = p.team
        if self.mode == "trial":
            L.by = 0           # 起灯时没有对手，抛出去的灯自己能接回来
            self.trial_thrown = True
        L.x = clamp(p.x + dx * (p.r + 16), L.r, W - L.r)
        L.y = clamp(p.y + dy * (p.r + 16) - 6, L.r, H - L.r)
        L.vx, L.vy = dx * speed, dy * speed
        L.air_t = CFG["flight_t"]
        L.air_h = CFG["flight_h"] * 0.45
        L.no_grab_t = CFG["flight_t"] + CFG["safe_t"]
        L.run_t = 0.0
        L.spin += 0.5
        self.spark(L.x, L.y, 8, (230, 201, 138), 170)
        self.sfx("grab")
        self.log(("赤方" if p.team == 1 else "白方") + " 抛灯")
        return True

    def on_lantern_land(self, L):
        """灯砸在地上：掉火、砸到附近的人、短暂谁也捡不走。"""
        L.no_grab_t = CFG["safe_t"]
        L.fire = max(0.0, L.fire - CFG["smash_fire"])
        # 砸下来就基本停住，别一路滑走 —— 抛出去的落点要可信
        L.vx *= 0.18
        L.vy *= 0.18
        self.shake = 4.0
        self.spark(L.x, L.y, 10, (201, 162, 92), 150)
        self.sfx("drop")
        for p in (self.p1, self.p2):
            if p.team == L.by:
                continue
            if dist(p.x, p.y, L.x, L.y) <= CFG["smash_r"] + p.r:
                p.stun = max(p.stun, CFG["smash_stun"])
                p.stamina = max(0.0, p.stamina - CFG["smash_sta"])
                nx, ny = norm_len(p.x - L.x, p.y - L.y)
                p.kx += nx * 90.0
                p.ky += ny * 90.0
                self.spark(p.x, p.y, 8, (224, 176, 112), 180)
                self.log(("赤方" if p.team == 1 else "白方") + " 被灯砸中")
        if L.fire <= 0:
            self.stats["extinguishes"] += 1
            self.log("灯砸地熄灭")


    def give_lantern(self, p):
        L = self.lantern
        L.held = p.team
        p.holding = True
        L.vx = L.vy = 0.0
        L.relight_t = 0.0
        L.run_t = 0.0
        L.no_grab_t = 0.0
        L.air_t = 0.0
        L.air_h = 0.0
        p.grab_cd = 0.35
        self.spark(L.x, L.y, 7, (230, 201, 138), 130)
        self.sfx("grab")
        self.log(("赤方" if p.team == 1 else "白方") + " 得灯")

    def try_grab(self):
        L = self.lantern
        if L.held is not None or L.no_grab_t > 0 or L.air_t > 0:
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
        """v0.2 起取消"站定罚站续火"：命灯抱起来跑两步就自己复燃（见 update_lantern）"""
        return

    def update_adopt(self, dt):
        L = self.lantern
        side = 0
        if dist(L.x, L.y, *CFG["ped_l"]) < CFG["ped_radius"]:
            side = 1
        elif dist(L.x, L.y, *CFG["ped_r"]) < CFG["ped_radius"]:
            side = 2
        # 灯顶在头上的时候比地面高 74px，站在自家灯座上也算落座；
        # 但站进对方灯座里不算（否则等于把分送人）
        if not side and L.held is not None:
            p = self.p1 if L.held == 1 else self.p2
            own = CFG["ped_l"] if p.team == 1 else CFG["ped_r"]
            if dist(p.x, p.y, *own) < CFG["ped_radius"]:
                side = p.team
        opp_holds = side and L.held == (3 - side)
        if side and L.fire > CFG["adopt_fire_min"] and not opp_holds:
            if L.adopt_side != side:
                L.adopt_side = side
                L.adopt = 0.0
            L.adopt += dt
            if L.adopt >= CFG["adopt_time"]:
                if self.mode == "trial":
                    if not self.trial_done:
                        self.trial_done = True
                        self.sfx("win")
                        self.spark(L.x, L.y, 22, (255, 226, 170), 260)
                        self.log("起灯礼成")
                else:
                    self.end_round(side, "太平灯落座 · 火未灭")
        else:
            L.adopt = 0.0
            L.adopt_side = 0

    def update_trial(self, dt):
        """起灯：四步，一步一步来。学会了才放你走下一步。
        顶灯 → 抛灯 → 接灯（自己的灯也能接，因为场里没有对手）→ 顶进灯座。"""
        L = self.lantern
        if self.trial_done:
            return
        if self.trial_step == 0 and L.held == 1:
            self.trial_step = 1
            self.sfx("relight")
            self.log("起灯 · 灯上头")
        elif self.trial_step == 1 and self.trial_thrown:
            self.trial_step = 2
            self.log("起灯 · 出手了")
        elif self.trial_step == 2 and L.held == 1:
            self.trial_step = 3
            self.sfx("grab")
            self.log("起灯 · 接回来")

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

        if L.air_t > 0 and L.by != p.team:
            # 有人把灯抛出来了：先去落点抢接，接住等于白得一颗灯
            gx = clamp(L.x + L.vx * L.air_t, L.r + 26, W - L.r - 26)
            gy = clamp(L.y + L.vy * L.air_t, L.r + 26, H - L.r - 26)
            if dist(p.x, p.y, gx, gy) < 340:
                ai["mode"] = "catch"
                ai["tx"], ai["ty"] = gx, gy
                ai["want"] = dist(p.x, p.y, gx, gy) < 260 and p.stamina > 26
                return

        if L.held == p.team:
            ai["mode"] = "carry"
            ai["tx"], ai["ty"] = float(my[0]), float(my[1])
            ai["want"] = False
            if p.stamina < 24 and dp > 290 and dist(p.x, p.y, my[0], my[1]) > 220:
                ai["mode"] = "rest"
                ai["tx"], ai["ty"] = p.x, p.y
            # 离自家灯座还剩一两步时，直接把灯扔进去（AI 也会用抛灯）
            dped = dist(p.x, p.y, my[0], my[1])
            ai["throw_t"] = max(0.0, ai.get("throw_t", 0.0) - 0.22)
            if (ai.get("throw_t", 0.0) <= 0 and 150 < dped < 300
                    and p.stamina > 40 and L.fire > 50 and random.random() < 0.5):
                if self.throw_lantern(p, my[0] - p.x, my[1] - p.y):
                    ai["throw_t"] = 3.5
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
        if ai["mode"] == "catch" and d < 26:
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
        """滚灯的球：外糊红纸、竹篾扎骨、球场中腰缠一道红绸，芯里一盏烛。
        外球 12 经 4 纬，内球挂在同一根轴上 —— 这就是"外滚内立"的结构。"""
        r = 90  # 3 倍，缩放后抗锯齿
        size = r * 2 + 6
        s = pygame.Surface((size, size), pygame.SRCALPHA)
        c = size // 2
        col = (226, 203, 158, 250)
        dim = (176, 152, 112, 210)
        ink = (92, 58, 34, 190)

        # 红纸：球里透出来的一层橘红，越靠中心越亮
        body = pygame.Surface((size, size), pygame.SRCALPHA)
        for rr, cc in ((r - 2, (128, 34, 16, 158)), (int(r * 0.72), (176, 56, 26, 132)),
                       (int(r * 0.42), (232, 128, 56, 138))):
            pygame.draw.circle(body, cc, (c, c), rr)
        pygame.draw.circle(body, (250, 206, 140, 120), (c, c), int(r * 0.20))
        pygame.draw.circle(s, (0, 0, 0, 0), (c, c), r)
        s.blit(pygame.transform.smoothscale(body, (r * 2, r * 2)), (c - r, c - r))
        # 球面裁圆，红纸只留在球里
        mask = pygame.Surface((size, size), pygame.SRCALPHA)
        pygame.draw.circle(mask, (255, 255, 255, 255), (c, c), r)
        s.blit(pygame.transform.smoothscale(mask, (r * 2, r * 2)),
               (c - r, c - r), special_flags=pygame.BLEND_RGBA_MIN)

        # 外球：12 根经线，暗线打底、亮线压上一层，篾条才有粗细
        for i in range(6):
            k = abs(math.cos(math.pi * i / 6))
            if k < 0.04:
                continue
            w = int(r * 2 * k)
            box = pygame.Rect(int(c - r * k), c - r, w, r * 2)
            pygame.draw.ellipse(s, ink, box.inflate(2, 2), 3)
            pygame.draw.ellipse(s, col, box, 2)
        # 外球：4 道纬线
        for k in (0.86, 0.60, 0.32):
            w = int(r * k)
            box = pygame.Rect(c - r, c - w, r * 2, w * 2)
            pygame.draw.ellipse(s, ink, box.inflate(2, 2), 3)
            pygame.draw.ellipse(s, col, box, 2)
        pygame.draw.circle(s, ink, (c, c), r + 1, 4)
        pygame.draw.circle(s, col, (c, c), r, 3)

        # 篾结：纬线与外圈的交接处打几个小扣
        for ang in (0.26, 0.92, 1.72, 2.34, 3.28, 4.02, 4.74, 5.42):
            nx, ny = c + math.cos(ang) * r, c + math.sin(ang) * r
            pygame.draw.circle(s, (146, 110, 66, 220), (int(nx), int(ny)), 4)
            pygame.draw.circle(s, (232, 208, 160, 210), (int(nx), int(ny)), 2)

        # 中腰一道红绸（外球转，绸带跟着转，绸上的褶用两道暗线表示）
        pygame.draw.rect(s, (168, 46, 26, 235), pygame.Rect(c - r, c - 5, r * 2, 10))
        pygame.draw.line(s, (112, 28, 16, 220), (c - r, c - 1), (c + r, c - 1), 2)
        pygame.draw.line(s, (214, 96, 60, 200), (c - r, c + 4), (c + r, c + 4), 1)

        # 顶部篾口：顶灯要顶的地方
        pygame.draw.ellipse(s, (150, 116, 70, 230), pygame.Rect(c - 12, c - r - 5, 24, 12), 2)

        # 内球：挂在轴上，亮一点，看得见里面还有一盏灯
        ir = int(r * 0.44)
        pygame.draw.circle(s, (252, 206, 120, 235), (c, c), ir, 2)
        for i in range(4):
            k = abs(math.cos(math.pi * i / 4))
            if k < 0.04:
                continue
            pygame.draw.ellipse(s, (236, 176, 96, 210),
                                pygame.Rect(int(c - ir * k), c - ir, int(ir * 2 * k), ir * 2), 2)
        w = int(ir * 0.62)
        pygame.draw.ellipse(s, (236, 176, 96, 210), pygame.Rect(c - ir, c - w, ir * 2, w * 2), 2)

        # 最后压一层暖光：夜里灯笼是"透"的，篾条之间的红纸要发亮
        warm = pygame.Surface((size, size), pygame.SRCALPHA)
        pygame.draw.circle(warm, (255, 140, 70, 54), (c, c), r - 4)
        pygame.draw.circle(warm, (255, 206, 148, 38), (c, c), int(r * 0.46))
        s.blit(warm, (0, 0), special_flags=pygame.BLEND_ADD)
        return s

    # ---------- 文本 ----------
    def text(self, surf, s, size, color, pos, serif=False, align="left", alpha=255, brush=False):
        key = (s, size, color, serif, brush)
        if key not in self.text_cache:
            self.text_cache[key] = self.fonts.render(s, size, color, serif, brush)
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
    def draw_braziers(self, surf, g):
        """场边的火盆：盆不动，火自己跳。纯气氛，不参与碰撞和玩法。"""
        t = g.tick
        for bi, (bx, by) in enumerate(CFG["braziers"]):
            # 一摊地上的暖光
            pw = 250
            pool = pygame.transform.smoothscale(self.lpool, (pw, int(pw * 0.44)))
            surf.blit(pool, (bx - pw // 2, by - pw // 8), special_flags=pygame.BLEND_ADD)

            # 石座 + 盆
            pygame.draw.ellipse(surf, (8, 6, 5), pygame.Rect(int(bx) - 42, int(by) + 6, 84, 20))
            pygame.draw.ellipse(surf, (52, 43, 33), pygame.Rect(int(bx) - 34, int(by) - 6, 68, 30))
            pygame.draw.ellipse(surf, (104, 86, 62), pygame.Rect(int(bx) - 34, int(by) - 6, 68, 30), 2)
            pygame.draw.ellipse(surf, (78, 28, 14), pygame.Rect(int(bx) - 27, int(by) - 2, 54, 20))
            # 盆底的炭火
            pygame.draw.ellipse(surf, (226, 116, 52), pygame.Rect(int(bx) - 20, int(by) - 4, 40, 10))
            pygame.draw.ellipse(surf, (255, 206, 140), pygame.Rect(int(bx) - 11, int(by) - 3, 22, 6))

            # 火苗：几条各自摆动的火舌，比一根三角更像真火
            fh = 150
            fl = pygame.Surface((120, fh), pygame.SRCALPHA)
            fx, fy = 60, fh - 8
            tongues = (((198, 62, 32, 200), 84, 20, -12, 1.00),
                       ((226, 88, 44, 210), 96, 17, 10, 0.86),
                       ((252, 146, 62, 215), 74, 13, -3, 1.14),
                       ((255, 206, 128, 220), 54, 9, 6, 0.78),
                       ((255, 244, 214, 230), 32, 6, 1, 1.30))
            for j, (colr, hgt, half, dx, spd) in enumerate(tongues):
                ph = t * 5.4 * spd + bi * 1.9 + j * 0.85
                tip = hgt * (0.76 + 0.24 * math.sin(ph * 1.5))
                sway = half * 0.9 * math.sin(ph * 0.9 + j)
                cx0 = fx + dx
                pts = [(cx0 - half, fy), (cx0 + half, fy),
                       (cx0 + half * 0.72 + sway * 0.5, fy - tip * 0.34),
                       (cx0 + sway, fy - tip),
                       (cx0 - half * 0.72 + sway * 0.5, fy - tip * 0.34)]
                pygame.draw.polygon(fl, colr, pts)
            surf.blit(fl, (int(bx) - fx, int(by) - fy))
            # 火心的一点亮
            gs = 86
            gimg = pygame.transform.smoothscale(self.glow, (gs, gs))
            gimg.set_alpha(int(96 + 24 * math.sin(t * 7.4 + bi)))
            surf.blit(gimg, (int(bx - gs / 2), int(by - 10 - gs / 2)), special_flags=pygame.BLEND_ADD)
            # 往上飘的火星
            for k in range(3):
                ph = t * 0.9 + k * 1.6 + bi
                up = (ph % 1.0)
                exx = bx + math.sin(ph * 3.1) * 12
                eyy = by - 12 - up * 46
                pygame.draw.circle(surf, (255, 176, 96), (int(exx), int(eyy)), 2 if up < 0.6 else 1)

    def draw_arena(self, surf, g):
        surf.blit(self.bg, (0, 0))
        L = g.lantern

        # 场边的灯串：灯会的底子，只是背景，不参与玩法
        for i in range(11):
            a = math.tau * i / 11 + 0.2
            lx = W / 2 + math.cos(a) * 706
            ly = H / 2 + math.sin(a) * 430
            fl = 0.5 + 0.5 * abs(math.sin(g.tick / 13.0 + i * 1.7))
            pygame.draw.line(surf, (48, 40, 30), (lx, ly - 20), (lx, ly - 7), 1)
            pygame.draw.circle(surf, (92, 62, 40), (int(lx), int(ly)), 7)
            pygame.draw.circle(surf, (226, 168, 96), (int(lx), int(ly)), 5)
            gs = int(22 + 10 * fl)
            gimg = pygame.transform.smoothscale(self.glow, (gs, gs))
            gimg.set_alpha(int(64 * fl))
            surf.blit(gimg, (int(lx - gs / 2), int(ly - gs / 2)), special_flags=pygame.BLEND_ADD)

        self.draw_braziers(surf, g)

        # 灯光在地面上的投影
        if L.fire > 0:
            frac = L.fire / CFG["fire_max"]
            pw = int(640 * (0.40 + frac * 0.60))
            ph = int(pw * 0.50)
            pool = pygame.transform.smoothscale(self.lpool, (pw, ph))
            gy = L.y + L.air_h + (CFG["head_h"] if L.held is not None else 0.0)
            surf.blit(pool, (L.x - pw // 2, gy - ph // 2 + 26), special_flags=pygame.BLEND_ADD)

        # 场中摆的空灯架：石墩上架一副竹篾骨，借滚灯的架子做场地布置
        for ox, oy, orr in CFG["pillars"]:
            pygame.draw.ellipse(surf, (10, 8, 6),
                                pygame.Rect(int(ox - orr - 6), int(oy + orr - 12), orr * 2 + 12, 26))
            pygame.draw.circle(surf, (36, 31, 24), (ox, oy), orr)
            pygame.draw.circle(surf, (72, 64, 50), (ox, oy), orr, 2)
            for k in (0.44, 0.76):
                w = int(orr * k)
                pygame.draw.ellipse(surf, (55, 49, 38),
                                    pygame.Rect(int(ox - w), int(oy - orr + 2), w * 2, (orr - 2) * 2), 2)
                pygame.draw.ellipse(surf, (55, 49, 38),
                                    pygame.Rect(int(ox - orr + 2), int(oy - w), (orr - 2) * 2, w * 2), 2)
            pygame.draw.circle(surf, (104, 92, 70), (ox - int(orr * 0.52), oy - int(orr * 0.52)), 2)

        self.draw_pedestal(surf, CFG["ped_l"], 1, "赤·灯座")
        if g.mode != "trial":
            self.draw_pedestal(surf, CFG["ped_r"], 2, "白·灯座")
        self.draw_adopt(surf, g)

        if g.lantern.held is None:
            self.draw_lantern(surf, g)
        self.draw_embers(surf, g)
        for p in (g.p1, g.p2):
            if g.mode == "trial" and p.team == 2:
                continue        # 起灯模式里没有对手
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
        if math.hypot(L.x - p.x, L.y - p.y) > L.r + CFG["head_h"] + 26:
            return   # 球被边界钳住离人太远，就不硬画胳膊
        for sgn in (-1, 1):
            # 小人始终是正立的贴图，所以手要按"屏幕左右"分，不能按朝向分，
            # 否则朝上跑的时候两条胳膊会叠成一根竖棍。
            hx = L.x + L.r * 0.50 * sgn
            hy = L.y + L.r * 0.56 - 4.0 * sgn * abs(math.sin(phi))
            sx = p.x + 16 * sgn
            sy = p.y - 69
            # 球被边界钳住时才可能出现远距离，胳膊长度限死
            dx, dy = hx - sx, hy - sy
            d = math.hypot(dx, dy)
            if d > 56:
                hx, hy = sx + dx / d * 56, sy + dy / d * 56
            # 手肘往外折一下，胳膊才不是一根直棍
            mx = (sx + hx) * 0.5 + 6 * sgn
            my = (sy + hy) * 0.5 - 2
            pygame.draw.line(surf, col, (sx, sy), (mx, my), 4)
            pygame.draw.line(surf, col, (mx, my), (hx, hy), 4)
            pygame.draw.circle(surf, (216, 186, 146), (int(hx), int(hy)), 4.2)
            pygame.draw.circle(surf, (12, 10, 8), (int(hx), int(hy)), 4.2, 1)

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

        vy = L.y - L.air_h        # 空中时球往上抬，影子留在地上

        # 影子：飞得越高越小越淡
        # 顶在头上时 L.y 是"头的位置"，影子要落回脚下，否则像糊了一顶黑帽子
        sh = 1.0 - min(1.0, L.air_h / (CFG["flight_h"] * 1.2))
        sw = int(L.r * (1.9 + 0.5 * sh))
        shs = pygame.Surface((sw, int(sw * 0.42)), pygame.SRCALPHA)
        ga = int(70 + 90 * sh)
        if L.held is not None:
            sw = int(L.r * 1.55)
            shs = pygame.Surface((sw, int(sw * 0.40)), pygame.SRCALPHA)
            ga = 64
        pygame.draw.ellipse(shs, (6, 5, 4, ga), pygame.Rect(0, 0, sw, int(shs.get_height())))
        gy = L.y + (CFG["head_h"] if L.held is not None else 0.0)
        surf.blit(shs, (int(L.x - sw / 2), int(gy + L.r * 0.62)))

        # 落点提示：飞行中在地面画一个虚圈；进可接窗口时换成实线圈，谁都能接
        if L.air_t > 0:
            lx = clamp(L.x + L.vx * L.air_t, L.r + 26, W - L.r - 26)
            ly = clamp(L.y + L.vy * L.air_t, L.r + 26, H - L.r - 26)
            if L.air_t <= CFG["catch_t"]:
                pygame.draw.circle(surf, (104, 94, 76), (int(lx), int(ly)),
                                   int(CFG["catch_r"]) + 1, 6)
                pygame.draw.circle(surf, (240, 229, 202), (int(lx), int(ly)),
                                   int(CFG["catch_r"]), 2)
            else:
                for k in range(12):
                    a = math.tau * k / 12
                    pygame.draw.circle(surf, (168, 148, 116),
                                       (int(lx + math.cos(a) * 30), int(ly + math.sin(a) * 30)), 1)

        if lit:
            size = int(150 * (0.55 + frac * 0.6))
            gl = pygame.transform.smoothscale(self.glow, (size, size))
            gl.set_alpha(int(96 * frac * flick))
            surf.blit(gl, (L.x - size // 2, vy - size // 2), special_flags=pygame.BLEND_ADD)

        ang = math.degrees(L.spin)
        scale = (L.r * 2.0) / 180.0
        if lit:
            img = pygame.transform.rotozoom(self.sphere_base, ang, scale)
        else:
            img = pygame.transform.rotozoom(self.sphere_base, ang, scale)
            img = img.copy()
            img.fill((110, 110, 110, 255), special_flags=pygame.BLEND_RGBA_MULT)
        surf.blit(img, img.get_rect(center=(L.x, vy)))

        if lit:
            rr = int(5 + 3 * frac + (random.random() * 2 if frac < CFG["fire_dim"] / CFG["fire_max"] else 0))
            core = pygame.Surface((rr * 2 + 2, rr * 2 + 2), pygame.SRCALPHA)
            pygame.draw.circle(core, (255, 232, 176, 235), (rr + 1, rr + 1), rr)
            pygame.draw.circle(core, (255, 190, 110, 120), (rr + 1, rr + 1), rr + 2, 2)
            surf.blit(core, (L.x - rr - 1, vy - rr - 1))

        # 火焰环
        col = COL_FIRE if lit else (107, 92, 68)
        self.arc(surf, L.x, vy, L.r + 11, frac, col, 2)
        # 死灯被抱着跑：复燃进度圈
        if not lit and L.held is not None and L.run_t > 0:
            self.arc(surf, L.x, vy, L.r + 18, L.run_t / CFG["relight_run"], COL_PAPER, 3)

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
        """舞灯人：短打上衣、立领斜襟、红绸腰带、灯笼裤、绑腿布条、布鞋、扎头巾。
        正立的贴图，朝向和胳膊另画。比例按"举得起一颗大灯的人"来定：肩宽、腿沉。"""
        s = pygame.Surface((96, 108), pygame.SRCALPHA)
        cx, cy = 48, 56
        col = COL_RED if team == 1 else COL_WHITE
        pants = (34, 29, 23) if team == 1 else (40, 37, 32)
        ink = (12, 10, 8)
        skin = (216, 186, 146)
        paper = (236, 226, 202)
        lean = -3 if pose == "carry" else (3 if pose == "dash" else 0)

        # 灯笼裤：腰窄脚宽，膝盖处最鼓，裤脚收口
        spread = 15 if pose == "carry" else (14 if pose == "dash" else 12)
        for sgn in (-1, 1):
            hip_x = cx + sgn * 6
            knee_x = cx + sgn * (spread * 0.72)
            foot_x = cx + sgn * spread
            pygame.draw.polygon(s, pants, [
                (hip_x - 6, cy + 4), (hip_x + 6, cy + 4),
                (knee_x + 7, cy + 15), (foot_x + 5, cy + 27),
                (foot_x - 5, cy + 27), (knee_x - 7, cy + 15)])
            # 绑腿：两道布条
            pygame.draw.rect(s, paper, pygame.Rect(int(foot_x) - 6, cy + 23, 12, 3))
            pygame.draw.rect(s, paper, pygame.Rect(int(foot_x) - 6, cy + 27, 12, 3))
            pygame.draw.line(s, ink, (foot_x - 6, cy + 24), (foot_x + 6, cy + 24), 1)
            # 布鞋
            pygame.draw.ellipse(s, (24, 20, 16), pygame.Rect(int(foot_x) - 8, cy + 31, 17, 7))

        # 裆部：两腿之间填一块，别让两条腿看着是两根柱子
        pygame.draw.polygon(s, pants, [(cx - 7, cy + 4), (cx + 7, cy + 4),
                                       (cx + 5, cy + 16), (cx - 5, cy + 16)])

        # 短打上衣：肩宽，下摆略收
        top = [(cx - 13 + lean, cy - 22), (cx + 13 + lean, cy - 22),
               (cx + 10, cy + 7), (cx - 10, cy + 7)]
        pygame.draw.polygon(s, col, top)
        pygame.draw.polygon(s, ink, top, 1)
        # 立领（纸色一抹）+ 斜襟
        pygame.draw.line(s, paper, (cx - 4 + lean, cy - 21), (cx + 4 + lean, cy - 21), 2)
        pygame.draw.line(s, ink, (cx + lean, cy - 19), (cx + 5, cy + 5), 1)
        # 云肩：肩上披的一圈滚边，袖口也来一道，衣服才不是一块红布
        pygame.draw.arc(s, paper, pygame.Rect(int(cx - 15 + lean), int(cy - 27), 30, 20),
                        0.25, math.pi - 0.25, 2)
        for sgn in (-1, 1):
            pygame.draw.line(s, paper, (cx + sgn * 13 + lean, cy - 17),
                             (cx + sgn * 12 + lean, cy - 12), 1)
        # 红绸腰带：纸色主带 + 两道垂下来的绸尾
        pygame.draw.rect(s, paper, pygame.Rect(cx - 11, cy + 4, 22, 5))
        pygame.draw.line(s, ink, (cx - 11, cy + 9), (cx + 11, cy + 9), 1)
        pygame.draw.line(s, COL_RED, (cx - 8, cy + 9), (cx - 11, cy + 21), 2)
        pygame.draw.line(s, COL_RED, (cx - 4, cy + 9), (cx - 6, cy + 16), 2)

        # 脖子 + 头
        pygame.draw.line(s, skin, (cx + lean * 0.6, cy - 21), (cx + lean, cy - 27), 4)
        pygame.draw.circle(s, skin, (cx + lean, cy - 31), 9)
        pygame.draw.circle(s, ink, (cx + lean, cy - 31), 9, 1)
        # 眉眼：舞灯的人都黑，脸上一笔眉眼就够
        for sgn in (-1, 1):
            pygame.draw.line(s, ink, (cx + lean + sgn * 3.6 - 1.4, cy - 34),
                             (cx + lean + sgn * 3.6 + 1.8, cy - 34), 1)
            pygame.draw.circle(s, ink, (int(cx + lean + sgn * 3.6), int(cy - 30)), 1)
        pygame.draw.line(s, (126, 96, 72), (cx + lean - 2, cy - 25), (cx + lean + 2, cy - 25), 1)

        # 头巾：额上一道布带，脑后两条带子甩出去
        pygame.draw.arc(s, col, pygame.Rect(int(cx + lean - 9), int(cy - 41), 18, 18),
                        0.05, math.pi - 0.05, 4)
        pygame.draw.line(s, paper, (cx + lean - 8, cy - 36), (cx + lean - 13, cy - 31), 1)
        pygame.draw.line(s, COL_RED, (cx + lean - 9, cy - 38), (cx + lean - 16, cy - 27), 2)
        pygame.draw.line(s, COL_RED, (cx + lean - 9, cy - 38), (cx + lean - 14, cy - 20), 2)
        return s

    def figure(self, team, pose):
        key = (team, pose)
        if key not in self.fig_cache:
            base = self.make_figure(team, pose)
            self.fig_cache[key] = pygame.transform.rotozoom(base, 0, 1.45)
        return self.fig_cache[key]

    def draw_player(self, surf, p):
        col = COL_RED if p.team == 1 else COL_WHITE
        x = p.x + ((random.random() - 0.5) * 2.2 if p.exhausted > 0 else 0.0)
        y = p.y

        # 影子
        pygame.draw.ellipse(surf, (9, 7, 5),
                            pygame.Rect(int(x) - 23, int(y) + 17, 46, 15))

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
        surf.blit(img, img.get_rect(center=(int(x), int(y) - 34)))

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
            if p.holding:
                break          # 举灯的胳膊由 draw_grip 画在球上，这里不重复
            sx = x + sgn * 16
            sy = y - 69
            hx = sx + ux * reach + nx * side * sgn
            hy = sy + uy * reach + ny * side * sgn
            mx, my = (sx + hx) / 2 + nx * 2.2 * sgn, (sy + hy) / 2 + ny * 2.2 * sgn
            pygame.draw.line(surf, col, (sx, sy), (mx, my), 4)
            pygame.draw.line(surf, col, (mx, my), (hx, hy), 4)
            pygame.draw.circle(surf, (216, 186, 146), (int(hx), int(hy)), 3.8)
            pygame.draw.circle(surf, (12, 10, 8), (int(hx), int(hy)), 3.8, 1)

        # 地面朝向箭头
        ax, ay = x + ux * 26, y + 26 + uy * 8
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
        if g.mode == "trial":
            self.text(surf, "起 灯", 30, COL_PAPER, (W // 2, 22), serif=True, align="center")
            steps = ("① 走过去，把灯顶起来", "② 按冲刺，把灯抛出去",
                     "③ 冲进白圈，把它接回来", "④ 顶进你的赤灯座，稳住 3 秒")
            if g.trial_done:
                self.text(surf, "起灯礼成 · 顶、抛、接、进座，你都会了", 17, COL_FIRE,
                          (W // 2, 74), align="center")
                self.text(surf, "Enter 或 Esc 回起始页 · R 再练一次", 13, COL_DIM,
                          (W // 2, H - 108), align="center", alpha=200)
            elif g.trial_step < 4:
                self.text(surf, steps[g.trial_step], 17, (216, 202, 172),
                          (W // 2, 74), align="center")
            for i in range(4):
                col = COL_RED if i <= g.trial_step and not g.trial_done else (86, 76, 60)
                if g.trial_done:
                    col = COL_RED
                pygame.draw.circle(surf, col, (W // 2 - 27 + i * 18, 100), 3)
        else:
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
            if g.mode == "trial" and p.team == 2:
                continue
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
        if g.mode == "trial":
            # 起灯模式的提示已经写在上面的步骤条里，底部不再叠一句
            pass
        elif L.air_t > 0:
            tip = "灯在飞 · 冲进落点圈按冲刺去接，站着干等会被砸"
        elif L.fire <= 0:
            if L.held is not None:
                tip = "死灯 · 抱着它跑 %.1f 秒就复燃" % max(0.0, CFG["relight_run"] - L.run_t)
            else:
                tip = "灯已熄灭 · 抢起来抱着跑 2 秒就复燃"
        elif L.adopt > 0:
            tip = "%s方落座中 · %.1f 秒" % ("赤" if L.adopt_side == 1 else "白",
                                          CFG["adopt_time"] - L.adopt)
        elif g.mode == "ai" and L.held == 2:
            behind = ((g.p1.x - g.p2.x) * g.p2.dirx + (g.p1.y - g.p2.y) * g.p2.diry) < 0.0
            tip = "你在灯后 · 背后撞不掉灯，绕到前方再撞" if behind else "你在灯前 · 冲刺撞他，灯就脱手"
        elif L.held == 1:
            if g.p1.stamina < 32:
                tip = "力气将尽 · 冲刺抛灯进灯座，别硬扛"
            else:
                tip = "顶灯不能冲刺 · 按冲刺就把灯抛出去，落地还会砸人"
        elif L.fire <= CFG["fire_dim"] and L.held is not None:
            tip = "火弱 · 再摔一次就熄"
        if tip:
            self.text(surf, tip, 17, COL_RED if L.fire <= 0 else COL_DIM,
                      (W // 2, H - 108), align="center", alpha=205)

        if g.mode != "trial" and g.phase == "play" and (CFG["round_time"] - g.time) < 8:
            hint = "左：WASD + J/Shift     右：方向键 + 右Ctrl / 小键盘1" if g.mode == "pvp" else "WASD 移动 · J 或 Shift 冲刺 · 顶灯时按冲刺＝把灯抛出去"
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
        pygame.display.set_caption("舞火夺灯 · 非遗滚灯竞技")
        try:
            base = os.path.dirname(os.path.abspath(sys.argv[0]))
            for nm in ("舞火夺灯_icon.png", "夺黑心_icon.png"):
                ip = os.path.join(base, nm)
                if os.path.exists(ip):
                    pygame.display.set_icon(pygame.image.load(ip))
                    break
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
        self.promo_t = 0.0
        self.promo_rect = pygame.Rect(985, 214, 346, 282)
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
        # 后台悄悄问一次有没有新版本，别卡启动（试验版不联网，免得被正式版覆盖）
        if not EXPERIMENT:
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

        # 3) 标题：行楷四字，一字一簇火，从灯芯里依次亮起来
        tt = t - self.BOOT_ROLL - 0.16
        if tt > 0:
            ctx, cty = 800, 342
            # 底纹：一圈往外扎出去的竹篾，像滚灯剖开的经线
            weave = pygame.Surface((W, H), pygame.SRCALPHA)
            k_in = min(1.0, tt / 0.5)
            for i in range(20):
                a = math.tau * i / 20 + 0.09
                r0 = 186 + (i % 3) * 24
                r1 = r0 + int(66 * k_in)
                x1, y1 = ctx + math.cos(a) * r0, cty + math.sin(a) * r0 * 0.44
                x2, y2 = ctx + math.cos(a) * r1, cty + math.sin(a) * r1 * 0.44
                pygame.draw.line(weave, (92, 72, 46, 110), (x1, y1), (x2, y2), 1)
            pygame.draw.ellipse(weave, (104, 82, 52, 130),
                                pygame.Rect(ctx - 186, cty - 82, 372, 164), 2)
            w.blit(weave, (0, 0))

            for i, (ch, colr) in enumerate((("舞", COL_PAPER), ("火", COL_PAPER),
                                            ("夺", COL_RED), ("灯", COL_RED))):
                k = clamp(tt / 0.34 - i * 0.26, 0.0, 1.0)
                if k <= 0.001:
                    continue
                x = ctx - 172 + i * 86
                # 字背后的火光：字是点着的，不是印上去的
                gs = int(160 + 46 * k)
                gimg = pygame.transform.smoothscale(r.glow, (gs, gs))
                gimg.set_alpha(int(66 * k * (0.82 + 0.18 * math.sin(t * 5.2 + i * 1.4))))
                w.blit(gimg, (x + 43 - gs // 2, cty - gs // 2), special_flags=pygame.BLEND_ADD)
                r.text(w, ch, 94, colr, (x, cty - 52), brush=True, alpha=int(255 * k))
                # 字下一道篾：两截竹片，跟字一起亮
                seg = int(70 * k)
                pygame.draw.line(w, (70, 56, 38), (x + 8, cty + 58), (x + 8 + seg, cty + 58), 3)
                pygame.draw.line(w, (150, 124, 86), (x + 8, cty + 56), (x + 8 + seg, cty + 56), 1)

            # 朱印：标题右下角盖一枚，印文是"灯"
            if tt > 0.86:
                k = clamp((tt - 0.86) / 0.22, 0.0, 1.0)
                sx, sy = ctx + 226, cty + 6
                stamp = pygame.Surface((56, 56), pygame.SRCALPHA)
                pygame.draw.rect(stamp, (150, 40, 26, int(220 * k)), pygame.Rect(0, 0, 56, 56))
                pygame.draw.rect(stamp, (222, 198, 168, int(200 * k)), pygame.Rect(3, 3, 50, 50), 1)
                r.text(stamp, "灯", 30, (238, 224, 198), (28, 28), align="center",
                       alpha=int(240 * k), brush=True)
                w.blit(stamp, (int(sx), int(sy - 14 * (1 - k))))

        # 4) 副标题与横线
        if tt > 0.34:
            k = min(1.0, (tt - 0.34) / 0.34)
            line_w = int(268 * k)
            pygame.draw.line(w, (66, 56, 42), (800 - line_w // 2, 424),
                             (800 + line_w // 2, 424), 1)
            r.text(w, "非遗滚灯 · 顶灯竞技", 19, (176, 160, 132),
                   (800, 444), align="center", serif=True, alpha=int(210 * k))

        if tt > 0.62:
            k = min(1.0, (tt - 0.62) / 0.3)
            r.text(w, "竹篾为骨 · 烛火为心 · 灯不落地火就不灭", 14, (162, 142, 112),
                   (800, 736), align="center", alpha=int(190 * k))
            r.text(w, "任意键 / 点击 跳过", 12, (120, 106, 84),
                   (W - 34, H - 26), align="right", alpha=int(150 * k))

        # 5) 收尾淡出
        left = self.BOOT_LEN - t
        if left < 0.34:
            fade = pygame.Surface((W, H), pygame.SRCALPHA)
            fade.fill((4, 3, 2, int(255 * (1 - max(0.0, left) / 0.34))))
            w.blit(fade, (0, 0))

    # ---------- 界面 ----------
    def draw_promo(self, w):
        """开始页右侧循环放映的小片子：起灯 → 顶灯 → 行灯 → 抛接 → 落座，十四秒一轮。"""
        r = self.r
        st = self.promo_t % 14.0
        cx, floor = 1152.0, 462.0
        rb = 40.0
        H = 118.0
        yc = floor - 0.361 * H                 # 小人贴图中心
        head_top = yc - 0.314 * H
        ball_head = head_top - rb + 8          # 顶在头上时的球心
        sh_y = yc - 0.222 * H                  # 肩

        # 台口：一道细框、一束顶光、一条台面线；框是可点的，点开跳滚灯实拍
        self.promo_rect = pygame.Rect(985, 214, 346, 282)
        hover = self.promo_rect.collidepoint(self.mouse_world())
        edge = (198, 160, 98) if hover else (64, 53, 38)
        pygame.draw.rect(w, edge, self.promo_rect, 1)
        for dx, dy in ((0, 0), (338, 0), (0, 274), (338, 274)):
            c = (226, 190, 126) if hover else (128, 108, 78)
            pygame.draw.line(w, c, (985 + dx, 214 + dy), (985 + dx + 8, 214 + dy), 1)
            pygame.draw.line(w, c, (985 + dx, 214 + dy), (985 + dx, 214 + dy + 8), 1)
        gsz = None
        # 顶光：从框顶往下渐隐的一片暖色，不是糊上去的一团
        shaft = pygame.Surface((346, 272), pygame.SRCALPHA)
        for yy in range(272):
            a = int(30 * (1 - yy / 272.0) ** 1.6)
            if a > 0:
                pygame.draw.line(shaft, (238, 158, 96, a), (0, yy), (346, yy))
        w.blit(shaft, (985, 214))
        pygame.draw.line(w, (58, 48, 34), (cx - 156, floor), (cx + 156, floor), 1)
        r.text(w, "滚灯小样", 11, (128, 112, 88), (995, 222), alpha=170)
        # 提示：这块能点，点了去看真的滚灯
        r.text(w, "看真滚灯 ↗" if hover else "点击看真滚灯 ↗", 11,
               (242, 202, 132) if hover else (172, 152, 120), (1322, 224), align="right",
               alpha=235 if hover else 205)

        # 画里的东西一律裁在框里，别让光晕漫到框外去
        old_clip = w.get_clip()
        w.set_clip(self.promo_rect.inflate(-2, -2))

        bx, by, spin = cx, ball_head, 0.0
        fire, person, px = 92.0, 0.0, cx
        ped, stamp, cap = 0.0, 0.0, ""

        if st < 3.0:                            # 一 · 起灯：灯从左边滚进来
            p = st / 3.0
            e = 1 - (1 - p) ** 2
            bx = 1012 + (cx - 1012) * e
            by = floor - rb - 2 - 4 * abs(math.sin(p * 9))
            spin = -(bx - 1012) / rb * 0.6
            fire = 58 + 34 * e
            cap = "一 · 起灯"
        elif st < 5.8:                          # 二 · 顶灯：灯贴着身侧抬起来，再上头
            p = (st - 3.0) / 2.8
            e = p * p * (3 - 2 * p)
            bx = cx + 58 * (1 - e) ** 1.15
            by = (floor - rb - 2) + (ball_head - (floor - rb - 2)) * e
            person = min(1.0, p * 2.6)
            cap = "二 · 顶灯"
        elif st < 8.6:                          # 三 · 行灯：顶着走两步
            p = (st - 5.8) / 2.8
            px = cx + 28 * math.sin(p * math.tau)
            bx = px + 3 * math.sin(p * math.tau * 2)
            by = ball_head - 2 * abs(math.sin(p * math.tau * 2))
            person = 1.0
            spin = p * math.tau
            cap = "三 · 行灯"
        elif st < 11.2:                         # 四 · 抛接：抡起来，再接回头顶
            p = (st - 8.6) / 2.6
            person = 1.0
            if p < 0.62:
                q = p / 0.62
                bx = px + 22 * q
                by = ball_head - 68 * 4 * q * (1 - q)
                spin = q * 4.6
            else:
                q = (p - 0.62) / 0.38
                bx = px + 22 * (1 - q)
                by = ball_head - 0.6 * 10 * q
                spin = 4.6 * (1 - q * 0.5)
            fire = 86.0
            cap = "四 · 抛接"
        else:                                    # 五 · 落座：灯归座，火头一旺
            p = (st - 11.2) / 2.8
            e = p * p * (3 - 2 * p)
            person = max(0.0, 1.0 - p * 3.2)
            px = cx + 34 * min(1.0, p * 3.2)
            bx = cx + (8 * (1 - e))
            by = ball_head + (floor - rb - 12 - ball_head) * e
            ped = min(1.0, p * 3.2)
            fire = 92 + 8 * e
            spin = 4.6 * (1 - e)
            stamp = max(0.0, (p - 0.5) / 0.5)
            cap = "五 · 落座"

        # 灯座：落座那一段才浮出来
        if ped > 0.02:
            pr = 30 * ped
            pygame.draw.ellipse(w, (8, 6, 5), pygame.Rect(int(cx - pr - 4), int(floor - 6), int(pr * 2 + 8), 14))
            pygame.draw.ellipse(w, (44, 37, 29), pygame.Rect(int(cx - pr), int(floor - 14), int(pr * 2), int(pr * 0.7)))
            pygame.draw.ellipse(w, (98, 84, 62), pygame.Rect(int(cx - pr), int(floor - 14), int(pr * 2), int(pr * 0.7)), 2)
            pygame.draw.ellipse(w, (150, 56, 36), pygame.Rect(int(cx - pr * 0.55), int(floor - 10), int(pr * 1.1), int(pr * 0.36)))

        # 小人：走的是同一套贴图，缩到台口的高度
        if person > 0.01:
            sp = r.figure(1, "carry" if st >= 3.0 else "idle")
            k = H / sp.get_height()
            sp2 = pygame.transform.smoothscale(sp, (max(1, int(sp.get_width() * k)), int(H)))
            if person < 0.999:
                sp2 = sp2.copy()
                sp2.set_alpha(int(255 * person))
            w.blit(sp2, sp2.get_rect(center=(int(px), int(yc))))

        # 球
        sz = int(150 * (0.62 + 0.38 * fire / 100.0))
        gl = pygame.transform.smoothscale(r.glow, (sz, sz))
        gl.set_alpha(int(96 * min(1.6, fire / 90.0)))
        w.blit(gl, (int(bx - sz / 2), int(by - sz / 2)), special_flags=pygame.BLEND_ADD)
        shs = pygame.Surface((int(rb * 2.1), int(rb * 0.72)), pygame.SRCALPHA)
        pygame.draw.ellipse(shs, (6, 5, 4, 120), shs.get_rect())
        w.blit(shs, (int(bx - rb * 1.05), int(floor - rb * 0.30)))
        bimg = pygame.transform.rotozoom(r.sphere_base, math.degrees(spin), rb * 2.0 / 180.0)
        w.blit(bimg, bimg.get_rect(center=(int(bx), int(by))))
        core = pygame.Surface((16, 16), pygame.SRCALPHA)
        pygame.draw.circle(core, (255, 240, 202, 235), (8, 8), 5)
        pygame.draw.circle(core, (255, 190, 110, 120), (8, 8), 8, 2)
        w.blit(core, (int(bx - 8), int(by - 8)))
        # 火环：一圈顺着火势走，别画成虚线
        r.arc(w, bx, by, rb + 7, fire / 100.0, COL_FIRE, 2)

        # 抱着／顶着时的手臂，抛到高处也伸着够
        if person > 0.4:
            for sgn in (-1, 1):
                hx = bx + rb * 0.46 * sgn
                hy = by + rb * 0.56
                sx, sy = px + 0.12 * H * sgn, sh_y
                dx, dy = hx - sx, hy - sy
                d = math.hypot(dx, dy)
                if d > 0.72 * H:
                    hx, hy = sx + dx / d * 0.72 * H, sy + dy / d * 0.72 * H
                mx = (sx + hx) * 0.5 + 5 * sgn
                my = (sy + hy) * 0.5 - 2
                pygame.draw.line(w, COL_RED, (sx, sy), (mx, my), 3)
                pygame.draw.line(w, COL_RED, (mx, my), (hx, hy), 3)
                pygame.draw.circle(w, (216, 186, 146), (int(hx), int(hy)), 3)

        # 飘起来的火星
        for k in range(4):
            ph = self.promo_t * 1.3 + k * 1.7
            up = ph % 1.0
            exx = bx + math.sin(ph * 2.6) * rb * 0.8
            eyy = by - rb * 0.6 - up * 44
            pygame.draw.circle(w, (255, 178, 98), (int(exx), int(eyy)), 2 if up < 0.5 else 1)

        w.set_clip(old_clip)

        # 字幕
        if cap:
            r.text(w, cap, 12, (198, 182, 152), (cx, floor + 14), align="center", alpha=215)

        # 收尾的朱印
        if stamp > 0.01:
            sw, sh = 62, 62
            stp = pygame.Surface((sw, sh), pygame.SRCALPHA)
            pygame.draw.rect(stp, (152, 42, 26, int(215 * stamp)), pygame.Rect(0, 0, sw, sh))
            pygame.draw.rect(stp, (228, 204, 174, int(200 * stamp)), pygame.Rect(3, 3, sw - 6, sh - 6), 1)
            r.text(stp, "太平", 16, (252, 244, 226), (sw // 2, sh // 2), align="center",
                   alpha=int(245 * stamp))
            w.blit(stp, (int(cx + 106), int(floor - 102)))

    def draw_start(self):
        w = self.world
        w.blit(self.r.bg, (0, 0))

        veil = pygame.Surface((W, H), pygame.SRCALPHA)
        veil.fill((6, 5, 4, 176))
        w.blit(veil, (0, 0))

        # 右侧：一段循环放映的滚灯小片子（起灯→顶灯→行灯→抛接→落座）
        self.draw_promo(w)
        self.r.text(w, "太平灯 · 武灯", 16, (238, 226, 202), (1150, 512), align="center")
        self.r.text(w, "竹篾十二根，内外两球", 13, (168, 152, 126), (1150, 538), align="center")
        self.r.text(w, "球怎么滚，烛火不灭", 13, (168, 152, 126), (1150, 558), align="center")
        self.r.text(w, "九套二十七式 · 夺灯者武功最高", 12, (134, 120, 98), (1150, 584), align="center")

        self.r.text(w, "非遗滚灯 · RULESET " + RULESET, 14, (150, 136, 112), (140, 132))
        self.r.text(w, "舞火", 96, COL_PAPER, (140, 168), brush=True)
        self.r.text(w, "夺灯", 96, COL_RED, (332, 168), brush=True)
        self.r.text(w, "灯不落地，火就不灭", 18, (176, 160, 134), (142, 286), serif=True)

        pygame.draw.line(w, (52, 46, 37), (140, 336), (900, 336), 1)

        rules = [
            ("一", "场上只有一颗太平灯。把它顶回自家灯座，在光圈里稳住 3 秒", "即胜；扔进去也算。一局 60 秒。"),
            ("二", "灯一上手就顶在头上：跑得慢、拐得笨，按冲刺会把灯抡出去。", "抛出去的灯落地会砸人，落地前的最后一瞬能被人接走。"),
            ("三", "火不怕滚，只怕摔。跑动不掉火，只有被撞、被砸才掉；灯躺", "在地上会自己缓回来。火灭了抱起它跑两秒就复燃，火弱抛不远。"),
            ("四", "从背后撞不掉灯，只会连人带灯推向灯座；要夺灯得绕到前方。", ""),
        ]
        y = 366
        for num, s1, s2 in rules:
            self.r.text(w, num, 20, COL_PAPER, (146, y), serif=True)
            self.r.text(w, s1, 18, (201, 191, 166), (188, y), alpha=225)
            self.r.text(w, s2, 18, (201, 191, 166), (188, y + 28), alpha=225)
            y += 70

        self.r.text(w, "W A S D 移动    J 或 Shift 冲刺 / 顶灯时＝抛灯        方向键 + 右Ctrl 或 小键盘1（双人）        1 起灯  2 双人  R 重开  V 看滚灯实拍  Esc 返回",
                      15, COL_DIM, (146, 664), alpha=180)

        self.buttons = []
        self.button(w, pygame.Rect(146, 720, 176, 56), "起灯 · 入门", "start_trial", solid=True)
        self.button(w, pygame.Rect(336, 720, 176, 56), "斗灯 · 对 AI", "start_ai")
        self.button(w, pygame.Rect(526, 720, 176, 56), "斗灯 · 双人同屏", "start_pvp")
        self.r.text(w, "60 秒一局 · 桌面直接运行", 13, (110, 100, 82), (146, 792), alpha=150)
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

        if EXPERIMENT:
            self.r.text(w, "试验版 · 不联网更新", 14, (176, 132, 96), (box.right - 16, box.y + 20),
                        align="right", alpha=225)
            self.r.text(w, "顶灯 / 抛灯 / 接灯", 11, (146, 130, 106), (box.right - 16, box.y + 44),
                        align="right", alpha=180)
            return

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
            head, col, tail = "", (140, 126, 104), "启动自检 · 按 U 查更新"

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
        self.r.text(w, "非遗滚灯", 13, (110, 96, 78), (1460, 84), align="right", alpha=150)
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
            ("接住飞灯", "%d 次" % st.get("catches", 0)),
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
                if self.scene in ("play", "end"):
                    self.do("back")
                else:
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
            elif e.key == pygame.K_1 and self.scene == "start":
                self.do("start_trial")
            elif e.key == pygame.K_u and self.scene == "start":
                self.request_update()
            elif e.key == pygame.K_v and self.scene == "start":
                self.open_video()
            elif e.key in (pygame.K_RETURN, pygame.K_SPACE) and self.scene == "end":
                self.do("again")
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if self.scene == "start" and self.promo_rect.collidepoint(self.mouse_world()):
                self.open_video()
                return
            for rect, action in self.buttons:
                if rect.collidepoint(self.mouse_world()):
                    self.do(action)
                    break

    def raw_edges(self):
        for name in ("esc", "m", "r", "f1", "enter", "space", "1", "2", "u", "v"):
            down = key_down(name)
            if down and not self.raw_prev.get(name, False) and self.boot_guard <= 0:
                self.on_raw(name)
            self.raw_prev[name] = down

    def request_update(self):
        if EXPERIMENT:
            return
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
            # 局内按 Esc 是"回起始页"，不是退出程序 —— 先前的设计太硬了
            if self.scene in ("play", "end"):
                self.do("back")
            else:
                self.running = False
        elif name == "m":
            self.muted = not self.muted
        elif name == "f1":
            self.debug = not self.debug
        elif name == "u" and self.scene == "start":
            self.request_update()
        elif name == "v" and self.scene == "start":
            self.open_video()
        elif name == "r" and self.scene == "play":
            self.game.start(self.game.mode)
        elif name == "2" and self.scene == "start":
            self.do("start_pvp")
        elif name == "1" and self.scene == "start":
            self.do("start_trial")
        elif name in ("enter", "space"):
            if self.scene == "start":
                self.do("start_ai")
            elif self.scene == "end":
                self.do("again")
            elif self.scene == "play" and self.game.mode == "trial" and self.game.trial_done:
                self.do("back")

    def open_video(self):
        """用系统默认浏览器打开滚灯实拍；万一 webbrowser 不认，就走 Windows 的 startfile。"""
        try:
            webbrowser.open(VIDEO_URL)
        except Exception:
            try:
                os.startfile(VIDEO_URL)
            except Exception:
                pass

    def do(self, action):
        if action in ("start_ai", "start_pvp", "start_trial"):
            self.game.start({"start_ai": "ai", "start_pvp": "pvp",
                             "start_trial": "trial"}[action])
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
            self.promo_t += real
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
                None, tb[-700:], "舞火夺灯 · 启动失败（详情见 运行时错误.txt）", 0x10)
        except Exception:
            pass


if __name__ == "__main__":
    main()

