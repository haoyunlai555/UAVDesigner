# -*- coding: utf-8 -*-
"""
无人机总体设计推理引擎 (Rule-Based Sizing Engine)
==================================================

【设计流程 —— 全部为显式规则与公式, 无 AI】
  阶段 1  需求归一化    : 量级统计 + 用户要求 -> 设计指标
  阶段 2  翼型选择      : 按规则打分 (雷诺数/失速升力/厚度/用途)
  阶段 3  机翼尺寸      : 失速速度约束 + 翼载荷约束 -> S, AR, b, 弦长分布
  阶段 4  尾翼尺寸      : 尾容量系数 -> S_h, S_v, 尾力臂
  阶段 5  机身尺寸      : 载荷/电池容积 + 长细比 -> L, d
  阶段 6  阻力分解      : Cf·FF·Swet 部件分解 -> CD0, e, L/D
  阶段 7  动力匹配      : 功率/推力需求 -> 电机 + 螺旋桨 + 电调
  阶段 8  电池选型      : 续航需求 -> 能量需求 -> 电池
  阶段 9  质量平衡      : 各部件质量 -> MTOW, 迭代收敛
  阶段 10 重心与稳定性  : 部件位置 -> CG, 中性点, 静稳定裕度
  阶段 11 结构          : 根部弯矩 -> 碳管主梁, 挠度/应力/颤振校核
  阶段 12 性能          : 失速/巡航/爬升/滑翔/续航/航程/起飞距离
  阶段 13 舵面与舵机    : 铰链力矩 -> 舵机选型
  阶段 14 故障规避校验  : 用故障知识库的约束逐条检查
"""

import math
import time

from .atmosphere import isa, G0
from .airfoil import (AirfoilPolar, select_airfoil, lift_slope_3d,
                      oswald_efficiency, induced_drag, airfoil_coords)
from .propulsion import (Motor, Propeller, Battery, select_esc, select_servo,
                         select_carbon_tube, match_propulsion, get_material,
                         MATERIAL_DB, SERVO_DB)
from .aero import (AircraftAero, parasite_drag_breakdown, neutral_point,
                   downwash_gradient, static_margin, tail_volume_coefficients,
                   elevator_trim, wing_root_bending_moment, tube_moment_of_inertia,
                   control_surface_hinge_moment, structural_mass_estimate)
from .examples import (get_class, class_statistics, find_similar,
                       REFERENCE_AIRCRAFT)
from .reasoning import ReasoningTrace
from .faults import FaultKnowledgeBase

# ------------------------------------------------------------ 布局常量
WING_LE_FRAC = 0.28     # 机翼前缘初始位置 (占机身长度比例)
TAIL_AC_FRAC = 0.88     # 尾翼气动中心位置 (占机身长度比例, 固定在机身尾部)


# ============================================================ 需求归一化
def normalize_requirements(req):
    """把用户输入与量级默认值合并成完整的设计指标"""
    cid = req.get('cls', 'small')
    cls = get_class(cid)
    if cls is None:
        raise ValueError('未知量级: %s' % cid)

    def pick(key, rng, default_q=0.5):
        v = req.get(key)
        if v is not None and v != '':
            try:
                return float(v)
            except (TypeError, ValueError):
                pass
        lo, hi = rng
        return lo + (hi - lo) * default_q

    out = dict(req)
    out['cls'] = cid
    out['class_name'] = cls['name']
    out.setdefault('name', '%s电动固定翼无人机' % cls['name'])

    out['payload_kg'] = max(0.0, pick('payload_kg', cls['payload_range'], 0.15))
    out['endurance_h'] = max(0.05, pick('endurance_h', cls['endurance_range'], 0.18))
    # 巡航速度: 用户显式给出则固定, 否则由翼载荷与设计升力系数反推
    out['cruise_fixed'] = bool(req.get('cruise_ms'))
    out['cruise_ms'] = max(5.0, pick('cruise_ms', cls['cruise_range'], 0.45))
    out['stall_ms'] = max(3.0, pick('stall_ms', cls['stall_range'], 0.5))
    out['altitude_m'] = float(req.get('altitude_m') or 0.0)
    out['launch'] = req.get('launch') or cls['launch_default']
    out['layout'] = req.get('layout') or 'conventional'
    out['prop_position'] = req.get('prop_position') or (
        'pusher' if out['layout'] == 'flyingwing' else 'tractor')
    out['wing_config'] = req.get('wing_config') or 'high'
    out['priority'] = req.get('priority') or 'general'
    # 成本模式: 默认开启「尽量节约成本」。用户可显式传 False 关闭。
    cs = req.get('cost_saving')
    if cs is None or cs == '':
        cs = True
    if isinstance(cs, str):
        cs = cs.strip().lower() not in ('0', 'false', 'no', 'off', '标准')
    out['cost_saving'] = bool(cs)
    # 蒙皮材料按量级给默认值 (小型/中型机体必须用发泡材料才可能达标)
    default_skin = {'small': 'LW-PLA', 'medium': 'LW-PLA', 'large': 'LW-PLA'}[cid]
    out['material_id'] = req.get('material_id') or default_skin
    out['frame_material_id'] = req.get('frame_material_id') or 'PETG'
    out['structure_mode'] = req.get('structure_mode') or 'shell'
    # 壁厚默认值随量级递增 (LW-PLA 发泡材料可用 0.8 mm 双壁)
    out['wall_mm'] = float(req.get('wall_mm') or
                           {'small': 0.8, 'medium': 1.0, 'large': 1.2}[cid])
    out['infill'] = float(req.get('infill') or 0.25)
    out['rib_spacing_m'] = float(req.get('rib_spacing_m') or 0.0)   # 0 = 按弦长自动
    out['roughness'] = float(req.get('roughness') or 1.35)
    out['load_factor'] = float(req.get('load_factor') or 3.8)
    out['landing_gear'] = req.get('landing_gear') or \
        {'small': '无', 'medium': '滑橇式', 'large': '轮式'}[cid]
    out['special'] = (req.get('special') or '').strip()

    bed = req.get('bed_mm')
    if not bed:
        bed = cls['print_bed_mm']
    out['bed_mm'] = tuple(bed)

    # 权重: 由优先级决定各约束的取点位置
    q = {'endurance': 0.80, 'speed': 0.20, 'payload': 0.60,
         'stol': 0.15, 'general': 0.50}.get(out['priority'], 0.5)
    out['_q'] = q
    return out, cls


# ============================================================ 主入口
def design_aircraft(req, kb=None, progress=None):
    """
    执行完整设计流程, 返回 design dict。
    progress: 可选回调 fn(stage_name, fraction)
    """
    t0 = time.time()
    trace = ReasoningTrace('无人机总体设计推导')
    kb = kb or FaultKnowledgeBase()

    def prog(name, f):
        if progress:
            progress(name, f)

    req, cls = normalize_requirements(req)
    stats = class_statistics(req['cls'])

    # ---------------------------------------------------- 阶段 1 需求
    trace.section('阶段 1 · 需求与量级统计')
    atm = isa(req['altitude_m'])
    trace.log('设计高度', '%.0f m' % req['altitude_m'],
              'ISA: T=%.1f K, p=%.0f Pa, rho=%.4f kg/m³, a=%.1f m/s' %
              (atm['T'], atm['p'], atm['rho'], atm['a']))
    trace.log('量级', '%s (%s)' % (cls['name'], cls['name_en']),
              cls['description'])
    trace.log('参考机型样本', '%d 架' % stats.get('_count', 0),
              '用于统计本量级的翼载荷/展弦比/推重比等取值范围')
    for k, label in (('wing_loading', '翼载荷 N/m²'), ('ar', '展弦比'),
                     ('power_loading', '功率载荷 W/kg'), ('ld', '最大升阻比'),
                     ('cruise_ms', '巡航速度 m/s'), ('stall_ms', '失速速度 m/s'),
                     ('endurance_h', '续航 h')):
        s = stats.get(k)
        if s:
            trace.log('  统计 ' + label,
                      'p10=%.2f  中位=%.2f  p90=%.2f' % (s['p10'], s['median'], s['p90']))
    trace.log('设计指标',
              '载荷 %.2f kg | 续航 %.2f h | 巡航 %.1f m/s | 失速 %.1f m/s | 起飞 %s | 布局 %s' %
              (req['payload_kg'], req['endurance_h'], req['cruise_ms'],
               req['stall_ms'], req['launch'], req['layout']))
    if req['special']:
        trace.log('特别要求', req['special'])

    # ---- 成本模式与成本规则 (显式规则, 全部可复核)
    trace.log('成本模式', '节约成本' if req['cost_saving'] else '标准配置',
              '节约模式在组件选型打分中加入价格项, 并在材料清单中剔除备件/可选航电; '
              '气动、结构、热、力矩与故障知识库硬约束保持不变')
    if req['cost_saving']:
        for rtext in (
            'C1 打印件逐件计价, 耗材项仅计支撑/损耗补差, 消除重复计价',
            'C2 清单分「必需/建议/可选」三级, 节约模式只计入「必需」项',
            'C3 备用件与可选工具/冗余航电移入备选清单, 不计入采购总价',
            'C4 航电采用经济版成套清单, 标准版升级项可人工加回',
            'C6 安全底线不削减: 舵机规格/数量、主梁规格、电流与低压监测、消防件',
            'C7 故障知识库派生硬约束优先于成本优化',
        ):
            trace.log('  成本规则', rtext)

    # ---- 需求越界检查: 输入超出本量级能力范围时明确提示 (不静默接受, 也不强行拒绝)
    for key, label, rng in (('payload_kg', '有效载荷', cls['payload_range']),
                            ('endurance_h', '续航时间', cls['endurance_range']),
                            ('stall_ms', '失速速度', cls['stall_range'])):
        v = req[key]
        lo, hi = rng
        if v > hi * 1.02:
            trace.warn('%s %.2f 超出%s量级常规范围 (%.1f ~ %.1f), 超出 %.0f%%。'
                       '设计仍会继续, 但机体尺寸、结构重量与成本会显著偏离该量级典型值, '
                       '建议改用更大量级或降低该指标。'
                       % (label, v, cls['name'], lo, hi, (v / hi - 1) * 100),
                       key='req_over_%s' % key)
        elif v < lo * 0.98 and key != 'payload_kg':
            trace.warn('%s %.2f 低于%s量级常规范围 (%.1f ~ %.1f), 属于该量级的下限工况。'
                       % (label, v, cls['name'], lo, hi),
                       key='req_under_%s' % key)

    # ---------------------------------------------------- 迭代准备
    rho = atm['rho']
    mu = atm['mu']
    material = get_material(req['material_id']) or MATERIAL_DB[0]
    frame_material = get_material(req['frame_material_id']) or MATERIAL_DB[2]
    trace.log('蒙皮材料', '%s (密度 %.0f kg/m³, 拉伸 %.0f MPa)' %
              (material['name'], material['density'], material['tensile_mpa']),
              material['notes'])
    trace.log('骨架材料', '%s (电机座/舵机座/起落架等承力件)' % frame_material['name'])
    trace.log('结构形式', '空心壳体 + 肋板' if req['structure_mode'] == 'shell'
              else '实心填充 (填充率 %.0f%%)' % (req['infill'] * 100),
              '壁厚 %.1f mm, 肋板间距 %.0f mm' %
              (req['wall_mm'], req['rib_spacing_m'] * 1000))

    # 预估初始总重
    m_payload = req['payload_kg']
    m_avionics = {'small': 0.08, 'medium': 0.35, 'large': 1.50}[req['cls']]
    m_mtow = max(cls['mtow_range'][0] * 1.2,
                 (m_payload + m_avionics) * 3.2 + cls['mtow_range'][0])
    if req.get('max_mtow_kg'):
        m_mtow = min(m_mtow, float(req['max_mtow_kg']))

    q = req['_q']
    wl_lo, wl_hi = cls['wing_loading_range']
    ar_lo, ar_hi = cls['ar_range']

    # 初步翼型选择用的雷诺数估计
    mac_prelim = math.sqrt(cls['span_range'][1] * cls['span_range'][0]) / 8.0
    re_prelim = rho * req['cruise_ms'] * mac_prelim / mu

    airfoil_spec, airfoil_scores = select_airfoil({
        're': re_prelim,
        'cl_cruise': 0.45,
        'cl_max_need': 2 * m_mtow * G0 / (rho * req['stall_ms'] ** 2 *
                                          (cls['span_range'][0] ** 2 / ar_hi)),
        'config': req['layout'],
        'surface': 'wing',
        'min_thickness': max(0.09, 0.6 * req['wall_mm'] / (mac_prelim * 1000.0) * 8),
        'priority': req['priority'],
    }, trace)

    trace.section('阶段 2 · 翼型选择')
    trace.log('初步雷诺数', '%.0f (按 MAC≈%.0f mm, V=%.1f m/s 估计)' %
              (re_prelim, mac_prelim * 1000, req['cruise_ms']),
              'Re = rho·V·c/mu')

    # 尾翼翼型
    htail_spec, _ = select_airfoil({'re': re_prelim * 0.6, 'surface': 'htail',
                                    'config': req['layout'], 'priority': 'general'}, None)
    vtail_spec, _ = select_airfoil({'re': re_prelim * 0.6, 'surface': 'vtail',
                                    'config': req['layout'], 'priority': 'general'}, None)

    # ---------------------------------------------------- 阶段 3~9 迭代
    trace.section('阶段 3~9 · 总体尺寸迭代 (质量-气动-动力耦合)')
    converged = False
    it = 0
    max_it = 80
    design = None

    # 约束取点
    target_wl = wl_lo + (wl_hi - wl_lo) * (0.25 + 0.5 * (1 - q)) if req['priority'] != 'stol' \
        else wl_lo * 1.15
    target_ar = ar_lo + (ar_hi - ar_lo) * q
    if req['priority'] == 'speed':
        target_ar = ar_lo + (ar_hi - ar_lo) * 0.15
    if req['priority'] == 'stol':
        target_ar = ar_lo + (ar_hi - ar_lo) * 0.45

    batt_shortfall = 0.0          # 电池能量缺口标记 (Wh), >0 表示库内电池不够用
    batt_need = 0.0               # 触发缺口时的能量需求 (Wh)

    while it < max_it:
        it += 1
        W = m_mtow * G0

        # ---- 机翼面积: 失速约束 (上限) 与巡航效率目标 (下限) 共同决定翼载荷
        polar_tmp = AirfoilPolar(airfoil_spec, re_prelim)
        cl_max_est = polar_tmp.cl_max * (0.90 + 0.10 * min(1.0, target_ar / 8.0))
        # 设计巡航升力系数: 按优先级取翼型最有利点
        cl_design = {
            'endurance': polar_tmp.cl_cdmin,
            'general': polar_tmp.cl_cdmin,
            'speed': max(0.25, polar_tmp.cl_cdmin * 0.7),
            'payload': min(polar_tmp.cl_cdmin * 1.15, cl_max_est * 0.6),
            'stol': min(polar_tmp.cl_cdmin * 1.35, cl_max_est * 0.7),
        }.get(req['priority'], polar_tmp.cl_cdmin)

        ws_stall = 0.5 * rho * req['stall_ms'] ** 2 * cl_max_est      # 失速约束上限
        if req['cruise_fixed']:
            ws_cruise = 0.5 * rho * req['cruise_ms'] ** 2 * cl_design
            ws = min(ws_stall, ws_cruise)
        else:
            ws = min(ws_stall, max(0.5 * rho * req['cruise_ms'] ** 2 * cl_design,
                                   wl_lo * 1.1))
        ws = min(ws, wl_hi * 1.25)
        S = W / ws

        # 若未固定巡航速度, 由翼载荷与设计升力系数反推巡航速度
        if not req['cruise_fixed']:
            v_new = math.sqrt(2 * ws / (rho * cl_design))
            v_new = max(cls['cruise_range'][0], min(cls['cruise_range'][1], v_new))
            req['cruise_ms'] = 0.5 * req['cruise_ms'] + 0.5 * v_new

        # ---- 展弦比与翼展
        AR = target_ar
        b = math.sqrt(AR * S)
        if req.get('max_span_m'):
            bmax = float(req['max_span_m'])
            if b > bmax:
                b = bmax
                AR = b * b / S
        b = max(b, cls['span_range'][0] * 0.8)
        AR = b * b / S

        mac = S / b
        taper = cls['taper_range'][0] + (cls['taper_range'][1] - cls['taper_range'][0]) * 0.55
        if req['layout'] == 'flyingwing':
            taper = max(0.35, taper - 0.15)
        c_root = 2 * mac / (1 + taper)
        c_tip = c_root * taper
        sweep = 0.0
        if req['layout'] == 'flyingwing':
            sweep = 18.0 + 10.0 * (1 - taper)
        sweep = float(req.get('sweep_deg') or sweep)
        dihedral = {'high': 3.0, 'mid': 4.0, 'low': 6.0}.get(req['wing_config'], 3.0)
        if req['layout'] == 'flyingwing':
            dihedral = 2.0

        # ---- 雷诺数与翼型极曲线
        Re = rho * req['cruise_ms'] * mac / mu
        polar = AirfoilPolar(airfoil_spec, Re)

        # ---- 机身 (先定机身, 尾力臂由机身长度约束)
        fus_len, fus_diam, fineness = _size_fuselage(
            req, cls, b, mac, m_payload, m_avionics)

        # ---- 尾翼
        S_h, S_v, l_h, l_v, c_h, c_v, b_h, b_v = _size_tail(
            req, cls, S, b, mac, fus_len, stats, q)

        # ---- 阻力分解
        geom = {
            'S_ref': S, 'span': b, 'tc_wing': airfoil_spec['thickness'],
            'tc_tail': htail_spec['thickness'], 'S_htail': S_h, 'S_vtail': S_v,
            'fus_len': fus_len, 'fus_diam': fus_diam, 'mac': mac,
            'tail_chord': c_h,
        }
        cd0, cd_parts, re_info = parasite_drag_breakdown(
            geom, req['cruise_ms'], rho, mu, req['roughness'],
            trace if it == max_it or it == 1 else None)

        e = oswald_efficiency(AR, cd0, fus_diam, b, sweep)

        aero = AircraftAero(S, b, cd0, e, airfoil_spec, Re)
        aero.cla_3d = lift_slope_3d(airfoil_spec['cl_alpha'], AR, e)
        aero.cl_max_3d = polar.cl_max * (0.90 + 0.10 * min(1.0, AR / 8.0))

        # ---- 巡航与最大功率需求
        cl_cr = aero.cl_required(W, req['cruise_ms'], rho)
        if cl_cr > aero.cl_max_3d * 0.95:
            cl_cr = aero.cl_max_3d * 0.90
            req['cruise_ms'] = math.sqrt(2 * W / (rho * S * cl_cr))
            trace.warn('巡航升力系数过高, 巡航速度上调至 %.1f m/s' % req['cruise_ms'],
                       key='cl_cruise_high')
            continue

        P_req_cruise = aero.power_required(W, req['cruise_ms'], rho)
        # 爬升功率需求 (爬升率目标)
        rc_target = {'small': 3.0, 'medium': 2.5, 'large': 2.0}[req['cls']]
        v_climb = max(req['cruise_ms'], aero.v_ld_max(W, rho))
        P_req_climb = aero.power_required(W, v_climb, rho) + rc_target * W
        P_max_need = max(P_req_climb, P_req_cruise * 1.6)
        # 静态推力需求 (推重比)
        tw_lo, tw_hi = cls['thrust_to_weight']
        T_static_need = W * (tw_lo + (tw_hi - tw_lo) * 0.35)

        # ---- 电池: 先由续航反推能量需求
        eta_guess = 0.55
        E_need_wh = P_req_cruise / eta_guess * req['endurance_h'] / 0.85
        batt = _select_battery(E_need_wh, req, cls, stats,
                               trace if it <= 2 else None, req['cost_saving'])
        if batt is None:
            batt_shortfall = max(batt_shortfall, E_need_wh)
            batt_need = max(batt_need, E_need_wh)
            trace.warn('数据库中没有满足能量需求 (%.0f Wh) 的电池, 已改用库内最大电池。'
                       '续航将低于目标值, 详见"飞行性能"页的实际续航。'
                       '建议: 降低续航要求、换用更高能量密度电池 (如半固态锂电), '
                       '或改用油电混合动力。' % E_need_wh,
                       key='battery_energy')
            batt = _select_battery(E_need_wh * 0.7, req, cls, stats, None,
                                  req['cost_saving']) or \
                Battery(_biggest_battery())

        v_batt = batt.v_nom

        # ---- 动力匹配
        prop_max_d = min(b * 0.60, fus_len * 0.35, 1.25)
        if req.get('max_prop_d_in'):
            prop_max_d = min(prop_max_d, float(req['max_prop_d_in']) * 0.0254)
        # 螺旋桨离地间隙约束 (规则: 桨盘最低点须高于地面 clearance_req)
        clr_req = 0.055
        kb_clr = kb.active_constraints().get('prop_clearance')
        if kb_clr:
            clr_req = max(clr_req, kb_clr['params'].get('min_mm', 55.0) / 1000.0)
        gear_min = {'small': 0.08, 'medium': 0.16, 'large': 0.26}[req['cls']]
        gear_max = {'small': 0.18, 'medium': 0.34, 'large': 0.50}[req['cls']]
        no_gear = req['landing_gear'] in ('无', 'none', False, None)
        if no_gear:
            # 机腹着陆: 桨盘必须完全落在机身直径之内
            prop_max_d_clear = fus_diam - 2 * clr_req
            if prop_max_d_clear < 0.05:
                req['landing_gear'] = '滑橇式'
                no_gear = False
                trace.warn('机身直径 %.0f mm 无法容纳螺旋桨并保证离地间隙, '
                           '已自动加装滑橇式起落架' % (fus_diam * 1000),
                           key='gear_auto')
        if not no_gear:
            prop_max_d_clear = fus_diam + 2 * gear_max - 2 * clr_req
        if prop_max_d_clear > 0.05:
            prop_max_d = min(prop_max_d, prop_max_d_clear)
        else:
            trace.warn('机身过细 (直径 %.0f mm), 无法同时满足离地间隙与螺旋桨直径, '
                       '建议加装起落架' % (fus_diam * 1000),
                       key='prop_clearance')
        req['_gear_h'] = 0.0 if no_gear else gear_min
        match = match_propulsion(
            P_req_cruise, P_max_need, T_static_need, b, batt.cells, v_batt,
            rho, prop_max_d, req['cruise_ms'],
            trace if it <= 2 else None,
            extra_rules=_propulsion_rules_from_kb(kb),
            cost_saving=req['cost_saving'])

        if match is None:
            # 放宽: 允许更大螺旋桨
            match = match_propulsion(P_req_cruise, P_max_need, T_static_need * 0.8,
                                     b, batt.cells, v_batt, rho,
                                     min(b * 0.75, 1.4), req['cruise_ms'], None,
                                     cost_saving=req['cost_saving'])
        if match is None:
            trace.fail('数据库中没有可用的电机/螺旋桨组合, 请放宽要求',
                       key='no_propulsion')
            break

        motor = match['motor']
        prop = match['prop']
        st = match['static']
        cr = match['cruise']

        # ---- 起落架高度: 按实际选定的螺旋桨反推, 保证离地间隙
        if not no_gear:
            need_h = prop.D / 2 - fus_diam / 2 + clr_req + 0.010
            req['_gear_h'] = max(gear_min, min(gear_max, need_h))
        else:
            req['_gear_h'] = 0.0

        # ---- 电调
        peak_current = max(st['current'], cr['current'] * 1.3)
        esc = select_esc(peak_current, batt.cells,
                         trace if it <= 2 else None, req['cost_saving'])

        # ---- 舵机数量与质量
        n_servo = cls['n_servo_default']
        if req['layout'] == 'flyingwing':
            n_servo = max(2, n_servo - 2)
        if req.get('n_servo'):
            n_servo = int(req['n_servo'])

        # ---- 结构质量
        struct = structural_mass_estimate(
            S, b, fus_len, fus_diam, mac, airfoil_spec['thickness'],
            material['density'], req['structure_mode'], req['wall_mm'],
            req['infill'], req['rib_spacing_m'], n_servo)
        m_struct = sum(v for k, v in struct.items() if not k.startswith('sigma')
                       and k not in ('t_avg_mm', 'mode'))

        # ---- 舵机 (先按经验质量, 精确选型在阶段 13)
        servo_guess = _guess_servo(cls)
        m_servos = n_servo * servo_guess['mass_g'] / 1000.0

        # ---- 质量平衡
        m_prop_sys = motor.mass + prop.mass + esc['mass_g'] / 1000.0
        m_misc = 0.04 * (m_struct + m_prop_sys + m_servos + m_avionics + batt.mass)
        m_empty = m_struct + m_prop_sys + m_servos + m_avionics + m_misc
        m_new = m_empty + batt.mass + m_payload

        # 阻尼收敛
        m_mtow = 0.6 * m_mtow + 0.4 * m_new
        rel = abs(m_new - m_mtow) / max(m_mtow, 1e-6)

        # 发散保护: 超出量级上限 2.5 倍说明需求与结构方案不匹配
        if m_mtow > cls['mtow_range'][1] * 2.5:
            tips = []
            if material['density'] > 600:
                tips.append('蒙皮材料 %s 密度 %.0f kg/m³ 过重, 改用 LW-PLA (420 kg/m³)'
                            % (material['name'], material['density']))
            if req['structure_mode'] == 'solid':
                tips.append('实心填充结构过重, 改用空心壳体 (shell) + 肋板')
            if req['wall_mm'] > 1.0:
                tips.append('壁厚 %.1f mm 偏大, 可减至 0.8 mm' % req['wall_mm'])
            tips.append('降低续航 (当前 %.2f h) 或载荷 (当前 %.2f kg) 要求'
                        % (req['endurance_h'], req['payload_kg']))
            tips.append('改用更大量级')
            tip_txt = '\n    '.join('%s %s' % ('①②③④⑤'[i], t)
                                    for i, t in enumerate(tips))
            msg = ('设计发散: 起飞总重 %.1f kg 超出 %s 量级上限 %.1f kg 的 2.5 倍。\n'
                   '本轮结构质量 %.2f kg, 占实际总重 %.0f%%, '
                   '说明当前结构方案无法支撑该指标。\n'
                   '建议:\n    %s' %
                   (m_mtow, cls['name'], cls['mtow_range'][1], m_struct,
                    m_struct / max(m_new, 1e-6) * 100, tip_txt))
            trace.fail(msg, key='diverged')
            raise RuntimeError(msg)

        design = dict(
            _iter=it, _rel=rel, _converged=rel < 0.004,
            mtow_kg=m_mtow, W=W, S=S, b=b, AR=AR, mac=mac,
            c_root=c_root, c_tip=c_tip, taper=taper, sweep=sweep, dihedral=dihedral,
            S_h=S_h, S_v=S_v, l_h=l_h, l_v=l_v, c_h=c_h, c_v=c_v,
            b_h=b_h, b_v=b_v,
            fus_len=fus_len, fus_diam=fus_diam, fineness=fineness,
            cd0=cd0, cd_parts=cd_parts, re_info=re_info, e=e,
            aero=aero, polar=polar, Re=Re, cl_cr=cl_cr,
            P_req_cruise=P_req_cruise, P_req_climb=P_req_climb,
            P_max_need=P_max_need, T_static_need=T_static_need,
            motor=motor, prop=prop, esc=esc, batt=batt,
            st=st, cr=cr, peak_current=peak_current,
            m_payload=m_payload, m_avionics=m_avionics, m_servos=m_servos,
            m_prop_sys=m_prop_sys, m_struct=m_struct, m_misc=m_misc,
            m_empty=m_empty, struct=struct, n_servo=n_servo,
            material=material, airfoil_spec=airfoil_spec,
            htail_spec=htail_spec, vtail_spec=vtail_spec,
            servo_guess=servo_guess, v_climb=v_climb, rc_target=rc_target,
        )

        if rel < 0.004 and it >= 4:
            converged = True
            break
        prog('总体尺寸迭代', 0.15 + 0.45 * min(1.0, it / 30.0))

    if design is None:
        raise RuntimeError('设计迭代失败: 无法找到满足要求的构型')

    trace.log('迭代次数', '%d 次, 收敛误差 %.3f%%' % (it, design['_rel'] * 100),
              '质量-气动-动力耦合, 每轮重新计算 S/b/阻力/功率/电池')
    if design['mtow_kg'] > cls['mtow_range'][1]:
        trace.warn('起飞总重 %.1f kg 超出%s量级上限 %.1f kg (超出 %.0f%%)。'
                   '该机已不属于%s量级, 参考机型与统计取值不再适用, '
                   '结构与动力方案需要重新评估 (尤其是主梁与起落架)。'
                   % (design['mtow_kg'], cls['name'], cls['mtow_range'][1],
                      (design['mtow_kg'] / cls['mtow_range'][1] - 1) * 100,
                      cls['name']),
                   key='mtow_over_class')
    sp_lo, sp_hi = cls['span_range']
    if design['b'] > sp_hi * 1.02:
        trace.warn('翼展 %.2f m 超出%s量级常规上限 %.1f m, 存放、运输与起降场地需要重新规划, '
                   '主梁刚度与颤振裕度也会明显下降。可在"翼展上限"中填写限制值。'
                   % (design['b'], cls['name'], sp_hi),
                   key='span_over_class')
    if design['AR'] > cls['ar_range'][1] * 1.05:
        trace.warn('展弦比 %.1f 超出%s量级常规上限 %.1f, 机翼细长, 副翼效率与阵风响应会变差, '
                   '结构刚度要求更高。' % (design['AR'], cls['name'], cls['ar_range'][1]),
                   key='ar_over_class')
    trace.log('起飞总重 MTOW', '%.3f kg' % design['mtow_kg'])
    trace.log('机翼面积 S', '%.4f m² (%.1f dm²)' % (design['S'], design['S'] * 100))
    trace.log('翼展 b', '%.3f m' % design['b'])
    trace.log('展弦比 AR', '%.2f' % design['AR'])
    trace.log('平均气动弦长 MAC', '%.1f mm' % (design['mac'] * 1000))
    trace.log('根弦 / 梢弦', '%.0f mm / %.0f mm (根梢比 %.2f)' %
              (design['c_root'] * 1000, design['c_tip'] * 1000, design['taper']))
    trace.log('翼载荷', '%.1f N/m² (%.1f kg/m²)' %
              (design['W'] / design['S'], design['mtow_kg'] / design['S']))

    # ---------------------------------------------------- 阶段 6 阻力
    trace.section('阶段 6 · 阻力分解与升阻比')
    ld_max, cl_star = design['aero'].ld_max()
    trace.log('奥斯瓦尔德效率 e', '%.3f' % design['e'],
              'e = 1.78·(1-0.045·AR^0.68)-0.64, 再按机身/后掠修正')
    trace.log('最大升阻比 (L/D)max', '%.2f @ CL=%.3f' % (ld_max, cl_star),
              '(L/D)max = 0.5·sqrt(π·AR·e/CD0)')
    trace.log('巡航升力系数', '%.3f' % design['cl_cr'],
              'CL = 2W/(ρ·V²·S)')
    cd_cr = design['aero'].cd_total(design['cl_cr'])
    trace.log('巡航阻力系数', 'CD=%.5f (CD0=%.5f + CDi=%.5f)' %
              (cd_cr, design['cd0'], cd_cr - design['cd0']),
              'CDi = CL²/(π·AR·e)')
    trace.log('巡航所需功率', '%.1f W' % design['P_req_cruise'], 'P = D·V')

    # ---------------------------------------------------- 阶段 7 动力
    trace.section('阶段 7 · 动力系统')
    trace.log('电机', '%s (KV=%d, 最大 %.0f W / %.0f A, %.0f g)' %
              (design['motor'].id, design['motor'].kv, design['motor'].P_max,
               design['motor'].I_max, design['motor'].mass * 1000))
    trace.log('螺旋桨', '%s (直径 %.1f in, 螺距 %.1f in, %d 叶, %.0f g)' %
              (design['prop'].id, design['prop'].D / 0.0254, design['prop'].P / 0.0254,
               design['prop'].nb, design['prop'].mass * 1000))
    trace.log('静态工作点', '%.0f rpm, 推力 %.1f N, 电流 %.1f A, 轴功率 %.0f W' %
              (design['st']['rpm'], design['st']['thrust'], design['st']['current'],
               design['st']['power_shaft']))
    trace.log('巡航工作点', '%.0f rpm, 油门 %.0f%%, 电流 %.1f A, 总效率 %.0f%%' %
              (design['cr']['rpm'], design['cr'].get('throttle', 1.0) * 100,
               design['cr']['current'], design['cr']['eta_total'] * 100))
    trace.log('电调', '%s (持续 %.0f A, 支持 %dS)' %
              (design['esc']['id'], design['esc']['cont_a'], design['esc']['cells_max']))
    trace.log('电池', '%s (%dS, %.0f mAh, %.0f g, %.1f Wh)' %
              (design['batt'].id, design['batt'].cells, design['batt'].cap_ah * 1000,
               design['batt'].mass * 1000, design['batt'].energy_wh))
    trace.log('推重比', '%.2f' % (design['st']['thrust'] / design['W']))
    trace.log('功率载荷', '%.0f W/kg' % (design['motor'].P_max / design['mtow_kg']))

    # ---------------------------------------------------- 阶段 10 稳定性
    trace.section('阶段 10 · 重心与稳定性')
    cla_h = lift_slope_3d(design['htail_spec']['cl_alpha'], design['b_h'] ** 2 /
                          max(design['S_h'], 1e-6), 0.80)
    deps = downwash_gradient(design['aero'].cla_3d, design['AR'])
    mac = design['mac']
    fus_len = design['fus_len']
    S, b = design['S'], design['b']

    def tail_arms(xw):
        """给定机翼前缘位置 -> (l_h, l_v)"""
        if req['layout'] == 'flyingwing':
            return 0.0, 0.50 * fus_len
        if req['layout'] == 'canard':
            return 0.22 * fus_len, 0.60 * fus_len
        arm = max(TAIL_AC_FRAC * fus_len - xw - 0.25 * mac, 0.20 * b)
        return arm, arm

    def x_np_fn(xw):
        lh, _ = tail_arms(xw)
        vh_ = design['S_h'] * lh / (S * mac)
        np_ = neutral_point({'x_ac_wing': 0.25, 'vh': vh_}, design['aero'].cla_3d, cla_h)
        return max(0.25, min(np_, 0.95))

    sm_target = {'endurance': 0.12, 'speed': 0.08, 'payload': 0.10,
                 'stol': 0.12, 'general': 0.10}.get(req['priority'], 0.10)

    x_cg, x_np, x_wing_le, batt_pos, sm = _solve_wing_position(
        design, req, cls, x_np_fn, sm_target, trace)

    l_h, l_v = tail_arms(x_wing_le)
    design['l_h'], design['l_v'] = l_h, l_v
    design['x_wing_le'] = x_wing_le
    design['batt_pos'] = batt_pos
    vh, vv = tail_volume_coefficients(design['S_h'], l_h, design['S_v'],
                                      l_v, S, b, mac)
    trace.log('水平尾容量系数 V_h', '%.3f' % vh, 'V_h = S_h·l_h/(S·MAC)')
    trace.log('垂直尾容量系数 V_v', '%.4f' % vv, 'V_v = S_v·l_v/(S·b)')
    trace.log('尾力臂 l_h / l_v', '%.0f mm / %.0f mm' % (l_h * 1000, l_v * 1000),
              '尾翼气动中心固定在机身 %.0f%% 处; 机翼前缘距机头 %.0f mm' %
              (TAIL_AC_FRAC * 100, x_wing_le * 1000))
    trace.log('下洗梯度 dε/dα', '%.3f' % deps, 'dε/dα ≈ 2a/(π·AR)')
    trace.log('中性点位置', '%.3f MAC' % x_np,
              'x_np = x_ac + V_h·(a_h/a_w)·(1-dε/dα)')
    trace.log('目标静稳定裕度', '%.1f%%' % (sm_target * 100),
              '按设计优先级取值 (长航时取大, 高速取小)')
    cl_h_trim, delta_e = elevator_trim({'x_ac_wing': 0.25, 'vh': vh},
                                       design['aero'].cla_3d, cla_h, x_cg,
                                       design['airfoil_spec']['cm0'], design['cl_cr'])
    trace.log('重心位置', '%.3f MAC' % x_cg, '由各部件质量与位置加权求得')
    trace.log('电池安装位置', '距机头 %.0f mm' % (batt_pos * 1000))
    trace.log('静稳定裕度 SM', '%.1f%%' % (sm * 100), 'SM = (x_np - x_cg)/MAC')
    trace.log('配平升降舵偏角', '%.1f° (需平尾 CL=%.3f)' % (delta_e, cl_h_trim))
    ok_dir, need_vv = _check_directional(vv, fus_len, design['fus_diam'], S, b)
    trace.log('方向稳定性', 'V_v=%.4f (需 ≥%.4f) %s' %
              (vv, need_vv, '满足' if ok_dir else '不满足'))

    # ---------------------------------------------------- 阶段 11 结构
    trace.section('阶段 11 · 结构与主梁')
    n_lim = req['load_factor']
    M_root = wing_root_bending_moment(design['W'], design['b'], n_lim)
    trace.log('设计过载系数 n', '%.1f' % n_lim)
    trace.log('翼根弯矩', '%.1f N·m' % M_root, 'M = 0.9·n·W·b/8 (半椭圆升力分布)')
    # 主梁挠度/应力限值取自故障知识库 (试验故障会收紧这些限值)
    kb_c = kb.active_constraints()
    defl_lim = kb_c.get('spar_deflection', {}).get('params', {}).get('max_ratio', 0.030)
    tube, defl_ratio, sigma, spar_n = select_carbon_tube(
        M_root, design['b'] / 2, defl_lim, 1.5, trace)
    if defl_ratio > defl_lim:
        trace.warn('最大规格碳管 x%d 仍无法满足刚度要求 (挠度比 %.2f%% > %.2f%%), '
                   '需改用箱型梁 / 加大梁高 / 改用玻纤或碳板叠层' %
                   (spar_n, defl_ratio * 100, defl_lim * 100),
                   key='spar_stiffness')

    # 结构质量占比校验
    struct_frac = design['m_struct'] / design['mtow_kg']
    trace.log('结构质量占比', '%.1f%%' % (struct_frac * 100))
    if struct_frac > 0.42:
        trace.warn('结构占比过高 (%.0f%%), 3D 打印件偏重。建议: 改用 LW-PLA 发泡材料、'
                   '减薄壁厚、或在机翼内部开减重孔' % (struct_frac * 100),
                   key='struct_fraction')

    # 颤振速度估计
    v_flutter = _estimate_flutter_speed(design, tube, req['wall_mm'], rho, material)
    trace.log('估计颤振速度', '%.1f m/s' % v_flutter,
              '典型剖面: V_f ≈ 0.45·2b·ω_θ·sqrt(μ), ω_θ=sqrt(GJ/s / I_θ); 一阶估算, 放飞前应做模态验证')
    v_max_est = design['aero'].max_speed_from_power(
        design['W'], design['motor'].P_max * 0.85, rho)
    trace.log('估计最大平飞速度', '%.1f m/s' % v_max_est, 'P_avail = P_req(V) 数值求解')
    flutter_margin = v_flutter / max(v_max_est, 1.0)
    trace.log('颤振裕度', '%.2f' % flutter_margin,
              '裕度 = V_flutter / V_max (要求 ≥ 1.2~1.35)')

    # ---------------------------------------------------- 阶段 12 性能
    trace.section('阶段 12 · 飞行性能')
    v_stall = design['aero'].stall_speed(design['W'], rho)
    v_ldmax = design['aero'].v_ld_max(design['W'], rho)
    v_minp = design['aero'].v_min_power(design['W'], rho)
    v_cruise = req['cruise_ms']
    glide = design['aero'].glide_ratio(v_cruise, design['W'], rho)
    sink = design['aero'].sink_rate(v_ldmax, design['W'], rho)

    # 爬升率 (用巡航工作点推力外推到爬升速度)
    p_avail_climb = design['motor'].P_max * 0.80 * design['cr']['eta_total']
    rc = design['aero'].climb_rate(design['W'], design['v_climb'], p_avail_climb, rho)
    rc = max(rc, 0.0)
    thrust_climb = _thrust_at_speed(design, design['v_climb'], rho)
    climb_angle = design['aero'].climb_angle_deg(design['W'], design['v_climb'],
                                                 thrust_climb, rho)

    # 续航与航程 (用巡航功率 + 实际效率)
    eta_sys = design['cr']['eta_total']
    endurance = design['batt'].energy_wh * 0.85 / max(design['P_req_cruise'] / eta_sys, 1e-6)
    range_km = endurance * v_cruise * 3.6
    # 最优续航速度下的续航
    p_minp = design['aero'].power_required(design['W'], v_minp, rho)
    endurance_max = design['batt'].energy_wh * 0.85 / max(p_minp / eta_sys, 1e-6)

    takeoff = design['aero'].takeoff_ground_roll(
        design['W'], design['st']['thrust'] * 0.8, rho,
        0.04 if req['landing_gear'] != '无' else 0.12)
    landing = design['aero'].landing_ground_roll(
        design['W'], rho, 0.35 if req['landing_gear'] != '无' else 0.15)

    # 实用升限: 爬升率衰减到 0.5 m/s 时的高度 (ISA, 螺旋桨效率随密度下降)
    ceiling = 0.0
    for h in range(0, 8001, 250):
        a_h = isa(float(h))
        rho_h = a_h['rho']
        p_avail_h = (design['motor'].P_max * 0.80 * design['cr']['eta_total']
                     * (rho_h / rho) ** 0.75)
        rc_h = design['aero'].climb_rate(design['W'], design['v_climb'],
                                         p_avail_h, rho_h)
        if rc_h < 0.5:
            ceiling = float(h)
            break
    else:
        ceiling = 8000.0

    trace.log('失速速度 Vs', '%.2f m/s (%.0f km/h)' % (v_stall, v_stall * 3.6),
              'Vs = sqrt(2W/(ρ·S·CLmax)), CLmax=%.3f' % design['aero'].cl_max_3d)
    trace.log('巡航速度', '%.1f m/s (%.0f km/h)' % (v_cruise, v_cruise * 3.6))
    trace.log('最有利速度 V(L/D)max', '%.1f m/s' % v_ldmax)
    trace.log('最小功率速度', '%.1f m/s' % v_minp, 'V_mp = V(L/D)max·3^(-1/4)')
    trace.log('最大速度', '%.1f m/s (%.0f km/h)' % (v_max_est, v_max_est * 3.6))
    trace.log('滑翔比', '%.1f : 1 @ 巡航' % glide)
    trace.log('最小下沉率', '%.2f m/s' % sink)
    trace.log('爬升率', '%.2f m/s (爬升角 %.1f°)' % (rc, climb_angle))
    trace.log('续航 (巡航速度)', '%.2f h (%.0f 分钟)' % (endurance, endurance * 60),
              't = E_usable / (P_req/η)')
    trace.log('续航 (最小功率速度)', '%.2f h (%.0f 分钟)' % (endurance_max, endurance_max * 60))
    trace.log('航程', '%.0f km' % range_km, 'R = V·t')

    # ---- 指标达成度核对: 实际结果与用户要求逐项比对
    if endurance < req['endurance_h'] * 0.90:
        trace.warn('续航未达标: 目标 %.2f h, 实际仅 %.2f h (巡航) / %.2f h (最小功率速度), '
                   '缺口 %.0f%%。%s'
                   % (req['endurance_h'], endurance, endurance_max,
                      (1 - endurance / req['endurance_h']) * 100,
                      '原因是库内最大电池能量不足: 需求约 %.0f Wh, '
                      '所选电池可用仅 %.0f Wh。'
                      % (batt_need, design['batt'].energy_wh * 0.85)
                      if batt_shortfall > 0 else
                      '原因是巡航功率需求高于预估。'),
                   key='endurance_short')
    if not converged:
        trace.warn('总体尺寸迭代在 %d 轮内未完全收敛 (残差 %.2f%%), 结果为最后一次迭代的近似解, '
                   '建议人工复核关键尺寸。' % (it, design['_rel'] * 100),
                   key='not_converged')
    if req['launch'] in ('手抛', '弹射'):
        trace.log('起飞滑跑距离 (参考)', '%.1f m' % takeoff, '能量法近似')
    else:
        trace.log('起飞滑跑距离', '%.1f m' % takeoff, '能量法近似, 摩擦系数 0.04')

    # ---------------------------------------------------- 阶段 13 舵面与舵机
    trace.section('阶段 13 · 舵面与舵机')
    servo, hinge = _size_control_surfaces(design, req, rho, v_max_est, trace)

    # ---------------------------------------------------- 阶段 14 故障规避
    trace.section('阶段 14 · 故障知识库约束校验')

    # ---- 组装最终 design dict
    motor_dt, motor_temp, _ = design['motor'].thermal_load(
        design['cr']['current'], 25.0, v_cruise)
    batt_temp = 25.0 + (design['cr']['current'] ** 2 * design['batt'].r) * 6.0

    prop_clear = _prop_clearance(design, req)

    out = {
        'name': req['name'],
        'cls': req['cls'],
        'class_name': req['class_name'],
        'requirements': req,
        'atmosphere': atm,
        'generated_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'iterations': it,
        'converged': converged,

        # ---- 质量
        'mtow_kg': design['mtow_kg'],
        'empty_kg': design['m_empty'],
        'payload_kg': design['m_payload'],
        'battery_kg': design['batt'].mass,
        'mass_breakdown': {
            '结构 (机翼+机身+尾翼+起落架)': design['m_struct'],
            '动力系统 (电机+桨+电调)': design['m_prop_sys'],
            '电池': design['batt'].mass,
            '航电': design['m_avionics'],
            '舵机': design['m_servos'],
            '线束/紧固件/其他': design['m_misc'],
            '有效载荷': design['m_payload'],
        },
        'structure_detail': {k: v for k, v in design['struct'].items()
                             if not k.startswith('sigma')},

        # ---- 机翼
        'wing': {
            'area': design['S'], 'span': design['b'], 'ar': design['AR'],
            'mac': design['mac'], 'root_chord': design['c_root'],
            'tip_chord': design['c_tip'], 'taper': design['taper'],
            'sweep_deg': design['sweep'], 'dihedral_deg': design['dihedral'],
            'airfoil': design['airfoil_spec'], 'reynolds': design['Re'],
            'wing_loading': design['W'] / design['S'],
            'cl_max_3d': design['aero'].cl_max_3d,
            'cla_3d': design['aero'].cla_3d,
            'polar': design['polar'],
        },

        # ---- 尾翼
        'tail': {
            'S_h': design['S_h'], 'S_v': design['S_v'],
            'l_h': design['l_h'], 'l_v': design['l_v'],
            'chord_h': design['c_h'], 'chord_v': design['c_v'],
            'span_h': design['b_h'], 'span_v': design['b_v'],
            'vh': vh, 'vv': vv,
            'airfoil_h': design['htail_spec'], 'airfoil_v': design['vtail_spec'],
        },

        # ---- 机身
        'fuselage': {
            'length': design['fus_len'], 'diameter': design['fus_diam'],
            'fineness': design['fineness'],
        },

        # ---- 气动
        'aero': {
            'cd0': design['cd0'], 'e': design['e'], 'ld_max': ld_max,
            'cl_star': cl_star, 'cd_parts': design['cd_parts'],
            'reynolds': design['re_info'],
        },

        # ---- 性能
        'performance': {
            'v_stall': v_stall, 'v_cruise': v_cruise, 'v_max': v_max_est,
            'v_ldmax': v_ldmax, 'v_minpower': v_minp,
            'glide_ratio': glide, 'sink_rate': sink,
            'climb_rate': rc, 'climb_angle': climb_angle,
            'endurance_h': endurance, 'endurance_max_h': endurance_max,
            'range_km': range_km, 'takeoff_roll': takeoff,
            'landing_roll': landing,
            'service_ceiling_m': ceiling,
            'prop_clearance_mm': prop_clear,
            'power_required_cruise': design['P_req_cruise'],
            'power_required_climb': design['P_req_climb'],
            'cl_cruise': design['cl_cr'],
        },

        # ---- 动力
        'propulsion': {
            'motor': design['motor'].spec, 'prop': design['prop'].spec,
            'esc': design['esc'], 'battery': design['batt'].spec,
            'cells': design['batt'].cells,
            'voltage': design['batt'].v_nom,
            'static_thrust': design['st']['thrust'],
            'static_rpm': design['st']['rpm'],
            'static_current': design['st']['current'],
            'cruise_rpm': design['cr']['rpm'],
            'cruise_current': design['cr']['current'],
            'cruise_throttle': design['cr'].get('throttle', 1.0),
            'cruise_eta': design['cr']['eta_total'],
            'cruise_current_ratio': design['cr']['current'] / design['motor'].I_max,
            'peak_current': design['peak_current'],
            'esc_to_peak_ratio': design['esc']['cont_a'] / max(design['peak_current'], 1e-6),
            'esc_cells_max': design['esc']['cells_max'],
            'battery_c_usage': design['cr']['current'] / design['batt'].cap_ah,
            'battery_energy_density': design['batt'].energy_density,
            'battery_temp_c': batt_temp,
            'motor_temp_c': motor_temp,
            'motor_temp_rise': motor_dt,
            'thrust_to_weight': design['st']['thrust'] / design['W'],
            'power_loading': design['motor'].P_max / design['mtow_kg'],
            'tip_mach': design['prop'].tip_mach(design['st']['rpm'], req['altitude_m']),
            'bec_margin': design['esc']['bec_a'] / max(
                design['n_servo'] * servo['mass_g'] / 1000.0 * 12.0 + 0.4, 1e-6),
        },

        # ---- 稳定性
        'stability': {
            'x_cg': x_cg, 'x_np': x_np, 'sm': sm, 'sm_target': sm_target,
            'battery_x': batt_pos, 'elevator_trim_deg': delta_e,
            'cl_tail_trim': cl_h_trim, 'deps_dalpha': deps,
            'directional_ok': ok_dir,
        },

        # ---- 结构
        'structure': {
            'root_moment': M_root, 'spar': tube, 'spar_count': spar_n,
            'deflection_ratio': defl_ratio,
            'stress_mpa': sigma / 1e6, 'n_limit': n_lim,
            'flutter_speed': v_flutter, 'flutter_margin': flutter_margin,
        },

        # ---- 舵面与舵机
        'servos': {
            'count': design['n_servo'], 'servo': servo,
            'hinge_moment': hinge, 'torque_margin':
                servo['torque_kgcm'] * 0.0980665 / max(hinge, 1e-6),
        },

        # ---- 材料与打印
        'materials': {
            'material_id': material['id'], 'material': material,
            'frame_material_id': frame_material['id'],
            'frame_material': frame_material,
            'structure_mode': req['structure_mode'],
            'wall_mm': req['wall_mm'], 'infill': req['infill'],
            'rib_spacing_m': req['rib_spacing_m'],
            'roughness': req['roughness'], 'bed_mm': req['bed_mm'],
        },

        # ---- 几何 (供 CAD 生成)
        'geometry_mm': _build_geometry_mm(design, req, batt_pos, prop_clear, tube),

        # ---- 参考机型
        'similar_aircraft': find_similar(req['cls'], design['mtow_kg'],
                                         design['b'], 5),
        'airfoil_candidates': airfoil_scores[:8],
        'trace': trace,
        'elapsed_s': time.time() - t0,
    }

    # ---- 故障知识库校验
    violations, passed = kb.check_design(out)
    out['fault_check'] = {'violations': violations, 'passed': passed}
    if violations:
        for v in violations:
            trace.fail('[%s] %s —— %s' % (v['name'], v['msg'],
                                          '来源故障: ' + ', '.join(v['source_faults'])
                                          if v['source_faults'] else ''))
    else:
        trace.log('约束校验', '全部 %d 项约束通过' % len(passed))
    if passed:
        trace.log('已规避的历史故障', '%d 类' % len(passed))
        for p in passed[:10]:
            if p['source_faults']:
                trace.log('  ' + p['name'],
                          '%s (来自故障 %s)' % (p['msg'], ', '.join(p['source_faults'])))

    prog('完成', 1.0)
    return out


# ============================================================ 子模块
def _size_tail(req, cls, S, b, mac, fus_len, stats, q):
    """
    尾翼尺寸 (尾容量系数法)。

    尾力臂由机身长度约束: 尾翼气动中心固定在机身尾部 88% 处,
    机翼气动中心在机翼前缘后 25% MAC 处, 因此
        l_h = 0.88·L_fus - x_wing_le - 0.25·MAC
    机翼纵向位置由重心/静稳定裕度求解器确定 (见 _solve_wing_position),
    这里取初始机翼位置 x_wing_le = 0.28·L_fus。
    """
    layout = req['layout']
    vh_lo, vh_hi = cls['tail_volume_h']
    vv_lo, vv_hi = cls['tail_volume_v']

    if layout == 'flyingwing':
        vh = 0.0
        vv = vv_lo * 1.2
    elif layout == 'canard':
        vh = vh_lo * 0.8
        vv = vv_lo + (vv_hi - vv_lo) * 0.5
    else:
        vh = vh_lo + (vh_hi - vh_lo) * (0.35 + 0.4 * q)
        vv = vv_lo + (vv_hi - vv_lo) * 0.5

    # 尾力臂 (由机身长度与初始机翼位置确定)
    x_wing_le = WING_LE_FRAC * fus_len
    if layout == 'flyingwing':
        l_h = 0.0
        l_v = 0.50 * fus_len
    elif layout == 'canard':
        l_h = 0.22 * fus_len
        l_v = 0.60 * fus_len
    else:
        l_h = TAIL_AC_FRAC * fus_len - x_wing_le - 0.25 * mac
        l_v = l_h
    l_h = max(l_h, 0.20 * b)
    l_v = max(l_v, 0.20 * b)

    if layout == 'flyingwing':
        S_h = 0.0
        c_h = mac
        b_h = 0.0
    else:
        S_h = vh * S * mac / max(l_h, 1e-6)
        ar_h = 4.0 if req['cls'] != 'large' else 4.5
        b_h = math.sqrt(ar_h * S_h)
        c_h = S_h / b_h

    S_v = vv * S * b / max(l_v, 1e-6)
    ar_v = 1.8
    b_v = math.sqrt(ar_v * S_v)
    c_v = S_v / b_v
    return S_h, S_v, l_h, l_v, c_h, c_v, b_h, b_v


def _size_fuselage(req, cls, b, mac, m_payload, m_avionics):
    """机身尺寸 (容积法 + 长细比)"""
    f_lo, f_hi = cls['fuselage_fineness']
    # 机身长度: 常规布局需容纳机翼与尾翼, 取翼展的 0.60~0.65 倍
    if req['layout'] == 'flyingwing':
        L = b * 0.42
    elif req['layout'] == 'canard':
        L = b * 0.50
    else:
        L = b * (0.64 if req['cls'] == 'small' else 0.60)
    L = max(L, mac * 2.2)

    # 容积需求
    v_payload = m_payload / 1400.0
    v_avionics = m_avionics / 900.0
    v_batt = 0.06 / 1700.0 * max(1.0, m_payload * 4)     # 电池占位预估
    v_need = (v_payload + v_avionics + v_batt) * 1.8      # 填充系数
    d_vol = math.sqrt(4 * v_need / (math.pi * L)) if L > 0 else 0.05

    # 长细比约束
    d_ratio = L / f_hi
    d = max(d_vol, d_ratio * 0.75)
    d = max(d, mac * 0.35)
    d = min(d, L / f_lo)

    fineness = L / d if d > 0 else f_lo
    return L, d, fineness


def _select_battery(E_need_wh, req, cls, stats, trace, cost_saving=False):
    """按能量需求与电流需求选电池。

    硬约束: 可用能量 >= 需求, 节数落在量级范围。
    成本规则 (cost_saving): 在满足硬约束的候选中, 把参考单价以 12% 权重并入
    "能量最接近需求"的排序, 避免选到容量远大于所需且昂贵的电池。
    """
    from .propulsion import BATTERY_DB, Battery as _B, battery_price_cny
    best = None
    cands = []
    for s in BATTERY_DB:
        b = _B(s)
        if b.energy_wh * 0.85 < E_need_wh:
            continue
        # 节数合理性: 小型 2~4S, 中型 4~8S, 大型 8~16S
        lo, hi = {'small': (2, 6), 'medium': (4, 12), 'large': (8, 16)}[req['cls']]
        if not (lo <= b.cells <= hi):
            continue
        cands.append(b)
    if not cands:
        return None
    max_price = max(battery_price_cny(b.cap_ah * 1000, b.cells) for b in cands) or 1.0

    def _key(b):
        diff = abs(b.energy_wh * 0.85 - E_need_wh) / max(E_need_wh, 1)
        if cost_saving:
            price = battery_price_cny(b.cap_ah * 1000, b.cells) / max_price
            return (diff + 0.12 * price, -b.energy_density)
        return (diff, -b.energy_density)

    cands.sort(key=_key)
    best = cands[0]
    if trace is not None:
        trace.log('电池选型', '%s (需 %.0f Wh, 选 %.0f Wh, 能量密度 %.0f Wh/kg, 参考价 %.0f 元)' %
                  (best.id, E_need_wh, best.energy_wh * 0.85, best.energy_density,
                   battery_price_cny(best.cap_ah * 1000, best.cells)),
                  '规则: 可用能量 ≥ 需求, 且节数落在量级推荐范围'
                  + ('; 成本规则: 单价以 12% 权重参与候选排序' if cost_saving else ''))
    return best


def _biggest_battery():
    from .propulsion import BATTERY_DB
    return max(BATTERY_DB, key=lambda s: s['capacity_mah'] * s['cells'])


def _guess_servo(cls):
    idx = {'small': 2, 'medium': 4, 'large': 6}[cls['id']]
    return SERVO_DB[min(idx, len(SERVO_DB) - 1)]


def _propulsion_rules_from_kb(kb):
    """把故障知识库中与动力相关的约束转成动力匹配的打分规则"""
    rules = []
    act = kb.active_constraints()

    if 'motor_thermal' in act:
        lim = act['motor_thermal']['params'].get('max_load_ratio', 0.80)

        def r_motor(motor, prop, st, cr, lim=lim):
            load = cr['current'] / motor.I_max
            if load > lim:
                return 30 * (load - lim) / max(1 - lim, 1e-6), \
                    '电机热余量约束: 巡航负载 %.0f%% > %.0f%%' % (load * 100, lim * 100)
            return 0, None
        rules.append(r_motor)

    if 'tip_speed' in act:
        lim = act['tip_speed']['params'].get('max_mach', 0.72)

        def r_tip(motor, prop, st, cr, lim=lim):
            tm = prop.tip_speed(st['rpm']) / 340.3
            if tm > lim:
                return 25 * (tm - lim) / 0.1, '桨尖马赫数约束: %.2f > %.2f' % (tm, lim)
            return 0, None
        rules.append(r_tip)

    if 'cruise_throttle' in act:
        lim = act['cruise_throttle']['params'].get('max', 0.75)

        def r_thr(motor, prop, st, cr, lim=lim):
            th = cr.get('throttle', 1.0)
            if th > lim:
                return 20 * (th - lim) / 0.25, '巡航油门约束: %.0f%% > %.0f%%' % (th * 100, lim * 100)
            return 0, None
        rules.append(r_thr)

    if 'esc_margin' in act:
        f = act['esc_margin']['params'].get('factor', 1.30)

        def r_esc(motor, prop, st, cr, f=f):
            peak = max(st['current'], cr['current'] * 1.3)
            if peak * f > motor.I_max * 1.5:
                return 15, '电调余量约束: 峰值电流 %.0f A 偏大' % peak
            return 0, None
        rules.append(r_esc)

    return rules


def _solve_battery_position(design, req, x_cg_target, x_wing_le):
    """
    给定机翼前缘位置, 求电池安装位置使重心落在目标位置。

    坐标系: x = 0 为机头, 沿机身轴线向后为正 (单位 m)。
    x_cg / x_cg_target 以 MAC 前缘为基准归一化。

    返回 (x_cg 归一化, 电池绝对位置 m)
    """
    mac = design['mac']
    fus_len = design['fus_len']

    pos = {
        'motor': 0.02 if req['prop_position'] == 'tractor' else fus_len * 0.92,
        'prop': 0.0 if req['prop_position'] == 'tractor' else fus_len * 0.95,
        'esc': 0.08 * fus_len,
        'avionics': 0.20 * fus_len,
        'payload': 0.34 * fus_len,
        'struct_wing': x_wing_le + 0.35 * design['c_root'],
        'struct_fus': 0.45 * fus_len,
        'struct_tail': TAIL_AC_FRAC * fus_len,
        'servos': x_wing_le + 0.40 * design['c_root'],
        'misc': 0.45 * fus_len,
    }
    mass = {
        'motor': design['motor'].mass,
        'prop': design['prop'].mass,
        'esc': design['esc']['mass_g'] / 1000.0,
        'avionics': design['m_avionics'],
        'payload': design['m_payload'],
        'struct_wing': design['struct']['机翼结构'],
        'struct_fus': design['struct']['机身结构'],
        'struct_tail': design['struct']['尾翼结构'],
        'servos': design['m_servos'],
        'misc': design['m_misc'],
    }
    m_batt = design['batt'].mass
    m_fixed = sum(mass.values())
    m_total = m_fixed + m_batt
    moment_fixed = sum(mass[k] * pos[k] for k in mass)

    x_cg_abs_target = x_wing_le + x_cg_target * mac
    xb = (x_cg_abs_target * m_total - moment_fixed) / max(m_batt, 1e-9)
    xb = max(0.03 * fus_len, min(0.90 * fus_len, xb))
    xcg = (moment_fixed + m_batt * xb) / m_total
    return (xcg - x_wing_le) / mac, xb


def _solve_wing_position(design, req, cls, x_np_fn, sm_target, trace):
    """
    求解机翼纵向位置与电池位置, 使静稳定裕度达到目标值。

    耦合关系:
      机翼前移 d  ->  重心相对 MAC 后移 d/MAC  (SM 减小)
                  ->  尾力臂增大 d, V_h 增大, 中性点后移 (SM 略增)
      净效果: SM 随 x_wing_le 减小而减小, 可用简单迭代求解。

    x_np_fn(x_wing_le) -> 中性点位置 (由调用方按当前尾力臂计算)
    返回 (x_cg, x_np, x_wing_le, batt_pos, l_h_eff)
    """
    mac = design['mac']
    fus_len = design['fus_len']
    x_wing_le = WING_LE_FRAC * fus_len
    lo, hi = 0.10 * fus_len, 0.55 * fus_len

    best = None
    for _ in range(60):
        x_np = x_np_fn(x_wing_le)
        x_cg_target = x_np - sm_target
        x_cg, xb = _solve_battery_position(design, req, x_cg_target, x_wing_le)
        sm = x_np - x_cg
        best = (x_cg, x_np, x_wing_le, xb, sm)
        err = sm - sm_target
        if abs(err) < 0.004:
            break
        # 机翼前移 -> SM 减小
        x_wing_le = max(lo, min(hi, x_wing_le - err * mac * 0.55))

    x_cg, x_np, x_wing_le, xb, sm = best
    return x_cg, x_np, x_wing_le, xb, sm


def _check_directional(vv, fus_len, fus_diam, S, b):
    ratio = (fus_len * fus_diam) / max(S, 1e-6)
    need = 0.020 + 0.010 * min(3.0, ratio)
    return vv >= need, need


def _estimate_flutter_speed(design, tube, wall_mm, rho, material):
    """
    机翼颤振速度的一阶估算 (典型剖面弯扭颤振)。

    【模型】
      扭转固有频率:
          K_θ = GJ / s            (N·m/rad, s = 半翼展, 悬臂扭转刚度)
          I_θ = m_half · r_g²     (kg·m²,   r_g ≈ 0.25·c 回转半径)
          ω_θ = sqrt(K_θ / I_θ)

      质量比:
          μ = m' / (π·ρ·b²)       (m' = 半翼单位展长质量, b = 半弦长)

      典型剖面弯扭颤振速度 (Bisplinghoff 一阶近似):
          V_f ≈ 0.45 · 2b · ω_θ · sqrt(μ)

    【抗扭刚度 GJ】
      碳管:   GJ_tube = G_cf · J,  J = π/2·(ro⁴ - ri⁴),  G_cf = 20 GPa
      蒙皮:   Bredt-Batho  GJ_skin = 4·A²·t·G / P
              A = 翼型截面面积, P = 截面周长, t = 壁厚, G = 打印材料剪切模量
      打印件各向异性且存在蠕变, 有效剪切模量取 G = 0.5·E/(2(1+ν))

    【适用范围与局限】
      本式为一阶估算, 忽略: 舵面自由间隙与质量不平衡 (舵面颤振)、
      机身/尾翼耦合、发动机/电机振动激励、非定常气动力。
      实际放飞前应做模态分析或地面振动试验; 故障知识库另设 1.2~1.35 倍裕度约束。
    """
    b = design['b']
    s = b / 2.0
    c = design['mac']
    b_semi = c / 2.0

    # ---- 抗扭刚度
    ro = tube['od_mm'] / 2000.0
    ri = tube['id_mm'] / 2000.0
    J_tube = math.pi / 2.0 * (ro ** 4 - ri ** 4)
    GJ_tube = 20e9 * J_tube

    upper, lower = airfoil_coords(design['airfoil_spec']['thickness'],
                                  design['airfoil_spec']['camber'],
                                  design['airfoil_spec']['camber_pos'],
                                  design['airfoil_spec'].get('le_factor', 1.0),
                                  design['airfoil_spec'].get('reflex', 0.0), 30)
    from .airfoil import section_area_centroid, airfoil_loop
    loop = airfoil_loop(upper, lower)
    area, _ = section_area_centroid(loop)
    perim = 2.0 * (1.0 + 0.6 * design['airfoil_spec']['thickness'])
    t = wall_mm / 1000.0
    E_mat = material['tensile_mpa'] * 1e6
    G_skin = 0.5 * E_mat / (2.0 * (1.0 + 0.35))
    A = area * c * c
    P = perim * c
    GJ_skin = 4.0 * A * A * t * G_skin / P if P > 0 else 0.0
    GJ = GJ_tube + GJ_skin

    # ---- 扭转频率
    m_wing_half = design['struct']['机翼结构'] / 2.0
    r_g = 0.25 * c
    I_theta = m_wing_half * r_g * r_g
    if I_theta <= 0 or s <= 0:
        return 200.0
    K_theta = GJ / s
    omega = math.sqrt(K_theta / I_theta)

    # ---- 质量比
    m_prime = m_wing_half / s
    mu = m_prime / (math.pi * rho * b_semi * b_semi)
    if mu <= 0:
        return 200.0

    v_f = 0.45 * 2.0 * b_semi * omega * math.sqrt(mu)
    return max(5.0, v_f)


def _thrust_at_speed(design, V, rho):
    """用电机模型外推给定速度下的推力"""
    try:
        r = design['motor'].solve(design['prop'], design['batt'].v_nom, V, rho, 0.85)
        return r['thrust']
    except Exception:
        return design['st']['thrust'] * 0.7


def _size_control_surfaces(design, req, rho, v_max, trace):
    """舵面尺寸与舵机选型"""
    mac = design['mac']
    b = design['b']
    q = 0.5 * rho * v_max * v_max

    # 副翼: 占半翼展 40%, 弦长 25% MAC
    ail_span = 0.40 * b / 2
    ail_chord = 0.25 * mac
    S_ail = ail_span * ail_chord
    # 升降舵: 占平尾 40%
    S_elev = design['S_h'] * 0.40 if design['S_h'] > 0 else 0.10 * design['S']
    elev_chord = design['c_h'] * 0.40
    # 方向舵: 占垂尾 40%
    S_rud = design['S_v'] * 0.40
    rud_chord = design['c_v'] * 0.40

    h_ail = control_surface_hinge_moment(S_ail, ail_chord, v_max, rho, 0.50, 0.02)
    h_elev = control_surface_hinge_moment(S_elev, elev_chord, v_max, rho, 0.55, 0.02)
    h_rud = control_surface_hinge_moment(S_rud, rud_chord, v_max, rho, 0.45, 0.02)
    h_max = max(h_ail, h_elev, h_rud)

    trace.log('副翼', '展长 %.0f mm × 弦长 %.0f mm, 面积 %.4f m²' %
              (ail_span * 1000, ail_chord * 1000, S_ail),
              '规则: 半翼展的 40%, 弦长 25% MAC')
    if design['S_h'] > 0:
        trace.log('升降舵', '面积 %.4f m², 弦长 %.0f mm' % (S_elev, elev_chord * 1000),
                  '规则: 平尾面积的 40%')
    trace.log('方向舵', '面积 %.4f m², 弦长 %.0f mm' % (S_rud, rud_chord * 1000),
              '规则: 垂尾面积的 40%')
    trace.log('最大铰链力矩', '%.3f N·m @ Vmax=%.1f m/s' % (h_max, v_max),
              'H = q·S·c·(Cf + 0.18·Cl)')

    # 成本模式只改变"力矩达标候选"中的价格取舍, 力矩系数硬约束不变
    servo = select_servo(h_max, 2.0, trace, req['cost_saving'])
    design['_surfaces'] = {
        'aileron': {'span': ail_span, 'chord': ail_chord, 'area': S_ail},
        'elevator': {'area': S_elev, 'chord': elev_chord},
        'rudder': {'area': S_rud, 'chord': rud_chord},
    }
    return servo, h_max


def _prop_clearance(design, req):
    """螺旋桨离地间隙 (mm)"""
    prop_d = design['prop'].D
    r = prop_d / 2
    fus_r = design['fus_diam'] / 2
    gear_h = float(req.get('_gear_h') or 0.0)
    return max(0.0, (gear_h + fus_r - r) * 1000)


def _build_geometry_mm(design, req, batt_pos, prop_clear, tube=None):
    """生成 CAD 用的几何参数 (全部 mm / 度)"""
    fus_len = design['fus_len'] * 1000
    fus_d = design['fus_diam'] * 1000
    b = design['b'] * 1000
    c_root = design['c_root'] * 1000
    c_tip = design['c_tip'] * 1000
    mac = design['mac'] * 1000
    x_wing_le = design.get('x_wing_le', WING_LE_FRAC * design['fus_len']) * 1000
    z_wing = {'high': fus_d * 0.45, 'mid': 0.0, 'low': -fus_d * 0.42}.get(
        req['wing_config'], fus_d * 0.45)
    # 尾翼前缘: 气动中心在机身尾部 TAIL_AC_FRAC 处, 前缘再前移 25% 弦长
    x_tail_ac = TAIL_AC_FRAC * fus_len
    x_htail_le = x_tail_ac - 0.25 * design['c_h'] * 1000
    x_vtail_le = x_tail_ac - 0.25 * design['c_v'] * 1000

    prop_d = design['prop'].D * 1000
    prop_x = 0.0 if req['prop_position'] == 'tractor' else fus_len
    prop_z = 0.0

    return {
        'wing': {
            'span': b, 'root_chord': c_root, 'tip_chord': c_tip, 'mac': mac,
            'sweep_deg': design['sweep'], 'dihedral_deg': design['dihedral'],
            'incidence_deg': 2.0,
            'x_root_le': x_wing_le, 'z_root': z_wing,
            'airfoil': design['airfoil_spec'],
            'taper': design['taper'],
        },
        'htail': {
            'span': design['b_h'] * 1000, 'chord': design['c_h'] * 1000,
            'area': design['S_h'] * 1e6, 'x_le': x_htail_le,
            'z': 0.0, 'airfoil': design['htail_spec'],
            'thickness': design['htail_spec']['thickness'],
        },
        'vtail': {
            'span': design['b_v'] * 1000, 'chord': design['c_v'] * 1000,
            'area': design['S_v'] * 1e6, 'x_le': x_vtail_le,
            'airfoil': design['vtail_spec'],
            'thickness': design['vtail_spec']['thickness'],
        },
        'fuselage': {
            'length': fus_len, 'diameter': fus_d,
            'nose_len': fus_len * 0.20, 'tail_len': fus_len * 0.28,
            'battery_x': batt_pos * 1000,
            'wall_mm': req['wall_mm'], 'infill': req['infill'],
        },
        'prop': {
            'diameter': prop_d, 'hub': design['prop'].hub * 1000,
            'blades': design['prop'].nb, 'x': prop_x, 'z': prop_z,
            'position': req['prop_position'],
        },
        'motor': {
            'id': design['motor'].id, 'stator': design['motor'].spec['stator'],
            'mass_g': design['motor'].mass * 1000,
        },
        'spar': {
            'id': tube['id'] if tube else '',
            'od': tube['od_mm'] if tube else 0.0,
            'id_mm': tube['id_mm'] if tube else 0.0,
            'count': design.get('spar_count', 1),
        },
        'gear_height_mm': float(req.get('_gear_h') or 0.0) * 1000,
        'prop_clearance_mm': prop_clear,
        'bed_mm': req['bed_mm'],
        'structure_mode': req['structure_mode'],
        'frame_material': req['frame_material_id'],
    }
