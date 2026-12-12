# -*- coding: utf-8 -*-
"""
整机气动 / 性能 / 稳定性 / 结构计算
====================================
全部为公开的工程公式, 逐条注明依据。

【阻力】部件分解法 (Raymer / Hoerner):
    CD0 = sum( Cf_i * FF_i * S_wet_i ) / S_ref  *  k_interference
【诱导阻力】CDi = CL^2 / (pi * AR * e)
【性能】P_req = D * V;  RC = (P_avail - P_req)/W
【稳定性】中性点 x_np = x_ac + V_h * (a_h/a_w) * (1 - dε/dα)
【结构】悬臂梁根部弯矩 M = 0.9 * n * W * b / 8
"""

import math
from .atmosphere import isa
from .airfoil import AirfoilPolar, lift_slope_3d, induced_drag, oswald_efficiency


# ============================================================ 摩擦阻力
def skin_friction_coefficient(Re, roughness_factor=1.0):
    """
    蒙皮摩擦阻力系数 (层流-湍流混合边界层)。
        层流:   Cf = 1.328 / sqrt(Re)
        湍流:   Cf = 0.455 / (log10 Re)^2.58
        过渡区按对数雷诺数线性混合
    roughness_factor: 表面粗糙度修正 (3D 打印表面通常取 1.30~1.60)
    """
    if Re <= 0:
        return 0.0
    Re = max(Re, 1000.0)
    cf_lam = 1.328 / math.sqrt(Re)
    cf_turb = 0.455 / (math.log10(Re)) ** 2.58
    lo, hi = math.log10(1.0e5), math.log10(5.0e5)
    w = (math.log10(Re) - lo) / (hi - lo)
    w = max(0.0, min(1.0, w))
    return ((1 - w) * cf_lam + w * cf_turb) * roughness_factor


def form_factor_wing(tc):
    """机翼/尾翼形状因子 FF = 1 + 2.7*(t/c) + 100*(t/c)^4   (Raymer)"""
    return 1.0 + 2.7 * tc + 100.0 * tc ** 4


def form_factor_fuselage(fineness):
    """机身形状因子 FF = 1 + 60/f^3  (f 为长细比)  + 尾部上翘修正"""
    f = max(fineness, 1.5)
    return 1.0 + 60.0 / (f ** 3) + 0.5 / f


# ============================================================ 阻力分解
def parasite_drag_breakdown(geom, V, rho, mu, roughness=1.35, trace=None):
    """
    部件分解法计算零升阻力系数 CD0。

    geom 字段 (SI 单位):
        S_ref      参考面积 (m^2)
        span       翼展 (m)
        tc_wing    机翼相对厚度
        tc_tail    尾翼相对厚度
        S_wet_wing 机翼湿面积 (m^2)   —— 缺省按 2*S*(1+0.2*tc)
        S_wet_htail, S_wet_vtail, S_wet_fus, S_wet_misc
        fus_len, fus_diam
        mac        平均气动弦长 (m)
        tail_chord 尾翼特征弦长 (m)
    """
    S = geom['S_ref']
    b = geom['span']
    mac = geom.get('mac', S / b)
    tc_w = geom.get('tc_wing', 0.12)
    tc_t = geom.get('tc_tail', 0.10)

    # ---- 特征雷诺数
    Re_w = rho * V * mac / mu
    Re_f = rho * V * geom.get('fus_len', mac * 4) / mu
    Re_t = rho * V * geom.get('tail_chord', mac * 0.6) / mu

    # ---- 湿面积
    Sw_w = geom.get('S_wet_wing') or 2.0 * S * (1.0 + 0.2 * tc_w)
    Sw_h = geom.get('S_wet_htail') or 2.0 * geom.get('S_htail', 0.18 * S) * 1.15
    Sw_v = geom.get('S_wet_vtail') or 2.0 * geom.get('S_vtail', 0.10 * S) * 1.15
    L_f = geom.get('fus_len', mac * 4)
    d_f = geom.get('fus_diam', mac * 0.7)
    f_ratio = L_f / d_f if d_f > 0 else 6.0
    Sw_f = geom.get('S_wet_fus') or math.pi * d_f * L_f * (1.0 - 2.0 / max(f_ratio, 3.0))
    Sw_m = geom.get('S_wet_misc') or 0.06 * (Sw_w + Sw_f)

    # ---- 摩擦系数
    cf_w = skin_friction_coefficient(Re_w, roughness)
    cf_f = skin_friction_coefficient(Re_f, roughness)
    cf_t = skin_friction_coefficient(Re_t, roughness)
    cf_m = cf_f

    # ---- 形状因子
    ff_w = form_factor_wing(tc_w)
    ff_t = form_factor_wing(tc_t)
    ff_f = form_factor_fuselage(f_ratio)
    ff_m = 1.6

    # ---- 各部件阻力面积 f = Cf * FF * Swet
    f_w = cf_w * ff_w * Sw_w
    f_h = cf_t * ff_t * Sw_h
    f_v = cf_t * ff_t * Sw_v
    f_f = cf_f * ff_f * Sw_f
    f_m = cf_m * ff_m * Sw_m

    f_total = f_w + f_h + f_v + f_f + f_m
    # 干扰阻力 (部件连接处), 取 8%
    k_int = 1.08
    cd0 = f_total * k_int / S

    parts = {
        '机翼': (cf_w, ff_w, Sw_w, f_w / S * k_int),
        '平尾': (cf_t, ff_t, Sw_h, f_h / S * k_int),
        '垂尾': (cf_t, ff_t, Sw_v, f_v / S * k_int),
        '机身': (cf_f, ff_f, Sw_f, f_f / S * k_int),
        '其他(电机罩/起落架/舵面缝隙)': (cf_m, ff_m, Sw_m, f_m / S * k_int),
    }

    if trace is not None:
        trace.log('特征雷诺数', '机翼 Re=%.0f, 机身 Re=%.0f, 尾翼 Re=%.0f' % (Re_w, Re_f, Re_t),
                  'Re = rho*V*L/mu, rho=%.3f, mu=%.2e' % (rho, mu))
        trace.log('摩擦系数 Cf', '机翼 %.5f, 机身 %.5f (粗糙度修正 x%.2f)' % (cf_w, cf_f, roughness),
                  'Cf_turb=0.455/(lgRe)^2.58, Cf_lam=1.328/sqrt(Re), 过渡区对数混合')
        for k, (cf, ff, sw, cdp) in parts.items():
            trace.log('  %s' % k, 'Cf=%.5f  FF=%.3f  Swet=%.4f m²  → CD0 贡献 %.5f' %
                      (cf, ff, sw, cdp), 'f = Cf·FF·Swet / S_ref')
        trace.log('零升阻力 CD0', '%.5f (含 8%% 干扰修正)' % cd0,
                  'CD0 = Σ(Cf·FF·Swet)/S_ref × 1.08')
    return cd0, parts, {'Re_wing': Re_w, 'Re_fus': Re_f, 'Re_tail': Re_t}


# ============================================================ 整机气动
class AircraftAero:
    """整机气动模型"""

    def __init__(self, wing_area, span, cd0, e, airfoil_spec, re_ref=200000.0,
                 cl_max_wing=None):
        self.S = wing_area
        self.b = span
        self.AR = span * span / wing_area if wing_area > 0 else 1.0
        self.cd0 = cd0
        self.e = e
        self.spec = airfoil_spec
        self.polar = AirfoilPolar(airfoil_spec, re_ref)
        self.cla_2d = airfoil_spec['cl_alpha']
        self.cla_3d = lift_slope_3d(self.cla_2d, self.AR, e)
        # 三维失速升力: 低展弦比下有所下降
        self.cl_max_3d = (cl_max_wing if cl_max_wing else self.polar.cl_max) * \
            (0.90 + 0.10 * min(1.0, self.AR / 8.0))

    # -------------------------------------------------------- 基本量
    def cl_required(self, W, V, rho):
        return W / (0.5 * rho * V * V * self.S) if V > 0 and self.S > 0 else 99.0

    def cd_total(self, cl):
        return self.cd0 + induced_drag(cl, self.AR, self.e)

    def drag(self, W, V, rho):
        cl = self.cl_required(W, V, rho)
        q = 0.5 * rho * V * V
        return q * self.S * self.cd_total(cl), cl

    def ld_max(self):
        """最大升阻比与对应速度系数"""
        k = 1.0 / (math.pi * self.AR * self.e)
        return 0.5 / math.sqrt(self.cd0 * k), math.sqrt(self.cd0 / k)

    def v_ld_max(self, W, rho):
        _, cl_star = self.ld_max()
        return math.sqrt(2 * W / (rho * self.S * cl_star))

    def v_min_power(self, W, rho):
        """最小功率速度 (最大续航速度) = V(L/D)max * 3^(-1/4)"""
        return self.v_ld_max(W, rho) * (3.0 ** -0.25)

    def stall_speed(self, W, rho, cl_max=None):
        clm = cl_max or self.cl_max_3d
        return math.sqrt(2 * W / (rho * self.S * clm))

    def max_speed_from_power(self, W, P_avail, rho, v_hi=120.0):
        """由可用功率求最大平飞速度 (数值搜索)"""
        v = 5.0
        best = 0.0
        while v < v_hi:
            d, _ = self.drag(W, v, rho)
            if d * v <= P_avail:
                best = v
            else:
                break
            v += 0.25
        return best

    def power_required(self, W, V, rho):
        d, _ = self.drag(W, V, rho)
        return d * V

    def endurance_estimate(self, energy_wh, V, W, rho, eta_total=0.55, usable=0.85):
        """给定能量与巡航速度的续航 (小时)"""
        p = self.power_required(W, V, rho) / max(eta_total, 0.05)
        return energy_wh * usable / p if p > 0 else 0.0

    def range_estimate(self, energy_wh, V, W, rho, eta_total=0.55, usable=0.85):
        return self.endurance_estimate(energy_wh, V, W, rho, eta_total, usable) * V * 3.6

    def climb_rate(self, W, V, P_avail, rho):
        p_req = self.power_required(W, V, rho)
        return (P_avail - p_req) / W

    def climb_angle_deg(self, W, V, thrust, rho):
        d, _ = self.drag(W, V, rho)
        s = (thrust - d) / W
        return math.degrees(math.asin(max(-1.0, min(1.0, s))))

    def glide_ratio(self, V, W, rho):
        d, cl = self.drag(W, V, rho)
        return W / d if d > 0 else 0.0

    def sink_rate(self, V, W, rho):
        d, _ = self.drag(W, V, rho)
        return d * V / W

    def takeoff_ground_roll(self, W, thrust_avg, rho, mu=0.04, cl_max=None, k_lof=1.15):
        """
        起飞滑跑距离 (能量法, Raymer 近似):
            Sg = 1.44 * W^2 / (g * rho * S * CLmax * T) * (1 + mu*CLmax/k) 近似
        """
        clm = cl_max or self.cl_max_3d
        v_lof = k_lof * self.stall_speed(W, rho, clm)
        q = 0.5 * rho * v_lof * v_lof
        d_lof = q * self.S * (self.cd0 + induced_drag(clm * 0.6, self.AR, self.e))
        lift_lof = q * self.S * clm * 0.6
        friction = mu * max(0.0, W - lift_lof)
        net = thrust_avg - d_lof - friction
        if net <= 0:
            return 999.0
        a = net / (W / 9.80665)
        return v_lof * v_lof / (2 * a)

    def landing_ground_roll(self, W, rho, mu=0.35, cl_max=None, k_td=1.15,
                            flare_m=15.0):
        """
        着陆滑跑距离 (减速段能量法):
            V_td = k_td · V_s
            S_ground = V_td² / (2·g·μ_eff) ,  μ_eff = μ + 0.5·CD0/CL_td (气动减速)
            S_total  = S_flare + S_ground
        """
        clm = cl_max or self.cl_max_3d
        v_td = k_td * self.stall_speed(W, rho, clm)
        cl_td = clm * 0.55
        mu_eff = mu + 0.5 * self.cd0 / max(cl_td, 0.1)
        s_ground = v_td * v_td / (2 * 9.80665 * mu_eff)
        return flare_m + s_ground

    def turn_load_factor(self, V, bank_deg, rho, W):
        """给定坡度角所需过载系数"""
        return 1.0 / math.cos(math.radians(bank_deg))

    def turn_radius(self, V, bank_deg, g=9.80665):
        return V * V / (g * math.tan(math.radians(bank_deg)))

    def max_load_factor_aero(self, V, W, rho):
        cl = self.cl_required(W, V, rho)
        return self.cl_max_3d / cl if cl > 0 else 99.0


# ============================================================ 稳定性
def neutral_point(geom, cla_wing_3d, cla_tail_3d):
    """
    计算中性点位置 (以 MAC 前缘为基准, 归一化)。

    geom 字段:
        x_ac_wing  机翼气动中心 (MAC 前缘起, 归一化)
        vh         水平尾容量系数 V_h = S_h * l_h / (S * c)
        vv         垂尾容量系数
        deps_dalpha  下洗梯度
    公式:
        x_np = x_ac + V_h * (a_h/a_w) * (1 - dε/dα)
    """
    x_ac = geom.get('x_ac_wing', 0.25)
    vh = geom.get('vh', 0.55)
    ratio = cla_tail_3d / cla_wing_3d if cla_wing_3d > 0 else 1.0
    deps = geom.get('deps_dalpha', 0.30)
    return x_ac + vh * ratio * (1.0 - deps)


def downwash_gradient(cla_wing_3d_per_deg, aspect_ratio):
    """下洗梯度 dε/dα ≈ 2*a/(pi*AR)   (椭圆升力分布)"""
    a = cla_wing_3d_per_deg * math.pi / 180.0
    return 2.0 * a / (math.pi * max(aspect_ratio, 1.0))


def static_margin(x_np, x_cg):
    """静稳定裕度 SM = (x_np - x_cg) / MAC"""
    return x_np - x_cg


def tail_volume_coefficients(S_h, l_h, S_v, l_v, S_w, b_w, c_w):
    """V_h = S_h*l_h/(S_w*c_w);  V_v = S_v*l_v/(S_w*b_w)"""
    vh = S_h * l_h / (S_w * c_w) if S_w * c_w > 0 else 0.0
    vv = S_v * l_v / (S_w * b_w) if S_w * b_w > 0 else 0.0
    return vh, vv


def elevator_trim(geom, cla_wing_3d, cla_tail_3d, x_cg, cm0_wing, cl_cruise):
    """
    求配平所需平尾升力系数与升降舵偏角。

        Cm_cg = Cm0 + CL·(x_cg - x_ac) - V_h·CL_h = 0
        => CL_h = (Cm0 + CL·(x_cg - x_ac)) / V_h
        舵面效率: ΔCL_h = a_h · τ · δ_e   (δ_e 单位: 弧度, τ ≈ 0.45)
        => δ_e = CL_h / (a_h · τ)

    cla_tail_3d 单位为 每度, 内部换算为 每弧度。
    """
    x_ac = geom.get('x_ac_wing', 0.25)
    vh = geom.get('vh', 0.55)
    cl_h = (cm0_wing + cl_cruise * (x_cg - x_ac)) / max(vh, 0.05)
    a_h_rad = cla_tail_3d * 180.0 / math.pi
    tau = 0.45
    delta_rad = cl_h / max(a_h_rad * tau, 1e-6)
    return cl_h, math.degrees(delta_rad)


def directional_stability_check(vv, fuselage_side_area_ratio):
    """方向稳定性判据 (经验): V_v 应 >= 0.02 + 机身侧面积修正"""
    need = 0.020 + 0.010 * min(3.0, fuselage_side_area_ratio)
    return vv >= need, need


# ============================================================ 结构
def wing_root_bending_moment(W, span, n=3.8, factor=0.90):
    """
    机翼根部弯矩 (半椭圆升力分布近似):
        M_root = factor * n * W * b / 8
    """
    return factor * n * W * span / 8.0


def wing_shear_at_root(W, n=3.8):
    """根部剪力 ≈ n * W / 2"""
    return n * W / 2.0


def wing_deflection_check(M, half_span, I, E=230e9):
    """悬臂梁挠度 delta = M*L^2/(3EI), 返回挠度与半展长之比"""
    L = half_span
    if I <= 0:
        return 1.0
    delta = M * L * L / (3 * E * I)
    return delta / L


def tube_moment_of_inertia(od_mm, id_mm):
    ro = od_mm / 2000.0
    ri = id_mm / 2000.0
    return math.pi / 4.0 * (ro ** 4 - ri ** 4)


def control_surface_hinge_moment(S_surf, c_surf, V, rho, cl_surf=0.45, cd_surf=0.02):
    """
    舵面铰链力矩:
        H = 0.5*rho*V^2 * S_surf * c_surf * (Cf + 0.18*Cl)
    返回 N·m
    """
    q = 0.5 * rho * V * V
    return q * S_surf * c_surf * (cd_surf + 0.18 * abs(cl_surf))


# ============================================================ 质量估算
def structural_mass_estimate(wing_area, span, fus_len, fus_diam, chord_mean, tc,
                             material_density, mode='shell', wall_mm=1.2,
                             infill=0.25, rib_spacing=0.10, n_servo=4):
    """
    3D 打印结构质量估算。

    【面密度模型】
      机翼截面平均厚度  t_avg = 0.68 · (t/c) · c
      肋板间距随弦长缩放: s_rib = max(0.35·c, 0.08 m)
      (固定间距在大弦长时会使结构质量超线性增长, 导致总体设计迭代发散)
      空心壳体 (shell) : σ = ρ · ( 2·t_wall + t_wall · t_avg / rib_spacing )
                         2·t_wall —— 上下蒙皮
                         t_wall·t_avg/rib_spacing —— 内部肋板
      实心填充 (solid) : σ = ρ · ( 2·t_wall + t_avg · infill )
                         蒙皮 + 内部填充

      机身: σ_f = ρ · ( t_wall · 1.6 )  (单层壳 + 隔框)

    参数
    ----
    material_density : 材料密度 kg/m³
    mode             : 'shell' 空心壳体 (推荐) | 'solid' 实心填充
    wall_mm          : 打印壁厚 mm
    infill           : 填充率 (仅 solid 模式)
    rib_spacing      : 肋板间距 m (仅 shell 模式)
    """
    t_wall = wall_mm / 1000.0
    t_avg = 0.68 * tc * chord_mean
    if rib_spacing is None or rib_spacing <= 0:
        rib_spacing = max(0.35 * chord_mean, 0.08)

    if mode == 'solid':
        sigma_wing = material_density * (2.0 * t_wall + t_avg * infill)
    else:
        sigma_wing = material_density * (2.0 * t_wall +
                                         t_wall * t_avg / max(rib_spacing, 0.02))
    sigma_fus = material_density * t_wall * 1.6

    # 机身湿面积: 尾部收缩, 实际湿面积约为圆柱的 0.85 倍
    S_fus_wet = 0.85 * math.pi * fus_diam * fus_len
    m_wing = wing_area * sigma_wing
    m_fus = S_fus_wet * sigma_fus
    m_tail = 0.18 * m_wing
    # 起落架/舵机座/电机座/线束槽/紧固件
    m_misc = 0.22 * (m_wing + m_fus) + 0.004 * n_servo
    return {
        '机翼结构': m_wing,
        '机身结构': m_fus,
        '尾翼结构': m_tail,
        '起落架/舵机座/电机座/紧固件': m_misc,
        'sigma_wing': sigma_wing,
        'sigma_fus': sigma_fus,
        't_avg_mm': t_avg * 1000.0,
        'mode': mode,
    }
