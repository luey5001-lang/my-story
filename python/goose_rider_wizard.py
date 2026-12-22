import array
import math
import random
import sys
import pygame

# =============================================================================
# 1. 기본 설정 및 1점 소실점 원근 투영 상수
# =============================================================================
WIDTH, HEIGHT = 960, 640
FPS = 60

HORIZON_Y = 178          # 소실점 Y 좌표
GROUND_Y = 565           # 플레이어 기준 바닥 Y 좌표
ROAD_HALF_W = 410        # 바닥 기준 도로 반폭
PERSP_K = 4.0            # 원근 깊이 감쇠 계수 (z: 0.0=플레이어 ~ 1.0=소실점)
INV_MIN = 1.0 / (1.0 + PERSP_K)  # 0.2

# 픽셀 아트 시안 기반 팔레트
PAL = {
    "outline": (24, 22, 36),
    "goose": (248, 248, 252),
    "goose_sh": (198, 210, 228),
    "beak": (244, 140, 36),
    "beak_sh": (196, 88, 22),
    "hat": (46, 72, 128),
    "hat_sh": (28, 44, 84),
    "hat_hi": (86, 118, 182),
    "gold": (248, 206, 76),
    "cape": (198, 42, 58),
    "cape_sh": (136, 24, 38),
    "hair": (118, 70, 48),
    "hair_sh": (78, 44, 30),
    "skin": (252, 214, 184),
    "tunic": (52, 82, 140),
    "yolk": (255, 208, 42),
    "egg": (255, 252, 242),
    "egg_sh": (222, 214, 198),
}


def project(wx: float, wz: float, wy: float = 0.0):
    """월드 좌표(wx, wz, wy) -> 화면 좌표(sx, sy) 및 원근 스케일 반환"""
    wz_c = max(-0.08, min(1.05, wz))
    inv = 1.0 / (1.0 + max(0.0, wz_c) * PERSP_K)
    p = (inv - INV_MIN) / (1.0 - INV_MIN)
    scale = 0.20 + 0.80 * p
    sx = WIDTH * 0.5 + wx * (ROAD_HALF_W * scale)
    ground_sy = HORIZON_Y + (GROUND_Y - HORIZON_Y) * p
    sy = ground_sy - wy * (250.0 * scale)
    return sx, sy, ground_sy, scale


def unproject_ground(sx: float, sy: float):
    """화면 좌표(sx, sy) -> 바닥 기준 월드 좌표(wx, wz) 역투영"""
    clamped_y = max(HORIZON_Y + 10, min(GROUND_Y - 28, sy))
    p = (clamped_y - HORIZON_Y) / (GROUND_Y - HORIZON_Y)
    inv = INV_MIN + p * (1.0 - INV_MIN)
    wz = (1.0 / inv - 1.0) / PERSP_K
    scale = 0.20 + 0.80 * p
    wx = (sx - WIDTH * 0.5) / max(1.0, ROAD_HALF_W * scale)
    return max(-1.12, min(1.12, wx)), max(0.08, min(0.98, wz))


# =============================================================================
# 2. 레트로 8-Bit 절차적 사운드 합성기 (외부 오디오 파일 불필요)
# =============================================================================
class RetroAudio:
    def __init__(self):
        self.enabled = False
        self.sounds = {}
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=512)
            self.enabled = True
            self.sounds["egg"] = self._make_sweep(340, 680, 0.09, 0.28, "square")
            self.sounds["gold_egg"] = self._make_sweep(520, 140, 0.22, 0.36, "saw")
            self.sounds["splat"] = self._make_noise(0.11, 0.26)
            self.sounds["dash"] = self._make_sweep(620, 240, 0.14, 0.22, "noise_mix")
            self.sounds["hit"] = self._make_sweep(210, 75, 0.22, 0.35, "square")
            self.sounds["boss_die"] = self._make_noise(0.45, 0.40)
            self.sounds["charge_ready"] = self._make_sweep(580, 980, 0.12, 0.20, "sine")
        except Exception:
            self.enabled = False

    def _make_sweep(self, f0, f1, dur, vol, wave="square"):
        sr = 22050
        n = int(sr * dur)
        buf = array.array("h")
        phase = 0.0
        for i in range(n):
            t = i / max(1, n - 1)
            freq = f0 + (f1 - f0) * t
            phase += 2.0 * math.pi * freq / sr
            env = (1.0 - t) ** 1.4
            if wave == "square":
                s = 1.0 if math.sin(phase) >= 0 else -1.0
            elif wave == "saw":
                s = 2.0 * ((phase / (2.0 * math.pi)) % 1.0) - 1.0
            elif wave == "noise_mix":
                s = 0.5 * math.sin(phase) + 0.5 * random.uniform(-1.0, 1.0)
            else:
                s = math.sin(phase)
            val = int(max(-32767, min(32767, s * env * vol * 32767)))
            buf.append(val)
        return pygame.mixer.Sound(buffer=buf.tobytes())

    def _make_noise(self, dur, vol):
        sr = 22050
        n = int(sr * dur)
        buf = array.array("h")
        for i in range(n):
            t = i / max(1, n - 1)
            env = (1.0 - t) ** 1.8
            s = random.uniform(-1.0, 1.0)
            buf.append(int(max(-32767, min(32767, s * env * vol * 32767))))
        return pygame.mixer.Sound(buffer=buf.tobytes())

    def play(self, name):
        if self.enabled and name in self.sounds:
            self.sounds[name].play()


# =============================================================================
# 3. 거위 탄 마법사 소녀 픽셀 아트 렌더러 (64x64 내부 캔버스 -> Nearest 확대)
# =============================================================================
def draw_goose_wizard_sprite(state: str, anim_t: float, facing: int, charge_ratio: float, flash: bool):
    """
    state: 'idle', 'strafe', 'shot', 'dash', 'hit'
    facing: -1(좌), 0(정면), +1(우)
    """
    surf = pygame.Surface((64, 64), pygame.SRCALPHA)
    cx = 32
    bob = int(round(math.sin(anim_t * 9.0)))
    step = math.sin(anim_t * 14.0)

    # 공통 발 / 그림자 위치
    if state == "shot":
        # [03. EGG SHOT] 고개를 카메라 아래로 숙이고 엉덩이·꼬리를 위로 번쩍 치켜든 포즈
        dir_x = -1 if facing < 0 else 1
        # 거위 다리 (단단히 버팀)
        for fx in (cx - 7, cx + 6):
            pygame.draw.line(surf, PAL["beak"], (fx, 49), (fx, 57), 2)
            pygame.draw.polygon(surf, PAL["beak"], [(fx - 4, 58), (fx + 4, 58), (fx, 55)])

        # 치켜든 거위 몸통 & 엉덩이 (뒤쪽 상단으로 돌출)
        body_pts = [
            (cx - 12 * dir_x, 48),
            (cx - 4 * dir_x, 51),
            (cx + 11 * dir_x, 47),
            (cx + 16 * dir_x, 34),  # 번쩍 든 엉덩이/꼬리 끝
            (cx + 8 * dir_x, 31),
            (cx - 8 * dir_x, 39),
        ]
        pygame.draw.polygon(surf, PAL["goose"], body_pts)
        pygame.draw.polygon(surf, PAL["outline"], body_pts, 2)
        # 엉덩이 음영
        pygame.draw.ellipse(surf, PAL["goose_sh"], (cx - 7, 43, 18, 7))

        # 숙인 거위 목 & 머리 (카메라 쪽 바닥 가까이)
        hx = cx - 14 * dir_x
        hy = 49
        pygame.draw.circle(surf, PAL["goose"], (hx, hy), 6)
        pygame.draw.circle(surf, PAL["outline"], (hx, hy), 6, 2)
        # 부리 (바닥을 향해 콱 숙임)
        beak_pts = [(hx - 5 * dir_x, hy), (hx - 12 * dir_x, hy + 4), (hx - 4 * dir_x, hy + 5)]
        pygame.draw.polygon(surf, PAL["beak"], beak_pts)
        pygame.draw.polygon(surf, PAL["outline"], beak_pts, 1)
        # 힘주는 코믹 눈 (><)
        pygame.draw.circle(surf, PAL["outline"], (hx - 1 * dir_x, hy - 1), 1)

        # 소녀 (앞으로 숙여 고삐를 꽉 잡음 + 빨간 숏 망토)
        gx, gy = cx - 4 * dir_x, 33
        # 빨간 숏 망토 (발사구를 가리지 않게 어깨~등 중앙으로 짧게)
        cape_pts = [(gx - 6, gy + 3), (gx + 10 * dir_x, gy - 1), (gx + 8 * dir_x, gy + 7), (gx - 5, gy + 8)]
        pygame.draw.polygon(surf, PAL["cape"], cape_pts)
        pygame.draw.polygon(surf, PAL["outline"], cape_pts, 1)
        # 몸통 & 머리
        pygame.draw.rect(surf, PAL["tunic"], (gx - 4, gy + 2, 8, 8))
        pygame.draw.circle(surf, PAL["hair"], (gx, gy - 3), 7)
        pygame.draw.circle(surf, PAL["skin"], (gx - 1 * dir_x, gy - 2), 5)
        pygame.draw.rect(surf, PAL["outline"], (gx - 3, gy - 3, 2, 2))
        pygame.draw.rect(surf, PAL["outline"], (gx + 1, gy - 3, 2, 2))
        # 남색 마법사 모자
        _draw_wizard_hat(surf, gx, gy - 8, tilt=-dir_x * 4)

        # 발사 직후 엉덩이 끝 연기 뽕! 이펙트
        tx = cx + 16 * dir_x
        ty = 31
        pygame.draw.circle(surf, (235, 240, 250), (tx + 3 * dir_x, ty - 3), 4)
        pygame.draw.circle(surf, PAL["egg"], (tx + 5 * dir_x, ty - 7), 3)

    elif state == "dash":
        # [04. EVASIVE WING DASH] 양 날개를 활짝 펼치고 횡회전/슬라이딩 대시
        dir_x = -1 if facing < 0 else 1
        # 속도선
        for sy in (22, 34, 48):
            pygame.draw.line(surf, (215, 232, 255), (cx - 28 * dir_x, sy), (cx - 14 * dir_x, sy), 1)

        # 양쪽 활짝 펼친 날개
        lw = [(cx - 5, 38), (cx - 28, 25 + bob), (cx - 24, 37), (cx - 10, 44)]
        rw = [(cx + 5, 38), (cx + 28, 25 - bob), (cx + 24, 37), (cx + 10, 44)]
        pygame.draw.polygon(surf, PAL["goose"], lw)
        pygame.draw.polygon(surf, PAL["outline"], lw, 2)
        pygame.draw.polygon(surf, PAL["goose"], rw)
        pygame.draw.polygon(surf, PAL["outline"], rw, 2)

        # 몸통 & 뒤로 접은 발
        pygame.draw.ellipse(surf, PAL["goose"], (cx - 12, 37, 24, 14))
        pygame.draw.ellipse(surf, PAL["outline"], (cx - 12, 37, 24, 14), 2)
        pygame.draw.line(surf, PAL["beak"], (cx - 4 * dir_x, 50), (cx - 10 * dir_x, 55), 3)
        pygame.draw.line(surf, PAL["beak"], (cx + 2 * dir_x, 50), (cx - 3 * dir_x, 56), 3)

        # 길게 뻗은 거위 목 & 머리
        hx = cx + 16 * dir_x
        hy = 41
        pygame.draw.line(surf, PAL["goose"], (cx + 6 * dir_x, 42), (hx, hy), 6)
        pygame.draw.circle(surf, PAL["goose"], (hx, hy), 5)
        pygame.draw.circle(surf, PAL["outline"], (hx, hy), 5, 1)
        beak_pts = [(hx + 3 * dir_x, hy - 1), (hx + 11 * dir_x, hy + 1), (hx + 3 * dir_x, hy + 3)]
        pygame.draw.polygon(surf, PAL["beak"], beak_pts)
        pygame.draw.rect(surf, PAL["outline"], (hx + 1 * dir_x, hy - 2, 2, 2))

        # 소녀 & 휘날리는 숏 망토
        gx, gy = cx, 29
        cape_pts = [(gx, gy + 2), (gx - 15 * dir_x, gy + 1), (gx - 12 * dir_x, gy + 9), (gx + 3 * dir_x, gy + 8)]
        pygame.draw.polygon(surf, PAL["cape"], cape_pts)
        pygame.draw.polygon(surf, PAL["outline"], cape_pts, 1)
        pygame.draw.rect(surf, PAL["tunic"], (gx - 4, gy + 2, 8, 9))
        pygame.draw.circle(surf, PAL["hair"], (gx, gy - 2), 7)
        pygame.draw.circle(surf, PAL["skin"], (gx, gy - 1), 5)
        pygame.draw.rect(surf, PAL["outline"], (gx - 3, gy - 2, 2, 2))
        pygame.draw.rect(surf, PAL["outline"], (gx + 1, gy - 2, 2, 2))
        _draw_wizard_hat(surf, gx, gy - 8, tilt=-dir_x * 6)

    else:
        # [01. IDLE / 02. STRAFE / HIT] 정면 부감 시점
        lean = facing * 3 if state == "strafe" else 0
        shake = int(math.sin(anim_t * 55) * 2) if charge_ratio > 0.25 else 0
        cx_s = cx + shake

        # 쫑쫑 걷는 주황 물갈퀴 발
        l_foot_y = 56 + (int(step * 2) if state == "strafe" else 0)
        r_foot_y = 56 - (int(step * 2) if state == "strafe" else 0)
        pygame.draw.line(surf, PAL["beak"], (cx_s - 6, 48), (cx_s - 7, l_foot_y), 2)
        pygame.draw.polygon(surf, PAL["beak"], [(cx_s - 11, l_foot_y + 2), (cx_s - 4, l_foot_y + 2), (cx_s - 7, l_foot_y - 1)])
        pygame.draw.line(surf, PAL["beak"], (cx_s + 6, 48), (cx_s + 7, r_foot_y), 2)
        pygame.draw.polygon(surf, PAL["beak"], [(cx_s + 4, r_foot_y + 2), (cx_s + 11, r_foot_y + 2), (cx_s + 7, r_foot_y - 1)])

        # 살짝 보이는 뒤쪽 거위 꼬리깃 (하이 앵글 부감 포인트)
        tail_y = 35 + bob
        pygame.draw.polygon(surf, PAL["goose_sh"], [(cx_s - 8, tail_y + 4), (cx_s, tail_y - 4), (cx_s + 8, tail_y + 4)])
        pygame.draw.polygon(surf, PAL["outline"], [(cx_s - 8, tail_y + 4), (cx_s, tail_y - 4), (cx_s + 8, tail_y + 4)], 1)

        # 양옆 작은 날개 (대기 시 들썩임)
        wing_lift = int(math.sin(anim_t * 7.0) * 3)
        pygame.draw.ellipse(surf, PAL["goose"], (cx_s - 18, 37 - wing_lift, 10, 12))
        pygame.draw.ellipse(surf, PAL["outline"], (cx_s - 18, 37 - wing_lift, 10, 12), 1)
        pygame.draw.ellipse(surf, PAL["goose"], (cx_s + 8, 37 - wing_lift, 10, 12))
        pygame.draw.ellipse(surf, PAL["outline"], (cx_s + 8, 37 - wing_lift, 10, 12), 1)

        # 거위 통통한 정면 몸통
        pygame.draw.ellipse(surf, PAL["goose"], (cx_s - 13, 35 + bob, 26, 16))
        pygame.draw.ellipse(surf, PAL["goose_sh"], (cx_s - 10, 44 + bob, 20, 6))
        pygame.draw.ellipse(surf, PAL["outline"], (cx_s - 13, 35 + bob, 26, 16), 2)

        # 소녀 (거위 등에 탑승)
        gx = cx_s + lean
        gy = 27 + bob
        # 빨간 숏 망토 (어깨 양옆으로 퍼짐)
        cape_sway = -lean * 3
        cape_pts = [
            (gx - 7, gy + 2),
            (gx + 7, gy + 2),
            (gx + 13 + cape_sway, gy + 10),
            (gx - 13 + cape_sway, gy + 10),
        ]
        pygame.draw.polygon(surf, PAL["cape"], cape_pts)
        pygame.draw.polygon(surf, PAL["cape_sh"], [(gx - 10 + cape_sway, gy + 8), (gx + 10 + cape_sway, gy + 8), (gx + 12 + cape_sway, gy + 10), (gx - 12 + cape_sway, gy + 10)])
        pygame.draw.polygon(surf, PAL["outline"], cape_pts, 1)

        # 튜닉 상체 & 다리
        pygame.draw.rect(surf, PAL["tunic"], (gx - 5, gy + 2, 10, 9))
        pygame.draw.rect(surf, PAL["outline"], (gx - 5, gy + 2, 10, 9), 1)

        # 소녀 얼굴 & 밤색 단발머리
        pygame.draw.circle(surf, PAL["hair"], (gx, gy - 2), 7)
        pygame.draw.circle(surf, PAL["outline"], (gx, gy - 2), 7, 1)
        pygame.draw.circle(surf, PAL["skin"], (gx, gy - 1), 5)
        # 앞머리
        pygame.draw.rect(surf, PAL["hair"], (gx - 5, gy - 6, 10, 3))
        if state == "hit":
            # 눈 질끈 (><)
            pygame.draw.line(surf, PAL["outline"], (gx - 3, gy - 2), (gx - 1, gy), 1)
            pygame.draw.line(surf, PAL["outline"], (gx + 3, gy - 2), (gx + 1, gy), 1)
        else:
            pygame.draw.rect(surf, PAL["outline"], (gx - 3, gy - 2, 2, 2))
            pygame.draw.rect(surf, PAL["outline"], (gx + 1, gy - 2, 2, 2))

        # 남색 마법사 모자 (피격 시 머리 위로 붕 뜸)
        hat_pop = -7 if state == "hit" else 0
        _draw_wizard_hat(surf, gx, gy - 8 + hat_pop, tilt=cape_sway)

        # 정면 앞쪽 거위 목 & 머리 (소녀 무릎 앞)
        head_x = cx_s + (lean // 2)
        head_y = 36 + bob
        pygame.draw.circle(surf, PAL["goose"], (head_x, head_y), 5)
        pygame.draw.circle(surf, PAL["outline"], (head_x, head_y), 5, 1)
        # 차지 중일 때 거위 볼 발그레
        if charge_ratio > 0.2:
            pygame.draw.circle(surf, (255, 110, 110), (head_x - 3, head_y), 2)
            pygame.draw.circle(surf, (255, 110, 110), (head_x + 3, head_y), 2)
        # 주황 정면 부리
        pygame.draw.ellipse(surf, PAL["beak"], (head_x - 3, head_y, 6, 5))
        pygame.draw.ellipse(surf, PAL["outline"], (head_x - 3, head_y, 6, 5), 1)
        # 거위 눈
        pygame.draw.rect(surf, PAL["outline"], (head_x - 3, head_y - 2, 2, 2))
        pygame.draw.rect(surf, PAL["outline"], (head_x + 1, head_y - 2, 2, 2))

    # 차지 완료 황금 오라
    if charge_ratio >= 1.0:
        pygame.draw.circle(surf, PAL["gold"], (cx, 38), 26, 2)

    # 피격 화이트 플래시
    if flash:
        mask = pygame.mask.from_surface(surf)
        white_s = mask.to_surface(setcolor=(255, 255, 255, 220), unsetcolor=(0, 0, 0, 0))
        surf.blit(white_s, (0, 0))

    return surf


def _draw_wizard_hat(surf, x, y, tilt=0):
    # 챙 (Brim)
    brim = [(x - 13, y + 3), (x + 13, y + 3), (x + 9, y), (x - 9, y)]
    pygame.draw.polygon(surf, PAL["hat_sh"], brim)
    pygame.draw.polygon(surf, PAL["outline"], brim, 1)
    # 뾰족 콘 (Cone)
    tip_x = x + max(-8, min(8, tilt))
    cone = [(x - 8, y + 1), (x + 8, y + 1), (tip_x + 2, y - 11), (tip_x - 2, y - 10)]
    pygame.draw.polygon(surf, PAL["hat"], cone)
    pygame.draw.polygon(surf, PAL["outline"], cone, 1)
    # 띠 & 금색 버클
    pygame.draw.rect(surf, PAL["hat_hi"], (x - 6, y - 2, 12, 3))
    pygame.draw.rect(surf, PAL["gold"], (x - 2, y - 3, 5, 4))
    pygame.draw.rect(surf, PAL["outline"], (x - 2, y - 3, 5, 4), 1)


# =============================================================================
# 4. 게임 엔티티 (알 투사체, 적, 적 탄환, 파티클)
# =============================================================================
class EggProjectile:
    def __init__(self, start_wx, target_wx, target_wz, target_wy, is_gold=False):
        self.start_wx = start_wx
        self.start_wz = 0.04
        self.start_wy = 0.24
        self.target_wx = target_wx
        self.target_wz = target_wz
        self.target_wy = target_wy
        self.is_gold = is_gold
        self.t = 0.0
        self.duration = 0.30 + target_wz * 0.26
        self.wx = start_wx
        self.wz = self.start_wz
        self.wy = self.start_wy
        self.alive = True
        self.peak = 0.28 + target_wz * 0.32

    def update(self, dt):
        self.t += dt
        u = min(1.0, self.t / self.duration)
        self.wx = self.start_wx + (self.target_wx - self.start_wx) * u
        self.wz = self.start_wz + (self.target_wz - self.start_wz) * u
        base_y = self.start_wy + (self.target_wy - self.start_wy) * u
        arc = 4.0 * self.peak * u * (1.0 - u)
        self.wy = max(0.0, base_y + arc)
        if u >= 1.0:
            self.alive = False
            return True  # 착탄
        return False

    def draw(self, screen):
        sx, sy, gsy, scale = project(self.wx, self.wz, self.wy)
        # 바닥 그림자 (원근 입체감 핵심)
        sh_w = max(4, int((26 if self.is_gold else 16) * scale))
        sh_h = max(2, int(sh_w * 0.38))
        shadow_surf = pygame.Surface((sh_w, sh_h), pygame.SRCALPHA)
        pygame.draw.ellipse(shadow_surf, (0, 0, 0, 110), (0, 0, sh_w, sh_h))
        screen.blit(shadow_surf, (int(sx - sh_w / 2), int(gsy - sh_h / 2)))

        # 알 본체
        rx = max(4, int((18 if self.is_gold else 11) * scale))
        ry = max(5, int(rx * 1.28))
        rect = pygame.Rect(int(sx - rx), int(sy - ry), rx * 2, ry * 2)
        fill = PAL["gold"] if self.is_gold else PAL["egg"]
        shade = (210, 145, 25) if self.is_gold else PAL["egg_sh"]
        pygame.draw.ellipse(screen, fill, rect)
        pygame.draw.ellipse(screen, shade, pygame.Rect(rect.x + rx // 2, rect.y + ry // 2, rx, ry))
        pygame.draw.ellipse(screen, PAL["outline"], rect, max(1, int(2 * scale)))
        # 하이라이트
        pygame.draw.circle(screen, (255, 255, 255), (int(sx - rx * 0.35), int(sy - ry * 0.35)), max(1, int(3 * scale)))


class EnemyBullet:
    def __init__(self, wx, wz, wy, target_wx, speed=0.52, color=(255, 78, 78)):
        self.wx = wx
        self.wz = wz
        self.wy = wy
        self.vx = (target_wx - wx) / max(0.25, wz / speed)
        self.vz = -speed
        self.color = color
        self.alive = True
        self.anim = 0.0

    def update(self, dt):
        self.anim += dt
        self.wx += self.vx * dt
        self.wz += self.vz * dt
        self.wy = max(0.14, self.wy - 0.12 * dt)
        if self.wz < -0.06:
            self.alive = False

    def get_screen_rect(self):
        sx, sy, _, scale = project(self.wx, self.wz, self.wy)
        r = max(5, int(18 * scale))
        return pygame.Rect(int(sx - r), int(sy - r), r * 2, r * 2), sx, sy, r

    def draw(self, screen):
        _, sx, sy, r = self.get_screen_rect()
        pulse = int(math.sin(self.anim * 24) * 2)
        pygame.draw.circle(screen, (255, 230, 140), (int(sx), int(sy)), max(2, r + pulse + 3))
        pygame.draw.circle(screen, self.color, (int(sx), int(sy)), max(2, r))
        pygame.draw.circle(screen, PAL["outline"], (int(sx), int(sy)), max(2, r), 2)


class Enemy:
    def __init__(self, kind: str, wx: float, wz: float = 0.98):
        self.kind = kind  # 'slime', 'goblin', 'knight', 'boss'
        self.wx = wx
        self.wz = wz
        self.wy = 0.0
        self.anim = random.uniform(0, 6.28)
        self.flash_timer = 0.0
        self.alive = True

        if kind == "slime":
            self.max_hp = 2
            self.stop_wz = 0.10
            self.speed_z = 0.24
            self.strafe_spd = 0.35
            self.score = 120
            self.fire_cd = 999.0
            self.size = (54, 46)
        elif kind == "goblin":
            self.max_hp = 3
            self.stop_wz = random.uniform(0.42, 0.66)
            self.speed_z = 0.20
            self.strafe_spd = 0.55
            self.score = 220
            self.fire_cd = random.uniform(1.1, 2.2)
            self.size = (56, 70)
        elif kind == "knight":
            self.max_hp = 6
            self.stop_wz = 0.14
            self.speed_z = 0.14
            self.strafe_spd = 0.20
            self.score = 350
            self.fire_cd = random.uniform(1.8, 2.8)
            self.size = (68, 86)
        else:  # BOSS: 철갑 호박 마왕
            self.max_hp = 48
            self.stop_wz = 0.50
            self.speed_z = 0.16
            self.strafe_spd = 0.65
            self.score = 2500
            self.fire_cd = 1.6
            self.size = (135, 130)

        self.hp = self.max_hp
        self.dir = random.choice([-1, 1])

    def update(self, dt, player_wx, bullets_out, enemies_out):
        self.anim += dt
        if self.flash_timer > 0:
            self.flash_timer -= dt

        # 소실점에서 전진
        if self.wz > self.stop_wz:
            self.wz = max(self.stop_wz, self.wz - self.speed_z * dt)

        # 종류별 움직임
        if self.kind == "slime":
            self.wy = abs(math.sin(self.anim * 6.0)) * 0.16
            self.wx += math.sin(self.anim * 2.5) * self.strafe_spd * dt
        elif self.kind == "goblin":
            self.wx += self.dir * self.strafe_spd * dt
            if abs(self.wx) > 0.85:
                self.dir *= -1
        elif self.kind == "knight":
            # 플레이어 방향으로 천천히 추적
            diff = player_wx - self.wx
            self.wx += max(-1, min(1, diff)) * self.strafe_spd * dt
        elif self.kind == "boss":
            self.wy = abs(math.sin(self.anim * 3.0)) * 0.08
            self.wx += self.dir * self.strafe_spd * dt
            if abs(self.wx) > 0.68:
                self.dir *= -1

        self.wx = max(-0.98, min(0.98, self.wx))

        # 원거리 공격
        if self.wz <= self.stop_wz + 0.18:
            self.fire_cd -= dt
            if self.fire_cd <= 0:
                if self.kind == "goblin":
                    bullets_out.append(EnemyBullet(self.wx, self.wz, 0.22, player_wx, speed=0.52, color=(255, 80, 60)))
                    self.fire_cd = random.uniform(2.0, 3.0)
                elif self.kind == "knight":
                    bullets_out.append(EnemyBullet(self.wx, self.wz, 0.26, player_wx, speed=0.45, color=(190, 90, 255)))
                    self.fire_cd = random.uniform(2.3, 3.3)
                elif self.kind == "boss":
                    # 3갈래 화염탄 + 가끔 슬라임 소환
                    for offset in (-0.34, 0.0, 0.34):
                        bullets_out.append(
                            EnemyBullet(self.wx, self.wz, 0.30, player_wx + offset, speed=0.55, color=(255, 60, 120))
                        )
                    if len(enemies_out) < 4 and random.random() < 0.45:
                        enemies_out.append(Enemy("slime", self.wx + random.uniform(-0.3, 0.3), self.wz + 0.08))
                    self.fire_cd = 1.65 if self.hp > self.max_hp * 0.5 else 1.25

        # 근접 충돌 도달 (슬라임/기사가 플레이어 코앞까지 접근 시)
        if self.wz <= 0.11 and self.kind in ("slime", "knight"):
            return True
        return False

    def get_screen_rect(self):
        sx, sy, gsy, scale = project(self.wx, self.wz, self.wy)
        w = max(12, int(self.size[0] * scale))
        h = max(12, int(self.size[1] * scale))
        rect = pygame.Rect(int(sx - w / 2), int(sy - h), w, h)
        return rect, sx, gsy, scale

    def draw(self, screen):
        rect, sx, gsy, scale = self.get_screen_rect()
        # 바닥 그림자
        sw = max(8, int(rect.width * 0.85))
        sh = max(3, int(sw * 0.32))
        sh_s = pygame.Surface((sw, sh), pygame.SRCALPHA)
        pygame.draw.ellipse(sh_s, (0, 0, 0, 115), (0, 0, sw, sh))
        screen.blit(sh_s, (int(sx - sw / 2), int(gsy - sh / 2)))

        flashing = self.flash_timer > 0
        c_out = (255, 255, 255) if flashing else PAL["outline"]

        if self.kind == "slime":
            body_col = (255, 255, 255) if flashing else (86, 214, 116)
            pygame.draw.ellipse(screen, body_col, rect)
            pygame.draw.ellipse(screen, c_out, rect, max(1, int(2 * scale)))
            # 눈
            ey = rect.y + int(rect.height * 0.42)
            er = max(2, int(4 * scale))
            pygame.draw.circle(screen, PAL["outline"], (rect.centerx - er * 2, ey), er)
            pygame.draw.circle(screen, PAL["outline"], (rect.centerx + er * 2, ey), er)

        elif self.kind == "goblin":
            body_col = (255, 255, 255) if flashing else (112, 168, 72)
            cloak_col = (255, 255, 255) if flashing else (142, 48, 86)
            # 망토 몸통
            pygame.draw.rect(screen, cloak_col, (rect.x + rect.w * 0.18, rect.y + rect.h * 0.42, rect.w * 0.64, rect.h * 0.54), border_radius=4)
            # 머리 & 뾰족 귀
            head_r = pygame.Rect(rect.x + rect.w * 0.18, rect.y + rect.h * 0.08, rect.w * 0.64, rect.h * 0.42)
            pygame.draw.polygon(screen, body_col, [(head_r.left, head_r.centery), (rect.left - 3, head_r.top), (head_r.left + 4, head_r.top + 3)])
            pygame.draw.polygon(screen, body_col, [(head_r.right, head_r.centery), (rect.right + 3, head_r.top), (head_r.right - 4, head_r.top + 3)])
            pygame.draw.ellipse(screen, body_col, head_r)
            pygame.draw.ellipse(screen, c_out, head_r, max(1, int(2 * scale)))
            # 노란 눈
            er = max(2, int(4 * scale))
            pygame.draw.circle(screen, (255, 230, 50), (rect.centerx - er * 2, head_r.centery), er)
            pygame.draw.circle(screen, (255, 230, 50), (rect.centerx + er * 2, head_r.centery), er)

        elif self.kind == "knight":
            armor = (255, 255, 255) if flashing else (126, 138, 166)
            shield = (255, 255, 255) if flashing else (178, 52, 52)
            # 투구 & 갑옷
            pygame.draw.rect(screen, armor, rect, border_radius=6)
            pygame.draw.rect(screen, c_out, rect, max(1, int(2 * scale)), border_radius=6)
            # 붉은 투구 장식
            pygame.draw.rect(screen, shield, (rect.centerx - int(6 * scale), rect.y - int(8 * scale), max(4, int(12 * scale)), max(4, int(10 * scale))))
            # 바이저 눈빛
            pygame.draw.rect(screen, (255, 65, 65), (rect.x + rect.w * 0.24, rect.y + rect.h * 0.24, rect.w * 0.52, max(2, int(6 * scale))))
            # 방패
            sh_rect = pygame.Rect(rect.x - int(6 * scale), rect.y + int(rect.h * 0.36), int(rect.w * 0.52), int(rect.h * 0.52))
            pygame.draw.rect(screen, shield, sh_rect, border_radius=4)
            pygame.draw.rect(screen, PAL["gold"], sh_rect, max(1, int(2 * scale)), border_radius=4)

        else:  # BOSS: 철갑 호박 마왕
            pump = (255, 255, 255) if flashing else (238, 114, 28)
            armor = (255, 255, 255) if flashing else (68, 52, 92)
            # 거대 갑옷 몸통
            body_r = pygame.Rect(rect.x + rect.w * 0.1, rect.y + rect.h * 0.45, rect.w * 0.8, rect.h * 0.55)
            pygame.draw.rect(screen, armor, body_r, border_radius=10)
            pygame.draw.rect(screen, PAL["gold"], body_r, max(2, int(3 * scale)), border_radius=10)
            # 거대 호박 머리
            head_r = pygame.Rect(rect.x + rect.w * 0.08, rect.y + rect.h * 0.06, rect.w * 0.84, rect.h * 0.55)
            pygame.draw.ellipse(screen, pump, head_r)
            pygame.draw.ellipse(screen, c_out, head_r, max(2, int(3 * scale)))
            # 호박 꼭지
            pygame.draw.rect(screen, (62, 138, 54), (rect.centerx - int(8 * scale), head_r.y - int(10 * scale), max(6, int(16 * scale)), max(6, int(14 * scale))))
            # 빛나는 삼각 눈 & 톱니 입
            eye_y = head_r.y + int(head_r.h * 0.40)
            eo = int(head_r.w * 0.20)
            es = max(4, int(12 * scale))
            for ex in (rect.centerx - eo, rect.centerx + eo):
                pygame.draw.polygon(screen, (255, 240, 80), [(ex - es, eye_y + es // 2), (ex + es, eye_y + es // 2), (ex, eye_y - es)])
            pygame.draw.rect(screen, (255, 220, 60), (rect.centerx - int(26 * scale), head_r.y + int(head_r.h * 0.68), int(52 * scale), max(4, int(12 * scale))))

        # 일반 적 체력바 (피격 시 표시)
        if self.kind != "boss" and self.hp < self.max_hp:
            bw = max(20, rect.width)
            bh = 5
            bx = rect.centerx - bw // 2
            by = rect.y - 10
            pygame.draw.rect(screen, (30, 30, 40), (bx, by, bw, bh))
            pygame.draw.rect(screen, (240, 70, 70), (bx, by, int(bw * self.hp / self.max_hp), bh))


class Particle:
    def __init__(self, x, y, vx, vy, color, size, life, gravity=340.0, shape="circle"):
        self.x, self.y = x, y
        self.vx, self.vy = vx, vy
        self.color = color
        self.size = size
        self.life = life
        self.max_life = life
        self.gravity = gravity
        self.shape = shape

    def update(self, dt):
        self.life -= dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.vy += self.gravity * dt
        return self.life > 0

    def draw(self, screen):
        ratio = max(0.0, self.life / self.max_life)
        r = max(1, int(self.size * ratio))
        if self.shape == "feather":
            pygame.draw.ellipse(screen, self.color, (int(self.x - r * 1.4), int(self.y - r * 0.6), int(r * 2.8), max(2, int(r * 1.2))))
        else:
            pygame.draw.circle(screen, self.color, (int(self.x), int(self.y)), r)


# =============================================================================
# 5. 메인 게임 컨트롤러
# =============================================================================
class GooseRiderGame:
    def __init__(self):
        pygame.init()
        self.screen = pygame.display.set_mode((WIDTH, HEIGHT))
        pygame.display.set_caption("GOOSE RIDER WIZARD - 1점 원근 아케이드 슈팅")
        self.clock = pygame.time.Clock()
        self.audio = RetroAudio()
        pygame.mouse.set_visible(False)

        # 한글 지원 시스템 폰트 자동 탐색
        font_name = self._pick_font()
        self.font_sm = pygame.font.SysFont(font_name, 16, bold=True)
        self.font_md = pygame.font.SysFont(font_name, 22, bold=True)
        self.font_lg = pygame.font.SysFont(font_name, 42, bold=True)

        self.show_debug = False
        self.reset()

    def _pick_font(self):
        avail = set(pygame.font.get_fonts())
        for name in ("malgungothic", "applegothic", "nanumgothic", "notosanscjkkr", "gulim"):
            if name in avail:
                return name
        return None

    def reset(self):
        self.player_wx = 0.0
        self.player_vx = 0.0
        self.facing = 0
        self.hp = 5
        self.max_hp = 5
        self.score = 0
        self.combo = 0
        self.combo_timer = 0.0

        self.anim_t = 0.0
        self.road_scroll = 0.0
        self.shot_anim_t = 0.0
        self.fire_cd = 0.0
        self.hit_timer = 0.0
        self.invuln_timer = 0.0
        self.shake_timer = 0.0

        # 회피 대시
        self.dash_timer = 0.0
        self.dash_cd = 0.0
        self.dash_dir = 1
        self.afterimages = []

        # 황금알 차지
        self.charging = False
        self.charge_time = 0.0
        self.charge_ready_notified = False
        self.charge_max = 0.65

        # 엔티티
        self.eggs = []
        self.enemies = []
        self.enemy_bullets = []
        self.particles = []

        # 웨이브 진행 (Wave 1~3 + Wave 4 보스)
        self.wave = 1
        self.wave_kills = 0
        self.wave_targets = {1: 8, 2: 12, 3: 15, 4: 1}
        self.spawn_timer = 0.8
        self.boss_spawned = False
        self.wave_banner_t = 2.0

        self.paused = False
        self.game_over = False
        self.victory = False

    def spawn_feathers(self, sx, sy, count=6):
        for _ in range(count):
            self.particles.append(
                Particle(
                    sx + random.uniform(-16, 16),
                    sy + random.uniform(-14, 10),
                    random.uniform(-110, 110),
                    random.uniform(-140, -30),
                    PAL["goose"],
                    random.randint(4, 6),
                    random.uniform(0.35, 0.65),
                    gravity=160.0,
                    shape="feather",
                )
            )

    def spawn_egg_splat(self, sx, sy, scale, is_gold=False):
        cnt = 26 if is_gold else 14
        for _ in range(cnt):
            col = random.choice([PAL["gold"], (255, 240, 130), (255, 165, 30)] if is_gold else [PAL["yolk"], PAL["egg"], (255, 235, 120)])
            spd = random.uniform(70, 260 if is_gold else 170) * max(0.5, scale)
            ang = random.uniform(0, math.tau)
            self.particles.append(
                Particle(
                    sx, sy,
                    math.cos(ang) * spd,
                    math.sin(ang) * spd - 40,
                    col,
                    random.randint(4, 9 if is_gold else 6),
                    random.uniform(0.25, 0.55),
                    gravity=380.0,
                )
            )

    def fire_egg(self, is_gold=False):
        mx, my = pygame.mouse.get_pos()

        # 카발식 록온: 조준점이 적 스프라이트 위에 있으면 해당 적의 깊이(wz)와 높이(wy)로 정확히 조준
        locked_target = None
        for e in sorted(self.enemies, key=lambda x: x.wz):  # 가까운 적 우선
            rect, _, gsy, scale = e.get_screen_rect()
            if rect.inflate(14, 14).collidepoint(mx, my):
                twx = (mx - WIDTH * 0.5) / max(1.0, ROAD_HALF_W * scale)
                twy = max(0.06, (gsy - my) / max(1.0, 250.0 * scale))
                locked_target = (twx, e.wz, twy)
                break

        if locked_target:
            twx, twz, twy = locked_target
        else:
            twx, twz = unproject_ground(mx, my)
            twy = 0.02

        self.eggs.append(EggProjectile(self.player_wx, twx, twz, twy, is_gold=is_gold))
        self.shot_anim_t = 0.22
        self.fire_cd = 0.26 if is_gold else 0.17
        self.audio.play("gold_egg" if is_gold else "egg")

        psx, psy, _, _ = project(self.player_wx, 0.0, 0.18)
        self.spawn_feathers(psx, psy - 12, count=8 if is_gold else 4)
        if is_gold:
            self.shake_timer = 0.16

    def trigger_dash(self):
        if self.dash_cd > 0 or self.dash_timer > 0:
            return
        keys = pygame.key.get_pressed()
        if keys[pygame.K_a] or keys[pygame.K_LEFT]:
            self.dash_dir = -1
        elif keys[pygame.K_d] or keys[pygame.K_RIGHT]:
            self.dash_dir = 1
        else:
            mx, _ = pygame.mouse.get_pos()
            psx, _, _, _ = project(self.player_wx, 0.0)
            self.dash_dir = -1 if mx < psx else 1

        self.facing = self.dash_dir
        self.dash_timer = 0.28
        self.invuln_timer = max(self.invuln_timer, 0.34)
        self.dash_cd = 0.85
        self.audio.play("dash")
        psx, psy, _, _ = project(self.player_wx, 0.0, 0.15)
        self.spawn_feathers(psx, psy, count=10)

    def damage_player(self):
        if self.invuln_timer > 0 or self.game_over or self.victory:
            return
        self.hp -= 1
        self.combo = 0
        self.hit_timer = 0.35
        self.invuln_timer = 1.25
        self.shake_timer = 0.25
        self.audio.play("hit")
        psx, psy, _, _ = project(self.player_wx, 0.0, 0.20)
        self.spawn_feathers(psx, psy - 20, count=14)
        if self.hp <= 0:
            self.game_over = True

    def handle_egg_impact(self, egg: EggProjectile):
        ex, ey, _, escale = project(egg.wx, egg.wz, egg.wy)
        self.spawn_egg_splat(ex, ey, escale, egg.is_gold)
        self.audio.play("splat")

        dmg = 4 if egg.is_gold else 1
        splash_px = int((92 if egg.is_gold else 34) * max(0.55, escale))
        z_tol = 0.22 if egg.is_gold else 0.14

        hit_any = False
        # 1. 적 탄환 요격 (카발 전통 기믹)
        for b in self.enemy_bullets:
            brect, bx, by, _ = b.get_screen_rect()
            if math.hypot(bx - ex, by - ey) <= splash_px + brect.width * 0.5:
                b.alive = False
                self.score += 30
                hit_any = True

        # 2. 적 데미지 판정
        for e in self.enemies:
            if not e.alive:
                continue
            erect, _, _, _ = e.get_screen_rect()
            dist_rect = erect.inflate(splash_px, splash_px)
            if dist_rect.collidepoint(ex, ey) and abs(e.wz - egg.wz) <= z_tol:
                e.hp -= dmg
                e.flash_timer = 0.12
                hit_any = True
                if e.hp <= 0:
                    e.alive = False
                    self.combo += 1
                    self.combo_timer = 2.5
                    self.score += e.score + self.combo * 25
                    self.wave_kills += 1
                    self.spawn_egg_splat(erect.centerx, erect.centery, escale, is_gold=True)
                    if e.kind == "boss":
                        self.audio.play("boss_die")
                        self.shake_timer = 0.5
                        self.victory = True

        if hit_any and egg.is_gold:
            self.shake_timer = 0.20

    def spawn_wave_enemies(self, dt):
        if self.wave == 4:
            if not self.boss_spawned:
                self.enemies.append(Enemy("boss", 0.0, 0.96))
                self.boss_spawned = True
            return

        self.spawn_timer -= dt
        max_on_field = 3 + self.wave
        if self.spawn_timer <= 0 and len(self.enemies) < max_on_field:
            wx = random.uniform(-0.85, 0.85)
            if self.wave == 1:
                kind = random.choices(["slime", "goblin"], weights=[60, 40])[0]
                self.spawn_timer = random.uniform(1.15, 1.65)
            elif self.wave == 2:
                kind = random.choices(["slime", "goblin", "knight"], weights=[30, 45, 25])[0]
                self.spawn_timer = random.uniform(0.95, 1.45)
            else:
                kind = random.choices(["slime", "goblin", "knight"], weights=[20, 45, 35])[0]
                self.spawn_timer = random.uniform(0.80, 1.25)
            self.enemies.append(Enemy(kind, wx, 0.99))

        # 웨이브 목표 달성 시 다음 웨이브 전환
        if self.wave_kills >= self.wave_targets[self.wave]:
            self.wave += 1
            self.wave_kills = 0
            self.wave_banner_t = 2.4

    def update(self, dt):
        if self.paused or self.game_over or self.victory:
            return

        self.anim_t += dt
        self.road_scroll = (self.road_scroll + dt * 0.58) % 1.0
        if self.shot_anim_t > 0:
            self.shot_anim_t -= dt
        if self.fire_cd > 0:
            self.fire_cd -= dt
        if self.hit_timer > 0:
            self.hit_timer -= dt
        if self.invuln_timer > 0:
            self.invuln_timer -= dt
        if self.shake_timer > 0:
            self.shake_timer -= dt
        if self.dash_cd > 0:
            self.dash_cd -= dt
        if self.wave_banner_t > 0:
            self.wave_banner_t -= dt
        if self.combo_timer > 0:
            self.combo_timer -= dt
            if self.combo_timer <= 0:
                self.combo = 0

        # 플레이어 이동 & 대시
        keys = pygame.key.get_pressed()
        if self.dash_timer > 0:
            self.dash_timer -= dt
            self.player_vx = self.dash_dir * 2.55
            # 잔상 기록
            if int(self.anim_t * 60) % 2 == 0:
                self.afterimages.append([self.player_wx, self.dash_dir, 0.22])
        else:
            move = 0
            if keys[pygame.K_a] or keys[pygame.K_LEFT]:
                move -= 1
            if keys[pygame.K_d] or keys[pygame.K_RIGHT]:
                move += 1
            self.player_vx = move * 1.18
            self.facing = move

        self.player_wx = max(-0.92, min(0.92, self.player_wx + self.player_vx * dt))

        # 잔상 페이드
        for ai in self.afterimages:
            ai[2] -= dt
        self.afterimages = [ai for ai in self.afterimages if ai[2] > 0]

        # 차지 샷 충전
        if self.charging:
            self.charge_time = min(self.charge_max, self.charge_time + dt)
            if self.charge_time >= self.charge_max and not self.charge_ready_notified:
                self.charge_ready_notified = True
                self.audio.play("charge_ready")

        # 웨이브 스폰
        self.spawn_wave_enemies(dt)

        # 알 투사체 업데이트
        for egg in self.eggs:
            landed = egg.update(dt)
            if landed:
                self.handle_egg_impact(egg)
        self.eggs = [e for e in self.eggs if e.alive]

        # 적 업데이트
        new_enemies = []
        for e in self.enemies:
            reached = e.update(dt, self.player_wx, self.enemy_bullets, new_enemies)
            if reached:
                if abs(e.wx - self.player_wx) < 0.20:
                    self.damage_player()
                e.alive = False
        self.enemies.extend(new_enemies)
        self.enemies = [e for e in self.enemies if e.alive]

        # 적 탄환 업데이트 & 축소 허트박스 피격 판정
        hurtbox_half_wx = 0.085  # 스프라이트 대비 약 38% 중심부 허트박스
        for b in self.enemy_bullets:
            b.update(dt)
            if b.alive and 0.0 <= b.wz <= 0.08:
                if abs(b.wx - self.player_wx) <= hurtbox_half_wx:
                    b.alive = False
                    self.damage_player()
        self.enemy_bullets = [b for b in self.enemy_bullets if b.alive]

        # 파티클 업데이트
        self.particles = [p for p in self.particles if p.update(dt)]

    # -------------------------------------------------------------------------
    # 배경 및 원근 무대 렌더링
    # -------------------------------------------------------------------------
    def draw_perspective_stage(self, surf):
        # 1. 하늘 그라데이션 (고전 아케이드 황혼 판타지)
        for y in range(0, HORIZON_Y, 4):
            t = y / HORIZON_Y
            r = int(28 + 86 * t)
            g = int(26 + 44 * t)
            b = int(68 + 48 * t)
            pygame.draw.rect(surf, (r, g, b), (0, y, WIDTH, 4))

        # 소실점 뒤 원경 고성 실루엣
        castle_col = (34, 28, 56)
        cx = WIDTH // 2
        pygame.draw.rect(surf, castle_col, (cx - 110, HORIZON_Y - 52, 220, 52))
        for tx, th in ((-95, 86), (-38, 102), (38, 102), (95, 86)):
            pygame.draw.rect(surf, castle_col, (cx + tx - 14, HORIZON_Y - th, 28, th))
            pygame.draw.polygon(surf, (46, 36, 76), [(cx + tx - 18, HORIZON_Y - th), (cx + tx + 18, HORIZON_Y - th), (cx + tx, HORIZON_Y - th - 26)])

        # 2. 잔디/평원 바탕
        pygame.draw.rect(surf, (38, 68, 46), (0, HORIZON_Y, WIDTH, HEIGHT - HORIZON_Y))

        # 3. 1점 소실점 사다리꼴 석재 도로
        fl_x, _, _, _ = project(-1.05, 1.0)
        fr_x, _, _, _ = project(1.05, 1.0)
        nl_x, _, _, _ = project(-1.05, 0.0)
        nr_x, _, _, _ = project(1.05, 0.0)
        road_poly = [(fl_x, HORIZON_Y), (fr_x, HORIZON_Y), (nr_x, HEIGHT), (nl_x, HEIGHT)]
        pygame.draw.polygon(surf, (78, 72, 86), road_poly)

        # 도로 가장자리 석재 경계선
        pygame.draw.line(surf, (132, 124, 140), (fl_x, HORIZON_Y), (nl_x, HEIGHT), 4)
        pygame.draw.line(surf, (132, 124, 140), (fr_x, HORIZON_Y), (nr_x, HEIGHT), 4)

        # 종방향 원근 가이드 레인
        for lane_wx in (-0.52, 0.0, 0.52):
            x0, _, _, _ = project(lane_wx, 1.0)
            x1, _, _, _ = project(lane_wx, 0.0)
            pygame.draw.line(surf, (96, 90, 106), (x0, HORIZON_Y), (x1, HEIGHT), 2)

        # 4. 소실점에서 플레이어 쪽으로 다가오는 횡방향 보도블록 & 측면 기둥
        num_stripes = 9
        for i in range(num_stripes):
            z = ((i + (1.0 - self.road_scroll)) / num_stripes)
            if z <= 0.01 or z >= 0.99:
                continue
            lx, _, gy, sc = project(-1.05, z)
            rx, _, _, _ = project(1.05, z)
            pygame.draw.line(surf, (96, 90, 106), (lx, gy), (rx, gy), max(1, int(3 * sc)))

            # 양쪽 석재 기둥 & 횃불 (깊이감 극대화)
            if i % 2 == 0:
                for side in (-1.22, 1.22):
                    px, py, pgy, psc = project(side, z, 0.0)
                    pw = max(4, int(26 * psc))
                    ph = max(10, int(92 * psc))
                    pygame.draw.rect(surf, (58, 54, 70), (int(px - pw / 2), int(pgy - ph), pw, ph))
                    pygame.draw.rect(surf, PAL["outline"], (int(px - pw / 2), int(pgy - ph), pw, ph), 1)
                    # 횃불 불꽃
                    fr = max(2, int(9 * psc))
                    flick = int(math.sin(self.anim_t * 18 + i) * 2)
                    pygame.draw.circle(surf, (255, 160, 35), (int(px), int(pgy - ph - fr + flick)), fr)
                    pygame.draw.circle(surf, (255, 240, 130), (int(px), int(pgy - ph - fr + flick)), max(1, fr // 2))

    def draw_player(self, surf):
        # 회피 대시 반투명 잔상
        for awx, adir, alife in self.afterimages:
            asx, _, agsy, _ = project(awx, 0.0)
            spr = draw_goose_wizard_sprite("dash", self.anim_t, adir, 0.0, False)
            big = pygame.transform.scale(spr, (132, 132))
            big.set_alpha(int(140 * (alife / 0.22)))
            surf.blit(big, (int(asx - 66), int(agsy - 122)))

        # 현재 상태 결정
        if self.hit_timer > 0:
            st = "hit"
        elif self.dash_timer > 0:
            st = "dash"
        elif self.shot_anim_t > 0:
            st = "shot"
        elif abs(self.player_vx) > 0.05:
            st = "strafe"
        else:
            st = "idle"

        psx, _, pgsy, _ = project(self.player_wx, 0.0)

        # 플레이어 그림자
        sh_s = pygame.Surface((84, 24), pygame.SRCALPHA)
        pygame.draw.ellipse(sh_s, (0, 0, 0, 125), (0, 0, 84, 24))
        surf.blit(sh_s, (int(psx - 42), int(pgsy - 12)))

        # 무적 깜박임
        if self.invuln_timer > 0 and self.dash_timer <= 0 and int(self.anim_t * 20) % 2 == 0:
            return

        charge_ratio = self.charge_time / self.charge_max if self.charging else 0.0
        spr = draw_goose_wizard_sprite(st, self.anim_t, self.facing, charge_ratio, self.hit_timer > 0.22)
        big = pygame.transform.scale(spr, (132, 132))
        surf.blit(big, (int(psx - 66), int(pgsy - 122)))

        # 디버그: 축소된 중앙 허트박스 표시 (F1)
        if self.show_debug:
            hb_w = int(0.085 * 2 * ROAD_HALF_W)
            pygame.draw.rect(surf, (0, 255, 120), (int(psx - hb_w / 2), int(pgsy - 68), hb_w, 42), 2)

    def draw_crosshair(self, surf):
        mx, my = pygame.mouse.get_pos()
        locked = any(e.get_screen_rect()[0].inflate(14, 14).collidepoint(mx, my) for e in self.enemies)
        col = (255, 70, 70) if locked else (255, 224, 96)
        r = 16 if locked else 20
        pygame.draw.circle(surf, col, (mx, my), r, 2)
        pygame.draw.line(surf, col, (mx - r - 6, my), (mx - 6, my), 2)
        pygame.draw.line(surf, col, (mx + 6, my), (mx + r + 6, my), 2)
        pygame.draw.line(surf, col, (mx, my - r - 6), (mx, my - 6), 2)
        pygame.draw.line(surf, col, (mx, my + 6), (mx, my + r + 6), 2)
        pygame.draw.circle(surf, col, (mx, my), 2)

        # 차지 게이지 원호
        if self.charging and self.charge_time > 0.08:
            ratio = min(1.0, self.charge_time / self.charge_max)
            bar_w = 44
            pygame.draw.rect(surf, (20, 20, 30), (mx - bar_w // 2, my + r + 10, bar_w, 6))
            c = PAL["gold"] if ratio >= 1.0 else (255, 255, 255)
            pygame.draw.rect(surf, c, (mx - bar_w // 2, my + r + 10, int(bar_w * ratio), 6))

    def draw_hud(self, surf):
        # 상단 반투명 바
        bar = pygame.Surface((WIDTH, 48), pygame.SRCALPHA)
        bar.fill((12, 14, 24, 195))
        surf.blit(bar, (0, 0))

        # 하트 HP
        for i in range(self.max_hp):
            col = (238, 60, 76) if i < self.hp else (65, 65, 78)
            hx = 22 + i * 28
            pygame.draw.circle(surf, col, (hx, 22), 7)
            pygame.draw.circle(surf, col, (hx + 10, 22), 7)
            pygame.draw.polygon(surf, col, [(hx - 7, 24), (hx + 17, 24), (hx + 5, 36)])

        # 점수 / 웨이브 / 콤보
        score_txt = self.font_md.render(f"SCORE {self.score:06d}", True, PAL["gold"])
        surf.blit(score_txt, (WIDTH // 2 - score_txt.get_width() // 2, 10))

        w_label = "BOSS: 철갑 호박 마왕" if self.wave == 4 else f"WAVE {self.wave}/3  ({self.wave_kills}/{self.wave_targets[self.wave]})"
        w_txt = self.font_sm.render(w_label, True, (220, 232, 255))
        surf.blit(w_txt, (WIDTH - w_txt.get_width() - 18, 14))

        if self.combo >= 2:
            cb = self.font_md.render(f"{self.combo} COMBO!", True, (255, 190, 60))
            surf.blit(cb, (20, 56))

        # 보스 HP 바
        for e in self.enemies:
            if e.kind == "boss":
                bw = 440
                bx = WIDTH // 2 - bw // 2
                by = 56
                pygame.draw.rect(surf, (28, 20, 36), (bx - 2, by - 2, bw + 4, 18))
                pygame.draw.rect(surf, (230, 54, 78), (bx, by, int(bw * max(0, e.hp) / e.max_hp), 14))
                bt = self.font_sm.render("IRON PUMPKIN WARLORD", True, (255, 245, 220))
                surf.blit(bt, (WIDTH // 2 - bt.get_width() // 2, by + 18))

        # 하단 대시 쿨다운 & 조작 안내
        dash_ready = self.dash_cd <= 0
        d_col = (90, 230, 150) if dash_ready else (150, 150, 165)
        d_txt = self.font_sm.render(
            f"[SHIFT/우클릭] 날개 회피: {'READY' if dash_ready else f'{self.dash_cd:.1f}s'}  |  [좌클릭 홀드] 황금알 차지  |  [F1] 히트박스",
            True,
            d_col,
        )
        surf.blit(d_txt, (16, HEIGHT - 28))

        # 웨이브 시작 배너
        if self.wave_banner_t > 0:
            msg = "WARNING! BOSS APPROACHING!" if self.wave == 4 else f"WAVE {self.wave} START!"
            b_surf = self.font_lg.render(msg, True, PAL["gold"])
            surf.blit(b_surf, (WIDTH // 2 - b_surf.get_width() // 2, HEIGHT // 2 - 70))

        # 일시정지 / 게임오버 / 승리 오버레이
        if self.paused or self.game_over or self.victory:
            ov = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            ov.fill((8, 10, 18, 170))
            surf.blit(ov, (0, 0))
            if self.victory:
                title, col = "STAGE CLEAR! (승리!)", PAL["gold"]
                sub = f"최종 점수: {self.score}점  |  [R] 키를 눌러 다시 플레이"
            elif self.game_over:
                title, col = "GAME OVER", (245, 80, 80)
                sub = f"최종 점수: {self.score}점  |  [R] 키를 눌러 재도전"
            else:
                title, col = "PAUSED", (220, 230, 255)
                sub = "[P] 키를 눌러 재개"
            t_s = self.font_lg.render(title, True, col)
            s_s = self.font_md.render(sub, True, (240, 240, 245))
            surf.blit(t_s, (WIDTH // 2 - t_s.get_width() // 2, HEIGHT // 2 - 48))
            surf.blit(s_s, (WIDTH // 2 - s_s.get_width() // 2, HEIGHT // 2 + 12))

    def render(self):
        canvas = pygame.Surface((WIDTH, HEIGHT))
        self.draw_perspective_stage(canvas)

        # 깊이 정렬(Painter's Algorithm): 먼 객체(wz 큰 값) -> 가까운 객체(wz 작은 값)
        draw_queue = []
        for e in self.enemies:
            draw_queue.append((e.wz, e.draw))
        for b in self.enemy_bullets:
            draw_queue.append((b.wz, b.draw))
        for egg in self.eggs:
            draw_queue.append((egg.wz, egg.draw))

        draw_queue.sort(key=lambda item: item[0], reverse=True)
        for _, draw_fn in draw_queue:
            draw_fn(canvas)

        self.draw_player(canvas)

        for p in self.particles:
            p.draw(canvas)

        # 화면 흔들림(Screen Shake) 적용
        ox = random.randint(-5, 5) if self.shake_timer > 0 else 0
        oy = random.randint(-5, 5) if self.shake_timer > 0 else 0
        self.screen.fill((12, 12, 20))
        self.screen.blit(canvas, (ox, oy))

        self.draw_hud(self.screen)
        self.draw_crosshair(self.screen)
        pygame.display.flip()

    def run(self):
        while True:
            dt = min(self.clock.tick(FPS) / 1000.0, 0.05)

            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    pygame.quit()
                    sys.exit()
                elif ev.type == pygame.KEYDOWN:
                    if ev.key == pygame.K_ESCAPE:
                        pygame.quit()
                        sys.exit()
                    elif ev.key == pygame.K_p and not (self.game_over or self.victory):
                        self.paused = not self.paused
                    elif ev.key == pygame.K_r and (self.game_over or self.victory):
                        self.reset()
                    elif ev.key == pygame.K_F1:
                        self.show_debug = not self.show_debug
                    elif ev.key in (pygame.K_LSHIFT, pygame.K_RSHIFT, pygame.K_z) and not self.paused:
                        self.trigger_dash()
                    elif ev.key == pygame.K_SPACE and not self.paused and not self.game_over and not self.victory:
                        self.charging = True
                        self.charge_time = 0.0
                        self.charge_ready_notified = False
                elif ev.type == pygame.KEYUP:
                    if ev.key == pygame.K_SPACE and self.charging:
                        is_gold = self.charge_time >= self.charge_max
                        self.charging = False
                        self.charge_time = 0.0
                        if self.fire_cd <= 0 or is_gold:
                            self.fire_egg(is_gold=is_gold)
                elif ev.type == pygame.MOUSEBUTTONDOWN and not self.paused and not self.game_over and not self.victory:
                    if ev.button == 1:
                        self.charging = True
                        self.charge_time = 0.0
                        self.charge_ready_notified = False
                    elif ev.button == 3:
                        self.trigger_dash()
                elif ev.type == pygame.MOUSEBUTTONUP:
                    if ev.button == 1 and self.charging:
                        is_gold = self.charge_time >= self.charge_max
                        self.charging = False
                        self.charge_time = 0.0
                        if self.fire_cd <= 0 or is_gold:
                            self.fire_egg(is_gold=is_gold)

            self.update(dt)
            self.render()


if __name__ == "__main__":
    GooseRiderGame().run()
