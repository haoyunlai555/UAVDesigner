# -*- coding: utf-8 -*-
"""
故障知识库 + 规则化故障因果推理 + 故障规避约束
===============================================

【设计原则】
本模块不是 AI。它由三部分组成:
  1. 故障模式库 (Failure Mode Library) —— 每种故障模式写明「触发现象关键词」、
     「机理 (Mechanism)」、「证据检验函数」、「预防措施 (Design Rule)」。
  2. 证据打分推理 —— 把故障记录 (现象 + 飞行条件 + 当时的设计参数) 送入所有故障模式,
     每个模式给出 0~1 的支持度, 按支持度排序得出最可能的根因。
  3. 规避约束库 —— 从已确认的故障中派生可机器校验的约束,
     在后续设计中被强制执行, 从而"以后避免此故障"。

用户每记录一条新故障, 系统:
  (a) 自动推理根因并给出置信度;
  (b) 派生新的规避约束 (可由用户修订参数);
  (c) 持久化保存;
  (d) 之后的所有设计都会执行这些约束, 并在报告中标注"已规避 XX 故障"。
"""

import json
import math
import os
import time
import uuid


# ============================================================ 证据辅助
def _get(d, *keys, default=None):
    """按多级 key 取值, 任一级缺失返回 default"""
    cur = d
    for k in keys:
        if cur is None or not isinstance(cur, dict):
            return default
        cur = cur.get(k)
    return default if cur is None else cur


def _kw_hit(text, keywords):
    """关键词命中列表"""
    t = (text or '').lower()
    return [k for k in keywords if k.lower() in t]


def _score(value, warn_lo=None, warn_hi=None, hard_lo=None, hard_hi=None):
    """
    把一个数值映射为 0~1 的"问题支持度"。
    落在 warn 区间外开始计分, 超出 hard 区间给满分。
    """
    s = 0.0
    if warn_lo is not None and value < warn_lo:
        span = (warn_lo - hard_lo) if hard_lo is not None else warn_lo * 0.5
        s = max(s, min(1.0, (warn_lo - value) / max(span, 1e-9)))
    if warn_hi is not None and value > warn_hi:
        span = (hard_hi - warn_hi) if hard_hi is not None else warn_hi * 0.5
        s = max(s, min(1.0, (value - warn_hi) / max(span, 1e-9)))
    return s


# ============================================================ 约束注册表
# 每个约束: id -> dict(name, desc, unit, check(design, params) -> (ok, actual, limit, msg))
# params 可被故障知识库覆盖 (例如把余量从 1.25 提高到 1.45)


def _c_motor_thermal(d, p):
    margin = p.get('max_load_ratio', 0.80)
    load = _get(d, 'propulsion', 'cruise_current_ratio', default=None)
    if load is None:
        return True, None, margin, '缺少巡航电流数据, 跳过'
    ok = load <= margin
    return ok, load, margin, ('巡航电流占电机额定 %.0f%% (上限 %.0f%%)' % (load * 100, margin * 100))


def _c_esc_margin(d, p):
    need = p.get('factor', 1.30)
    ratio = _get(d, 'propulsion', 'esc_to_peak_ratio', default=None)
    if ratio is None:
        return True, None, need, '缺少电调数据, 跳过'
    return ratio >= need, ratio, need, ('电调持续电流/峰值电流 = %.2f (下限 %.2f)' % (ratio, need))


def _c_battery_c(d, p):
    limit = p.get('max_c', 0.85)
    c = _get(d, 'propulsion', 'battery_c_usage', default=None)
    if c is None:
        return True, None, limit, '缺少电池数据, 跳过'
    return c <= limit, c, limit, ('电池放电倍率使用率 %.2fC (上限 %.2fC)' % (c, limit))


def _c_static_margin(d, p):
    lo = p.get('min', 0.05)
    hi = p.get('max', 0.20)
    sm = _get(d, 'stability', 'sm', default=None)
    if sm is None:
        return True, None, None, '缺少静稳定裕度数据, 跳过'
    ok = lo <= sm <= hi
    return ok, sm, (lo, hi), ('静稳定裕度 %.1f%% (允许 %.0f%%~%.0f%%)' % (sm * 100, lo * 100, hi * 100))


def _c_thrust_to_weight(d, p):
    lo = p.get('min', 0.35)
    tw = _get(d, 'propulsion', 'thrust_to_weight', default=None)
    if tw is None:
        return True, None, lo, '缺少推重比数据, 跳过'
    return tw >= lo, tw, lo, ('推重比 %.2f (下限 %.2f)' % (tw, lo))


def _c_wing_loading(d, p):
    hi = p.get('max', 60.0)
    wl = _get(d, 'wing', 'wing_loading', default=None)
    if wl is None:
        return True, None, hi, '缺少翼载荷数据, 跳过'
    return wl <= hi, wl, hi, ('翼载荷 %.1f N/m² (上限 %.1f)' % (wl, hi))


def _c_flutter_speed(d, p):
    lo = p.get('min_factor', 1.20)
    ratio = _get(d, 'structure', 'flutter_margin', default=None)
    if ratio is None:
        return True, None, lo, '缺少颤振裕度数据, 跳过'
    return ratio >= lo, ratio, lo, ('最大速度/估计颤振速度 = %.2f (下限 %.2f)' % (ratio, lo))


def _c_servo_torque(d, p):
    need = p.get('factor', 2.0)
    ratio = _get(d, 'servos', 'torque_margin', default=None)
    if ratio is None:
        return True, None, need, '缺少舵机数据, 跳过'
    return ratio >= need, ratio, need, ('舵机力矩余量 %.2fx (下限 %.2fx)' % (ratio, need))


def _c_prop_clearance(d, p):
    need = p.get('min_mm', 40.0)
    cl = _get(d, 'geometry_mm', 'prop_clearance_mm', default=None)
    if cl is None:
        return True, None, need, '缺少桨叶离地间隙数据, 跳过'
    return cl >= need, cl, need, ('螺旋桨离地间隙 %.0f mm (下限 %.0f mm)' % (cl, need))


def _c_bec_current(d, p):
    need = p.get('factor', 1.50)
    ratio = _get(d, 'propulsion', 'bec_margin', default=None)
    if ratio is None:
        return True, None, need, '缺少 BEC 数据, 跳过'
    return ratio >= need, ratio, need, ('BEC 电流余量 %.2fx (下限 %.2fx)' % (ratio, need))


def _c_tip_speed(d, p):
    hi = p.get('max_mach', 0.72)
    tm = _get(d, 'propulsion', 'tip_mach', default=None)
    if tm is None:
        return True, None, hi, '缺少桨尖马赫数数据, 跳过'
    return tm <= hi, tm, hi, ('桨尖马赫数 %.2f (上限 %.2f)' % (tm, hi))


def _c_wall_thickness(d, p):
    lo = p.get('min_mm', 1.2)
    w = _get(d, 'materials', 'wall_mm', default=None)
    if w is None:
        return True, None, lo, '缺少壁厚数据, 跳过'
    return w >= lo, w, lo, ('打印壁厚 %.2f mm (下限 %.2f mm)' % (w, lo))


def _c_infill(d, p):
    lo = p.get('min', 0.20)
    v = _get(d, 'materials', 'infill', default=None)
    if v is None:
        return True, None, lo, '缺少填充率数据, 跳过'
    return v >= lo, v, lo, ('打印填充率 %.0f%% (下限 %.0f%%)' % (v * 100, lo * 100))


def _c_cruise_throttle(d, p):
    hi = p.get('max', 0.75)
    th = _get(d, 'propulsion', 'cruise_throttle', default=None)
    if th is None:
        return True, None, hi, '缺少巡航油门数据, 跳过'
    return th <= hi, th, hi, ('巡航油门 %.0f%% (上限 %.0f%%)' % (th * 100, hi * 100))


def _c_spar_deflection(d, p):
    hi = p.get('max_ratio', 0.030)
    r = _get(d, 'structure', 'deflection_ratio', default=None)
    if r is None:
        return True, None, hi, '缺少主梁挠度数据, 跳过'
    return r <= hi, r, hi, ('主梁挠度/半展长 %.2f%% (上限 %.2f%%)' % (r * 100, hi * 100))


def _c_structural_stress(d, p):
    hi = p.get('max_mpa', 1200.0)
    s = _get(d, 'structure', 'stress_mpa', default=None)
    if s is None:
        return True, None, hi, '缺少应力数据, 跳过'
    return s <= hi, s, hi, ('主梁应力 %.0f MPa (上限 %.0f MPa)' % (s, hi))


def _c_battery_temp(d, p):
    hi = p.get('max_c', 60.0)
    t = _get(d, 'propulsion', 'battery_temp_c', default=None)
    if t is None:
        return True, None, hi, '缺少电池温度数据, 跳过'
    return t <= hi, t, hi, ('电池估算温度 %.0f°C (上限 %.0f°C)' % (t, hi))


def _c_motor_temp(d, p):
    hi = p.get('max_c', 100.0)
    t = _get(d, 'propulsion', 'motor_temp_c', default=None)
    if t is None:
        return True, None, hi, '缺少电机温度数据, 跳过'
    return t <= hi, t, hi, ('电机估算温度 %.0f°C (上限 %.0f°C)' % (t, hi))


def _c_glide_ratio(d, p):
    lo = p.get('min', 8.0)
    ld = _get(d, 'performance', 'ld_max', default=None)
    if ld is None:
        return True, None, lo, '缺少升阻比数据, 跳过'
    return ld >= lo, ld, lo, ('最大升阻比 %.1f (下限 %.1f)' % (ld, lo))


def _c_climb_rate(d, p):
    lo = p.get('min_ms', 2.0)
    rc = _get(d, 'performance', 'climb_rate', default=None)
    if rc is None:
        return True, None, lo, '缺少爬升率数据, 跳过'
    return rc >= lo, rc, lo, ('爬升率 %.2f m/s (下限 %.2f)' % (rc, lo))


def _c_stall_speed(d, p):
    hi = p.get('max_ms', 12.0)
    vs = _get(d, 'performance', 'v_stall', default=None)
    if vs is None:
        return True, None, hi, '缺少失速速度数据, 跳过'
    return vs <= hi, vs, hi, ('失速速度 %.1f m/s (上限 %.1f)' % (vs, hi))


def _c_endurance(d, p):
    lo = p.get('min_h', 0.25)
    e = _get(d, 'performance', 'endurance_h', default=None)
    if e is None:
        return True, None, lo, '缺少续航数据, 跳过'
    return e >= lo, e, lo, ('续航 %.2f h (下限 %.2f h)' % (e, lo))


CONSTRAINT_REGISTRY = {
    'motor_thermal': dict(name='电机热余量', unit='负载率', default_params={'max_load_ratio': 0.80},
                          check=_c_motor_thermal),
    'esc_margin': dict(name='电调电流余量', unit='倍', default_params={'factor': 1.30},
                       check=_c_esc_margin),
    'battery_c': dict(name='电池放电倍率', unit='C', default_params={'max_c': 0.85},
                      check=_c_battery_c),
    'static_margin': dict(name='静稳定裕度', unit='MAC', default_params={'min': 0.05, 'max': 0.20},
                          check=_c_static_margin),
    'thrust_to_weight': dict(name='推重比下限', unit='倍', default_params={'min': 0.35},
                             check=_c_thrust_to_weight),
    'wing_loading': dict(name='翼载荷上限', unit='N/m²', default_params={'max': 60.0},
                         check=_c_wing_loading),
    'flutter_margin': dict(name='颤振速度裕度', unit='倍', default_params={'min_factor': 1.20},
                           check=_c_flutter_speed),
    'servo_torque': dict(name='舵机力矩余量', unit='倍', default_params={'factor': 2.0},
                         check=_c_servo_torque),
    'prop_clearance': dict(name='螺旋桨离地间隙', unit='mm', default_params={'min_mm': 40.0},
                           check=_c_prop_clearance),
    'bec_margin': dict(name='BEC 电流余量', unit='倍', default_params={'factor': 1.50},
                       check=_c_bec_current),
    'tip_speed': dict(name='桨尖马赫数', unit='Ma', default_params={'max_mach': 0.72},
                      check=_c_tip_speed),
    'wall_thickness': dict(name='打印壁厚', unit='mm', default_params={'min_mm': 1.2},
                           check=_c_wall_thickness),
    'infill': dict(name='打印填充率', unit='比例', default_params={'min': 0.20},
                   check=_c_infill),
    'cruise_throttle': dict(name='巡航油门上限', unit='比例', default_params={'max': 0.75},
                            check=_c_cruise_throttle),
    'spar_deflection': dict(name='主梁挠度', unit='比例', default_params={'max_ratio': 0.030},
                            check=_c_spar_deflection),
    'structural_stress': dict(name='主梁应力', unit='MPa', default_params={'max_mpa': 1200.0},
                              check=_c_structural_stress),
    'battery_temp': dict(name='电池温度', unit='°C', default_params={'max_c': 60.0},
                         check=_c_battery_temp),
    'motor_temp': dict(name='电机温度', unit='°C', default_params={'max_c': 100.0},
                       check=_c_motor_temp),
    'glide_ratio': dict(name='最大升阻比', unit='倍', default_params={'min': 8.0},
                        check=_c_glide_ratio),
    'climb_rate': dict(name='爬升率', unit='m/s', default_params={'min_ms': 2.0},
                       check=_c_climb_rate),
    'stall_speed': dict(name='失速速度', unit='m/s', default_params={'max_ms': 12.0},
                        check=_c_stall_speed),
    'endurance': dict(name='续航时间', unit='h', default_params={'min_h': 0.25},
                      check=_c_endurance),
}


# ============================================================ 故障模式库
# 每个模式:
#   id, name
#   keywords   : 现象描述中出现的词 (强证据)
#   phases     : 易发飞行阶段
#   evidence   : fn(design, cond) -> (0~1 支持度, [证据说明])
#   mechanism  : 故障发生的物理机理 (文字)
#   prevention : 预防措施
#   constraint : 派生的规避约束 (约束 id + 参数增量)

FAILURE_MODES = [
    dict(
        id='MOTOR_OVERHEAT',
        name='电机过热烧毁',
        keywords=['电机过热', '电机烧', '电机烫', '电机冒烟', '绕组', '电机温度', '磁钢退磁',
                  'motor overheat', 'motor burn', '热保护'],
        phases=['climb', 'cruise', 'takeoff'],
        evidence=lambda d, c: _ev_motor_thermal(d, c),
        mechanism=(
            '电机绕组铜损 P_cu = I²·Rm 随电流平方增长; 铁损与空载电流 I0 成正比。'
            '热量通过机壳对流散出, 散热功率约正比于 (T_w - T_amb)·(1 + k·V)。'
            '当「持续工作电流 > 散热能力对应电流」时, 绕组温度单调上升直至超过漆包线'
            '绝缘等级 (通常 120~155°C), 造成匝间短路; 若温度超过磁钢居里点则磁钢退磁, '
            'KV 值下降、效率进一步恶化, 形成正反馈热失控。'),
        prevention='降低巡航与爬升电流负载, 提高桨效率, 增大迎风冷却, 必要时换大一号电机或改用更大直径低 KV 螺旋桨。',
        constraint=('motor_thermal', {'max_load_ratio': 0.72}),
        constraint2=('motor_temp', {'max_c': 90.0}),
    ),
    dict(
        id='ESC_BURN',
        name='电调烧毁 / MOSFET 击穿',
        keywords=['电调烧', '电调冒烟', 'mosfet', '电调炸', 'esc burn', '电调击穿', '电调过热'],
        phases=['takeoff', 'climb', 'cruise'],
        evidence=lambda d, c: _ev_esc(d, c),
        mechanism=(
            '电调 MOSFET 的导通损耗 = I²·R_ds(on), 开关损耗与 PWM 频率和母线电压成正比。'
            '当电机峰值电流 (堵转或急加速) 超过电调持续额定值, 或散热不足时, 结温超过 150°C, '
            'MOSFET 热击穿。若电池节数超过电调耐压, 则直接发生雪崩击穿。'
            '另外, 电机与电调相位线接触不良会产生电弧, 造成局部烧蚀。'),
        prevention='电调持续电流 ≥ 1.3~1.5 倍电机峰值电流; 电调耐压 ≥ 电池满电电压并留 10% 余量; 保证散热与接线可靠。',
        constraint=('esc_margin', {'factor': 1.45}),
    ),
    dict(
        id='BATTERY_SAG',
        name='电池电压骤降 / 欠压保护',
        keywords=['电池没电', '电压骤降', '欠压', '掉电', '电压低', '电池鼓包', '动力中断',
                  'battery sag', '低电压', '续航突然'],
        phases=['cruise', 'climb'],
        evidence=lambda d, c: _ev_battery_c(d, c),
        mechanism=(
            '电池端电压 V_load = V_oc(soc) - I·R_internal。大电流放电时内阻压降占主导, '
            '尤其在低 SOC 时 V_oc 本身已下降, 端电压会提前跌破截止电压, 触发飞控欠压保护或'
            '导致电机控制失步。内阻还随温度下降而上升 (低温下更严重)。'
            '长期高倍率放电会使电芯产热超过散热, 造成 SEI 膜破坏、鼓包, 内阻进一步上升。'),
        prevention='放电倍率留 20% 以上余量; 低温环境预热电池; 选用高倍率电芯或增加并联数; 巡航电流控制在合理范围。',
        constraint=('battery_c', {'max_c': 0.75}),
        constraint2=('battery_temp', {'max_c': 55.0}),
    ),
    dict(
        id='WING_FLUTTER',
        name='机翼/尾翼颤振',
        keywords=['颤振', '抖动', '机翼抖', '高速抖', '翼面震颤', 'flutter', '舵面抖动',
                  '结构共振', '越飞越抖'],
        phases=['cruise', 'dive'],
        evidence=lambda d, c: _ev_flutter(d, c),
        mechanism=(
            '颤振是气动力、弹性恢复力与惯性力耦合的自激振动。经典弯扭颤振发生在'
            '弯曲固有频率与扭转固有频率接近时, 气流速度超过临界颤振速度 V_f 后, '
            '气动阻尼由正变负, 振幅按指数发散。V_f 正比于 (扭转刚度/转动惯量)^(1/2), '
            '并随翼面弦长增大而降低。3D 打印件层间结合弱、碳管主梁抗扭刚度不足、'
            '舵面自由间隙大, 都会显著降低 V_f。'),
        prevention='提高抗扭刚度 (增加壁厚/加碳管/加肋), 控制最大飞行速度低于 0.8·V_f, 消除舵面间隙, 避免大后掠薄翼在高速下飞行。',
        constraint=('flutter_margin', {'min_factor': 1.35}),
        constraint2=('spar_deflection', {'max_ratio': 0.022}),
    ),
    dict(
        id='SERVO_STALL',
        name='舵机堵转 / 扫齿',
        keywords=['舵机烧', '舵机坏', '舵机无力', '舵面卡', '扫齿', '舵机堵转', 'servo stall',
                  '舵面不动', '失控'],
        phases=['takeoff', 'cruise', 'landing'],
        evidence=lambda d, c: _ev_servo(d, c),
        mechanism=(
            '舵面铰链力矩 H = q·S·c·(Cf + 0.18·Cl), 与动压成正比, 随速度平方增长。'
            '当 H 超过舵机额定输出力矩时, 舵机进入堵转, 电流达到最大值, 绕组迅速升温烧毁; '
            '若使用塑料齿轮, 则先发生扫齿。舵面在大迎角或大偏角时 Cl 项显著增大, '
            '因此高速急转与阵风是主要诱因。'),
        prevention='舵机额定力矩 ≥ 2~3 倍最大铰链力矩; 高速机型选用金属齿轮舵机; 减小舵面面积或弦长; 限制最大动压下的舵面偏角。',
        constraint=('servo_torque', {'factor': 2.6}),
    ),
    dict(
        id='CG_AFT',
        name='重心靠后导致静不稳定 / 俯仰发散',
        keywords=['重心靠后', '机头轻', '俯仰发散', '翻筋斗', '失稳', '抬头失控', '不稳定',
                  '来回摆动', 'pitch oscillation', '静不稳定'],
        phases=['cruise', 'takeoff', 'climb'],
        evidence=lambda d, c: _ev_cg(d, c, aft=True),
        mechanism=(
            '静稳定裕度 SM = (x_np - x_cg)/MAC。当重心位于中性点之后 (SM < 0) 时, '
            '迎角增大引起的附加气动力矩与扰动同号, 形成正反馈, 俯仰姿态发散。'
            'SM 过小 (0~3%) 时虽理论稳定, 但实际舵面效率与配平能力不足, 加上阵风扰动, '
            '表现为俯仰振荡 (短周期模态阻尼不足)。'),
        prevention='保持 SM 在 5%~20% 之间; 电池作为配重件前后可调; 校验空机/满载两种状态的 CG。',
        constraint=('static_margin', {'min': 0.07}),
    ),
    dict(
        id='CG_FWD',
        name='重心靠前导致升降舵饱和 / 拉不起来',
        keywords=['重心靠前', '机头重', '拉不起来', '升降舵不够', '抬头困难', '栽头',
                  '起降困难', '俯冲'],
        phases=['takeoff', 'landing', 'cruise'],
        evidence=lambda d, c: _ev_cg(d, c, aft=False),
        mechanism=(
            '重心过于靠前时, 配平所需平尾升力系数 CL_h = (Cm0 + CL·(x_cg - x_ac))/V_h 增大。'
            '当所需升降舵偏角超过舵面最大偏角 (通常 ±25°) 或舵机行程时, 俯仰配平能力饱和, '
            '飞机无法抬头到所需迎角, 表现为起飞拉不起来、进近时栽头。'),
        prevention='增大水平尾容量系数 V_h; 减小机翼弯度 (降低 Cm0); 把电池后移; 保证升降舵有 ±25° 以上行程。',
        constraint=('static_margin', {'max': 0.16}),
    ),
    dict(
        id='LAUNCH_STALL',
        name='起飞/手抛失速坠落',
        keywords=['手抛失速', '起飞失速', '抛出去就掉', '起飞掉高度', '离手就摔',
                  'launch stall', '起飞后失速', '刚起飞'],
        phases=['takeoff', 'launch'],
        evidence=lambda d, c: _ev_launch(d, c),
        mechanism=(
            '起飞时飞机速度低于 1.15~1.2 倍失速速度, 或手抛时迎角过大, 进入失速区。'
            '失速后升力系数从 CLmax 骤降, 阻力骤增, 高度迅速损失。'
            '根本原因是失速速度过高 (翼载荷过大、CLmax 不足) 或推重比不足, '
            '无法在短时间内加速到安全速度。'),
        prevention='手抛机型翼载荷控制在 30~45 N/m² 以内; 推重比 ≥ 0.4; 选用高 CLmax 翼型; 起飞后先平飞加速再爬升。',
        constraint=('wing_loading', {'max': 45.0}),
        constraint2=('thrust_to_weight', {'min': 0.42}),
    ),
    dict(
        id='PROP_STRIKE',
        name='螺旋桨触地 / 桨叶损坏',
        keywords=['螺旋桨打地', '桨叶断', '桨打到', '螺旋桨损坏', '桨叶扫', 'prop strike',
                  '擦地', '桨叶裂'],
        phases=['landing', 'takeoff', 'ground'],
        evidence=lambda d, c: _ev_prop_clearance(d, c),
        mechanism=(
            '机腹着陆或滑跑时, 机身下沉使螺旋桨盘面低于地面, 桨叶触地瞬间受到极大冲击载荷, '
            '导致桨叶折断、桨毂开裂, 甚至电机轴弯曲。桨尖线速度高, 即使轻微擦地也会造成'
            '不平衡, 引起整机剧烈振动, 进一步损坏电机轴承与机身结构。'),
        prevention='保证桨盘离地间隙 ≥ 40~60 mm; 加装起落架或滑橇; 桨尖加装保护条; 限制桨径。',
        constraint=('prop_clearance', {'min_mm': 55.0}),
    ),
    dict(
        id='STRUCTURAL_WING_FAILURE',
        name='机翼根部/主梁结构破坏',
        keywords=['机翼折断', '机翼断', '主梁断', '翼根开裂', '结构破坏', '空中解体',
                  '机翼弯', 'wing failure', '折翼'],
        phases=['climb', 'turn', 'cruise'],
        evidence=lambda d, c: _ev_structure(d, c),
        mechanism=(
            '机翼根部弯矩 M = 0.9·n·W·b/8, 在急转弯 (高过载) 或阵风载荷下达到峰值。'
            '3D 打印件是各向异性材料, 层间结合强度仅为拉伸强度的 30%~60%, '
            '若主梁未贯通或搭接长度不足, 根部会出现分层扩展并迅速断裂。'
            '此外, 打印件长期暴露在紫外与湿热环境下会老化变脆。'),
        prevention='碳管主梁必须贯通整个翼展并伸出到机身内; 翼根加厚或加装金属/碳片加强; 限制过载系数 ≤ 3.5; 定期目视检查分层。',
        constraint=('structural_stress', {'max_mpa': 900.0}),
        constraint2=('spar_deflection', {'max_ratio': 0.020}),
    ),
    dict(
        id='BEC_BROWNOUT',
        name='BEC 供电不足导致飞控重启',
        keywords=['飞控重启', '失控', '重启', '供电不足', '接收机掉电', '图传干扰',
                  'bec', '电压不稳', '控制丢失'],
        phases=['cruise', 'takeoff', 'climb'],
        evidence=lambda d, c: _ev_bec(d, c),
        mechanism=(
            '多舵机同时动作 (尤其是大扭矩舵机堵转) 时, 瞬时电流可达额定值的 2~3 倍。'
            '若 BEC 额定电流余量不足, 输出电压瞬间跌落, 飞控与接收机欠压复位, '
            '造成舵面失控。线性 BEC 在大压差下还会严重发热。'),
        prevention='BEC 额定电流 ≥ 1.5~2 倍全部舵机最大电流之和; 高压系统改用独立 UBEC; 大扭矩舵机使用独立供电。',
        constraint=('bec_margin', {'factor': 2.0}),
    ),
    dict(
        id='PRINT_DELAMINATION',
        name='3D 打印件层间分层 / 翘曲开裂',
        keywords=['分层', '开裂', '翘曲', '层间', '打印件断', '脱层', 'delamination',
                  '强度不够', '一掰就断'],
        phases=['ground', 'cruise', 'postflight'],
        evidence=lambda d, c: _ev_print(d, c),
        mechanism=(
            'FDM 打印件由层叠而成, 层间结合依靠上一层的重熔与分子扩散。'
            '若层高过大、喷嘴温度偏低、打印速度过快或冷却过强, 层间结合强度会大幅下降。'
            '此外, ABS/ASA 等高收缩材料在冷却时产生内应力, 造成翘曲与微裂纹, '
            '在交变载荷下扩展为宏观断裂。'),
        prevention='提高喷嘴温度 5~10°C, 降低层高到 0.16~0.20 mm, 增加壁厚到 ≥1.2 mm, 填充率 ≥20%; 受力方向尽量沿打印层方向; 使用 PETG/PA-CF 等韧性材料。',
        constraint=('wall_thickness', {'min_mm': 1.6}),
        constraint2=('infill', {'min': 0.25}),
    ),
    dict(
        id='TIP_STALL_SPIN',
        name='翼尖失速 / 进入螺旋',
        keywords=['螺旋', '翼尖失速', '自转', '急转失速', '侧滑', 'spin', '掉高度旋转',
                  '失速螺旋'],
        phases=['turn', 'cruise', 'landing'],
        evidence=lambda d, c: _ev_tip_stall(d, c),
        mechanism=(
            '当机翼采用较大根梢比 (外翼弦长明显小于翼根) 时, 翼尖雷诺数更低, '
            '同时在副翼偏转与后掠作用下, 翼尖先于翼根达到失速迎角。'
            '一旦翼尖失速, 升力中心前移且左右不对称, 产生滚转力矩, '
            '飞机进入自转螺旋, 高度迅速损失。垂尾容量不足时无法改出。'),
        prevention='根梢比不宜小于 0.5; 翼尖采用更大相对厚度或更高 CLmax 翼型; 保证垂尾容量系数 ≥ 0.03; 设置副翼差动与失速告警。',
        constraint=('static_margin', {'min': 0.06}),
    ),
    dict(
        id='HIGH_DRAG_POOR_GLIDE',
        name='阻力过大 / 滑翔性能差',
        keywords=['滑翔差', '掉高度快', '阻力大', '飞不远', '耗电快', '滑翔比低',
                  '滑行距离短', 'poor glide'],
        phases=['cruise', 'descent'],
        evidence=lambda d, c: _ev_drag(d, c),
        mechanism=(
            '零升阻力 CD0 由蒙皮摩擦阻力与形状阻力构成。3D 打印表面粗糙度远高于'
            '模压/覆膜表面, 摩擦阻力系数增加 30%~60%; 机身长细比过小、'
            '部件连接处台阶、舵面缝隙、电机与桨毂裸露、起落架未整流, 都会显著增加寄生阻力。'
            '此外, 诱导阻力在低速时占主导, 展弦比不足会使低速效率大幅下降。'),
        prevention='提高机身长细比到 6 以上; 打磨打印表面或涂覆; 增大展弦比; 减少外露部件; 保证舵面缝隙 ≤1 mm。',
        constraint=('glide_ratio', {'min': 9.0}),
    ),
    dict(
        id='POWER_INSUFFICIENT',
        name='动力不足 / 无法维持巡航',
        keywords=['动力不足', '飞不快', '油门推满', '爬升困难', '速度上不去', '无力',
                  'power insufficient', '推力不够'],
        phases=['climb', 'cruise'],
        evidence=lambda d, c: _ev_power(d, c),
        mechanism=(
            '巡航所需功率 P_req = D·V。动力不足表现为巡航油门长期接近 100%, '
            '此时电机工作在高电流低效率区, 发热严重且续航大幅缩短。'
            '根本原因是功率载荷 (W/kg) 偏低, 或螺旋桨与电机 KV 匹配不当 '
            '(桨径过小则推力不足, 桨径过大则转速被拖低、电流过大)。'),
        prevention='功率载荷保持在量级推荐范围内; 电机 KV 与桨径匹配使巡航点落在螺旋桨峰值效率区; 巡航油门 ≤ 75%。',
        constraint=('cruise_throttle', {'max': 0.70}),
        constraint2=('climb_rate', {'min_ms': 2.5}),
    ),
    dict(
        id='ENDURANCE_SHORT',
        name='续航不足',
        keywords=['续航短', '飞不了多久', '耗电快', '电量不够', '续航不足', 'endurance short',
                  '航程短'],
        phases=['cruise'],
        evidence=lambda d, c: _ev_endurance(d, c),
        mechanism=(
            '续航时间 t = E_usable / P_cruise。电池能量密度是硬约束 '
            '(LiPo 约 180~200 Wh/kg), 因此降低巡航功率是唯一途径: '
            '巡航功率 P = D·V = W·V/(L/D)。应让飞机在最有利速度附近巡航, '
            '并尽可能提高升阻比。若为追求速度而巡航过快, 续航会按 1/V 以上的速率下降。'),
        prevention='巡航速度取最小功率速度附近 (约 0.8~0.9 倍 V(L/D)max); 提高升阻比; 增大电池容量占比; 减轻结构重量。',
        constraint=('endurance', {'min_h': 0.35}),
    ),
    dict(
        id='NOISE_VIBRATION',
        name='螺旋桨噪声 / 振动过大',
        keywords=['噪声大', '震动', '振动', '抖', '桨不平衡', '噪声', 'vibration', '不平衡'],
        phases=['ground', 'takeoff', 'cruise'],
        evidence=lambda d, c: _ev_tip_speed(d, c),
        mechanism=(
            '桨尖接近或超过声速时, 阻力急增、效率骤降, 并产生强烈噪声。'
            '桨叶质量分布不均 (打印件尤其常见) 会产生离心不平衡力 F = m·r·ω², '
            '引起整机振动, 长期作用会松动紧固件、损坏电机轴承并使 IMU 读数恶化。'),
        prevention='桨尖马赫数 ≤ 0.72; 打印桨叶做动平衡; 电机座加减振垫; 限制最大转速。',
        constraint=('tip_speed', {'max_mach': 0.68}),
    ),
    dict(
        id='MOTOR_MOUNT_FAILURE',
        name='电机座断裂 / 电机脱落',
        keywords=['电机掉', '电机座断', '电机座裂', '电机松', '电机脱落', 'mount failure'],
        phases=['takeoff', 'cruise', 'landing'],
        evidence=lambda d, c: _ev_motor_mount(d, c),
        mechanism=(
            '电机座承受螺旋桨反扭矩 T = P/(2πn) 与陀螺力矩 M_gyro = I_prop·ω·Ω。'
            '急转弯或阵风引起的高角速度会产生很大的陀螺力矩。'
            '3D 打印电机座若层间结合弱或螺栓孔周围应力集中, 会在交变载荷下疲劳断裂。'),
        prevention='电机座使用 PA-CF/PETG 等韧性材料; 增加壁厚与螺栓孔加强; 电机座与机身框一体打印; 加装保险钢丝。',
        constraint=('wall_thickness', {'min_mm': 1.8}),
    ),
]


# ---------------------------------------------------------- 证据函数
def _ev_motor_thermal(d, c):
    ev, s = [], 0.0
    load = _get(d, 'propulsion', 'cruise_current_ratio')
    if load is not None:
        sc = _score(load, warn_lo=0.70, hard_lo=0.95)
        if sc > 0:
            s = max(s, sc)
            ev.append('巡航电流占额定 %.0f%%, 热余量不足' % (load * 100))
        else:
            ev.append('巡航电流负载 %.0f%%, 正常' % (load * 100))
    temp = _get(d, 'propulsion', 'motor_temp_c')
    if temp is not None:
        sc = _score(temp, warn_hi=85.0, hard_hi=115.0)
        if sc > 0:
            s = max(s, sc)
            ev.append('估算绕组温度 %.0f°C, 接近绝缘极限' % temp)
    th = (c or {}).get('throttle')
    if th is not None and th > 0.85:
        s = max(s, 0.5)
        ev.append('故障发生时油门 %.0f%%, 长期高负荷运行' % (th * 100))
    dur = (c or {}).get('duration_min')
    if dur is not None and dur > 15:
        s = min(1.0, s + 0.15)
        ev.append('已连续运行 %.0f 分钟, 热积累充分' % dur)
    amb = (c or {}).get('ambient_c')
    if amb is not None and amb > 32:
        s = min(1.0, s + 0.15)
        ev.append('环境温度 %.0f°C, 散热条件差' % amb)
    return s, ev


def _ev_esc(d, c):
    ev, s = [], 0.0
    r = _get(d, 'propulsion', 'esc_to_peak_ratio')
    if r is not None:
        sc = _score(r, warn_hi=1.35, hard_hi=0.95)
        if sc > 0:
            s = max(s, sc)
            ev.append('电调持续/峰值电流比 %.2f, 余量不足' % r)
        else:
            ev.append('电调余量 %.2fx, 正常' % r)
    cells = _get(d, 'propulsion', 'cells')
    esc_cells = _get(d, 'propulsion', 'esc_cells_max')
    if cells and esc_cells and cells > esc_cells:
        s = 1.0
        ev.append('电池 %dS 超过电调耐压 %dS, 属过压击穿' % (cells, esc_cells))
    return s, ev


def _ev_battery_c(d, c):
    ev, s = [], 0.0
    cu = _get(d, 'propulsion', 'battery_c_usage')
    if cu is not None:
        sc = _score(cu, warn_hi=0.80, hard_hi=1.10)
        if sc > 0:
            s = max(s, sc)
            ev.append('放电倍率使用率 %.2fC, 偏高' % cu)
        else:
            ev.append('放电倍率 %.2fC, 正常' % cu)
    temp = _get(d, 'propulsion', 'battery_temp_c')
    if temp is not None:
        sc = _score(temp, warn_hi=55.0, hard_hi=75.0)
        if sc > 0:
            s = max(s, sc)
            ev.append('估算电池温度 %.0f°C, 超安全范围' % temp)
    amb = (c or {}).get('ambient_c')
    if amb is not None and amb < 5:
        s = min(1.0, s + 0.25)
        ev.append('环境温度 %.0f°C, 低温使内阻显著上升' % amb)
    return s, ev


def _ev_flutter(d, c):
    ev, s = [], 0.0
    fm = _get(d, 'structure', 'flutter_margin')
    if fm is not None:
        sc = _score(fm, warn_lo=1.25, hard_lo=0.95)
        if sc > 0:
            s = max(s, sc)
            ev.append('最大速度/颤振速度 = %.2f, 裕度不足' % fm)
        else:
            ev.append('颤振裕度 %.2f, 正常' % fm)
    dr = _get(d, 'structure', 'deflection_ratio')
    if dr is not None and dr > 0.025:
        s = max(s, 0.45)
        ev.append('主梁挠度比 %.2f%%, 刚度偏低' % (dr * 100))
    v = (c or {}).get('speed_ms')
    if v is not None:
        vmax = _get(d, 'performance', 'v_max')
        if vmax and v > vmax * 0.9:
            s = min(1.0, s + 0.3)
            ev.append('当时速度 %.1f m/s, 接近设计最大速度 %.1f m/s' % (v, vmax))
    wall = _get(d, 'materials', 'wall_mm')
    if wall is not None and wall < 1.0:
        s = min(1.0, s + 0.2)
        ev.append('打印壁厚 %.2f mm, 抗扭刚度不足' % wall)
    return s, ev


def _ev_servo(d, c):
    ev, s = [], 0.0
    m = _get(d, 'servos', 'torque_margin')
    if m is not None:
        sc = _score(m, warn_lo=2.2, hard_lo=1.2)
        if sc > 0:
            s = max(s, sc)
            ev.append('舵机力矩余量仅 %.2fx' % m)
        else:
            ev.append('舵机力矩余量 %.2fx, 正常' % m)
    v = (c or {}).get('speed_ms')
    if v is not None:
        vcr = _get(d, 'performance', 'v_cruise')
        if vcr and v > vcr * 1.3:
            s = min(1.0, s + 0.3)
            ev.append('当时速度 %.1f m/s 远高于巡航 %.1f m/s, 铰链力矩按速度平方增长' % (v, vcr))
    return s, ev


def _ev_cg(d, c, aft=True):
    ev, s = [], 0.0
    sm = _get(d, 'stability', 'sm')
    if sm is not None:
        if aft:
            sc = _score(sm, warn_lo=0.05, hard_lo=0.0)
            if sc > 0:
                s = max(s, sc)
                ev.append('静稳定裕度 %.1f%%, 重心偏后' % (sm * 100))
            else:
                ev.append('静稳定裕度 %.1f%%, 正常' % (sm * 100))
        else:
            sc = _score(sm, warn_hi=0.18, hard_hi=0.28)
            if sc > 0:
                s = max(s, sc)
                ev.append('静稳定裕度 %.1f%%, 重心偏前' % (sm * 100))
            else:
                ev.append('静稳定裕度 %.1f%%, 正常' % (sm * 100))
    trim = _get(d, 'stability', 'elevator_trim_deg')
    if trim is not None and abs(trim) > 12:
        s = min(1.0, s + 0.35)
        ev.append('配平升降舵偏角 %.1f°, 接近舵面行程极限' % trim)
    return s, ev


def _ev_launch(d, c):
    ev, s = [], 0.0
    wl = _get(d, 'wing', 'wing_loading')
    if wl is not None:
        sc = _score(wl, warn_hi=50.0, hard_hi=85.0)
        if sc > 0:
            s = max(s, sc)
            ev.append('翼载荷 %.1f N/m², 手抛/短距起飞困难' % wl)
    tw = _get(d, 'propulsion', 'thrust_to_weight')
    if tw is not None:
        sc = _score(tw, warn_lo=0.38, hard_lo=0.22)
        if sc > 0:
            s = max(s, sc)
            ev.append('推重比 %.2f, 起飞加速慢' % tw)
    vs = _get(d, 'performance', 'v_stall')
    if vs is not None:
        sc = _score(vs, warn_hi=10.0, hard_hi=15.0)
        if sc > 0:
            s = max(s, sc)
            ev.append('失速速度 %.1f m/s, 需要较长加速距离' % vs)
    launch = _get(d, 'requirements', 'launch')
    if launch in ('手抛', 'hand'):
        s = min(1.0, s + 0.15)
        ev.append('起飞方式为手抛, 对失速速度与推重比要求更严')
    return s, ev


def _ev_prop_clearance(d, c):
    ev, s = [], 0.0
    cl = _get(d, 'geometry_mm', 'prop_clearance_mm')
    if cl is not None:
        sc = _score(cl, warn_lo=45.0, hard_lo=15.0)
        if sc > 0:
            s = max(s, sc)
            ev.append('螺旋桨离地间隙仅 %.0f mm' % cl)
        else:
            ev.append('离地间隙 %.0f mm, 正常' % cl)
    gear = _get(d, 'requirements', 'landing_gear')
    if gear in (False, 'none', '无'):
        s = min(1.0, s + 0.25)
        ev.append('机腹着陆, 无起落架保护')
    return s, ev


def _ev_structure(d, c):
    ev, s = [], 0.0
    sig = _get(d, 'structure', 'stress_mpa')
    if sig is not None:
        sc = _score(sig, warn_hi=900.0, hard_hi=1600.0)
        if sc > 0:
            s = max(s, sc)
            ev.append('主梁应力 %.0f MPa, 接近许用值' % sig)
    dr = _get(d, 'structure', 'deflection_ratio')
    if dr is not None:
        sc = _score(dr, warn_hi=0.025, hard_hi=0.050)
        if sc > 0:
            s = max(s, sc)
            ev.append('主梁挠度比 %.2f%%, 刚度不足' % (dr * 100))
    n = (c or {}).get('load_factor')
    if n is not None and n > 3.0:
        s = min(1.0, s + 0.35)
        ev.append('故障时过载系数 %.1f g, 超出常规机动载荷' % n)
    mat = _get(d, 'materials', 'material_id')
    if mat in ('PLA', 'LW-PLA'):
        s = min(1.0, s + 0.20)
        ev.append('材料为 %s, 韧性与层间强度偏低' % mat)
    return s, ev


def _ev_bec(d, c):
    ev, s = [], 0.0
    m = _get(d, 'propulsion', 'bec_margin')
    if m is not None:
        sc = _score(m, warn_lo=1.6, hard_lo=1.0)
        if sc > 0:
            s = max(s, sc)
            ev.append('BEC 电流余量仅 %.2fx' % m)
        else:
            ev.append('BEC 余量 %.2fx, 正常' % m)
    ns = _get(d, 'servos', 'count')
    if ns is not None and ns >= 6:
        s = min(1.0, s + 0.15)
        ev.append('共 %d 个舵机, 同时动作时峰值电流大' % ns)
    return s, ev


def _ev_print(d, c):
    ev, s = [], 0.0
    w = _get(d, 'materials', 'wall_mm')
    if w is not None:
        sc = _score(w, warn_lo=1.2, hard_lo=0.6)
        if sc > 0:
            s = max(s, sc)
            ev.append('打印壁厚 %.2f mm, 偏薄' % w)
    inf = _get(d, 'materials', 'infill')
    if inf is not None:
        sc = _score(inf, warn_lo=0.20, hard_lo=0.08)
        if sc > 0:
            s = max(s, sc)
            ev.append('填充率 %.0f%%, 偏低' % (inf * 100))
    mat = _get(d, 'materials', 'material_id')
    if mat in ('ABS', 'ASA'):
        s = min(1.0, s + 0.25)
        ev.append('材料 %s 收缩率大, 易翘曲产生内应力' % mat)
    return s, ev


def _ev_tip_stall(d, c):
    ev, s = [], 0.0
    taper = _get(d, 'wing', 'taper')
    if taper is not None:
        sc = _score(taper, warn_lo=0.50, hard_lo=0.30)
        if sc > 0:
            s = max(s, sc)
            ev.append('根梢比 %.2f, 翼尖弦长过小' % taper)
    vv = _get(d, 'tail', 'vv')
    if vv is not None:
        sc = _score(vv, warn_lo=0.028, hard_lo=0.015)
        if sc > 0:
            s = max(s, sc)
            ev.append('垂尾容量系数 %.4f, 方向稳定性不足' % vv)
    sweep = _get(d, 'wing', 'sweep_deg')
    if sweep is not None and sweep > 20:
        s = min(1.0, s + 0.3)
        ev.append('后掠角 %.1f°, 加剧翼尖失速倾向' % sweep)
    return s, ev


def _ev_drag(d, c):
    ev, s = [], 0.0
    ld = _get(d, 'performance', 'ld_max')
    if ld is not None:
        sc = _score(ld, warn_lo=9.0, hard_lo=6.0)
        if sc > 0:
            s = max(s, sc)
            ev.append('最大升阻比仅 %.1f' % ld)
    cd0 = _get(d, 'aero', 'cd0')
    if cd0 is not None:
        sc = _score(cd0, warn_hi=0.045, hard_hi=0.080)
        if sc > 0:
            s = max(s, sc)
            ev.append('零升阻力系数 %.4f, 偏高' % cd0)
    ar = _get(d, 'wing', 'ar')
    if ar is not None and ar < 6.0:
        s = min(1.0, s + 0.25)
        ev.append('展弦比 %.1f, 诱导阻力偏大' % ar)
    return s, ev


def _ev_power(d, c):
    ev, s = [], 0.0
    th = _get(d, 'propulsion', 'cruise_throttle')
    if th is not None:
        sc = _score(th, warn_hi=0.75, hard_hi=0.95)
        if sc > 0:
            s = max(s, sc)
            ev.append('巡航油门 %.0f%%, 动力余量不足' % (th * 100))
    pl = _get(d, 'propulsion', 'power_loading')
    if pl is not None:
        sc = _score(pl, warn_lo=90.0, hard_lo=50.0)
        if sc > 0:
            s = max(s, sc)
            ev.append('功率载荷 %.0f W/kg, 偏低' % pl)
    rc = _get(d, 'performance', 'climb_rate')
    if rc is not None:
        sc = _score(rc, warn_lo=2.0, hard_lo=0.8)
        if sc > 0:
            s = max(s, sc)
            ev.append('爬升率 %.2f m/s, 偏低' % rc)
    return s, ev


def _ev_endurance(d, c):
    ev, s = [], 0.0
    e = _get(d, 'performance', 'endurance_h')
    if e is not None:
        sc = _score(e, warn_lo=0.30, hard_lo=0.12)
        if sc > 0:
            s = max(s, sc)
            ev.append('设计续航仅 %.2f h' % e)
    ed = _get(d, 'propulsion', 'battery_energy_density')
    if ed is not None and ed < 150:
        s = min(1.0, s + 0.25)
        ev.append('电池能量密度 %.0f Wh/kg, 偏低' % ed)
    return s, ev


def _ev_tip_speed(d, c):
    ev, s = [], 0.0
    tm = _get(d, 'propulsion', 'tip_mach')
    if tm is not None:
        sc = _score(tm, warn_hi=0.70, hard_hi=0.85)
        if sc > 0:
            s = max(s, sc)
            ev.append('桨尖马赫数 %.2f, 偏高' % tm)
        else:
            ev.append('桨尖马赫数 %.2f, 正常' % tm)
    return s, ev


def _ev_motor_mount(d, c):
    ev, s = [], 0.0
    mat = _get(d, 'materials', 'material_id')
    if mat in ('PLA', 'LW-PLA'):
        s = max(s, 0.55)
        ev.append('材料 %s 韧性不足, 不适合电机座' % mat)
    w = _get(d, 'materials', 'wall_mm')
    if w is not None and w < 1.4:
        s = max(s, 0.45)
        ev.append('壁厚 %.2f mm, 电机座强度不足' % w)
    return s, ev


_FM_INDEX = {m['id']: m for m in FAILURE_MODES}


def get_failure_mode(fid):
    return _FM_INDEX.get(fid)


def list_failure_modes():
    return list(FAILURE_MODES)


# ============================================================ 知识库
DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'data', 'fault_kb.json')


class FaultKnowledgeBase:
    """
    故障知识库。
    - faults      : 用户记录的故障条目
    - constraints : 由故障派生的规避约束 (id -> {params, source_faults, enabled})
    """

    def __init__(self, path=None):
        self.path = path or DEFAULT_DB_PATH
        self.faults = []
        self.constraints = {}
        self._load()
        if not self.constraints and not self.faults:
            self._seed()

    # -------------------------------------------------------- 持久化
    def _load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                self.faults = data.get('faults', [])
                self.constraints = data.get('constraints', {})
        except Exception:
            self.faults = []
            self.constraints = {}

    def save(self):
        d = os.path.dirname(self.path)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump({'faults': self.faults, 'constraints': self.constraints,
                       'saved_at': time.strftime('%Y-%m-%d %H:%M:%S')},
                      f, ensure_ascii=False, indent=2)

    def _seed(self):
        """预置少量行业常见故障作为初始知识"""
        seeds = [
            dict(symptom='手抛起飞后电机很烫, 连续飞两架次后电机冒烟',
                 phase='climb', conditions={'throttle': 0.95, 'duration_min': 6, 'ambient_c': 32},
                 design_hint={'propulsion': {'cruise_current_ratio': 0.88}},
                 note='预置示例: 高温环境下大油门持续工作导致绕组过热'),
            dict(symptom='高速俯冲时机翼剧烈抖动, 随后翼尖折断',
                 phase='dive', conditions={'speed_ms': 38},
                 design_hint={'structure': {'flutter_margin': 1.02, 'deflection_ratio': 0.034}},
                 note='预置示例: 抗扭刚度不足导致弯扭颤振'),
            dict(symptom='起飞后机头一直往下栽, 升降舵打到最大也拉不起来',
                 phase='takeoff', conditions={},
                 design_hint={'stability': {'sm': 0.24, 'elevator_trim_deg': 18}},
                 note='预置示例: 重心过于靠前导致配平饱和'),
            dict(symptom='机腹着陆时螺旋桨打到地面, 桨叶断了两片',
                 phase='landing', conditions={},
                 design_hint={'geometry_mm': {'prop_clearance_mm': 18},
                              'requirements': {'landing_gear': '无'}},
                 note='预置示例: 无起落架 + 桨盘离地间隙不足'),
        ]
        for s in seeds:
            self.add_fault(s, save=False, silent=True)
        self.save()

    # -------------------------------------------------------- 推理
    def infer(self, symptom, phase='', conditions=None, design=None):
        """
        规则化因果推理。
        返回按支持度降序排列的候选根因列表:
          [{mode_id, name, confidence, keyword_hits, evidence, mechanism, prevention}]
        """
        conditions = conditions or {}
        design = design or {}
        results = []

        for fm in FAILURE_MODES:
            kw = _kw_hit(symptom, fm['keywords'])
            s_param, ev = fm['evidence'](design, conditions)

            # 关键词证据
            s_kw = min(1.0, 0.55 + 0.20 * (len(kw) - 1)) if kw else 0.0
            # 飞行阶段证据
            s_phase = 0.20 if (phase and phase in fm['phases']) else 0.0
            # 参数证据 (本身不足时由关键词与阶段补强)
            support = 0.50 * s_kw + 0.35 * s_param + s_phase
            if s_kw == 0 and s_param < 0.15:
                continue                       # 既无现象匹配也无参数异常, 排除

            confidence = max(0.0, min(0.98, support))
            if kw:
                ev = ['现象关键词命中: ' + '、'.join(kw)] + ev
            if s_phase:
                ev.append('飞行阶段 "%s" 属于该模式高发阶段' % phase)
            if not ev:
                ev = ['无明显参数异常, 仅由现象描述推断']

            results.append({
                'mode_id': fm['id'],
                'name': fm['name'],
                'confidence': round(confidence, 3),
                'keyword_hits': kw,
                'evidence': ev,
                'mechanism': fm['mechanism'],
                'prevention': fm['prevention'],
                'constraint': fm.get('constraint'),
                'constraint2': fm.get('constraint2'),
            })

        results.sort(key=lambda r: r['confidence'], reverse=True)
        return results

    # -------------------------------------------------------- 记录故障
    def add_fault(self, record, save=True, silent=False):
        """
        记录一条新故障。
        record 字段:
            symptom       现象描述 (必填)
            phase         飞行阶段
            conditions    飞行条件 dict
            design        当时的设计参数快照 dict (可选)
            design_hint   手工补充的关键参数 (可选, 会合并进 design)
            note          用户备注/实际处理方式
            user_cause    用户确认的根因 (可选)
            user_fix      用户采取的解决措施 (可选)
        返回创建后的故障条目
        """
        symptom = (record.get('symptom') or '').strip()
        if not symptom:
            raise ValueError('故障现象描述不能为空')

        design = dict(record.get('design') or {})
        hint = record.get('design_hint') or {}
        for k, v in hint.items():
            if isinstance(v, dict):
                design.setdefault(k, {})
                design[k].update(v)
            else:
                design[k] = v

        conditions = record.get('conditions') or {}
        phase = record.get('phase') or ''

        causes = self.infer(symptom, phase, conditions, design)

        fid = record.get('id') or ('F%s' % uuid.uuid4().hex[:8].upper())
        entry = {
            'id': fid,
            'created_at': record.get('created_at') or time.strftime('%Y-%m-%d %H:%M:%S'),
            'aircraft_name': record.get('aircraft_name', ''),
            'aircraft_class': record.get('aircraft_class', ''),
            'symptom': symptom,
            'phase': phase,
            'conditions': conditions,
            'design_snapshot': design,
            'inferred_causes': causes[:5],
            'confirmed_cause': record.get('user_cause', ''),
            'user_fix': record.get('user_fix', ''),
            'note': record.get('note', ''),
            'derived_constraints': [],
            'status': 'active',
        }

        # 派生规避约束
        adopted = []
        if record.get('user_cause'):
            # 用户确认了根因 -> 采用该根因对应的模式
            targets = [c for c in causes if c['mode_id'] == record['user_cause']]
            if not targets:
                fm = get_failure_mode(record['user_cause'])
                if fm:
                    targets = [{'mode_id': fm['id'], 'name': fm['name'],
                                'constraint': fm.get('constraint'),
                                'constraint2': fm.get('constraint2')}]
            adopted = targets[:1]
        else:
            # 未确认 -> 采用置信度 >= 0.45 的所有候选
            adopted = [c for c in causes if c['confidence'] >= 0.45][:2]

        for c in adopted:
            for key in ('constraint', 'constraint2'):
                con = c.get(key)
                if not con:
                    continue
                cid, params = con
                if cid not in CONSTRAINT_REGISTRY:
                    continue
                merged = self.constraints.get(cid, {})
                new_params = dict(CONSTRAINT_REGISTRY[cid]['default_params'])
                new_params.update(merged.get('params', {}))
                # 收紧: 取更严格的一侧
                for pk, pv in params.items():
                    if pk in new_params and isinstance(pv, (int, float)):
                        if pk.startswith('min') or pk in ('factor', 'min_factor'):
                            new_params[pk] = max(new_params[pk], pv)
                        elif pk.startswith('max'):
                            new_params[pk] = min(new_params[pk], pv)
                        else:
                            new_params[pk] = pv
                    else:
                        new_params[pk] = pv
                src = list(merged.get('source_faults', []))
                if fid not in src:
                    src.append(fid)
                self.constraints[cid] = {
                    'params': new_params,
                    'source_faults': src,
                    'enabled': merged.get('enabled', True),
                    'updated_at': time.strftime('%Y-%m-%d %H:%M:%S'),
                }
                entry['derived_constraints'].append({'id': cid, 'params': new_params})

        self.faults.append(entry)
        if save:
            self.save()
        if not silent:
            return entry
        return entry

    # -------------------------------------------------------- 约束
    def active_constraints(self):
        out = {}
        for cid, c in self.constraints.items():
            if c.get('enabled', True) and cid in CONSTRAINT_REGISTRY:
                out[cid] = c
        return out

    def set_constraint(self, cid, params=None, enabled=None):
        if cid not in CONSTRAINT_REGISTRY:
            raise KeyError('未知约束: %s' % cid)
        c = self.constraints.setdefault(cid, {
            'params': dict(CONSTRAINT_REGISTRY[cid]['default_params']),
            'source_faults': [], 'enabled': True,
        })
        if params:
            c['params'].update(params)
        if enabled is not None:
            c['enabled'] = bool(enabled)
        c['updated_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
        self.save()

    def remove_constraint(self, cid):
        self.constraints.pop(cid, None)
        self.save()

    def check_design(self, design):
        """
        用当前所有生效约束检查一个设计。
        返回 (violations, passed):
            violations: [{id, name, actual, limit, msg, source_faults}]
            passed    : [{id, name, msg, source_faults}]  —— 已规避的故障
        """
        violations, passed = [], []
        for cid, c in self.active_constraints().items():
            reg = CONSTRAINT_REGISTRY[cid]
            try:
                ok, actual, limit, msg = reg['check'](design, c['params'])
            except Exception as ex:
                violations.append({'id': cid, 'name': reg['name'], 'actual': None,
                                   'limit': None, 'msg': '约束检查异常: %s' % ex,
                                   'source_faults': c.get('source_faults', [])})
                continue
            rec = {'id': cid, 'name': reg['name'], 'actual': actual, 'limit': limit,
                   'msg': msg, 'source_faults': c.get('source_faults', [])}
            (passed if ok else violations).append(rec)
        return violations, passed

    # -------------------------------------------------------- 统计
    def stats(self):
        by_mode = {}
        for f in self.faults:
            for c in f.get('inferred_causes', [])[:1]:
                by_mode[c['mode_id']] = by_mode.get(c['mode_id'], 0) + 1
        return {
            'total_faults': len(self.faults),
            'active_constraints': len(self.active_constraints()),
            'total_constraints': len(self.constraints),
            'by_mode': by_mode,
            'failure_modes': len(FAILURE_MODES),
        }

    def delete_fault(self, fid):
        before = len(self.faults)
        self.faults = [f for f in self.faults if f['id'] != fid]
        if len(self.faults) != before:
            self.save()
            return True
        return False

    def clear_all(self):
        self.faults = []
        self.constraints = {}
        self.save()

    def export_report(self):
        lines = []
        lines.append('=' * 76)
        lines.append('  故障知识库报告')
        lines.append('=' * 76)
        s = self.stats()
        lines.append('故障记录 %d 条 | 生效约束 %d 条 | 内置故障模式 %d 种' %
                     (s['total_faults'], s['active_constraints'], s['failure_modes']))
        lines.append('')
        for i, f in enumerate(self.faults, 1):
            lines.append('-' * 76)
            lines.append('[%d] %s  (%s)  阶段: %s' %
                         (i, f['id'], f['created_at'], f.get('phase') or '-'))
            if f.get('aircraft_name'):
                lines.append('    机型: %s (%s)' % (f['aircraft_name'], f.get('aircraft_class', '')))
            lines.append('    现象: %s' % f['symptom'])
            if f.get('conditions'):
                lines.append('    条件: %s' % json.dumps(f['conditions'], ensure_ascii=False))
            lines.append('    推理根因:')
            for c in f.get('inferred_causes', [])[:3]:
                lines.append('      · %s  (置信度 %.0f%%)' % (c['name'], c['confidence'] * 100))
                for e in c.get('evidence', [])[:4]:
                    lines.append('          - %s' % e)
            if f.get('confirmed_cause'):
                fm = get_failure_mode(f['confirmed_cause'])
                lines.append('    用户确认根因: %s' % (fm['name'] if fm else f['confirmed_cause']))
            if f.get('user_fix'):
                lines.append('    解决措施: %s' % f['user_fix'])
            if f.get('derived_constraints'):
                lines.append('    派生约束: %s' %
                             ', '.join(d['id'] for d in f['derived_constraints']))
            if f.get('note'):
                lines.append('    备注: %s' % f['note'])
        lines.append('')
        lines.append('=' * 76)
        lines.append('  当前生效的规避约束')
        lines.append('=' * 76)
        for cid, c in self.active_constraints().items():
            reg = CONSTRAINT_REGISTRY[cid]
            lines.append('  %-20s %s' % (reg['name'], json.dumps(c['params'], ensure_ascii=False)))
            lines.append('  %-20s 来源故障: %s' % ('', ', '.join(c.get('source_faults', [])) or '(内置默认)'))
        return '\n'.join(lines)
