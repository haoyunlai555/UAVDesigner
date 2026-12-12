# -*- coding: utf-8 -*-
"""
推理链记录器 (Reasoning Trace)
================================
本程序的所有设计决策都由显式规则/公式产生。
ReasoningTrace 把每一步的「输入 → 公式/规则 → 结论」记录下来,
用户可以在界面上看到完整的推导过程, 便于审查与教学。

这不是 AI 的"思维链", 而是可复核的工程计算日志。
"""

import time


class ReasoningTrace:
    """按步骤分组的推导记录"""

    def __init__(self, title=''):
        self.title = title
        self.sections = []          # [(name, [entries])]
        self._cur = None
        self._seen = set()          # 已记录过的警告/失败类别
        self.started = time.time()
        if title:
            self.section(title)

    def section(self, name):
        """开始一个新的推导阶段"""
        self._cur = (name, [])
        self.sections.append(self._cur)
        return self

    def log(self, key, value, formula=''):
        """记录一条推导: key = 变量/决策名, value = 结论, formula = 依据的公式或规则"""
        if self._cur is None:
            self.section('推导')
        self._cur[1].append({'key': str(key), 'value': str(value), 'formula': str(formula)})

    def note(self, text):
        self.log('说明', text)

    def warn(self, text, key=None):
        """
        记录一条警告。
        key: 警告类别。总体尺寸迭代会反复触发同类警告 (如"电池能量不足"),
             传入 key 后同一类别只记录第一次, 避免刷屏。
        """
        if key is not None:
            if key in self._seen:
                return self
            self._seen.add(key)
        self.log('⚠ 警告', text)
        return self

    def rule(self, rule_id, text):
        self.log('规则 %s' % rule_id, text)

    def fail(self, text, key=None):
        """记录一条不满足项, key 语义同 warn()"""
        if key is not None:
            if key in self._seen:
                return self
            self._seen.add(key)
        self.log('✖ 不满足', text)
        return self

    # ------------------------------------------------------------ 输出
    def to_text(self, max_entries=None):
        lines = []
        lines.append('=' * 74)
        lines.append('  推理链: %s' % self.title)
        lines.append('=' * 74)
        for name, entries in self.sections:
            if not entries:
                continue
            lines.append('')
            lines.append('【%s】' % name)
            lines.append('-' * 74)
            shown = entries if max_entries is None else entries[:max_entries]
            w = 0
            for e in shown:
                w = max(w, min(24, len(e['key'])))
            for e in shown:
                lines.append('  %-*s : %s' % (w, e['key'], e['value']))
                if e['formula']:
                    lines.append('  %-*s   └ 依据: %s' % (w, '', e['formula']))
        lines.append('')
        lines.append('=' * 74)
        return '\n'.join(lines)

    def to_dict(self):
        return {
            'title': self.title,
            'sections': [
                {'name': n, 'entries': list(e)} for n, e in self.sections
            ],
        }

    def count(self):
        return sum(len(e) for _, e in self.sections)
