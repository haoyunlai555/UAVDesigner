# -*- coding: utf-8 -*-
"""电动固定翼无人机设计系统 —— 程序入口

用法:
    UAVDesigner.exe                  启动图形界面
    UAVDesigner.exe --selftest [目录]  无界面自检: 跑一遍设计/CAD/清单并写出报告
"""

import os
import sys


def _setup_path():
    if getattr(sys, 'frozen', False):
        return
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)


def _selftest(out_dir):
    """无界面自检: 验证核心引擎、CAD 生成、清单与故障知识库全部可用"""
    _setup_path()
    from uavdesigner.core.design import design_aircraft
    from uavdesigner.core.faults import FaultKnowledgeBase
    from uavdesigner.core.cad.aircraft import generate_all_parts, build_preview_mesh
    from uavdesigner.core.cad.assembly import (build_placement, placement_to_csv,
                                                placement_to_text)
    from uavdesigner.core.cad.drawing import (generate_location_drawings,
                                              save_drawings)
    from uavdesigner.core.bom import build_bom, bom_to_csv, bom_to_text

    os.makedirs(out_dir, exist_ok=True)
    lines = []

    def say(s=''):
        lines.append(s)

    say('=' * 70)
    say('  电动固定翼无人机设计系统 —— 自检报告')
    say('=' * 70)
    say('Python %s' % sys.version.split()[0])
    say('运行模式: %s' % ('打包 exe' if getattr(sys, 'frozen', False) else '源码'))
    say('输出目录: %s' % out_dir)
    say('')

    kb = FaultKnowledgeBase()
    say('故障知识库: %d 条故障, %d 条约束, %d 种失效模式' %
        (len(kb.faults), len(kb.constraints),
         len(__import__('uavdesigner.core.faults', fromlist=['x']).list_failure_modes())))
    say('')

    ok = True
    for cls in ('small', 'medium', 'large'):
        say('-' * 70)
        say('量级: %s' % cls)
        try:
            d = design_aircraft({'cls': cls}, kb)
        except Exception as e:
            say('  ✖ 设计失败: %s' % e)
            ok = False
            continue
        cad = generate_all_parts(d, os.path.join(out_dir, 'STL_%s' % cls))
        meshes = build_preview_mesh(d)
        bom = build_bom(d, cad)
        s = cad['summary']
        pf = d['performance']
        say('  MTOW %.3f kg  翼展 %.3f m  面积 %.4f m²  AR %.2f' %
            (d['mtow_kg'], d['wing']['span'], d['wing']['area'], d['wing']['ar']))
        say('  失速 %.2f  巡航 %.1f  最大 %.1f m/s  爬升 %.2f m/s' %
            (pf['v_stall'], pf['v_cruise'], pf['v_max'], pf['climb_rate']))
        say('  续航 %.2f h  航程 %.0f km  升阻比 %.1f  静稳定裕度 %.1f%%' %
            (pf['endurance_h'], pf['range_km'], d['aero']['ld_max'],
             d['stability']['sm'] * 100))
        say('  动力 %s + %s + %s' %
            (d['propulsion']['motor']['id'], d['propulsion']['prop']['id'],
             d['propulsion']['battery']['id']))
        say('  零件 %d 个  打印质量 %.0f g  预计 %.1f h  预览三角形 %d' %
            (s['part_count'], s['total_mass_g'], s['total_time_h'],
             sum(len(m.faces) for m in meshes.values())))
        say('  水密检查: %s' % ('全部通过' if not s['not_watertight']
                               else '✖ ' + '、'.join(s['not_watertight'])))
        say('  平台适配: %s' % ('全部通过' if not s['oversize']
                               else '✖ ' + '、'.join(s['oversize'])))
        v = d['fault_check']['violations']
        say('  故障规避约束: %d 项通过, %d 项违反' %
            (len(d['fault_check']['passed']), len(v)))
        for x in v:
            say('     ✖ %s: %s' % (x['name'], x['msg']))
        say('  材料清单: %d 项, 节约后参考总价 %.0f 元 (标准配置 %.0f 元, 节省 %.0f 元 / %.1f%%), '
            '备选升级项 %d 项未计价' %
            (len(bom['items']), bom['total_cost'], bom['standard_cost'],
             bom['saving'], bom['saving_pct'], len(bom.get('optional_items', []))))
        say('  成本模式: %s' % ('节约成本' if bom.get('cost_saving') else '标准配置'))

        # ---- 装配定位图与位置表
        pl = build_placement(cad, d)
        loc = generate_location_drawings(d, cad, pl)
        nfile, _ = save_drawings(loc, os.path.join(out_dir, '图纸_%s' % cls))
        placement_to_csv(pl, os.path.join(out_dir, '%s_装配位置表.csv' % cls))
        with open(os.path.join(out_dir, '%s_装配位置表.txt' % cls), 'w',
                  encoding='utf-8') as f:
            f.write(placement_to_text(pl, d))
        codes = [it['code'] for it in pl['items']]
        bubbles = sum(len(v['drawing'].circles) for v in loc.values())
        say('  装配定位: %d 个零件 / %d 个分区 / %d 张定位图 (%d 个 SVG+DXF 文件), '
            '编号 %d 个 (唯一 %d), 图上气泡 %d 个' %
            (pl['total'], len(pl['zones']), len(loc), nfile, len(codes),
             len(set(codes)), bubbles))
        if len(set(codes)) != len(codes) or pl['total'] != s['part_count']:
            ok = False
        if s['not_watertight'] or s['oversize']:
            ok = False
        bom_to_csv(bom, os.path.join(out_dir, '%s_材料清单.csv' % cls))
        with open(os.path.join(out_dir, '%s_材料清单.txt' % cls), 'w',
                  encoding='utf-8') as f:
            f.write(bom_to_text(bom))
        with open(os.path.join(out_dir, '%s_推理链.txt' % cls), 'w',
                  encoding='utf-8') as f:
            f.write(d['trace'].to_text())

    # 故障知识库闭环
    say('-' * 70)
    say('故障知识库闭环测试')
    try:
        before = dict((k, dict(v['params'])) for k, v in kb.constraints.items())
        e = kb.add_fault({
            'symptom': '爬升阶段电机冒烟烧毁, 桨叶停转后迫降',
            'phase': '爬升', 'aircraft_class': 'small',
            'design': {'propulsion': {'motor_temp_c': 135.0,
                                      'cruise_current_ratio': 0.95}},
        }, save=False)
        say('  记录故障 %s' % e['id'])
        for c in e['inferred_causes'][:3]:
            say('     %.0f%%  %s' % (c['confidence'] * 100, c['name']))
        say('  派生约束: %s' % (', '.join(dc['id'] for dc in e['derived_constraints'])
                               or '无'))
        changed = [k for k, v in kb.constraints.items()
                   if before.get(k) != v['params']]
        say('  约束收紧: %s' % (', '.join(changed) or '无变化 (已是最严)'))
    except Exception as ex:
        say('  ✖ 故障知识库异常: %s' % ex)
        ok = False

    say('')
    say('=' * 70)
    say('  自检结果: %s' % ('全部通过 ✓' if ok else '存在失败项 ✖'))
    say('=' * 70)

    report = '\n'.join(lines)
    with open(os.path.join(out_dir, 'selftest_report.txt'), 'w',
              encoding='utf-8') as f:
        f.write(report)
    return ok


def main():
    args = sys.argv[1:]
    if args and args[0] == '--selftest':
        out = args[1] if len(args) > 1 else os.path.join(
            os.path.expanduser('~'), 'UAVDesigner_selftest')
        try:
            _selftest(out)
        except Exception:
            import traceback
            with open(os.path.join(out, 'selftest_error.txt'), 'w',
                      encoding='utf-8') as f:
                f.write(traceback.format_exc())
        return
    _setup_path()
    from uavdesigner.gui.app import main as run
    run()


if __name__ == '__main__':
    main()
