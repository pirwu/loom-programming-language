import re

_RE_MOV_RR = re.compile(r"^\s*mov\s+(r\d+|bp|sp),\s*(r\d+|bp|sp)\s*$")
_RE_MOV_RI = re.compile(r"^\s*mov\s+(r\d+|bp|sp),\s*(-?\d+)\s*$")
_RE_ADD_RR = re.compile(r"^\s*add\s+(r\d+),\s*(r\d+)\s*$")
_RE_ADD_RI = re.compile(r"^\s*add\s+(r\d+),\s*(-?\d+)\s*$")
_RE_SUB_RR = re.compile(r"^\s*sub\s+(r\d+),\s*(r\d+)\s*$")
_RE_SUB_RI = re.compile(r"^\s*sub\s+(r\d+),\s*(-?\d+)\s*$")
_RE_CMP_RR = re.compile(r"^\s*cmp\s+(r\d+),\s*(r\d+)\s*$")
_RE_CMP_RI = re.compile(r"^\s*cmp\s+(r\d+),\s*(-?\d+)\s*$")
_RE_LEA = re.compile(r"^\s*lea\s+(r\d+),\s*\[(.+)\]\s*$")
_RE_PUSH = re.compile(r"^\s*push\s+(r\d+)\s*$")
_RE_POP = re.compile(r"^\s*pop\s+(r\d+)\s*$")
_RE_JMP = re.compile(r"^\s*jmp\s+(\.[A-Za-z0-9_]+)\s*$")
_RE_JCC = re.compile(r"^\s*(j[a-z]+)\s+(\.[A-Za-z0-9_]+)\s*$")
_RE_LABEL = re.compile(r"^(\.[A-Za-z0-9_]+):\s*$")
_RE_FUNC = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):\s*$")
_RE_IMUL_RI = re.compile(r"^\s*imul\s+(r\d+),\s*(r\d+),\s*(-?\d+)\s*$")
_RE_DEC = re.compile(r"^\s*dec\s+(r\d+)\s*$")
_RE_INC = re.compile(r"^\s*inc\s+(r\d+)\s*$")
_RE_XOR_RR = re.compile(r"^\s*xor\s+(r\d+),\s*(r\d+)\s*$")
_RE_SETCC = re.compile(r"^\s*(set[a-z]+)\s+(r\d+|al|bl|cl|dl)\s*$")
_RE_CMOVCC = re.compile(r"^\s*(cmov[a-z]+)\s+(r\d+),\s*(r\d+)\s*$")
_RE_ADC_SBB = re.compile(r"^\s*(adc|sbb)\s+")

_FLAG_USERS = (_RE_JCC, _RE_SETCC, _RE_CMOVCC, _RE_ADC_SBB)
_FLAG_SETTERS_PREFIX = (
    "add ", "sub ", "cmp ", "test ", "and ", "or ", "xor ",
    "shl ", "shr ", "sar ", "sal ", "imul ", "dec ", "inc ",
    "neg ", "not ", "mul ", "div ", "idiv ",
)


def _split_functions(lines: list[str]) -> list[tuple[bool, list[str]]]:
    blocks: list[tuple[bool, list[str]]] = []
    i = 0
    n = len(lines)
    while i < n:
        if _RE_FUNC.match(lines[i]):
            start = i
            i += 1
            while i < n:
                s = lines[i].strip()
                if _RE_FUNC.match(lines[i]) or s.startswith("global ") or s.startswith("extern ") or s in (".data", ".rodata", ".code"):
                    break
                i += 1
            blocks.append((True, lines[start:i]))
        else:
            start = i
            while i < n and not _RE_FUNC.match(lines[i]):
                i += 1
            blocks.append((False, lines[start:i]))
    return blocks


def _count_reg_mentions(fn_lines: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in fn_lines:
        s = line.strip()
        if not s or s.endswith(":"):
            continue
        for m in re.finditer(r"\br\d+\b", s):
            r = m.group(0)
            counts[r] = counts.get(r, 0) + 1
    return counts


def _flags_used_after(lines: list[str], idx: int) -> bool:
    i = idx + 1
    n = len(lines)
    while i < n:
        s = lines[i].strip()
        if not s or s.endswith(":"):
            i += 1
            continue
        for rx in _FLAG_USERS:
            if rx.match(lines[i]):
                return True
        for p in _FLAG_SETTERS_PREFIX:
            if s.startswith(p):
                return False
        if s.startswith("ret") or s.startswith("jmp") or s.startswith("call"):
            return False
        i += 1
    return False


def _remove_dead_pushes(fn_lines: list[str]) -> tuple[list[str], bool]:
    counts = _count_reg_mentions(fn_lines)
    dead_regs: set[str] = set()

    for line in fn_lines:
        mp = _RE_PUSH.match(line)
        if mp:
            r = mp.group(1)
            if counts.get(r, 0) == 2:
                pop_cnt = sum(1 for l in fn_lines if _RE_POP.match(l) and _RE_POP.match(l).group(1) == r)
                if pop_cnt == 1:
                    dead_regs.add(r)

    if not dead_regs:
        return fn_lines, False

    out: list[str] = []
    for line in fn_lines:
        mp = _RE_PUSH.match(line)
        if mp and mp.group(1) in dead_regs:
            continue
        mo = _RE_POP.match(line)
        if mo and mo.group(1) in dead_regs:
            continue
        out.append(line)

    return out, True


def _forward_single_use_regs(fn_lines: list[str]) -> tuple[list[str], bool]:
    counts = _count_reg_mentions(fn_lines)
    out: list[str] = []
    changed = False
    i = 0
    n = len(fn_lines)

    while i < n:
        line = fn_lines[i]
        if i + 1 < n:
            nxt = fn_lines[i + 1]

            m_lea = _RE_LEA.match(line)
            m_mov = _RE_MOV_RR.match(nxt)
            if m_lea and m_mov:
                r_tmp, expr = m_lea.group(1), m_lea.group(2)
                r_dst, r_src = m_mov.group(1), m_mov.group(2)
                if r_src == r_tmp and counts.get(r_tmp, 0) == 2:
                    m_sub_expr = re.match(rf"^{re.escape(r_dst)}\s*-\s*(\d+)$", expr.strip())
                    m_add_expr = re.match(rf"^{re.escape(r_dst)}\s*\+\s*(\d+)$", expr.strip())
                    if m_sub_expr:
                        out.append(f"    sub {r_dst}, {m_sub_expr.group(1)}")
                    elif m_add_expr:
                        out.append(f"    add {r_dst}, {m_add_expr.group(1)}")
                    else:
                        out.append(f"    lea {r_dst}, [{expr}]")
                    changed = True
                    i += 2
                    continue

            m1 = _RE_MOV_RR.match(line)
            m_add = _RE_ADD_RR.match(nxt)
            if m1 and m_add:
                r_tmp, r_src = m1.group(1), m1.group(2)
                r_acc, r_rhs = m_add.group(1), m_add.group(2)
                if r_rhs == r_tmp and counts.get(r_tmp, 0) == 2 and r_acc != r_tmp:
                    out.append(f"    add {r_acc}, {r_src}")
                    changed = True
                    i += 2
                    continue

            m_cmp = _RE_CMP_RR.match(nxt)
            if m1 and m_cmp:
                r_tmp, r_src = m1.group(1), m1.group(2)
                r_a, r_b = m_cmp.group(1), m_cmp.group(2)
                if r_b == r_tmp and counts.get(r_tmp, 0) == 2 and r_a != r_tmp:
                    out.append(f"    cmp {r_a}, {r_src}")
                    changed = True
                    i += 2
                    continue
                if r_a == r_tmp and counts.get(r_tmp, 0) == 2 and r_b != r_tmp:
                    out.append(f"    cmp {r_src}, {r_b}")
                    changed = True
                    i += 2
                    continue

            if m1 and m_mov:
                r_tmp, r_src = m1.group(1), m1.group(2)
                r_dst, r_rhs = m_mov.group(1), m_mov.group(2)
                if r_rhs == r_tmp and counts.get(r_tmp, 0) == 2:
                    if r_dst != r_src:
                        out.append(f"    mov {r_dst}, {r_src}")
                    changed = True
                    i += 2
                    continue

        out.append(line)
        i += 1

    return out, changed


def _lea_from_mov_add(fn_lines: list[str]) -> tuple[list[str], bool]:
    out: list[str] = []
    changed = False
    i = 0
    n = len(fn_lines)

    while i < n:
        line = fn_lines[i]
        if i + 1 < n:
            m1 = _RE_MOV_RR.match(line)
            if m1:
                r_d, r_s = m1.group(1), m1.group(2)
                nxt = fn_lines[i + 1]

                m_add_rr = _RE_ADD_RR.match(nxt)
                if m_add_rr and m_add_rr.group(1) == r_d:
                    r_t = m_add_rr.group(2)
                    if not _flags_used_after(fn_lines, i + 1):
                        out.append(f"    lea {r_d}, [{r_s} + {r_t}]")
                        changed = True
                        i += 2
                        continue

                m_add_ri = _RE_ADD_RI.match(nxt)
                if m_add_ri and m_add_ri.group(1) == r_d:
                    imm = int(m_add_ri.group(2))
                    if imm != 0 and not _flags_used_after(fn_lines, i + 1):
                        sign = "+" if imm > 0 else "-"
                        out.append(f"    lea {r_d}, [{r_s} {sign} {abs(imm)}]")
                        changed = True
                        i += 2
                        continue

                m_sub_ri = _RE_SUB_RI.match(nxt)
                if m_sub_ri and m_sub_ri.group(1) == r_d:
                    imm = int(m_sub_ri.group(2))
                    if imm != 0 and not _flags_used_after(fn_lines, i + 1):
                        sign = "-" if imm > 0 else "+"
                        out.append(f"    lea {r_d}, [{r_s} {sign} {abs(imm)}]")
                        changed = True
                        i += 2
                        continue

                m_sub_rr = _RE_SUB_RR.match(nxt)
                if m_sub_rr and m_sub_rr.group(1) == r_d:
                    r_t = m_sub_rr.group(2)
                    if not _flags_used_after(fn_lines, i + 1):
                        out.append(f"    lea {r_d}, [{r_s} - {r_t}]")
                        changed = True
                        i += 2
                        continue

        out.append(line)
        i += 1

    return out, changed


def _test_from_cmp_zero(fn_lines: list[str]) -> tuple[list[str], bool]:
    out: list[str] = []
    changed = False
    i = 0
    n = len(fn_lines)

    while i < n:
        line = fn_lines[i]
        m = _RE_CMP_RI.match(line)
        if m and int(m.group(2)) == 0 and i + 1 < n:
            r = m.group(1)
            nxt = fn_lines[i + 1]
            if _RE_JCC.match(nxt):
                out.append(f"    test {r}, {r}")
                out.append(nxt)
                changed = True
                i += 2
                continue
        out.append(line)
        i += 1

    return out, changed


def _inc_dec(fn_lines: list[str]) -> tuple[list[str], bool]:
    out: list[str] = []
    changed = False
    i = 0
    n = len(fn_lines)

    while i < n:
        line = fn_lines[i]
        m_sub = _RE_SUB_RI.match(line)
        if m_sub and int(m_sub.group(2)) == 1:
            if not _flags_used_after(fn_lines, i):
                out.append(f"    dec {m_sub.group(1)}")
                changed = True
                i += 1
                continue
        m_add = _RE_ADD_RI.match(line)
        if m_add and int(m_add.group(2)) == 1:
            if not _flags_used_after(fn_lines, i):
                out.append(f"    inc {m_add.group(1)}")
                changed = True
                i += 1
                continue
        out.append(line)
        i += 1

    return out, changed


def _lea_simplify(fn_lines: list[str]) -> tuple[list[str], bool]:
    out: list[str] = []
    changed = False
    i = 0
    n = len(fn_lines)

    while i < n:
        line = fn_lines[i]
        m = _RE_LEA.match(line)
        if m:
            r_d, expr = m.group(1), m.group(2).strip()
            m_plain = re.match(r"^(r\d+)$", expr)
            if m_plain:
                out.append(f"    mov {r_d}, {m_plain.group(1)}")
                changed = True
                i += 1
                continue
            m_disp = re.match(r"^(r\d+)\s*([+-])\s*(\d+)$", expr)
            if m_disp:
                r_s, sign, num = m_disp.group(1), m_disp.group(2), int(m_disp.group(3))
                if r_s == r_d and not _flags_used_after(fn_lines, i):
                    if sign == "+":
                        out.append(f"    add {r_d}, {num}")
                    else:
                        out.append(f"    sub {r_d}, {num}")
                    changed = True
                    i += 1
                    continue
                if r_s != r_d:
                    out.append(f"    lea {r_d}, [{r_s} {sign} {num}]")
                    i += 1
                    continue
        out.append(line)
        i += 1

    return out, changed


def _imul_pow2(fn_lines: list[str]) -> tuple[list[str], bool]:
    out: list[str] = []
    changed = False
    for line in fn_lines:
        m = _RE_IMUL_RI.match(line)
        if m:
            r_d, r_s, num = m.group(1), m.group(2), int(m.group(3))
            if num > 0 and (num & (num - 1)) == 0:
                shift = num.bit_length() - 1
                if shift >= 1 and not _flags_used_after([line], 0):
                    if r_d == r_s:
                        out.append(f"    shl {r_d}, {shift}")
                    else:
                        out.append(f"    mov {r_d}, {r_s}")
                        out.append(f"    shl {r_d}, {shift}")
                    changed = True
                    continue
        out.append(line)
    return out, changed


def _xor_zero_from_sub(fn_lines: list[str]) -> tuple[list[str], bool]:
    out: list[str] = []
    changed = False
    for line in fn_lines:
        m = _RE_SUB_RR.match(line)
        if m and m.group(1) == m.group(2):
            out.append(f"    xor {m.group(1)}, {m.group(1)}")
            changed = True
            continue
        out.append(line)
    return out, changed


def _peephole_pass(lines: list[str]) -> tuple[list[str], bool]:
    changed = False
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        s = line.strip()

        m_self = _RE_MOV_RR.match(line)
        if m_self and m_self.group(1) == m_self.group(2):
            changed = True
            i += 1
            continue

        m_ri = _RE_MOV_RI.match(line)
        if m_ri and int(m_ri.group(2)) == 0 and m_ri.group(1) != "sp":
            reg = m_ri.group(1)
            out.append(f"    xor {reg}, {reg}")
            changed = True
            i += 1
            continue

        m_jmp = _RE_JMP.match(line)
        if m_jmp and i + 1 < n:
            m_lbl = _RE_LABEL.match(lines[i + 1])
            if m_lbl and m_lbl.group(1) == m_jmp.group(1):
                changed = True
                i += 1
                continue

        if s == "ret" or m_jmp:
            out.append(line)
            i += 1
            while i < n:
                nxt = lines[i]
                if _RE_LABEL.match(nxt) or _RE_FUNC.match(nxt) or nxt.strip().startswith("."):
                    break
                if nxt.strip():
                    changed = True
                i += 1
            continue

        if i + 1 < n:
            nxt = lines[i + 1]
            m1 = _RE_MOV_RR.match(line)
            m2 = _RE_MOV_RR.match(nxt)

            if m1 and m2 and m1.group(1) == m2.group(2) and m1.group(2) == m2.group(1):
                out.append(line)
                changed = True
                i += 2
                continue

        out.append(line)
        i += 1

    return out, changed


def _remove_unused_labels(lines: list[str]) -> tuple[list[str], bool]:
    used: set[str] = set()
    for line in lines:
        s = line.strip()
        if not s.endswith(":"):
            for m in re.finditer(r"\.[A-Za-z0-9_]+", s):
                used.add(m.group(0))

    out: list[str] = []
    changed = False
    for line in lines:
        m_lbl = _RE_LABEL.match(line)
        if m_lbl and m_lbl.group(1) not in used:
            changed = True
            continue
        out.append(line)
    return out, changed


def optimize_lasm(lasm_text: str) -> str:
    blocks = _split_functions(lasm_text.splitlines())
    final_lines: list[str] = []

    for is_func, b_lines in blocks:
        if not is_func:
            final_lines.extend(b_lines)
            continue

        cur = list(b_lines)
        for _ in range(10):
            cur, c1 = _remove_dead_pushes(cur)
            cur, c2 = _forward_single_use_regs(cur)
            cur, c3 = _lea_from_mov_add(cur)
            cur, c4 = _test_from_cmp_zero(cur)
            cur, c5 = _inc_dec(cur)
            cur, c6 = _lea_simplify(cur)
            cur, c7 = _imul_pow2(cur)
            cur, c8 = _xor_zero_from_sub(cur)
            cur, c9 = _peephole_pass(cur)
            cur, c10 = _remove_unused_labels(cur)
            if not (c1 or c2 or c3 or c4 or c5 or c6 or c7 or c8 or c9 or c10):
                break
        final_lines.extend(cur)

    return "\n".join(final_lines) + "\n"