# -*- coding: utf-8 -*-
"""
国际标准大气模型 (ISA) 与基础物理常数
======================================
所有公式均为公开的标准大气推导式，不含任何经验性猜测。
参考: ICAO Doc 7488 / ISO 2533
"""

import math

# ---------------------------------------------------------------- 物理常数
G0 = 9.80665          # 重力加速度 m/s^2
R_AIR = 287.05287     # 干空气气体常数 J/(kg.K)
GAMMA = 1.4           # 比热比
T0 = 288.15           # 海平面标准温度 K
P0 = 101325.0         # 海平面标准压力 Pa
RHO0 = 1.225          # 海平面标准密度 kg/m^3
MU0 = 1.7894e-5       # 海平面动力粘度 Pa.s
SUTHERLAND_T = 110.4  # Sutherland 常数 K


def isa(alt_m=0.0):
    """
    计算给定高度的国际标准大气参数。

    参数
    ----
    alt_m : float  几何高度 (m), 有效范围 -500 ~ 20000 m

    返回
    ----
    dict: T (K), p (Pa), rho (kg/m3), mu (Pa.s), a (m/s), sigma (密度比)
    """
    h = max(-500.0, min(float(alt_m), 20000.0))

    if h < 11000.0:                       # 对流层
        lapse = 0.0065
        T = T0 - lapse * h
        p = P0 * (T / T0) ** (G0 / (R_AIR * lapse))
    elif h < 20000.0:                     # 平流层下部 (等温)
        T = 216.65
        p11 = P0 * (216.65 / T0) ** (G0 / (R_AIR * 0.0065))
        p = p11 * math.exp(-G0 * (h - 11000.0) / (R_AIR * T))
    else:                                 # 平流层上部
        lapse = -0.001
        T = 216.65 - lapse * (h - 20000.0)
        p20 = P0 * (216.65 / T0) ** (G0 / (R_AIR * 0.0065)) * \
            math.exp(-G0 * 9000.0 / (R_AIR * 216.65))
        p = p20 * (T / 216.65) ** (-G0 / (R_AIR * lapse))

    rho = p / (R_AIR * T)
    # Sutherland 粘度公式
    mu = 1.458e-6 * T ** 1.5 / (T + SUTHERLAND_T)
    a = math.sqrt(GAMMA * R_AIR * T)

    return {
        'T': T,
        'p': p,
        'rho': rho,
        'mu': mu,
        'a': a,
        'sigma': rho / RHO0,
        'alt': h,
    }


def reynolds(rho, V, L, mu):
    """雷诺数 Re = rho * V * L / mu"""
    if mu <= 0 or L <= 0 or V <= 0:
        return 0.0
    return rho * V * L / mu


def dynamic_pressure(rho, V):
    """动压 q = 0.5 * rho * V^2  (Pa)"""
    return 0.5 * rho * V * V


def speed_of_sound(alt_m=0.0):
    return isa(alt_m)['a']


def density(alt_m=0.0):
    return isa(alt_m)['rho']


def density_ratio(alt_m=0.0):
    """密度比 sigma, 用于螺旋桨/发动机高度修正"""
    return isa(alt_m)['sigma']


def airspeed_from_mach(mach, alt_m=0.0):
    return mach * isa(alt_m)['a']


def tas_from_ias(ias, alt_m=0.0):
    """指示空速 -> 真空速 (忽略压缩性)"""
    return ias / math.sqrt(max(density_ratio(alt_m), 1e-6))


def ias_from_tas(tas, alt_m=0.0):
    """真空速 -> 指示空速"""
    return tas * math.sqrt(max(density_ratio(alt_m), 1e-6))
