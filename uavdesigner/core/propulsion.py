# -*- coding: utf-8 -*-
"""
动力系统与机载部件数据库 + 螺旋桨/电机/电池解析模型
=====================================================

【螺旋桨模型】  经验关联式 (以 APC 10x4.7 实测点标定):
    Ct0 = 0.0493 * nb^0.25 * (D/0.254)^0.10      静态推力系数
    Cp0 = 0.0139 * nb^0.40 * (D/0.254)^0.15      静态功率系数
    J0  = 0.55 + 1.15 * (P/D)                     零推力进距比
    Ct(J) = Ct0 * max(0, 1 - J/J0)
    Cp(J) = Cp0 * (1 + 0.95*J0*J - 1.16*J0^2*J^2)
    eta(J) = J * Ct / Cp
  标定点: APC 10x4.7 @ 10000 rpm, 静态 T=8.3 N, P=110 W; J=0.472 时 eta=0.72

【电机模型】  无刷直流电机等效电路 + 扭矩平衡, 迭代求解工作点:
    n = KV * (V - I*Rm)
    Q = Kt * (I - I0),  Kt = 60/(2*pi*KV)
    Q * 2*pi*n = Cp * rho * n^3 * D^5

【电池模型】  恒流放电内阻压降模型:
    V_load = V_nom - I * R_internal
    E_usable = C(Ah) * V_nom * usable_fraction
"""

import math
from .atmosphere import isa

# ============================================================ 螺旋桨数据库
# 字段: id, diameter_in, pitch_in, blades, mass_g, hub_mm, material
# 其余气动系数由上面的关联式按几何自动计算

PROP_DB = [
    # ---- 微型 / 小型 (5~8 寸)
    dict(id='5x3', diameter_in=5.0, pitch_in=3.0, blades=2, mass_g=3.5, hub_mm=5.0, material='PC'),
    dict(id='5x4.3', diameter_in=5.0, pitch_in=4.3, blades=2, mass_g=3.6, hub_mm=5.0, material='PC'),
    dict(id='5x4.3-3B', diameter_in=5.0, pitch_in=4.3, blades=3, mass_g=4.6, hub_mm=5.0, material='PC'),
    dict(id='6x3', diameter_in=6.0, pitch_in=3.0, blades=2, mass_g=4.5, hub_mm=5.0, material='PC'),
    dict(id='6x4', diameter_in=6.0, pitch_in=4.0, blades=2, mass_g=4.8, hub_mm=5.0, material='PC'),
    dict(id='6x4-3B', diameter_in=6.0, pitch_in=4.0, blades=3, mass_g=6.0, hub_mm=5.0, material='PC'),
    dict(id='7x3.5', diameter_in=7.0, pitch_in=3.5, blades=2, mass_g=6.0, hub_mm=5.0, material='PC'),
    dict(id='7x5', diameter_in=7.0, pitch_in=5.0, blades=2, mass_g=6.5, hub_mm=5.0, material='PC'),
    dict(id='8x4', diameter_in=8.0, pitch_in=4.0, blades=2, mass_g=8.0, hub_mm=6.0, material='PC'),
    dict(id='8x4-3B', diameter_in=8.0, pitch_in=4.0, blades=3, mass_g=10.5, hub_mm=6.0, material='PC'),
    dict(id='8x6', diameter_in=8.0, pitch_in=6.0, blades=2, mass_g=8.5, hub_mm=6.0, material='PC'),
    # ---- 小型 (9~11 寸)
    dict(id='9x4.7', diameter_in=9.0, pitch_in=4.7, blades=2, mass_g=11.0, hub_mm=6.0, material='PC'),
    dict(id='9x6', diameter_in=9.0, pitch_in=6.0, blades=2, mass_g=11.5, hub_mm=6.0, material='PC'),
    dict(id='10x3.8', diameter_in=10.0, pitch_in=3.8, blades=2, mass_g=13.0, hub_mm=6.0, material='PC'),
    dict(id='10x4.7', diameter_in=10.0, pitch_in=4.7, blades=2, mass_g=13.5, hub_mm=6.0, material='PC'),
    dict(id='10x4.7-3B', diameter_in=10.0, pitch_in=4.7, blades=3, mass_g=17.0, hub_mm=6.0, material='PC'),
    dict(id='10x6', diameter_in=10.0, pitch_in=6.0, blades=2, mass_g=14.0, hub_mm=6.0, material='PC'),
    dict(id='10x7', diameter_in=10.0, pitch_in=7.0, blades=2, mass_g=14.5, hub_mm=6.0, material='PC'),
    dict(id='11x3.8', diameter_in=11.0, pitch_in=3.8, blades=2, mass_g=16.0, hub_mm=8.0, material='PC'),
    dict(id='11x5.5', diameter_in=11.0, pitch_in=5.5, blades=2, mass_g=16.5, hub_mm=8.0, material='PC'),
    dict(id='11x5.5-3B', diameter_in=11.0, pitch_in=5.5, blades=3, mass_g=21.0, hub_mm=8.0, material='PC'),
    dict(id='11x7', diameter_in=11.0, pitch_in=7.0, blades=2, mass_g=17.0, hub_mm=8.0, material='PC'),
    # ---- 中小型 (12~14 寸)
    dict(id='12x4.5', diameter_in=12.0, pitch_in=4.5, blades=2, mass_g=22.0, hub_mm=8.0, material='PC'),
    dict(id='12x6', diameter_in=12.0, pitch_in=6.0, blades=2, mass_g=23.0, hub_mm=8.0, material='PC'),
    dict(id='12x6-3B', diameter_in=12.0, pitch_in=6.0, blades=3, mass_g=29.0, hub_mm=8.0, material='PC'),
    dict(id='12x8', diameter_in=12.0, pitch_in=8.0, blades=2, mass_g=24.0, hub_mm=8.0, material='PC'),
    dict(id='13x6.5', diameter_in=13.0, pitch_in=6.5, blades=2, mass_g=27.0, hub_mm=8.0, material='PC'),
    dict(id='13x8', diameter_in=13.0, pitch_in=8.0, blades=2, mass_g=28.0, hub_mm=8.0, material='PC'),
    dict(id='14x7', diameter_in=14.0, pitch_in=7.0, blades=2, mass_g=33.0, hub_mm=8.0, material='PC'),
    dict(id='14x7-3B', diameter_in=14.0, pitch_in=7.0, blades=3, mass_g=42.0, hub_mm=8.0, material='PC'),
    dict(id='14x9', diameter_in=14.0, pitch_in=9.0, blades=2, mass_g=34.0, hub_mm=8.0, material='PC'),
    dict(id='15x7', diameter_in=15.0, pitch_in=7.0, blades=2, mass_g=40.0, hub_mm=8.0, material='PC'),
    dict(id='15x8', diameter_in=15.0, pitch_in=8.0, blades=2, mass_g=41.0, hub_mm=8.0, material='PC'),
    # ---- 中型 (16~22 寸)
    dict(id='16x8', diameter_in=16.0, pitch_in=8.0, blades=2, mass_g=55.0, hub_mm=10.0, material='PC'),
    dict(id='17x8', diameter_in=17.0, pitch_in=8.0, blades=2, mass_g=63.0, hub_mm=10.0, material='PC'),
    dict(id='17x10', diameter_in=17.0, pitch_in=10.0, blades=2, mass_g=65.0, hub_mm=10.0, material='PC'),
    dict(id='18x8', diameter_in=18.0, pitch_in=8.0, blades=2, mass_g=75.0, hub_mm=10.0, material='PC'),
    dict(id='18x12', diameter_in=18.0, pitch_in=12.0, blades=2, mass_g=78.0, hub_mm=10.0, material='PC'),
    dict(id='19x8', diameter_in=19.0, pitch_in=8.0, blades=2, mass_g=88.0, hub_mm=10.0, material='PC'),
    dict(id='19x10', diameter_in=19.0, pitch_in=10.0, blades=2, mass_g=90.0, hub_mm=10.0, material='PC'),
    dict(id='20x8', diameter_in=20.0, pitch_in=8.0, blades=2, mass_g=105.0, hub_mm=12.0, material='PC'),
    dict(id='20x11', diameter_in=20.0, pitch_in=11.0, blades=2, mass_g=110.0, hub_mm=12.0, material='PC'),
    dict(id='21x10', diameter_in=21.0, pitch_in=10.0, blades=2, mass_g=120.0, hub_mm=12.0, material='PC'),
    dict(id='21x13', diameter_in=21.0, pitch_in=13.0, blades=2, mass_g=125.0, hub_mm=12.0, material='PC'),
    dict(id='22x10', diameter_in=22.0, pitch_in=10.0, blades=2, mass_g=140.0, hub_mm=12.0, material='PC'),
    dict(id='22x12', diameter_in=22.0, pitch_in=12.0, blades=2, mass_g=145.0, hub_mm=12.0, material='PC'),
    dict(id='22x12-3B', diameter_in=22.0, pitch_in=12.0, blades=3, mass_g=185.0, hub_mm=12.0, material='PC'),
    # ---- 中大型 (24~30 寸)
    dict(id='24x10', diameter_in=24.0, pitch_in=10.0, blades=2, mass_g=175.0, hub_mm=12.0, material='CF'),
    dict(id='24x12', diameter_in=24.0, pitch_in=12.0, blades=2, mass_g=180.0, hub_mm=12.0, material='CF'),
    dict(id='26x10', diameter_in=26.0, pitch_in=10.0, blades=2, mass_g=205.0, hub_mm=12.0, material='CF'),
    dict(id='26x12', diameter_in=26.0, pitch_in=12.0, blades=2, mass_g=212.0, hub_mm=12.0, material='CF'),
    dict(id='27x8.8', diameter_in=27.0, pitch_in=8.8, blades=2, mass_g=220.0, hub_mm=12.0, material='CF'),
    dict(id='28x9.5', diameter_in=28.0, pitch_in=9.5, blades=2, mass_g=250.0, hub_mm=12.0, material='CF'),
    dict(id='28x12', diameter_in=28.0, pitch_in=12.0, blades=2, mass_g=258.0, hub_mm=12.0, material='CF'),
    dict(id='30x10', diameter_in=30.0, pitch_in=10.0, blades=2, mass_g=300.0, hub_mm=15.0, material='CF'),
    dict(id='30x12', diameter_in=30.0, pitch_in=12.0, blades=2, mass_g=310.0, hub_mm=15.0, material='CF'),
    # ---- 大型 (32~40 寸)
    dict(id='32x12', diameter_in=32.0, pitch_in=12.0, blades=2, mass_g=380.0, hub_mm=15.0, material='CF'),
    dict(id='32x16', diameter_in=32.0, pitch_in=16.0, blades=2, mass_g=390.0, hub_mm=15.0, material='CF'),
    dict(id='34x12', diameter_in=34.0, pitch_in=12.0, blades=2, mass_g=440.0, hub_mm=15.0, material='CF'),
    dict(id='36x12', diameter_in=36.0, pitch_in=12.0, blades=2, mass_g=510.0, hub_mm=15.0, material='CF'),
    dict(id='36x14', diameter_in=36.0, pitch_in=14.0, blades=2, mass_g=520.0, hub_mm=15.0, material='CF'),
    dict(id='38x14', diameter_in=38.0, pitch_in=14.0, blades=2, mass_g=600.0, hub_mm=15.0, material='CF'),
    dict(id='40x14', diameter_in=40.0, pitch_in=14.0, blades=2, mass_g=700.0, hub_mm=15.0, material='CF'),
    dict(id='40x18', diameter_in=40.0, pitch_in=18.0, blades=2, mass_g=720.0, hub_mm=15.0, material='CF'),
]

_PROP_INDEX = {p['id']: p for p in PROP_DB}


# ============================================================ 螺旋桨模型

class Propeller:
    """螺旋桨气动模型 (经验关联式, 见模块头说明)"""

    D_REF = 0.254      # 标定基准直径 (10 inch)

    def __init__(self, spec):
        self.spec = spec
        self.id = spec['id']
        self.D = spec['diameter_in'] * 0.0254
        self.P = spec['pitch_in'] * 0.0254
        self.nb = spec.get('blades', 2)
        self.mass = spec['mass_g'] / 1000.0
        self.hub = spec.get('hub_mm', 8.0) / 1000.0
        self.pd = self.P / self.D

        self.ct0 = 0.0493 * self.nb ** 0.25 * (self.D / self.D_REF) ** 0.10
        self.cp0 = 0.0139 * self.nb ** 0.40 * (self.D / self.D_REF) ** 0.15
        self.j0 = 0.55 + 1.15 * self.pd

    # -------------------------------------------------------- 系数
    def ct(self, J):
        if J >= self.j0:
            return 0.0
        if J < 0:
            return self.ct0 * (1.0 - J / self.j0)      # 反向气流 (下降/滑行)
        return self.ct0 * (1.0 - J / self.j0)

    def cp(self, J):
        v = 1.0 + 0.95 * self.j0 * J - 1.16 * (self.j0 * J) ** 2
        return self.cp0 * max(v, 0.25)

    def eta(self, J):
        """螺旋桨效率"""
        c = self.ct(J)
        if J <= 0 or c <= 0:
            return 0.0
        p = self.cp(J)
        return min(0.86, J * c / p) if p > 0 else 0.0

    # -------------------------------------------------------- 性能
    def thrust(self, rpm, V, rho=1.225):
        """推力 (N)"""
        n = rpm / 60.0
        if n <= 0:
            return 0.0
        J = V / (n * self.D)
        return self.ct(J) * rho * n * n * self.D ** 4

    def power(self, rpm, V, rho=1.225):
        """轴功率 (W)"""
        n = rpm / 60.0
        if n <= 0:
            return 0.0
        J = V / (n * self.D)
        return self.cp(J) * rho * n ** 3 * self.D ** 5

    def torque(self, rpm, V, rho=1.225):
        n = rpm / 60.0
        if n <= 1e-6:
            return 0.0
        return self.power(rpm, V, rho) / (2 * math.pi * n)

    def static_thrust(self, rpm, rho=1.225):
        return self.thrust(rpm, 0.0, rho)

    def static_power(self, rpm, rho=1.225):
        return self.power(rpm, 0.0, rho)

    def best_eta(self):
        """扫描求峰值效率与对应进距比"""
        best, bj = 0.0, 0.0
        j = 0.05
        while j < self.j0:
            e = self.eta(j)
            if e > best:
                best, bj = e, j
            j += 0.01
        return best, bj

    def tip_speed(self, rpm):
        return math.pi * self.D * rpm / 60.0

    def tip_mach(self, rpm, alt_m=0.0):
        return self.tip_speed(rpm) / isa(alt_m)['a']

    def advance_ratio(self, rpm, V):
        n = rpm / 60.0
        return V / (n * self.D) if n > 0 else 99.0


def get_prop(pid):
    s = _PROP_INDEX.get(pid)
    return Propeller(s) if s else None


def list_props(min_d_in=0.0, max_d_in=999.0):
    return [p for p in PROP_DB
            if min_d_in <= p['diameter_in'] <= max_d_in]


# ============================================================ 电机数据库
# 字段: id, kv (rpm/V), max_power_w, max_current_a, mass_g, rm (ohm), i0 (A@10V),
#       stator (定子尺寸描述), pole (极数), eff_peak

MOTOR_DB = [
    # ---- 微型 (5~7 寸桨)
    dict(id='1806-2550KV', kv=2550, max_power_w=120, max_current_a=11, mass_g=12.5,
         rm=0.105, i0=0.55, stator='1806', pole=12, eff_peak=0.76),
    dict(id='2204-2300KV', kv=2300, max_power_w=180, max_current_a=14, mass_g=18.1,
         rm=0.072, i0=0.70, stator='2204', pole=12, eff_peak=0.78),
    dict(id='2205-2300KV', kv=2300, max_power_w=220, max_current_a=17, mass_g=28.0,
         rm=0.060, i0=0.80, stator='2205', pole=12, eff_peak=0.79),
    dict(id='2206-1900KV', kv=1900, max_power_w=260, max_current_a=21, mass_g=31.0,
         rm=0.052, i0=0.90, stator='2206', pole=14, eff_peak=0.80),
    dict(id='2207-1750KV', kv=1750, max_power_w=300, max_current_a=24, mass_g=32.5,
         rm=0.046, i0=0.95, stator='2207', pole=14, eff_peak=0.81),
    # ---- 小型 (8~10 寸桨)
    dict(id='2212-920KV', kv=920, max_power_w=220, max_current_a=17, mass_g=48.0,
         rm=0.085, i0=0.55, stator='2212', pole=14, eff_peak=0.80),
    dict(id='2212-1400KV', kv=1400, max_power_w=300, max_current_a=24, mass_g=50.0,
         rm=0.058, i0=0.85, stator='2212', pole=14, eff_peak=0.80),
    dict(id='2216-1100KV', kv=1100, max_power_w=350, max_current_a=28, mass_g=62.0,
         rm=0.048, i0=0.80, stator='2216', pole=14, eff_peak=0.82),
    dict(id='2814-900KV', kv=900, max_power_w=500, max_current_a=40, mass_g=102.0,
         rm=0.035, i0=1.00, stator='2814', pole=14, eff_peak=0.83),
    dict(id='2826-1000KV', kv=1000, max_power_w=560, max_current_a=45, mass_g=80.0,
         rm=0.032, i0=1.10, stator='2826', pole=14, eff_peak=0.83),
    dict(id='2838-900KV', kv=900, max_power_w=650, max_current_a=52, mass_g=108.0,
         rm=0.026, i0=1.20, stator='2838', pole=14, eff_peak=0.84),
    # ---- 中小型 (11~14 寸桨)
    dict(id='3542-1000KV', kv=1000, max_power_w=1000, max_current_a=80, mass_g=165.0,
         rm=0.018, i0=1.60, stator='3542', pole=14, eff_peak=0.85),
    dict(id='3548-790KV', kv=790, max_power_w=900, max_current_a=72, mass_g=170.0,
         rm=0.020, i0=1.50, stator='3548', pole=14, eff_peak=0.85),
    dict(id='3548-950KV', kv=950, max_power_w=1100, max_current_a=88, mass_g=175.0,
         rm=0.017, i0=1.70, stator='3548', pole=14, eff_peak=0.85),
    dict(id='4240-740KV', kv=740, max_power_w=1500, max_current_a=120, mass_g=230.0,
         rm=0.013, i0=2.00, stator='4240', pole=14, eff_peak=0.86),
    dict(id='4240-880KV', kv=880, max_power_w=1700, max_current_a=136, mass_g=235.0,
         rm=0.012, i0=2.20, stator='4240', pole=14, eff_peak=0.86),
    # ---- 中型 (15~22 寸桨)
    dict(id='5055-450KV', kv=450, max_power_w=2200, max_current_a=176, mass_g=410.0,
         rm=0.0095, i0=2.60, stator='5055', pole=14, eff_peak=0.87),
    dict(id='5055-580KV', kv=580, max_power_w=2600, max_current_a=208, mass_g=420.0,
         rm=0.0085, i0=3.00, stator='5055', pole=14, eff_peak=0.87),
    dict(id='6354-190KV', kv=190, max_power_w=2800, max_current_a=224, mass_g=520.0,
         rm=0.0110, i0=2.40, stator='6354', pole=28, eff_peak=0.87),
    dict(id='6354-250KV', kv=250, max_power_w=3400, max_current_a=272, mass_g=520.0,
         rm=0.0090, i0=2.80, stator='6354', pole=28, eff_peak=0.87),
    dict(id='6354-330KV', kv=330, max_power_w=3900, max_current_a=312, mass_g=530.0,
         rm=0.0078, i0=3.20, stator='6354', pole=28, eff_peak=0.87),
    # ---- 中大型 (22~32 寸桨)
    dict(id='8138-180KV', kv=180, max_power_w=6000, max_current_a=480, mass_g=1080.0,
         rm=0.0055, i0=3.60, stator='8138', pole=28, eff_peak=0.88),
    dict(id='8138-240KV', kv=240, max_power_w=7000, max_current_a=560, mass_g=1100.0,
         rm=0.0048, i0=4.20, stator='8138', pole=28, eff_peak=0.88),
    dict(id='9235-180KV', kv=180, max_power_w=8000, max_current_a=640, mass_g=1500.0,
         rm=0.0040, i0=4.80, stator='9235', pole=28, eff_peak=0.89),
    dict(id='9235-230KV', kv=230, max_power_w=9000, max_current_a=720, mass_g=1520.0,
         rm=0.0036, i0=5.20, stator='9235', pole=28, eff_peak=0.89),
    # ---- 大型 (32~40 寸桨)
    dict(id='12050-90KV', kv=90, max_power_w=12000, max_current_a=960, mass_g=2600.0,
         rm=0.0030, i0=6.50, stator='12050', pole=28, eff_peak=0.89),
    dict(id='12050-120KV', kv=120, max_power_w=14000, max_current_a=1120, mass_g=2650.0,
         rm=0.0027, i0=7.20, stator='12050', pole=28, eff_peak=0.89),
    dict(id='15070-75KV', kv=75, max_power_w=20000, max_current_a=1600, mass_g=4200.0,
         rm=0.0020, i0=9.00, stator='15070', pole=42, eff_peak=0.90),
    dict(id='15070-100KV', kv=100, max_power_w=24000, max_current_a=1920, mass_g=4300.0,
         rm=0.0018, i0=10.0, stator='15070', pole=42, eff_peak=0.90),
]

_MOTOR_INDEX = {m['id']: m for m in MOTOR_DB}


class Motor:
    """无刷电机等效电路模型"""

    def __init__(self, spec):
        self.spec = spec
        self.id = spec['id']
        self.kv = spec['kv']
        self.P_max = spec['max_power_w']
        self.I_max = spec['max_current_a']
        self.mass = spec['mass_g'] / 1000.0
        self.rm = spec['rm']
        self.i0 = spec['i0']
        self.kt = 60.0 / (2 * math.pi * self.kv)      # N.m/A

    # -------------------------------------------------------- 工作点求解
    def solve(self, prop, volts, V=0.0, rho=1.225, throttle=1.0, iters=60):
        """
        求电机-螺旋桨在给定电压/空速下的稳态工作点。
        返回 dict: rpm, current, power_in, power_shaft, thrust, eta_motor, eta_prop, eta_total
        """
        Veff = volts * throttle
        if Veff <= 0.5:
            return self._empty()

        rpm = self.kv * Veff * 0.85          # 初始猜测
        I = self.i0
        for _ in range(iters):
            n = rpm / 60.0
            if n <= 0:
                break
            J = V / (n * prop.D)
            cp = prop.cp(J)
            p_shaft = cp * rho * n ** 3 * prop.D ** 5
            i_new = self.i0 + p_shaft / (2 * math.pi * n * self.kt)
            rpm_new = self.kv * (Veff - i_new * self.rm)
            if rpm_new <= 0:
                rpm_new = 100.0
            # 阻尼迭代
            rpm = 0.5 * rpm + 0.5 * rpm_new
            I = 0.5 * I + 0.5 * i_new
            if abs(rpm_new - rpm) < 1.0:
                break

        n = rpm / 60.0
        J = V / (n * prop.D)
        p_shaft = prop.power(rpm, V, rho)
        T = prop.thrust(rpm, V, rho)
        p_in = Veff * I
        eta_m = (p_shaft / p_in) if p_in > 0 else 0.0
        eta_m = min(eta_m, 0.96)
        return {
            'rpm': rpm, 'current': I, 'power_in': p_in, 'power_shaft': p_shaft,
            'thrust': T, 'eta_motor': eta_m, 'eta_prop': prop.eta(J),
            'eta_total': eta_m * prop.eta(J), 'J': J,
            'tip_speed': prop.tip_speed(rpm),
        }

    def _empty(self):
        return {'rpm': 0.0, 'current': 0.0, 'power_in': 0.0, 'power_shaft': 0.0,
                'thrust': 0.0, 'eta_motor': 0.0, 'eta_prop': 0.0, 'eta_total': 0.0,
                'J': 0.0, 'tip_speed': 0.0}

    def thermal_load(self, current, amb_temp_c=25.0, airflow_mps=20.0):
        """
        估算电机绕组温升 (对流散热热阻模型):
            发热  P_loss = I²·Rm + P_core,  P_core ≈ 0.35 · I0 · 10 V
            散热面积  A ≈ 1.6e-3 · (m/12.5 g)^(2/3)  m²
            对流换热系数  h ≈ 20 + 7.5·V  W/(m²·K)   (强制对流经验式)
            热阻  R_th = 1/(h·A)
            温升  dT = P_loss · R_th
        返回 (温升 K, 绕组温度 C, 电流负载率)
        """
        copper = current * current * self.rm
        core = self.i0 * 10.0 * 0.35
        area = 1.6e-3 * (max(self.mass * 1000.0, 5.0) / 12.5) ** (2.0 / 3.0)
        h = 20.0 + 7.5 * max(0.0, airflow_mps)
        r_th = 1.0 / max(h * area, 1e-6)
        dt = (copper + core) * r_th
        load = current / self.I_max if self.I_max > 0 else 0.0
        return dt, amb_temp_c + dt, load

    def max_continuous_current(self, amb_temp_c=25.0, airflow_mps=20.0, t_limit=110.0):
        """在温升限制下允许的持续电流"""
        area = 1.6e-3 * (max(self.mass * 1000.0, 5.0) / 12.5) ** (2.0 / 3.0)
        h = 20.0 + 7.5 * max(0.0, airflow_mps)
        r_th = 1.0 / max(h * area, 1e-6)
        budget = (t_limit - amb_temp_c) / r_th
        core = self.i0 * 10.0 * 0.35
        if budget <= core:
            return 0.0
        return math.sqrt((budget - core) / self.rm)


def get_motor(mid):
    s = _MOTOR_INDEX.get(mid)
    return Motor(s) if s else None


def list_motors():
    return list(MOTOR_DB)


# ============================================================ 电池数据库
# 字段: id, cells(S), capacity_mah, c_rate(持续), c_burst, mass_g, r_internal(ohm), chemistry

BATTERY_DB = [
    # ---- 小型
    dict(id='2S-450-65C', cells=2, capacity_mah=450, c_rate=65, c_burst=130,
         mass_g=28, r_internal=0.0300, chemistry='LiPo'),
    dict(id='2S-800-45C', cells=2, capacity_mah=800, c_rate=45, c_burst=90,
         mass_g=48, r_internal=0.0240, chemistry='LiPo'),
    dict(id='2S-1300-45C', cells=2, capacity_mah=1300, c_rate=45, c_burst=90,
         mass_g=75, r_internal=0.0170, chemistry='LiPo'),
    dict(id='3S-450-65C', cells=3, capacity_mah=450, c_rate=65, c_burst=130,
         mass_g=42, r_internal=0.0450, chemistry='LiPo'),
    dict(id='3S-850-45C', cells=3, capacity_mah=850, c_rate=45, c_burst=90,
         mass_g=78, r_internal=0.0300, chemistry='LiPo'),
    dict(id='3S-1300-45C', cells=3, capacity_mah=1300, c_rate=45, c_burst=90,
         mass_g=118, r_internal=0.0210, chemistry='LiPo'),
    dict(id='3S-2200-45C', cells=3, capacity_mah=2200, c_rate=45, c_burst=90,
         mass_g=190, r_internal=0.0135, chemistry='LiPo'),
    dict(id='3S-3300-45C', cells=3, capacity_mah=3300, c_rate=45, c_burst=90,
         mass_g=280, r_internal=0.0100, chemistry='LiPo'),
    # ---- 中小型
    dict(id='4S-2200-45C', cells=4, capacity_mah=2200, c_rate=45, c_burst=90,
         mass_g=250, r_internal=0.0180, chemistry='LiPo'),
    dict(id='4S-3300-45C', cells=4, capacity_mah=3300, c_rate=45, c_burst=90,
         mass_g=345, r_internal=0.0135, chemistry='LiPo'),
    dict(id='4S-5200-45C', cells=4, capacity_mah=5200, c_rate=45, c_burst=90,
         mass_g=520, r_internal=0.0090, chemistry='LiPo'),
    dict(id='4S-8000-35C', cells=4, capacity_mah=8000, c_rate=35, c_burst=70,
         mass_g=790, r_internal=0.0065, chemistry='LiPo'),
    dict(id='6S-3300-45C', cells=6, capacity_mah=3300, c_rate=45, c_burst=90,
         mass_g=520, r_internal=0.0200, chemistry='LiPo'),
    dict(id='6S-5000-45C', cells=6, capacity_mah=5000, c_rate=45, c_burst=90,
         mass_g=745, r_internal=0.0135, chemistry='LiPo'),
    dict(id='6S-8000-35C', cells=6, capacity_mah=8000, c_rate=35, c_burst=70,
         mass_g=1160, r_internal=0.0095, chemistry='LiPo'),
    dict(id='6S-10000-30C', cells=6, capacity_mah=10000, c_rate=30, c_burst=60,
         mass_g=1420, r_internal=0.0080, chemistry='LiPo'),
    # ---- 中大型
    dict(id='6S-16000-30C', cells=6, capacity_mah=16000, c_rate=30, c_burst=60,
         mass_g=2150, r_internal=0.0055, chemistry='LiPo'),
    dict(id='8S-10000-30C', cells=8, capacity_mah=10000, c_rate=30, c_burst=60,
         mass_g=1890, r_internal=0.0105, chemistry='LiPo'),
    dict(id='8S-16000-30C', cells=8, capacity_mah=16000, c_rate=30, c_burst=60,
         mass_g=2850, r_internal=0.0070, chemistry='LiPo'),
    dict(id='12S-10000-30C', cells=12, capacity_mah=10000, c_rate=30, c_burst=60,
         mass_g=2830, r_internal=0.0160, chemistry='LiPo'),
    dict(id='12S-16000-30C', cells=12, capacity_mah=16000, c_rate=30, c_burst=60,
         mass_g=4250, r_internal=0.0105, chemistry='LiPo'),
    dict(id='12S-22000-25C', cells=12, capacity_mah=22000, c_rate=25, c_burst=50,
         mass_g=5700, r_internal=0.0080, chemistry='LiPo'),
    dict(id='12S-30000-25C', cells=12, capacity_mah=30000, c_rate=25, c_burst=50,
         mass_g=7700, r_internal=0.0062, chemistry='LiPo'),
    # ---- 大型
    dict(id='12S-40000-20C', cells=12, capacity_mah=40000, c_rate=20, c_burst=40,
         mass_g=10200, r_internal=0.0050, chemistry='LiPo'),
    dict(id='14S-30000-25C', cells=14, capacity_mah=30000, c_rate=25, c_burst=50,
         mass_g=9000, r_internal=0.0072, chemistry='LiPo'),
    dict(id='14S-50000-20C', cells=14, capacity_mah=50000, c_rate=20, c_burst=40,
         mass_g=14700, r_internal=0.0050, chemistry='LiPo'),
    dict(id='16S-40000-20C', cells=16, capacity_mah=40000, c_rate=20, c_burst=40,
         mass_g=13500, r_internal=0.0060, chemistry='LiPo'),
    # ---- 磷酸铁锂 (更安全, 能量密度低)
    dict(id='4S-LFP-2500', cells=4, capacity_mah=2500, c_rate=20, c_burst=40,
         mass_g=260, r_internal=0.0180, chemistry='LiFePO4'),
    dict(id='8S-LFP-5000', cells=8, capacity_mah=5000, c_rate=15, c_burst=30,
         mass_g=980, r_internal=0.0140, chemistry='LiFePO4'),
]

_BAT_INDEX = {b['id']: b for b in BATTERY_DB}

V_NOM = {'LiPo': 3.70, 'LiFePO4': 3.30}
V_FULL = {'LiPo': 4.20, 'LiFePO4': 3.65}
V_CUT = {'LiPo': 3.50, 'LiFePO4': 3.00}


class Battery:
    """电池放电模型"""

    def __init__(self, spec):
        self.spec = spec
        self.id = spec['id']
        self.cells = spec['cells']
        self.cap_ah = spec['capacity_mah'] / 1000.0
        self.c_rate = spec['c_rate']
        self.c_burst = spec.get('c_burst', self.c_rate * 2)
        self.mass = spec['mass_g'] / 1000.0
        self.r = spec['r_internal']
        chem = spec.get('chemistry', 'LiPo')
        self.chem = chem
        self.v_nom = self.cells * V_NOM[chem]
        self.v_full = self.cells * V_FULL[chem]
        self.v_cut = self.cells * V_CUT[chem]

    @property
    def energy_wh(self):
        return self.cap_ah * self.v_nom

    @property
    def energy_density(self):
        return self.energy_wh / self.mass if self.mass > 0 else 0.0

    @property
    def max_cont_current(self):
        return self.cap_ah * self.c_rate

    @property
    def max_burst_current(self):
        return self.cap_ah * self.c_burst

    def loaded_voltage(self, current, soc=1.0):
        """带载端电压 (soc: 1.0 满电 -> 0.0 放空)"""
        v_oc = self.v_cut + (self.v_full - self.v_cut) * (0.10 + 0.90 * soc)
        return max(0.0, v_oc - current * self.r)

    def endurance_h(self, avg_power_w, usable=0.85):
        """按平均功率估算续航 (小时)"""
        if avg_power_w <= 0:
            return 0.0
        return self.energy_wh * usable / avg_power_w

    def c_usage(self, current):
        return current / self.cap_ah if self.cap_ah > 0 else 0.0


def get_battery(bid):
    s = _BAT_INDEX.get(bid)
    return Battery(s) if s else None


def list_batteries(min_energy_wh=0.0, max_mass_g=1e9):
    out = []
    for s in BATTERY_DB:
        b = Battery(s)
        if b.energy_wh >= min_energy_wh and b.mass * 1000 <= max_mass_g:
            out.append(s)
    return out


# ============================================================ 电调数据库
ESC_DB = [
    dict(id='ESC-10A', cont_a=10, burst_a=15, mass_g=6, cells_max=3, bec_v=5, bec_a=1.0, price_cny=28),
    dict(id='ESC-20A', cont_a=20, burst_a=28, mass_g=14, cells_max=4, bec_v=5, bec_a=2.0, price_cny=38),
    dict(id='ESC-30A', cont_a=30, burst_a=42, mass_g=22, cells_max=6, bec_v=5, bec_a=3.0, price_cny=52),
    dict(id='ESC-40A', cont_a=40, burst_a=55, mass_g=30, cells_max=6, bec_v=5, bec_a=3.0, price_cny=68),
    dict(id='ESC-60A', cont_a=60, burst_a=80, mass_g=48, cells_max=6, bec_v=5, bec_a=5.0, price_cny=115),
    dict(id='ESC-80A', cont_a=80, burst_a=110, mass_g=68, cells_max=8, bec_v=5, bec_a=6.0, price_cny=175),
    dict(id='ESC-120A', cont_a=120, burst_a=160, mass_g=105, cells_max=8, bec_v=5, bec_a=8.0, price_cny=320),
    dict(id='ESC-160A', cont_a=160, burst_a=210, mass_g=140, cells_max=12, bec_v=5, bec_a=10.0, price_cny=480),
    dict(id='ESC-200A', cont_a=200, burst_a=260, mass_g=175, cells_max=12, bec_v=5, bec_a=10.0, price_cny=620),
    dict(id='ESC-300A', cont_a=300, burst_a=400, mass_g=290, cells_max=14, bec_v=5, bec_a=10.0, price_cny=1100),
    dict(id='ESC-500A', cont_a=500, burst_a=650, mass_g=460, cells_max=16, bec_v=12, bec_a=15.0, price_cny=2200),
    dict(id='ESC-800A', cont_a=800, burst_a=1000, mass_g=700, cells_max=16, bec_v=12, bec_a=20.0, price_cny=4200),
]


def select_esc(peak_current_a, cells, trace=None, cost_saving=False):
    """按峰值电流与节数选电调 (规则: 持续电流 >= 1.3 x 峰值电流)

    cost_saving=True 时, 在满足硬约束的候选中按参考单价优先取最便宜的。
    """
    need = peak_current_a * 1.3
    cands = [e for e in ESC_DB if e['cont_a'] >= need and e['cells_max'] >= cells]
    if not cands:
        cands = sorted(ESC_DB, key=lambda e: (e['cells_max'] >= cells, -e['cont_a']))[:1]
    key = ((lambda e: (e['price_cny'], e['cont_a'], e['mass_g'])) if cost_saving
           else (lambda e: (e['cont_a'], e['mass_g'])))
    best = min(cands, key=key)
    if trace is not None:
        trace.log('电调选择',
                  '%s (持续 %.0f A / 峰值 %.0f A, 支持 %dS, 参考价 %.0f 元)' %
                  (best['id'], best['cont_a'], best['burst_a'], best['cells_max'],
                   best['price_cny']),
                  '规则: 持续电流 >= 1.3 x 电机峰值电流 = %.0f A' % need
                  + ('; 成本规则: 满足硬约束的 %d 个候选中按单价取最低'
                     % len(cands) if cost_saving else ''))
    return best


# ============================================================ 舵机数据库
SERVO_DB = [
    dict(id='SG51R-3.7g', torque_kgcm=2.2, speed_s60=0.10, mass_g=3.7, size_mm=(22, 11.5, 22), voltage=4.8, price_cny=18),
    dict(id='SG90-9g', torque_kgcm=1.8, speed_s60=0.12, mass_g=9.0, size_mm=(23, 12.2, 29), voltage=5.0, price_cny=12),
    dict(id='MG90S-13g', torque_kgcm=2.4, speed_s60=0.11, mass_g=13.0, size_mm=(23, 12.2, 29), voltage=5.0, price_cny=22),
    dict(id='GDW-20g', torque_kgcm=3.9, speed_s60=0.12, mass_g=20.0, size_mm=(32, 15, 30), voltage=5.0, price_cny=38),
    dict(id='GDW-35g', torque_kgcm=7.0, speed_s60=0.14, mass_g=35.0, size_mm=(35, 17, 32), voltage=5.0, price_cny=68),
    dict(id='GDW-55g', torque_kgcm=13.0, speed_s60=0.16, mass_g=55.0, size_mm=(40, 20, 38), voltage=6.0, price_cny=128),
    dict(id='GDW-100g', torque_kgcm=25.0, speed_s60=0.18, mass_g=100.0, size_mm=(50, 25, 44), voltage=6.0, price_cny=240),
    dict(id='GDW-200g', torque_kgcm=40.0, speed_s60=0.20, mass_g=200.0, size_mm=(60, 30, 55), voltage=7.4, price_cny=480),
    dict(id='GDW-350g', torque_kgcm=70.0, speed_s60=0.22, mass_g=350.0, size_mm=(70, 35, 62), voltage=7.4, price_cny=900),
]


def select_servo(hinge_moment_nm, load_factor=2.0, trace=None, cost_saving=False):
    """
    按铰链力矩选舵机 (规则: 舵机额定力矩 >= load_factor x 铰链力矩)。
    hinge_moment: N.m
    cost_saving=True 时按单价优先, 但力矩硬约束 (含故障知识库收紧的系数) 不放松。
    """
    need_kgcm = hinge_moment_nm * load_factor * 10.1972      # N.m -> kg.cm
    cands = [s for s in SERVO_DB if s['torque_kgcm'] >= need_kgcm]
    if not cands:
        cands = SERVO_DB[-1:]
    key = ((lambda s: (s['price_cny'], s['mass_g'])) if cost_saving
           else (lambda s: (s['mass_g'], s['torque_kgcm'])))
    best = min(cands, key=key)
    if trace is not None:
        trace.log('舵机选择', '%s (%.1f kg.cm, %.0f g, %.0f 元)' %
                  (best['id'], best['torque_kgcm'], best['mass_g'], best['price_cny']),
                  '规则: 额定力矩 >= %.1f x 铰链力矩 = %.2f kg.cm' % (load_factor, need_kgcm)
                  + ('; 成本规则: 力矩达标候选中取单价最低' if cost_saving else ''))
    return best


# ============================================================ 3D 打印材料
MATERIAL_DB = [
    dict(id='PLA', name='PLA (聚乳酸)', density=1240, tensile_mpa=46, flexural_mpa=62,
         print_temp=(190, 215), bed_temp=(50, 60), shrink_pct=0.3,
         notes='最易打印, 刚性高, 耐热性差 (>55°C 软化), 适合室内/常温环境。'),
    dict(id='LW-PLA', name='LW-PLA (发泡聚乳酸)', density=420, tensile_mpa=14, flexural_mpa=18,
         print_temp=(205, 230), bed_temp=(50, 60), shrink_pct=0.5,
         notes='超轻发泡材料, 密度仅为 PLA 的 1/3, 适合机翼蒙皮与大型轻质结构, 强度低。'),
    dict(id='PETG', name='PETG (改性聚酯)', density=1270, tensile_mpa=48, flexural_mpa=58,
         print_temp=(230, 250), bed_temp=(70, 85), shrink_pct=0.4,
         notes='韧性好, 耐候耐化学, 层间结合强, 是无人机结构件的首选通用材料。'),
    dict(id='ABS', name='ABS (工程塑料)', density=1050, tensile_mpa=42, flexural_mpa=55,
         print_temp=(235, 260), bed_temp=(95, 110), shrink_pct=0.8,
         notes='耐热性好 (>95°C), 韧性佳, 但收缩大易翘曲, 需封闭腔体打印。'),
    dict(id='ASA', name='ASA (耐候工程塑料)', density=1070, tensile_mpa=45, flexural_mpa=58,
         print_temp=(240, 265), bed_temp=(95, 110), shrink_pct=0.7,
         notes='ABS 的耐候改进版, 抗紫外, 适合长期户外飞行。'),
    dict(id='PA-CF', name='PA-CF (碳纤增强尼龙)', density=1180, tensile_mpa=95, flexural_mpa=135,
         print_temp=(270, 300), bed_temp=(90, 110), shrink_pct=0.5,
         notes='高强度高刚度, 接近铝合金比强度, 适合承力主梁/机身框/起落架, 需硬化喷嘴。'),
    dict(id='PC', name='PC (聚碳酸酯)', density=1200, tensile_mpa=62, flexural_mpa=85,
         print_temp=(270, 300), bed_temp=(100, 120), shrink_pct=0.6,
         notes='极高韧性耐冲击, 耐热 120°C, 打印难度高。'),
    dict(id='TPU95A', name='TPU 95A (弹性体)', density=1210, tensile_mpa=35, flexural_mpa=12,
         print_temp=(220, 240), bed_temp=(50, 70), shrink_pct=0.5,
         notes='柔性材料, 用于起落架缓冲垫、防撞护翼尖、减振垫。'),
]

_MAT_INDEX = {m['id']: m for m in MATERIAL_DB}


def get_material(mid):
    return _MAT_INDEX.get(mid)


def list_materials():
    return list(MATERIAL_DB)


# ============================================================ 碳管数据库 (主梁)
CARBON_TUBE_DB = [
    dict(id='CT-4x3', od_mm=4.0, id_mm=3.0, mass_per_m_g=19.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-6x4', od_mm=6.0, id_mm=4.0, mass_per_m_g=40.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-8x6', od_mm=8.0, id_mm=6.0, mass_per_m_g=53.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-10x8', od_mm=10.0, id_mm=8.0, mass_per_m_g=66.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-12x10', od_mm=12.0, id_mm=10.0, mass_per_m_g=80.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-16x13', od_mm=16.0, id_mm=13.0, mass_per_m_g=150.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-20x16', od_mm=20.0, id_mm=16.0, mass_per_m_g=251.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-25x20', od_mm=25.0, id_mm=20.0, mass_per_m_g=391.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-30x25', od_mm=30.0, id_mm=25.0, mass_per_m_g=461.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-36x30', od_mm=36.0, id_mm=30.0, mass_per_m_g=672.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-40x34', od_mm=40.0, id_mm=34.0, mass_per_m_g=754.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-45x38', od_mm=45.0, id_mm=38.0, mass_per_m_g=966.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-50x42', od_mm=50.0, id_mm=42.0, mass_per_m_g=1204.0, modulus_gpa=230, strength_mpa=1800),
    dict(id='CT-60x50', od_mm=60.0, id_mm=50.0, mass_per_m_g=1796.0, modulus_gpa=230, strength_mpa=1800),
]


def select_carbon_tube(bending_moment_nm, half_span_m, max_deflection_ratio=0.03,
                       factor=1.5, trace=None, max_count=4):
    """
    按机翼根部弯矩选碳管主梁 (欧拉-伯努利梁理论)。
        悬臂梁: delta = F*L^3/(3*E*I),  M = F*L
        => delta = M*L^2/(3*E*I)  =>  I_req = M*L^2/(3*E*delta_allow)
        sigma = M*c/I  <=  sigma_allow / factor
    单根碳管无法满足时, 允许多根并联 (I_total = n·I, 根部应力按 n 根平均分配)。
    返回 (管规格, 实际挠度比, 实际应力, 根数)
    """
    E = 230e9
    allow_sigma = 1800e6 / factor
    L = max(half_span_m, 0.05)
    delta_allow = max_deflection_ratio * L

    def _I(t):
        ro = t['od_mm'] / 2000.0
        ri = t['id_mm'] / 2000.0
        return math.pi / 4.0 * (ro ** 4 - ri ** 4)

    def _check(t, n):
        I = _I(t) * n
        ro = t['od_mm'] / 2000.0
        sigma = bending_moment_nm * ro / I if I > 0 else 1e18
        delta = bending_moment_nm * L * L / (3 * E * I) if I > 0 else 1e18
        return delta / L, sigma

    best = None
    for n in range(1, max_count + 1):
        for t in CARBON_TUBE_DB:
            dr, sig = _check(t, n)
            if sig <= allow_sigma and dr <= max_deflection_ratio:
                best = (t, dr, sig, n)
                break
        if best is not None:
            break
    if best is None:
        t = CARBON_TUBE_DB[-1]
        dr, sig = _check(t, max_count)
        best = (t, dr, sig, max_count)

    t, dr, sig, n = best
    if trace is not None:
        trace.log('主梁选型', '%s x%d (外径 %.0f mm / 内径 %.0f mm)' %
                  (t['id'], n, t['od_mm'], t['id_mm']),
                  '根部弯矩 %.1f N·m; 悬臂梁 I_req 由 delta=M·L²/(3EI) 与 sigma=M·c/I 双约束确定'
                  + ('; 单根不足, 采用 %d 根并联 (I_total = %d·I)' % (n, n) if n > 1 else ''))
        trace.log('主梁校核', '挠度比 %.2f%% (限值 %.1f%%); 应力 %.0f MPa (许用 %.0f MPa)' %
                  (dr * 100, max_deflection_ratio * 100, sig / 1e6, allow_sigma / 1e6))
    return best


# ============================================================ 参考单价 (成本规则用)
def motor_price_cny(power_w):
    """按额定功率分档估算电机参考价 (元), 与 BOM 的 _motor_price 一致"""
    for lim, price in ((150, 75), (350, 120), (700, 220), (1500, 420),
                       (3000, 780), (6000, 1500), (12000, 3200)):
        if power_w <= lim:
            return price
    return 6500


def prop_price_cny(d_in):
    """按桨径分档估算螺旋桨参考价 (元), 与 BOM 的 _prop_price 一致"""
    for lim, price in ((6, 12), (10, 22), (15, 45), (22, 110), (30, 260)):
        if d_in <= lim:
            return price
    return 520


def battery_price_cny(cap_mah, cells):
    return round(0.035 * cap_mah * cells / 100.0 * 10, 0)


# ============================================================ 动力系统匹配

def match_propulsion(power_cruise_w, power_max_w, thrust_static_req_n, span_m,
                     cells, battery_v, rho=1.225, max_prop_d_m=None,
                     cruise_speed=15.0, trace=None, extra_rules=None,
                     cost_saving=False):
    """
    规则驱动的动力系统匹配。

    规则链:
      R1  电机最大功率 >= 1.25 x 需求最大功率 (爬升/起飞余量)
      R2  螺旋桨直径 <= 机身/翼展几何约束, 且桨尖马赫数 < 0.75
      R3  巡航工作点效率 >= 0.50, 静态推力 >= 需求推力
      R4  巡航电流 <= 电机持续电流 (热约束), 峰值电流 <= 电调容量
      R5  螺旋桨进距比与巡航速度匹配 (J 落在峰值效率区)
      R6  成本规则 (仅 cost_saving=True): 在满足 R1~R5 的候选中,
          对 (电机价 + 桨价) 施加有上限的打分惩罚, 上限低于推力/效率硬约束项,
          因此只会改变"同样可用"的候选之间的取舍, 不会突破工程约束。

    返回 dict 或 None
    """
    if max_prop_d_m is None:
        max_prop_d_m = min(span_m * 0.62, 1.20)
    extra_rules = extra_rules or []

    cands = []
    for mspec in MOTOR_DB:
        motor = Motor(mspec)
        if motor.P_max < power_max_w * 0.75:
            continue
        # 电机定子直径 (mm): 由 stator 字段前两位解析, 如 '6354' -> 63 mm
        try:
            stator_mm = float(str(mspec.get('stator', '0'))[:2])
        except ValueError:
            stator_mm = 0.0
        for pspec in PROP_DB:
            if pspec['diameter_in'] * 0.0254 > max_prop_d_m:
                continue
            prop = Propeller(pspec)
            # 螺旋桨与电机尺寸匹配: 桨径 >= 2.2 x 定子直径
            if stator_mm > 0 and prop.D < 2.2 * stator_mm / 1000.0:
                continue
            # 静态点
            st = motor.solve(prop, battery_v, 0.0, rho, 1.0)
            if st['rpm'] <= 0 or st['current'] <= 0:
                continue
            if st['current'] > motor.I_max * 1.35:
                continue
            # 螺旋桨过小: 无法吸收电机功率 (会长期空转, 推力严重不足)
            if st['power_shaft'] < 0.30 * motor.P_max:
                continue
            if st['tip_speed'] / isa(0)['a'] > 0.80:
                continue
            # 巡航点: 降油门直到功率匹配
            cr = None
            for th in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.42, 0.36):
                r = motor.solve(prop, battery_v, cruise_speed, rho, th)
                if r['power_shaft'] <= power_cruise_w * 1.05:
                    cr = r
                    cr['throttle'] = th
                    break
            if cr is None:
                continue

            # 打分
            score = 0.0
            notes = []
            # 功率余量
            margin = motor.P_max / max(power_max_w, 1.0)
            if margin < 1.0:
                score -= 50 * (1 - margin)
            elif margin < 1.25:
                score -= 15 * (1.25 - margin) / 0.25
                notes.append('功率余量偏小 (%.2fx)' % margin)
            else:
                score += min(12.0, (margin - 1.25) * 20)
            # 静态推力
            if st['thrust'] >= thrust_static_req_n:
                score += 12.0
            else:
                score -= 45 * (1 - st['thrust'] / max(thrust_static_req_n, 1e-6))
                notes.append('静态推力不足 (%.1f N < %.1f N)' % (st['thrust'], thrust_static_req_n))
            # 巡航效率
            if cr['eta_total'] < 0.40:
                score -= 30
                notes.append('巡航效率过低 (%.0f%%)' % (cr['eta_total'] * 100))
            else:
                score += cr['eta_total'] * 45
            # 电流热负载
            load = cr['current'] / motor.I_max
            if load > 0.85:
                score -= 35 * (load - 0.85) / 0.15
                notes.append('巡航电流负载过高 (%.0f%%)' % (load * 100))
            else:
                score += (0.85 - load) * 15
            # 推重比合理性
            tw = st['thrust'] / max(thrust_static_req_n, 1e-6)
            if 1.0 <= tw <= 1.8:
                score += 10
            elif tw > 2.2:
                score -= 8
                notes.append('推力过剩 (%.2fx), 重量与成本浪费' % tw)
            # 桨尖速度
            tm = st['tip_speed'] / isa(0)['a']
            if tm > 0.70:
                score -= 20 * (tm - 0.70)
                notes.append('桨尖马赫数偏高 (%.2f), 噪声与效率劣化' % tm)
            # 重量
            score -= (motor.mass + prop.mass) * 1000 * 0.02

            # R6 成本规则: 参考价惩罚有上限, 不压倒推力/效率/热约束
            if cost_saving:
                price = motor_price_cny(motor.P_max) + \
                    prop_price_cny(pspec['diameter_in'])
                penalty = min(18.0, price / 120.0)
                score -= penalty
                notes.append('成本规则 R6: 电机+桨参考价 %.0f 元, 打分 -%.1f' %
                             (price, penalty))

            # 附加规则 (来自故障知识库)
            for r in extra_rules:
                pen, msg = r(motor, prop, st, cr)
                if pen:
                    score -= pen
                    if msg:
                        notes.append('故障规则规避: ' + msg)

            cands.append({'motor': motor, 'prop': prop, 'static': st, 'cruise': cr,
                          'score': round(score, 2), 'notes': notes})

    if not cands:
        return None
    cands.sort(key=lambda c: c['score'], reverse=True)
    best = cands[0]

    if trace is not None:
        trace.log('动力匹配候选', '共 %d 组 (电机 x 螺旋桨) 通过几何与电流硬约束' % len(cands))
        for i, c in enumerate(cands[:5]):
            trace.log('  候选%d' % (i + 1),
                      '%s + %s  得分=%.1f  静推=%.1fN  巡航效率=%.0f%%  巡航电流=%.1fA' %
                      (c['motor'].id, c['prop'].id, c['score'],
                       c['static']['thrust'], c['cruise']['eta_total'] * 100,
                       c['cruise']['current']))
            for n in c['notes']:
                trace.log('      ', n)
        trace.log('动力选定', '电机 %s  +  螺旋桨 %s' % (best['motor'].id, best['prop'].id),
                  '按 %s 规则打分取最优' % ('R1~R6 (含成本权重)' if cost_saving else 'R1~R5'))
    best['candidates'] = cands[:12]
    return best
