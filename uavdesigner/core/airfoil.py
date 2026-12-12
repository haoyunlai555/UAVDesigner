# -*- coding: utf-8 -*-
"""
翼型几何生成 + 翼型气动数据库 + 翼型极曲线模型
================================================

本模块包含三部分:
1. 翼型几何生成器 —— NACA 四位数解析式 (精确) 与参数化重建式 (用于非 NACA 翼型)
2. 翼型气动数据库 —— 低雷诺数翼型实测特征值 (数据来源: UIUC 低速翼型数据库 /
   Abbott & von Doenhoff《Theory of Wing Sections》量级)
3. 极曲线模型 —— 附着流线性段 + 失速过渡段 + 平板分离流, 全部解析可追溯

【重要声明】
本模块不含任何 AI / 机器学习 / 神经网络。所有输出都是显式公式的计算结果。
"""

import math

# ============================================================ 几何生成


def _camber_line(x, m, p):
    """NACA 弯度线 yc"""
    if m == 0 or p == 0:
        return 0.0
    if x < p:
        return (m / (p * p)) * (2 * p * x - x * x)
    return (m / ((1 - p) ** 2)) * ((1 - 2 * p) + 2 * p * x - x * x)


def _camber_slope(x, m, p):
    if m == 0 or p == 0:
        return 0.0
    if x < p:
        return (2 * m / (p * p)) * (p - x)
    return (2 * m / ((1 - p) ** 2)) * (p - x)


def airfoil_coords(thickness=0.12, camber=0.0, camber_pos=0.4, le_factor=1.0,
                    reflex=0.0, n=40, closed_te=True):
    """
    生成翼型上下表面坐标 (无量纲, 弦长 = 1)。

    采用修正 NACA 四位数解析式:
        yt = 5t * ( a0*sqrt(x) - a1*x - a2*x^2 + a3*x^3 - a4*x^4 )
    其中 a0 乘以 le_factor 以调节前缘半径 (低雷诺数翼型前缘通常更钝)。

    参数
    ----
    thickness   : 相对厚度 t/c
    camber      : 最大相对弯度 m/c
    camber_pos  : 最大弯度位置 p/c
    le_factor   : 前缘半径系数 (1.0 = 标准 NACA)
    reflex      : 后缘上翘量 (用于飞翼/自稳定翼型)
    n           : 每侧采样点数
    closed_te   : True 使用闭合后缘系数

    返回
    ----
    (upper, lower) : 各为 n 个 (x, y) 元组, 从前缘到后缘
    """
    a0 = 0.2969 * le_factor
    a1 = 0.1260
    a2 = 0.3516
    a3 = 0.2843
    a4 = 0.1036 if closed_te else 0.1015

    upper, lower = [], []
    for i in range(n):
        # 余弦分布: 前缘加密
        beta = math.pi * i / (n - 1)
        x = 0.5 * (1 - math.cos(beta))

        yt = 5 * thickness * (a0 * math.sqrt(x) - a1 * x - a2 * x * x
                              + a3 * x ** 3 - a4 * x ** 4)
        yc = _camber_line(x, camber, camber_pos)
        dyc = _camber_slope(x, camber, camber_pos)

        if reflex != 0.0 and camber_pos < 1.0 and x > camber_pos:
            r = (x - camber_pos) / (1.0 - camber_pos)
            yc += reflex * r * r
            dyc += reflex * 2 * r / (1.0 - camber_pos)

        theta = math.atan(dyc)
        xu = x - yt * math.sin(theta)
        yu = yc + yt * math.cos(theta)
        xl = x + yt * math.sin(theta)
        yl = yc - yt * math.cos(theta)

        upper.append((xu, yu))
        lower.append((xl, yl))

    # 强制首尾点重合 (消除数值缝隙)
    upper[0] = (0.0, 0.0)
    lower[0] = (0.0, 0.0)
    upper[-1] = (1.0, upper[-1][1])
    lower[-1] = (1.0, lower[-1][1])
    if closed_te:
        te_y = 0.5 * (upper[-1][1] + lower[-1][1])
        upper[-1] = (1.0, te_y)
        lower[-1] = (1.0, te_y)
    return upper, lower


def airfoil_loop(upper, lower):
    """
    把上下表面拼成一条闭合轮廓 (用于放样成实体)。
    走向: 前缘 -> 上表面 -> 后缘 -> 下表面 -> 回到前缘
    """
    pts = list(upper) + list(reversed(lower[1:-1]))
    return pts


def section_area_centroid(loop):
    """用鞋带公式求闭合多边形面积与形心"""
    a = 0.0
    cx = 0.0
    cy = 0.0
    n = len(loop)
    for i in range(n):
        x0, y0 = loop[i]
        x1, y1 = loop[(i + 1) % n]
        cr = x0 * y1 - x1 * y0
        a += cr
        cx += (x0 + x1) * cr
        cy += (y0 + y1) * cr
    a *= 0.5
    if abs(a) < 1e-12:
        return 0.0, (0.0, 0.0)
    return abs(a), (cx / (6 * a), cy / (6 * a))


def thickness_at(upper, lower, x):
    """插值求弦向位置 x 处的上下表面 y 值与厚度"""
    def interp(curve, xx):
        for i in range(len(curve) - 1):
            x0, y0 = curve[i]
            x1, y1 = curve[i + 1]
            if x0 <= xx <= x1:
                if abs(x1 - x0) < 1e-12:
                    return y0
                t = (xx - x0) / (x1 - x0)
                return y0 + t * (y1 - y0)
        return curve[-1][1] if xx > curve[-1][0] else curve[0][1]
    yu = interp(upper, x)
    yl = interp(lower, x)
    return yu, yl, yu - yl


def truncate_loop(upper, lower, x0, x1):
    """
    截取翼型弦向 [x0, x1] 段, 返回新的闭合轮廓。
    用于把机翼切分为"主翼盒"与"舵面"。
    """
    def sample(curve, xx):
        for i in range(len(curve) - 1):
            xa, ya = curve[i]
            xb, yb = curve[i + 1]
            if xa <= xx <= xb:
                if abs(xb - xa) < 1e-12:
                    return ya
                t = (xx - xa) / (xb - xa)
                return ya + t * (yb - ya)
        return curve[-1][1] if xx > curve[-1][0] else curve[0][1]

    def slice_curve(curve, xa, xb, steps):
        out = []
        # 保留原始采样点
        for (x, y) in curve:
            if xa < x < xb:
                out.append((x, y))
        out.append((xa, sample(curve, xa)))
        out.append((xb, sample(curve, xb)))
        out.sort(key=lambda p: p[0])
        # 去重
        ded = [out[0]]
        for p in out[1:]:
            if abs(p[0] - ded[-1][0]) > 1e-9:
                ded.append(p)
        return ded

    if x0 <= 1e-9:
        up = [p for p in upper if p[0] <= x1] + [(x1, sample(upper, x1))]
        lo = [p for p in lower if p[0] <= x1] + [(x1, sample(lower, x1))]
    elif x1 >= 1 - 1e-9:
        up = [(x0, sample(upper, x0))] + [p for p in upper if p[0] > x0]
        lo = [(x0, sample(lower, x0))] + [p for p in lower if p[0] > x0]
    else:
        up = slice_curve(upper, x0, x1, 0)
        lo = slice_curve(lower, x0, x1, 0)

    # 统一采样数, 保证上下表面点数一致 (便于三角化)
    def resample(curve, k):
        xs = [p[0] for p in curve]
        xa, xb = xs[0], xs[-1]
        res = []
        for i in range(k):
            beta = math.pi * i / (k - 1)
            xx = xa + (xb - xa) * 0.5 * (1 - math.cos(beta))
            res.append((xx, sample(curve, xx)))
        return res

    k = max(8, min(30, len(up)))
    up = resample(up, k)
    lo = resample(lo, k)
    up[0] = (up[0][0], up[0][1])
    lo[0] = (up[0][0], lo[0][1])
    up[-1] = (up[-1][0], up[-1][1])
    lo[-1] = (lo[-1][0], lo[-1][1])
    return airfoil_loop(up, lo), up, lo


# ============================================================ 翼型数据库
# 字段说明
#   thickness/camber/camber_pos/le_factor/reflex : 几何参数
#   cl0        : 零迎角升力系数
#   cl_alpha   : 升力线斜率 (每度)
#   alpha_stall: 失速迎角 (度)
#   cl_max     : 最大升力系数
#   cd_min     : 最小型阻系数 (在 re_ref 下)
#   cl_cdmin   : 取得最小阻力时的升力系数
#   k_cd       : 极曲线二次项系数 CD = cd_min + k*(CL-cl_cdmin)^2
#   cm0        : 零升力矩系数 (四分之一弦)
#   cm_alpha   : 力矩斜率 (每度)
#   re_ref     : 数据参考雷诺数
#   re_valid   : 适用雷诺数范围
#   tags       : 用途标签 (规则匹配用)
#   notes      : 工程说明

AIRFOIL_DB = [
    # ------------------------------------------------ 对称翼型
    dict(id='NACA0009', name='NACA 0009', family='NACA',
         thickness=0.09, camber=0.0, camber_pos=0.4, le_factor=1.0, reflex=0.0,
         cl0=0.0, cl_alpha=0.104, alpha_stall=11.0, cl_max=1.05,
         cd_min=0.0070, cl_cdmin=0.0, k_cd=0.0160, cm0=0.0, cm_alpha=-0.0006,
         re_ref=200000, re_valid=[40000, 2000000],
         tags=['对称', '尾翼', '薄翼', '高速'],
         notes='薄对称翼型, 阻力低, 适合尾翼面与高速机翼; 失速升力较低。'),
    dict(id='NACA0012', name='NACA 0012', family='NACA',
         thickness=0.12, camber=0.0, camber_pos=0.4, le_factor=1.0, reflex=0.0,
         cl0=0.0, cl_alpha=0.106, alpha_stall=13.0, cl_max=1.28,
         cd_min=0.0078, cl_cdmin=0.0, k_cd=0.0140, cm0=0.0, cm_alpha=-0.0008,
         re_ref=200000, re_valid=[60000, 3000000],
         tags=['对称', '尾翼', '通用', '特技'],
         notes='最经典的对称翼型, 结构厚度充裕, 常用作平尾/垂尾与特技机主翼。'),
    dict(id='NACA0015', name='NACA 0015', family='NACA',
         thickness=0.15, camber=0.0, camber_pos=0.4, le_factor=1.0, reflex=0.0,
         cl0=0.0, cl_alpha=0.107, alpha_stall=14.0, cl_max=1.40,
         cd_min=0.0086, cl_cdmin=0.0, k_cd=0.0150, cm0=0.0, cm_alpha=-0.0010,
         re_ref=200000, re_valid=[80000, 3000000],
         tags=['对称', '尾翼', '厚翼', '低速'],
         notes='厚对称翼型, 低雷诺数下失速特性温和, 结构刚度高。'),
    dict(id='NACA0018', name='NACA 0018', family='NACA',
         thickness=0.18, camber=0.0, camber_pos=0.4, le_factor=1.0, reflex=0.0,
         cl0=0.0, cl_alpha=0.106, alpha_stall=15.0, cl_max=1.45,
         cd_min=0.0098, cl_cdmin=0.0, k_cd=0.0170, cm0=0.0, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[60000, 2000000],
         tags=['对称', '厚翼', '结构件', '低速'],
         notes='很厚的对称翼型, 适合需要走线/装电池的机翼与低雷诺数尾翼。'),

    # ------------------------------------------------ NACA 弯度翼型
    dict(id='NACA2309', name='NACA 2309', family='NACA',
         thickness=0.09, camber=0.018, camber_pos=0.15, le_factor=1.0, reflex=0.0,
         cl0=0.10, cl_alpha=0.106, alpha_stall=12.0, cl_max=1.20,
         cd_min=0.0068, cl_cdmin=0.25, k_cd=0.0120, cm0=-0.010, cm_alpha=-0.0008,
         re_ref=200000, re_valid=[80000, 3000000],
         tags=['薄翼', '高速', '低阻'],
         notes='前缘加载的五位数翼型, 巡航效率高, 失速较突然。'),
    dict(id='NACA2412', name='NACA 2412', family='NACA',
         thickness=0.12, camber=0.02, camber_pos=0.4, le_factor=1.0, reflex=0.0,
         cl0=0.25, cl_alpha=0.105, alpha_stall=14.0, cl_max=1.35,
         cd_min=0.0075, cl_cdmin=0.35, k_cd=0.0130, cm0=-0.052, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[60000, 3000000],
         tags=['通用', '低速', '滑翔', '经典'],
         notes='经典轻型飞机翼型, 升阻比均衡, 失速温和, 适合通用固定翼无人机。'),
    dict(id='NACA2414', name='NACA 2414', family='NACA',
         thickness=0.14, camber=0.02, camber_pos=0.4, le_factor=1.0, reflex=0.0,
         cl0=0.25, cl_alpha=0.106, alpha_stall=14.5, cl_max=1.40,
         cd_min=0.0082, cl_cdmin=0.35, k_cd=0.0135, cm0=-0.050, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[60000, 3000000],
         tags=['通用', '厚翼', '低速', '3D打印'],
         notes='比 2412 更厚, 结构余量大, 非常适合 3D 打印成型机翼。'),
    dict(id='NACA4412', name='NACA 4412', family='NACA',
         thickness=0.12, camber=0.04, camber_pos=0.4, le_factor=1.0, reflex=0.0,
         cl0=0.50, cl_alpha=0.105, alpha_stall=14.0, cl_max=1.45,
         cd_min=0.0076, cl_cdmin=0.55, k_cd=0.0135, cm0=-0.090, cm_alpha=-0.0014,
         re_ref=200000, re_valid=[60000, 3000000],
         tags=['高升力', '低速', '短距起降', '载重'],
         notes='大弯度翼型, 零迎角升力大, 适合短距起降与重载无人机, 俯仰力矩较大。'),
    dict(id='NACA4415', name='NACA 4415', family='NACA',
         thickness=0.15, camber=0.04, camber_pos=0.4, le_factor=1.0, reflex=0.0,
         cl0=0.50, cl_alpha=0.106, alpha_stall=14.5, cl_max=1.50,
         cd_min=0.0086, cl_cdmin=0.55, k_cd=0.0140, cm0=-0.088, cm_alpha=-0.0014,
         re_ref=200000, re_valid=[60000, 2000000],
         tags=['高升力', '厚翼', '短距起降', '载重', '3D打印'],
         notes='高升力厚翼型, 结构强度好, 适合大载重与低速长航时。'),
    dict(id='NACA6412', name='NACA 6412', family='NACA',
         thickness=0.12, camber=0.06, camber_pos=0.4, le_factor=1.0, reflex=0.0,
         cl0=0.75, cl_alpha=0.104, alpha_stall=13.0, cl_max=1.52,
         cd_min=0.0082, cl_cdmin=0.80, k_cd=0.0150, cm0=-0.130, cm_alpha=-0.0016,
         re_ref=200000, re_valid=[60000, 1500000],
         tags=['高升力', '超低速', '短距起降'],
         notes='极大弯度, 零迎角升力很高, 仅适合极低速起降, 配平力矩负担大。'),

    # ------------------------------------------------ 低雷诺数专用翼型 (Selig / UIUC)
    dict(id='S3021', name='Selig S3021', family='Selig',
         thickness=0.21, camber=0.041, camber_pos=0.30, le_factor=1.30, reflex=0.0,
         cl0=0.45, cl_alpha=0.102, alpha_stall=13.0, cl_max=1.42,
         cd_min=0.0098, cl_cdmin=0.50, k_cd=0.0130, cm0=-0.085, cm_alpha=-0.0015,
         re_ref=200000, re_valid=[50000, 700000],
         tags=['低雷诺数', '高升力', '滑翔', '厚翼', '3D打印'],
         notes='低雷诺数高升力翼型, 厚度 21% 极易 3D 打印, 升阻比优异, 适合小型滑翔无人机。'),
    dict(id='S8036', name='Selig S8036', family='Selig',
         thickness=0.16, camber=0.030, camber_pos=0.30, le_factor=1.20, reflex=0.0,
         cl0=0.35, cl_alpha=0.103, alpha_stall=13.0, cl_max=1.38,
         cd_min=0.0085, cl_cdmin=0.45, k_cd=0.0125, cm0=-0.060, cm_alpha=-0.0013,
         re_ref=200000, re_valid=[60000, 800000],
         tags=['低雷诺数', '滑翔', '长航时', '3D打印'],
         notes='低雷诺数长航时翼型, 巡航升阻比高, 厚度适中便于打印。'),
    dict(id='MH32', name='Martin Hepperle MH32', family='MH',
         thickness=0.10, camber=0.023, camber_pos=0.30, le_factor=1.10, reflex=0.0,
         cl0=0.30, cl_alpha=0.104, alpha_stall=13.0, cl_max=1.25,
         cd_min=0.0070, cl_cdmin=0.40, k_cd=0.0115, cm0=-0.055, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[60000, 800000],
         tags=['低雷诺数', '高速', '竞速', 'FPV'],
         notes='MH 系列低阻翼型, 适合高速穿越机与 FPV 固定翼。'),
    dict(id='MH45', name='Martin Hepperle MH45', family='MH',
         thickness=0.115, camber=0.028, camber_pos=0.30, le_factor=1.12, reflex=0.0,
         cl0=0.36, cl_alpha=0.104, alpha_stall=13.5, cl_max=1.30,
         cd_min=0.0072, cl_cdmin=0.45, k_cd=0.0118, cm0=-0.062, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[60000, 800000],
         tags=['低雷诺数', '长航时', '滑翔'],
         notes='低雷诺数巡航翼型, 升阻比优秀, 适合长航时测绘无人机。'),
    dict(id='MH60', name='Martin Hepperle MH60', family='MH',
         thickness=0.105, camber=0.022, camber_pos=0.30, le_factor=1.10, reflex=0.012,
         cl0=0.26, cl_alpha=0.103, alpha_stall=12.5, cl_max=1.20,
         cd_min=0.0072, cl_cdmin=0.35, k_cd=0.0120, cm0=-0.010, cm_alpha=-0.0008,
         re_ref=200000, re_valid=[60000, 700000],
         tags=['低雷诺数', '飞翼', '自稳定', 'FPV'],
         notes='带后缘反弯的飞翼翼型, 力矩接近零, 适合无尾飞翼布局。'),
    dict(id='MH91', name='Martin Hepperle MH91', family='MH',
         thickness=0.095, camber=0.020, camber_pos=0.30, le_factor=1.08, reflex=0.016,
         cl0=0.22, cl_alpha=0.102, alpha_stall=12.0, cl_max=1.15,
         cd_min=0.0074, cl_cdmin=0.30, k_cd=0.0125, cm0=0.004, cm_alpha=-0.0006,
         re_ref=200000, re_valid=[60000, 700000],
         tags=['低雷诺数', '飞翼', '自稳定', 'FPV', '高速'],
         notes='反弯更强的飞翼翼型, 自稳定特性好, 适合后掠飞翼。'),
    dict(id='SD7037', name='Selig-Donovan SD7037', family='SD',
         thickness=0.101, camber=0.030, camber_pos=0.30, le_factor=1.12, reflex=0.0,
         cl0=0.38, cl_alpha=0.104, alpha_stall=13.5, cl_max=1.30,
         cd_min=0.0065, cl_cdmin=0.45, k_cd=0.0110, cm0=-0.068, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[60000, 900000],
         tags=['低雷诺数', '长航时', '滑翔', '高升阻比'],
         notes='低雷诺数下升阻比极优的翼型, 是长航时滑翔无人机的首选之一。'),
    dict(id='SD7038', name='Selig-Donovan SD7038', family='SD',
         thickness=0.108, camber=0.032, camber_pos=0.30, le_factor=1.14, reflex=0.0,
         cl0=0.40, cl_alpha=0.104, alpha_stall=13.5, cl_max=1.33,
         cd_min=0.0067, cl_cdmin=0.48, k_cd=0.0112, cm0=-0.070, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[60000, 900000],
         tags=['低雷诺数', '长航时', '滑翔', '高升阻比', '3D打印'],
         notes='SD7037 的加厚版本, 略微牺牲升阻比换取结构余量。'),
    dict(id='SD7062', name='Selig-Donovan SD7062', family='SD',
         thickness=0.120, camber=0.030, camber_pos=0.30, le_factor=1.15, reflex=0.0,
         cl0=0.37, cl_alpha=0.104, alpha_stall=14.0, cl_max=1.34,
         cd_min=0.0070, cl_cdmin=0.45, k_cd=0.0115, cm0=-0.066, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[60000, 900000],
         tags=['低雷诺数', '长航时', '滑翔', '3D打印'],
         notes='12% 厚度低雷诺数翼型, 兼顾升阻比与 3D 打印结构强度。'),
    dict(id='RG15', name='Rolf Girkeler RG15', family='RG',
         thickness=0.090, camber=0.026, camber_pos=0.30, le_factor=1.08, reflex=0.0,
         cl0=0.33, cl_alpha=0.104, alpha_stall=12.5, cl_max=1.25,
         cd_min=0.0068, cl_cdmin=0.40, k_cd=0.0112, cm0=-0.058, cm_alpha=-0.0011,
         re_ref=200000, re_valid=[80000, 1000000],
         tags=['低雷诺数', '高速', '竞速', 'FPV'],
         notes='低阻薄翼型, 适合高速巡航与竞速无人机。'),
    dict(id='AG35', name='Gopalarathnam AG35', family='AG',
         thickness=0.095, camber=0.026, camber_pos=0.30, le_factor=1.10, reflex=0.0,
         cl0=0.33, cl_alpha=0.104, alpha_stall=12.5, cl_max=1.22,
         cd_min=0.0065, cl_cdmin=0.40, k_cd=0.0110, cm0=-0.060, cm_alpha=-0.0011,
         re_ref=200000, re_valid=[80000, 1000000],
         tags=['低雷诺数', '高速', '长航时'],
         notes='Gopalarathnam 系列低雷诺数翼型, 高速下阻力低。'),
    dict(id='E387', name='Eppler E387', family='Eppler',
         thickness=0.091, camber=0.038, camber_pos=0.30, le_factor=1.12, reflex=0.0,
         cl0=0.48, cl_alpha=0.104, alpha_stall=13.0, cl_max=1.30,
         cd_min=0.0066, cl_cdmin=0.55, k_cd=0.0112, cm0=-0.082, cm_alpha=-0.0013,
         re_ref=200000, re_valid=[70000, 1000000],
         tags=['低雷诺数', '滑翔', '高升力', '长航时'],
         notes='滑翔机常用翼型, 低雷诺数下升阻比高, 零迎角升力较大。'),
    dict(id='E423', name='Eppler E423', family='Eppler',
         thickness=0.130, camber=0.036, camber_pos=0.30, le_factor=1.18, reflex=0.0,
         cl0=0.45, cl_alpha=0.104, alpha_stall=14.0, cl_max=1.40,
         cd_min=0.0076, cl_cdmin=0.55, k_cd=0.0120, cm0=-0.075, cm_alpha=-0.0013,
         re_ref=200000, re_valid=[60000, 900000],
         tags=['低雷诺数', '滑翔', '厚翼', '3D打印', '载重'],
         notes='13% 厚度滑翔翼型, 结构余量大, 适合打印件与中型长航时无人机。'),
    dict(id='HT12', name='Hepperle HT12', family='HT',
         thickness=0.120, camber=0.030, camber_pos=0.30, le_factor=1.15, reflex=0.0,
         cl0=0.38, cl_alpha=0.104, alpha_stall=13.5, cl_max=1.32,
         cd_min=0.0072, cl_cdmin=0.45, k_cd=0.0118, cm0=-0.064, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[60000, 900000],
         tags=['低雷诺数', '通用', '长航时', '3D打印'],
         notes='12% 厚度通用低雷诺数翼型, 综合性能均衡。'),
    dict(id='CLARKY', name='Clark Y', family='经典',
         thickness=0.117, camber=0.034, camber_pos=0.30, le_factor=1.20, reflex=0.0,
         cl0=0.42, cl_alpha=0.104, alpha_stall=14.0, cl_max=1.32,
         cd_min=0.0075, cl_cdmin=0.50, k_cd=0.0125, cm0=-0.062, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[50000, 1500000],
         tags=['经典', '通用', '低速', '平底', '3D打印'],
         notes='经典平底翼型, 下表面平坦, 极易 3D 打印 (可平放打印), 综合性能良好。'),
    dict(id='GOE529', name='Göttingen GOE 529', family='GOE',
         thickness=0.100, camber=0.032, camber_pos=0.30, le_factor=1.10, reflex=0.0,
         cl0=0.40, cl_alpha=0.104, alpha_stall=13.0, cl_max=1.28,
         cd_min=0.0070, cl_cdmin=0.45, k_cd=0.0118, cm0=-0.070, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[70000, 1000000],
         tags=['低雷诺数', '滑翔', '长航时'],
         notes='哥廷根系列滑翔翼型, 低雷诺数性能稳定。'),
    dict(id='S1223', name='Selig S1223', family='Selig',
         thickness=0.121, camber=0.081, camber_pos=0.30, le_factor=1.35, reflex=0.0,
         cl0=0.95, cl_alpha=0.100, alpha_stall=12.0, cl_max=1.90,
         cd_min=0.0118, cl_cdmin=1.00, k_cd=0.0180, cm0=-0.240, cm_alpha=-0.0022,
         re_ref=200000, re_valid=[100000, 600000],
         tags=['超高升力', '超低速', '短距起降', '特种'],
         notes='超高升力翼型 (CLmax 可达 1.9), 用于极短距起降; 俯仰力矩极大, 需大平尾配平, 巡航效率低。'),
    dict(id='NACA6409R', name='NACA 6409 改 (反弯)', family='NACA',
         thickness=0.09, camber=0.035, camber_pos=0.40, le_factor=1.05, reflex=0.020,
         cl0=0.40, cl_alpha=0.103, alpha_stall=12.0, cl_max=1.18,
         cd_min=0.0074, cl_cdmin=0.45, k_cd=0.0125, cm0=-0.020, cm_alpha=-0.0008,
         re_ref=200000, re_valid=[60000, 800000],
         tags=['飞翼', '自稳定', '低雷诺数'],
         notes='带反弯的 NACA 翼型, 力矩较小, 适合飞翼布局。'),
    dict(id='PW51', name='PW51 (Platz-Whal)', family='PW',
         thickness=0.110, camber=0.030, camber_pos=0.30, le_factor=1.15, reflex=0.0,
         cl0=0.38, cl_alpha=0.104, alpha_stall=13.5, cl_max=1.33,
         cd_min=0.0069, cl_cdmin=0.45, k_cd=0.0115, cm0=-0.065, cm_alpha=-0.0012,
         re_ref=200000, re_valid=[60000, 900000],
         tags=['低雷诺数', '长航时', '滑翔', '3D打印'],
         notes='Platz/Whal 系列低雷诺数翼型, 巡航效率高。'),
    dict(id='NACA2415', name='NACA 2415', family='NACA',
         thickness=0.15, camber=0.02, camber_pos=0.4, le_factor=1.0, reflex=0.0,
         cl0=0.25, cl_alpha=0.106, alpha_stall=15.0, cl_max=1.42,
         cd_min=0.0088, cl_cdmin=0.35, k_cd=0.0140, cm0=-0.050, cm_alpha=-0.0013,
         re_ref=200000, re_valid=[50000, 2000000],
         tags=['通用', '厚翼', '低速', '3D打印', '载重'],
         notes='15% 厚度弯度翼型, 结构刚度好, 低雷诺数失速温和, 适合打印的大型无人机。'),
    dict(id='NACA4418', name='NACA 4418', family='NACA',
         thickness=0.18, camber=0.04, camber_pos=0.4, le_factor=1.05, reflex=0.0,
         cl0=0.50, cl_alpha=0.106, alpha_stall=15.5, cl_max=1.55,
         cd_min=0.0098, cl_cdmin=0.55, k_cd=0.0150, cm0=-0.086, cm_alpha=-0.0015,
         re_ref=200000, re_valid=[50000, 1500000],
         tags=['高升力', '厚翼', '载重', '短距起降', '3D打印'],
         notes='18% 厚度大弯度翼型, 专为大型重载无人机与低雷诺数条件设计, 结构刚性极高。'),
]

_AIRFOIL_INDEX = {a['id']: a for a in AIRFOIL_DB}


def get_airfoil(aid):
    """按 id 取翼型数据, 找不到返回 None"""
    return _AIRFOIL_INDEX.get(aid)


def list_airfoils():
    return list(AIRFOIL_DB)


# ============================================================ 极曲线模型

class AirfoilPolar:
    """
    翼型极曲线解析模型。

    升力线: 附着流线性段 -> 失速过渡段 (三次 Hermite) -> 平板分离流
    阻力线: 型阻抛物线 + 失速后平板阻力
    力矩线: 线性 + 失速后低头

    雷诺数修正 (低雷诺数下型阻上升、失速升力下降):
        cd_min(Re) = cd_min_ref * (Re_ref/Re)^0.35      (Re < Re_ref)
        cl_max(Re) = cl_max_ref * (Re/Re_ref)^0.12      (Re < Re_ref)
    """

    def __init__(self, spec, re=200000.0):
        self.spec = spec
        self.re = max(re, 20000.0)
        s = spec
        self.t = s['thickness']
        self.cl0 = s['cl0']
        self.cla = s['cl_alpha']
        self.a_stall = s['alpha_stall']
        self.cm0 = s['cm0']
        self.cma = s['cm_alpha']
        self.re_ref = s['re_ref']

        # ---- 雷诺数修正
        if self.re < self.re_ref:
            r = self.re / self.re_ref
            self.cd_min = s['cd_min'] * (self.re_ref / self.re) ** 0.35
            self.cl_max = s['cl_max'] * r ** 0.12
            self.a_stall = s['alpha_stall'] - 1.5 * (1 - r)
        else:
            r = self.re / self.re_ref
            self.cd_min = s['cd_min'] * max(0.82, r ** -0.06)
            self.cl_max = min(s['cl_max'] * 1.10, s['cl_max'] * r ** 0.04)
            self.a_stall = s['alpha_stall']

        self.k_cd = s['k_cd']
        self.cl_cdmin = s['cl_cdmin']
        self.a0 = -self.cl0 / self.cla if self.cla else 0.0   # 零升迎角

        # 附着流线性段终点
        self.a_lin = self.a_stall - 5.0
        self.cl_lin = self.cl0 + self.cla * self.a_lin
        if self.cl_lin > self.cl_max:
            self.a_lin = (self.cl_max - 0.02 - self.cl0) / self.cla
            self.cl_lin = self.cl0 + self.cla * self.a_lin

        # 负失速
        self.a_neg = 2 * self.a0 + 8.0 - self.a_stall
        self.cl_min = max(-1.0, self.cl0 + self.cla * self.a_neg * 0.85)

    # ---------------------------------------------------------- 升力
    def _cl_attached(self, alpha):
        if alpha <= self.a_lin:
            return self.cl0 + self.cla * alpha
        d = self.a_stall - self.a_lin
        if d <= 1e-6:
            return self.cl_max
        t = min(1.0, (alpha - self.a_lin) / d)
        h00 = 2 * t ** 3 - 3 * t ** 2 + 1
        h10 = t ** 3 - 2 * t ** 2 + t
        h01 = -2 * t ** 3 + 3 * t ** 2
        return h00 * self.cl_lin + h10 * d * self.cla + h01 * self.cl_max

    @staticmethod
    def _sigmoid(x, x0, delta=2.2):
        z = (x - x0) / delta
        if z > 40:
            return 1.0
        if z < -40:
            return 0.0
        return 1.0 / (1.0 + math.exp(-z))

    def cl(self, alpha_deg):
        """升力系数, alpha 单位: 度"""
        a = alpha_deg
        cl_att = self._cl_attached(a)
        # 平板分离流: 法向力 ~ 2 sin(a) cos(a)
        ar = math.radians(a)
        cl_fp = 0.95 * 2 * math.sin(ar) * math.cos(ar)
        if a > self.a_neg:
            sig = self._sigmoid(a, self.a_stall)
        else:
            sig = self._sigmoid(-a, -self.a_neg)
        return (1 - sig) * cl_att + sig * cl_fp

    # ---------------------------------------------------------- 阻力
    def cd(self, alpha_deg):
        """型阻系数"""
        a = alpha_deg
        cl_att = self._cl_attached(a)
        cd_att = self.cd_min + self.k_cd * (cl_att - self.cl_cdmin) ** 2
        ar = math.radians(a)
        cd_fp = self.cd_min + 1.90 * math.sin(ar) ** 2
        if a > self.a_neg:
            sig = self._sigmoid(a, self.a_stall)
        else:
            sig = self._sigmoid(-a, -self.a_neg)
        return (1 - sig) * cd_att + sig * cd_fp

    def cm(self, alpha_deg):
        """四分之一弦力矩系数"""
        a = alpha_deg
        cm_att = self.cm0 + self.cma * (a - self.a0)
        if a > self.a_neg:
            sig = self._sigmoid(a, self.a_stall)
        else:
            sig = self._sigmoid(-a, -self.a_neg)
        cm_fp = -0.28 if a > 0 else 0.10
        return (1 - sig) * cm_att + sig * cm_fp

    # ---------------------------------------------------------- 派生量
    def ld_max(self):
        """最大升阻比与对应升力系数"""
        best, best_cl = 0.0, 0.0
        a = self.a0
        while a < self.a_stall:
            c = self.cl(a)
            d = self.cd(a)
            if d > 0 and c > 0:
                v = c / d
                if v > best:
                    best, best_cl = v, c
            a += 0.25
        return best, best_cl

    def cl_at_cd_min(self):
        return self.cl_cdmin

    def cd_at(self, alpha_deg):
        return self.cd(alpha_deg)

    def alpha_for_cl(self, cl_target):
        """求达到给定升力系数的迎角 (附着流区, 牛顿迭代)"""
        lo, hi = self.a0, self.a_lin
        if cl_target <= self.cl0 + self.cla * lo:
            return lo
        if cl_target >= self._cl_attached(hi):
            return hi
        for _ in range(40):
            mid = 0.5 * (lo + hi)
            if self._cl_attached(mid) < cl_target:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def polar_table(self, a0=-6.0, a1=22.0, step=1.0):
        """输出极曲线数据表"""
        rows = []
        a = a0
        while a <= a1 + 1e-9:
            c = self.cl(a)
            d = self.cd(a)
            rows.append({'alpha': a, 'cl': c, 'cd': d, 'cm': self.cm(a),
                         'ld': c / d if d > 1e-9 else 0.0})
            a += step
        return rows


# ============================================================ 三维修正

def lift_slope_3d(cl_alpha_2d_per_deg, aspect_ratio, e=0.85):
    """
    有限翼展升力线斜率修正 (Helmbold 公式, 低展弦比适用)。
    返回每度值。
    """
    a2d = cl_alpha_2d_per_deg * math.pi / 180.0     # 转 1/rad
    ar = max(aspect_ratio, 0.5)
    a3d = a2d / (1.0 + a2d / (math.pi * ar * e) + 2.0 / (math.pi * ar * e) * 0.0)
    # Helmbold: a = a0 / (sqrt(1 + (a0/(pi*AR))^2) + a0/(pi*AR))
    ratio = a2d / (math.pi * ar)
    a3d = a2d / (math.sqrt(1.0 + ratio * ratio) + ratio)
    return a3d * 180.0 / math.pi


def induced_drag(cl, aspect_ratio, e=0.85):
    """诱导阻力系数 CDi = CL^2 / (pi * AR * e)"""
    if aspect_ratio <= 0:
        return 0.0
    return cl * cl / (math.pi * aspect_ratio * max(e, 0.1))


def oswald_efficiency(aspect_ratio, cd0, fuselage_width=0.0, span=1.0, sweep_deg=0.0):
    """
    奥斯瓦尔德效率因子 e 的经验估算 (多项式拟合, 公开经验式量级)。
        e = 1.78*(1 - 0.045*AR^0.68) - 0.64
    并对机身干扰与后掠做修正。
    """
    ar = max(aspect_ratio, 1.0)
    e = 1.78 * (1.0 - 0.045 * ar ** 0.68) - 0.64
    e = max(0.35, min(e, 0.95))
    if span > 0 and fuselage_width > 0:
        e *= (1.0 - 0.5 * min(0.35, fuselage_width / span))
    if sweep_deg:
        e *= (1.0 - 0.0012 * abs(sweep_deg))
    return max(0.30, min(e, 0.95))


# ============================================================ 翼型选择规则

# 规则库: 每条规则 (权重, 条件函数, 说明)
def select_airfoil(req, trace=None):
    """
    基于规则的翼型选择。

    req 字段:
        re          : 设计雷诺数
        cl_cruise   : 巡航升力系数
        cl_max_need : 需要的最大升力系数 (失速约束)
        config      : 'conventional' | 'flyingwing' | 'canard'
        surface     : 'wing' | 'htail' | 'vtail'
        min_thickness: 结构要求的最小相对厚度 (3D 打印/走线)
        priority    : 'endurance' | 'speed' | 'payload' | 'stol' | 'general'
    返回 (airfoil_spec, 得分明细列表)
    """
    re = req.get('re', 200000.0)
    config = req.get('config', 'conventional')
    surface = req.get('surface', 'wing')
    priority = req.get('priority', 'general')
    cl_max_need = req.get('cl_max_need', 1.2)
    cl_cruise = req.get('cl_cruise', 0.5)
    min_thk = req.get('min_thickness', 0.09)

    scored = []
    for spec in AIRFOIL_DB:
        if surface in ('htail', 'vtail'):
            # 尾翼: 优先对称翼型
            if '对称' not in spec['tags'] and '飞翼' not in spec['tags']:
                continue
        if config == 'flyingwing' and surface == 'wing':
            if '飞翼' not in spec['tags'] and '自稳定' not in spec['tags']:
                continue
        if config == 'canard' and surface == 'wing':
            if spec['cm0'] < -0.08:
                continue

        # 雷诺数适用性
        lo, hi = spec['re_valid']
        if re < lo * 0.7 or re > hi * 1.5:
            continue

        polar = AirfoilPolar(spec, re)
        score = 100.0
        notes = []

        # 1) 失速升力余量
        margin = polar.cl_max - cl_max_need
        if margin < 0:
            score -= 60 + 40 * abs(margin)
            notes.append('失速升力不足 (余量 %.2f)' % margin)
        else:
            score += min(18.0, margin * 25.0)
            notes.append('失速升力余量 %.2f' % margin)

        # 2) 巡航点升阻比
        a_cr = polar.alpha_for_cl(cl_cruise)
        cd_cr = polar.cd(a_cr)
        ld_cr = cl_cruise / cd_cr if cd_cr > 0 else 0
        score += min(30.0, ld_cr * 1.4)
        notes.append('巡航 L/D %.1f @CL=%.2f' % (ld_cr, cl_cruise))

        # 3) 厚度结构约束
        if spec['thickness'] < min_thk:
            score -= 40 * (min_thk - spec['thickness']) / min_thk
            notes.append('厚度不足 (%.1f%% < %.1f%%)' % (spec['thickness'] * 100, min_thk * 100))
        else:
            score += min(10.0, (spec['thickness'] - min_thk) * 60)
            notes.append('厚度 %.1f%% 满足结构' % (spec['thickness'] * 100))

        # 4) 用途优先级
        tag_bonus = {
            'endurance': (['长航时', '滑翔', '高升阻比', '低雷诺数'], 14.0),
            'speed': (['高速', '低阻', '竞速', '薄翼'], 14.0),
            'payload': (['载重', '厚翼', '高升力', '3D打印'], 14.0),
            'stol': (['短距起降', '高升力', '超高升力'], 16.0),
            'general': (['通用', '经典', '3D打印'], 10.0),
        }.get(priority, (['通用'], 8.0))
        hit = [t for t in tag_bonus[0] if t in spec['tags']]
        if hit:
            score += tag_bonus[1] * min(1.0, len(hit) / 2.0)
            notes.append('匹配优先级标签: ' + '/'.join(hit))

        # 5) 雷诺数匹配度
        if lo <= re <= hi:
            score += 6.0
        else:
            score -= 8.0
            notes.append('超出推荐雷诺数范围')

        # 6) 失速温和性 (厚翼 + 大失速迎角 = 温和)
        score += min(6.0, (spec['alpha_stall'] - 11.0) * 1.5)

        # 7) 俯仰力矩惩罚 (配平平尾负担)
        if surface == 'wing':
            score -= min(12.0, abs(spec['cm0']) * 45)
            if abs(spec['cm0']) > 0.15:
                notes.append('力矩系数大 (Cm0=%.3f), 需较大平尾' % spec['cm0'])

        scored.append({'spec': spec, 'score': round(score, 2), 'notes': notes,
                       'ld_cruise': round(ld_cr, 2), 'cl_max_re': round(polar.cl_max, 3),
                       'cd_min_re': round(polar.cd_min, 5)})

    scored.sort(key=lambda d: d['score'], reverse=True)
    if trace is not None and scored:
        trace.log('翼型选择', '按规则打分, 候选 %d 个' % len(scored))
        for i, s in enumerate(scored[:6]):
            trace.log('  候选%d' % (i + 1),
                      '%s  得分=%.1f  %s' % (s['spec']['name'], s['score'], '; '.join(s['notes'])))
        trace.log('翼型选定', '%s —— %s' % (scored[0]['spec']['name'],
                                             scored[0]['spec']['notes']))
    return (scored[0]['spec'] if scored else AIRFOIL_DB[6]), scored
