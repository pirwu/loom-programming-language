import copy

from . import ir as I

PURE_INSTRS = (I.Mov, I.BinOp, I.UnOp, I.Cmp, I.LeaField, I.LeaIndex)


def _val_key(v: I.Value | None) -> str | None:
    if isinstance(v, I.Temp):
        return f"t:{v.id}"
    if isinstance(v, I.Var):
        return f"v:{v.name}"
    return None


def _expr_val_sig(v: I.Value | None) -> str:
    if isinstance(v, I.Const):
        return f"c:{v.is_string}:{v.is_float}:{v.value}"
    if isinstance(v, I.Temp):
        return f"t:{v.id}"
    if isinstance(v, I.Var):
        return f"v:{v.name}"
    if isinstance(v, I.Global):
        return f"g:{v.name}"
    return repr(v)


def _is_const_int(v: I.Value | None) -> bool:
    return isinstance(v, I.Const) and not v.is_string and not v.is_float


def _is_power_of_two(n: int) -> int | None:
    if n > 0 and (n & (n - 1)) == 0:
        return n.bit_length() - 1
    return None


def _collect_addressable(fn: I.IRFunction) -> set[str]:
    addr: set[str] = set()
    for ins in fn.instrs:
        if isinstance(ins, I.AddrOf) and ins.var is not None:
            addr.add(ins.var.name)
    return addr


def _iter_uses(ins: I.Instr):
    if isinstance(ins, I.Mov):
        yield ins.src
    elif isinstance(ins, (I.BinOp, I.Cmp)):
        yield ins.a
        yield ins.b
    elif isinstance(ins, I.UnOp):
        yield ins.a
    elif isinstance(ins, I.Load):
        yield ins.addr
    elif isinstance(ins, I.Store):
        yield ins.addr
        yield ins.src
    elif isinstance(ins, I.LeaField):
        yield ins.base
    elif isinstance(ins, I.LeaIndex):
        yield ins.base
        yield ins.index
    elif isinstance(ins, I.Call):
        for a in ins.args:
            yield a
    elif isinstance(ins, I.Syscall):
        yield ins.nr
        for a in ins.args:
            yield a
    elif isinstance(ins, I.Ret):
        if ins.value is not None:
            yield ins.value
    elif isinstance(ins, (I.JmpIf, I.JmpIfZero)):
        yield ins.cond
    elif isinstance(ins, I.Alloc):
        yield ins.size
    elif isinstance(ins, I.Free):
        yield ins.ptr


def _replace_uses(ins: I.Instr, subst: dict[str, I.Value]) -> bool:
    changed = False

    def map_v(v: I.Value | None) -> I.Value | None:
        nonlocal changed
        k = _val_key(v)
        if k and k in subst:
            changed = True
            return subst[k]
        return v

    if isinstance(ins, I.Mov):
        ins.src = map_v(ins.src)
    elif isinstance(ins, (I.BinOp, I.Cmp)):
        ins.a = map_v(ins.a)
        ins.b = map_v(ins.b)
    elif isinstance(ins, I.UnOp):
        ins.a = map_v(ins.a)
    elif isinstance(ins, I.Load):
        ins.addr = map_v(ins.addr)
    elif isinstance(ins, I.Store):
        ins.addr = map_v(ins.addr)
        ins.src = map_v(ins.src)
    elif isinstance(ins, I.LeaField):
        ins.base = map_v(ins.base)
    elif isinstance(ins, I.LeaIndex):
        ins.base = map_v(ins.base)
        ins.index = map_v(ins.index)
    elif isinstance(ins, I.Call):
        ins.args = [map_v(a) for a in ins.args]
    elif isinstance(ins, I.Syscall):
        ins.nr = map_v(ins.nr)
        ins.args = [map_v(a) for a in ins.args]
    elif isinstance(ins, I.Ret):
        if ins.value is not None:
            ins.value = map_v(ins.value)
    elif isinstance(ins, (I.JmpIf, I.JmpIfZero)):
        ins.cond = map_v(ins.cond)
    elif isinstance(ins, I.Alloc):
        ins.size = map_v(ins.size)
    elif isinstance(ins, I.Free):
        ins.ptr = map_v(ins.ptr)

    return changed


def _idiv(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def _fold_constants(fn: I.IRFunction) -> bool:
    changed = False
    new_instrs: list[I.Instr] = []

    use_counts: dict[str, int] = {}
    for ins in fn.instrs:
        for v in _iter_uses(ins):
            k = _val_key(v)
            if k:
                use_counts[k] = use_counts.get(k, 0) + 1

    i = 0
    instrs = fn.instrs
    n = len(instrs)

    while i < n:
        ins = instrs[i]

        if (
            i + 1 < n
            and isinstance(ins, I.BinOp)
            and not ins.is_float
            and ins.op == "%"
            and _is_const_int(ins.b)
            and ins.b.value == 2
            and isinstance(ins.dst, I.Temp)
            and use_counts.get(f"t:{ins.dst.id}", 0) == 1
            and isinstance(instrs[i + 1], I.Cmp)
            and not instrs[i + 1].is_float
            and instrs[i + 1].op in ("==", "!=")
            and isinstance(instrs[i + 1].a, I.Temp)
            and instrs[i + 1].a.id == ins.dst.id
            and _is_const_int(instrs[i + 1].b)
            and instrs[i + 1].b.value == 0
        ):
            cmp_ins = instrs[i + 1]
            new_instrs.append(I.BinOp(line=ins.line, col=ins.col, op="&", dst=ins.dst, a=ins.a, b=I.Const(1)))
            new_instrs.append(cmp_ins)
            changed = True
            i += 2
            continue

        if isinstance(ins, I.BinOp) and not ins.is_float:
            if ins.op in ("+", "*", "&", "|", "^") and _is_const_int(ins.a) and not _is_const_int(ins.b):
                ins.a, ins.b = ins.b, ins.a
                changed = True

            if ins.op == "+" and _expr_val_sig(ins.a) == _expr_val_sig(ins.b):
                new_instrs.append(I.BinOp(line=ins.line, col=ins.col, op="<<", dst=ins.dst, a=ins.a, b=I.Const(1)))
                changed = True
                i += 1
                continue

            if _is_const_int(ins.a) and _is_const_int(ins.b):
                a, b = ins.a.value, ins.b.value
                res: int | None = None
                if ins.op == "+":
                    res = a + b
                elif ins.op == "-":
                    res = a - b
                elif ins.op == "*":
                    res = a * b
                elif ins.op == "/" and b != 0:
                    res = _idiv(a, b)
                elif ins.op == "%" and b != 0:
                    res = a - _idiv(a, b) * b
                elif ins.op == "&":
                    res = a & b
                elif ins.op == "|":
                    res = a | b
                elif ins.op == "^":
                    res = a ^ b
                elif ins.op == "<<" and 0 <= b < 64:
                    res = a << b
                elif ins.op == ">>" and 0 <= b < 64:
                    res = a >> b
                if res is not None:
                    new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=I.Const(res)))
                    changed = True
                    i += 1
                    continue

            if _is_const_int(ins.b):
                b = ins.b.value
                if ins.op in ("+", "-", "|", "^", "<<", ">>") and b == 0:
                    new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=ins.a))
                    changed = True
                    i += 1
                    continue
                if ins.op == "+" and b < 0:
                    new_instrs.append(I.BinOp(line=ins.line, col=ins.col, op="-", dst=ins.dst, a=ins.a, b=I.Const(-b)))
                    changed = True
                    i += 1
                    continue
                if ins.op == "-" and b < 0:
                    new_instrs.append(I.BinOp(line=ins.line, col=ins.col, op="+", dst=ins.dst, a=ins.a, b=I.Const(-b)))
                    changed = True
                    i += 1
                    continue
                if ins.op in ("*", "/") and b == 1:
                    new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=ins.a))
                    changed = True
                    i += 1
                    continue
                if ins.op == "*" and b == 0:
                    new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=I.Const(0)))
                    changed = True
                    i += 1
                    continue
                if ins.op == "*":
                    shift = _is_power_of_two(b)
                    if shift is not None and shift >= 1:
                        new_instrs.append(I.BinOp(line=ins.line, col=ins.col, op="<<", dst=ins.dst, a=ins.a, b=I.Const(shift)))
                        changed = True
                        i += 1
                        continue
                if ins.op == "%" and b == 1:
                    new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=I.Const(0)))
                    changed = True
                    i += 1
                    continue

            if ins.op in ("-", "^") and _expr_val_sig(ins.a) == _expr_val_sig(ins.b):
                new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=I.Const(0)))
                changed = True
                i += 1
                continue
            if ins.op == "&" and _expr_val_sig(ins.a) == _expr_val_sig(ins.b):
                new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=ins.a))
                changed = True
                i += 1
                continue
            if ins.op == "|" and _expr_val_sig(ins.a) == _expr_val_sig(ins.b):
                new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=ins.a))
                changed = True
                i += 1
                continue
            if ins.op == "&" and _is_const_int(ins.b) and ins.b.value == 0:
                new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=I.Const(0)))
                changed = True
                i += 1
                continue

        elif isinstance(ins, I.Cmp) and not ins.is_float:
            if _is_const_int(ins.a) and _is_const_int(ins.b):
                a, b = ins.a.value, ins.b.value
                ops = {
                    "==": a == b,
                    "!=": a != b,
                    "<": a < b,
                    "<=": a <= b,
                    ">": a > b,
                    ">=": a >= b,
                }
                if ins.op in ops:
                    new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=I.Const(int(ops[ins.op]))))
                    changed = True
                    i += 1
                    continue

        elif isinstance(ins, I.UnOp) and not ins.is_float and _is_const_int(ins.a):
            a = ins.a.value
            if ins.op == "-":
                new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=I.Const(-a)))
                changed = True
                i += 1
                continue
            if ins.op == "~":
                new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=I.Const(~a)))
                changed = True
                i += 1
                continue

        elif isinstance(ins, I.JmpIf) and _is_const_int(ins.cond):
            if ins.cond.value != 0:
                new_instrs.append(I.Jmp(line=ins.line, col=ins.col, target=ins.target))
            changed = True
            i += 1
            continue

        elif isinstance(ins, I.JmpIfZero) and _is_const_int(ins.cond):
            if ins.cond.value == 0:
                new_instrs.append(I.Jmp(line=ins.line, col=ins.col, target=ins.target))
            changed = True
            i += 1
            continue

        new_instrs.append(ins)
        i += 1

    fn.instrs = new_instrs
    return changed


def _eliminate_common_subexprs(fn: I.IRFunction, addressable: set[str], pure_funcs: set[str]) -> bool:
    changed = False
    avail: dict[str, tuple[I.Value, set[str]]] = {}
    new_instrs: list[I.Instr] = []

    def invalidate_key(k: str | None) -> None:
        if not k:
            return
        dead = []
        for sig, (dst_v, dep_keys) in avail.items():
            if k in dep_keys or _val_key(dst_v) == k:
                dead.append(sig)
        for sig in dead:
            avail.pop(sig, None)

    for ins in fn.instrs:
        if isinstance(ins, I.LabelInstr):
            avail.clear()
            new_instrs.append(ins)
            continue

        if isinstance(ins, (I.Call, I.Syscall, I.Store)):
            avail.clear()

        sig: str | None = None
        dep_keys: set[str] = set()

        if isinstance(ins, I.BinOp) and not ins.is_float:
            sa, sb = _expr_val_sig(ins.a), _expr_val_sig(ins.b)
            if ins.op in ("+", "*", "&", "|", "^") and sa > sb:
                sa, sb = sb, sa
            sig = f"bin:{ins.op}:{sa}:{sb}"
            for v in (ins.a, ins.b):
                vk = _val_key(v)
                if vk:
                    dep_keys.add(vk)
        elif isinstance(ins, I.Cmp) and not ins.is_float:
            sig = f"cmp:{ins.op}:{_expr_val_sig(ins.a)}:{_expr_val_sig(ins.b)}"
            for v in (ins.a, ins.b):
                vk = _val_key(v)
                if vk:
                    dep_keys.add(vk)
        elif isinstance(ins, I.UnOp) and not ins.is_float:
            sig = f"un:{ins.op}:{_expr_val_sig(ins.a)}"
            vk = _val_key(ins.a)
            if vk:
                dep_keys.add(vk)
        elif isinstance(ins, I.Call) and ins.dst is not None and ins.target in pure_funcs:
            args_sig = ",".join(_expr_val_sig(a) for a in ins.args)
            sig = f"call:{ins.target}({args_sig})"
            for a in ins.args:
                vk = _val_key(a)
                if vk:
                    dep_keys.add(vk)

        if sig is not None and sig in avail:
            prev_dst, _ = avail[sig]
            dst = getattr(ins, "dst", None)
            dk = _val_key(dst)
            if dk and _val_key(prev_dst) != dk:
                invalidate_key(dk)
            new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=dst, src=prev_dst))
            changed = True
            continue

        dst = getattr(ins, "dst", None)
        dk = _val_key(dst)
        if dk:
            invalidate_key(dk)

        if sig is not None and dk:
            has_addr = any(
                isinstance(v, I.Var) and v.name in addressable
                for v in _iter_uses(ins)
            )
            if not has_addr and dk not in dep_keys:
                avail[sig] = (dst, dep_keys)

        new_instrs.append(ins)

        if isinstance(ins, (I.Jmp, I.JmpIf, I.JmpIfZero, I.Ret)):
            avail.clear()

    fn.instrs = new_instrs
    return changed


def _propagate_ranges(fn: I.IRFunction, addressable: set[str]) -> bool:
    def_counts: dict[str, int] = {}
    for p in fn.params:
        def_counts[f"v:{p.name}"] = 1

    label_preds: dict[str, int] = {}
    for i, ins in enumerate(fn.instrs):
        dst = getattr(ins, "dst", None)
        dk = _val_key(dst)
        if dk:
            def_counts[dk] = def_counts.get(dk, 0) + 1
        if isinstance(ins, I.LabelInstr):
            if i == 0 or not isinstance(fn.instrs[i - 1], (I.Jmp, I.Ret)):
                label_preds[ins.name] = label_preds.get(ins.name, 0) + 1
        elif isinstance(ins, (I.Jmp, I.JmpIf, I.JmpIfZero)):
            label_preds[ins.target] = label_preds.get(ins.target, 0) + 1

    lower_bounds: dict[str, int] = {}
    pending_target_bounds: dict[str, dict[str, int]] = {}
    changed = False
    new_instrs: list[I.Instr] = []
    i = 0
    instrs = fn.instrs
    n = len(instrs)

    while i < n:
        ins = instrs[i]

        if isinstance(ins, I.LabelInstr):
            has_fallthrough = (i == 0 or not isinstance(instrs[i - 1], (I.Jmp, I.Ret)))
            if (not has_fallthrough and label_preds.get(ins.name, 0) == 1
                    and ins.name in pending_target_bounds):
                lower_bounds = dict(pending_target_bounds.pop(ins.name))
            else:
                lower_bounds.clear()
                pending_target_bounds.pop(ins.name, None)
            new_instrs.append(ins)
            i += 1
            continue

        if isinstance(ins, I.BinOp) and not ins.is_float and ins.op == "-" and _is_const_int(ins.b):
            ak = _val_key(ins.a)
            dk = _val_key(ins.dst)
            if ak in lower_bounds and dk and def_counts.get(dk, 0) == 1:
                lower_bounds[dk] = lower_bounds[ak] - ins.b.value

        if isinstance(ins, I.Cmp) and not ins.is_float and _is_const_int(ins.b):
            ak = _val_key(ins.a)
            c = ins.b.value
            if ak in lower_bounds:
                lb = lower_bounds[ak]
                known: int | None = None
                if ins.op == "<" and lb >= c:
                    known = 0
                elif ins.op == "<=" and lb > c:
                    known = 0
                elif ins.op == ">=" and lb >= c:
                    known = 1
                elif ins.op == ">" and lb > c:
                    known = 1
                elif ins.op == "==" and lb > c:
                    known = 0
                elif ins.op == "!=" and lb > c:
                    known = 1
                if known is not None:
                    new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=I.Const(known)))
                    changed = True
                    i += 1
                    continue

        if (
            isinstance(ins, I.Cmp)
            and not ins.is_float
            and _is_const_int(ins.b)
            and i + 1 < n
            and isinstance(ins.dst, I.Temp)
            and isinstance(instrs[i + 1], (I.JmpIf, I.JmpIfZero))
            and isinstance(instrs[i + 1].cond, I.Temp)
            and instrs[i + 1].cond.id == ins.dst.id
        ):
            ak = _val_key(ins.a)
            c = ins.b.value
            jmp_ins = instrs[i + 1]
            fall_lb: int | None = None
            targ_lb: int | None = None

            if isinstance(jmp_ins, I.JmpIfZero):
                if ins.op == "<":
                    fall_lb, targ_lb = None, c
                elif ins.op == "<=":
                    fall_lb, targ_lb = None, c + 1
                elif ins.op == ">=":
                    fall_lb, targ_lb = c, None
                elif ins.op == ">":
                    fall_lb, targ_lb = c + 1, None
            else:
                if ins.op == "<":
                    fall_lb, targ_lb = c, None
                elif ins.op == "<=":
                    fall_lb, targ_lb = c + 1, None
                elif ins.op == ">=":
                    fall_lb, targ_lb = None, c
                elif ins.op == ">":
                    fall_lb, targ_lb = None, c + 1

            if ak and def_counts.get(ak, 0) == 1 and not (isinstance(ins.a, I.Var) and ins.a.name in addressable):
                if targ_lb is not None:
                    tb = dict(lower_bounds)
                    tb[ak] = max(tb.get(ak, targ_lb), targ_lb)
                    pending_target_bounds[jmp_ins.target] = tb

                new_instrs.append(ins)
                new_instrs.append(jmp_ins)

                if fall_lb is not None:
                    lower_bounds[ak] = max(lower_bounds.get(ak, fall_lb), fall_lb)
                i += 2
                continue

        if isinstance(ins, (I.Jmp, I.Ret)):
            lower_bounds.clear()

        new_instrs.append(ins)
        i += 1

    fn.instrs = new_instrs
    return changed


def _propagate_immutable_vars(fn: I.IRFunction, addressable: set[str]) -> bool:
    def_counts: dict[str, int] = {}
    single_def: dict[str, I.Value] = {}

    for p in fn.params:
        def_counts[f"v:{p.name}"] = 1

    for ins in fn.instrs:
        dst = getattr(ins, "dst", None)
        dk = _val_key(dst)
        if dk:
            def_counts[dk] = def_counts.get(dk, 0) + 1
            if (
                isinstance(ins, I.Mov)
                and not ins.is_float
                and def_counts[dk] == 1
                and isinstance(ins.src, (I.Const, I.Temp, I.Var))
            ):
                if isinstance(ins.dst, I.Var) and ins.dst.name in addressable:
                    continue
                if isinstance(ins.src, I.Var) and ins.src.name in addressable:
                    continue
                single_def[dk] = ins.src

    subst: dict[str, I.Value] = {}
    for dk, src in single_def.items():
        if def_counts.get(dk, 0) != 1:
            continue
        sk = _val_key(src)
        if sk and def_counts.get(sk, 0) > 1:
            continue
        if sk != dk:
            subst[dk] = src

    if not subst:
        return False

    resolved: dict[str, I.Value] = {}
    for dk, src in subst.items():
        cur = src
        seen = {dk}
        while True:
            ck = _val_key(cur)
            if ck and ck in subst and ck not in seen:
                seen.add(ck)
                cur = subst[ck]
            else:
                break
        if _val_key(cur) != dk:
            resolved[dk] = cur

    if not resolved:
        return False

    changed = False
    for ins in fn.instrs:
        if _replace_uses(ins, resolved):
            changed = True
    return changed


def _propagate_copies(fn: I.IRFunction, addressable: set[str]) -> bool:
    changed = False
    subst: dict[str, I.Value] = {}

    def invalidate(key: str | None) -> None:
        if not key:
            return
        subst.pop(key, None)
        dead = [k for k, v in subst.items() if _val_key(v) == key]
        for k in dead:
            subst.pop(k, None)

    for ins in fn.instrs:
        if isinstance(ins, I.LabelInstr):
            subst.clear()
            continue

        if _replace_uses(ins, subst):
            changed = True

        if isinstance(ins, (I.Call, I.Syscall, I.Alloc, I.Free)):
            subst.clear()
        elif isinstance(ins, I.Store):
            dead = [k for k, v in subst.items()
                    if k.startswith("v:") or (_val_key(v) or "").startswith("v:")]
            for k in dead:
                subst.pop(k, None)

        dst = getattr(ins, "dst", None)
        dk = _val_key(dst)
        if dk:
            invalidate(dk)

        if isinstance(ins, I.Mov) and not ins.is_float and dk:
            if isinstance(ins.src, I.Var) and ins.src.name in addressable:
                continue
            if isinstance(ins.dst, I.Var) and ins.dst.name in addressable:
                continue
            sk = _val_key(ins.src)
            if sk != dk and isinstance(ins.src, (I.Const, I.Temp, I.Var)):
                root = ins.src
                rk = _val_key(root)
                if rk and rk in subst:
                    root = subst[rk]
                if _val_key(root) != dk:
                    subst[dk] = root

        if isinstance(ins, (I.Jmp, I.JmpIf, I.JmpIfZero, I.Ret)):
            subst.clear()

    return changed


def _thread_jumps(fn: I.IRFunction) -> bool:
    changed = False
    instrs = fn.instrs
    n = len(instrs)

    label_next: dict[str, I.Instr] = {}
    for i, ins in enumerate(instrs):
        if isinstance(ins, I.LabelInstr):
            j = i + 1
            while j < n and isinstance(instrs[j], I.LabelInstr):
                j += 1
            if j < n:
                label_next[ins.name] = instrs[j]

    new_instrs: list[I.Instr] = []
    for i, ins in enumerate(instrs):
        target = getattr(ins, "target", None)
        if isinstance(ins, (I.Jmp, I.JmpIf, I.JmpIfZero)) and target in label_next:
            nxt = label_next[target]
            if isinstance(nxt, I.Jmp) and nxt.target != target:
                ins.target = nxt.target
                changed = True
            elif isinstance(ins, I.Jmp) and isinstance(nxt, I.Ret):
                new_instrs.append(I.Ret(line=ins.line, col=ins.col, value=nxt.value))
                changed = True
                continue
        if isinstance(ins, (I.Jmp, I.JmpIf, I.JmpIfZero)):
            j = i + 1
            while j < n and isinstance(instrs[j], I.LabelInstr):
                if instrs[j].name == ins.target:
                    break
                j += 1
            if j < n and isinstance(instrs[j], I.LabelInstr) and instrs[j].name == ins.target:
                changed = True
                continue
        new_instrs.append(ins)

    fn.instrs = new_instrs
    return changed


def _eliminate_dead_code(fn: I.IRFunction, addressable: set[str], pure_funcs: set[str]) -> bool:
    changed = False
    reachable: list[I.Instr] = []
    dead_region = False
    for ins in fn.instrs:
        if isinstance(ins, I.LabelInstr):
            dead_region = False
            reachable.append(ins)
            continue
        if dead_region:
            changed = True
            continue
        reachable.append(ins)
        if isinstance(ins, (I.Jmp, I.Ret)):
            dead_region = True
    fn.instrs = reachable

    uses: set[str] = set()
    for ins in fn.instrs:
        for v in _iter_uses(ins):
            k = _val_key(v)
            if k:
                uses.add(k)

    cleaned: list[I.Instr] = []
    for ins in fn.instrs:
        if isinstance(ins, PURE_INSTRS) or (isinstance(ins, I.Call) and ins.target in pure_funcs):
            dst = getattr(ins, "dst", None)
            dk = _val_key(dst)
            if dk and dk not in uses:
                if isinstance(dst, I.Var) and dst.name in addressable:
                    cleaned.append(ins)
                    continue
                changed = True
                continue
        if isinstance(ins, I.Mov) and _val_key(ins.dst) == _val_key(ins.src):
            changed = True
            continue
        cleaned.append(ins)
    fn.instrs = cleaned

    used_var_names: set[str] = set(addressable)
    for ins in fn.instrs:
        dst = getattr(ins, "dst", None)
        if isinstance(dst, I.Var):
            used_var_names.add(dst.name)
        for v in _iter_uses(ins):
            if isinstance(v, I.Var):
                used_var_names.add(v.name)
    new_locals = [l for l in fn.locals if l.name in used_var_names]
    if len(new_locals) != len(fn.locals):
        fn.locals = new_locals
        changed = True
    return changed


def _remap_instr(cloned, remap_val, line=None, col=None, lbl_map=None):
    if line is not None:
        cloned.line = line
    if col is not None:
        cloned.col = col
    if getattr(cloned, "dst", None) is not None:
        cloned.dst = remap_val(cloned.dst)
    if isinstance(cloned, I.Mov):
        cloned.src = remap_val(cloned.src)
    elif isinstance(cloned, (I.BinOp, I.Cmp)):
        cloned.a = remap_val(cloned.a)
        cloned.b = remap_val(cloned.b)
    elif isinstance(cloned, I.UnOp):
        cloned.a = remap_val(cloned.a)
    elif isinstance(cloned, I.Load):
        cloned.addr = remap_val(cloned.addr)
    elif isinstance(cloned, I.Store):
        cloned.addr = remap_val(cloned.addr)
        cloned.src = remap_val(cloned.src)
    elif isinstance(cloned, I.LeaField):
        cloned.base = remap_val(cloned.base)
    elif isinstance(cloned, I.LeaIndex):
        cloned.base = remap_val(cloned.base)
        cloned.index = remap_val(cloned.index)
    elif isinstance(cloned, I.Call):
        cloned.args = [remap_val(a) for a in cloned.args]
    elif isinstance(cloned, I.Syscall):
        cloned.nr = remap_val(cloned.nr)
        cloned.args = [remap_val(a) for a in cloned.args]
    elif isinstance(cloned, I.Alloc):
        cloned.size = remap_val(cloned.size)
    elif isinstance(cloned, I.Free):
        cloned.ptr = remap_val(cloned.ptr)
    elif isinstance(cloned, (I.Jmp, I.JmpIf, I.JmpIfZero)):
        if lbl_map is not None and cloned.target in lbl_map:
            cloned.target = lbl_map[cloned.target]
        if isinstance(cloned, (I.JmpIf, I.JmpIfZero)):
            cloned.cond = remap_val(cloned.cond)
    elif isinstance(cloned, I.Ret):
        if cloned.value is not None:
            cloned.value = remap_val(cloned.value)
    return cloned


def _unroll_branching_recursion(fn: I.IRFunction, addressable: set[str]) -> bool:
    if fn.is_extern or fn.name == "main" or not fn.instrs:
        return False
    if len(fn.instrs) > 16 or addressable:
        return False
    if any(isinstance(ins, (I.AddrOf, I.Alloc, I.Free)) for ins in fn.instrs):
        return False

    self_calls = [ins for ins in fn.instrs if isinstance(ins, I.Call) and ins.target == fn.name]
    if len(self_calls) != 2:
        return False
    if len(fn.params) != 1:
        return False

    instrs = fn.instrs
    n = len(instrs)
    tail_calls = 0
    for i, ins in enumerate(instrs):
        if isinstance(ins, I.Call) and ins.target == fn.name:
            if i + 1 < n and isinstance(instrs[i + 1], I.Ret):
                tail_calls += 1
    if tail_calls < 2:
        return False

    orig_instrs = [copy.copy(ins) for ins in fn.instrs]
    max_tid = 0
    existing_vars: set[str] = {p.name for p in fn.params} | {l.name for l in fn.locals}
    existing_labels: set[str] = {ins.name for ins in fn.instrs if isinstance(ins, I.LabelInstr)}

    for ins in fn.instrs:
        for v in [getattr(ins, "dst", None), *list(_iter_uses(ins))]:
            if isinstance(v, I.Temp) and v.id > max_tid:
                max_tid = v.id
            elif isinstance(v, I.Var):
                existing_vars.add(v.name)

    unroll_seq = 0
    new_instrs: list[I.Instr] = []
    for ins in fn.instrs:
        if isinstance(ins, I.Call) and ins.target == fn.name:
            unroll_seq += 1
            while f"unr{unroll_seq}end" in existing_labels:
                unroll_seq += 1
            prefix = f"unr{unroll_seq}"
            end_lbl = f"unr{unroll_seq}_end"
            existing_labels.add(end_lbl)

            temp_map: dict[int, I.Temp] = {}
            var_map: dict[str, I.Var] = {}
            lbl_map: dict[str, str] = {}

            for c_ins in orig_instrs:
                if isinstance(c_ins, I.LabelInstr):
                    new_l = prefix + c_ins.name
                    lbl_map[c_ins.name] = new_l
                    existing_labels.add(new_l)

            def remap_val(v: I.Value | None) -> I.Value | None:
                nonlocal max_tid
                if isinstance(v, I.Temp):
                    if v.id not in temp_map:
                        max_tid += 1
                        temp_map[v.id] = I.Temp(max_tid)
                    return temp_map[v.id]
                if isinstance(v, I.Var):
                    if v.name not in var_map:
                        new_name = prefix + v.name
                        var_map[v.name] = I.Var(new_name)
                        if new_name not in existing_vars:
                            existing_vars.add(new_name)
                            fn.locals.append(I.IRParam(name=new_name, size=8, is_float=False))
                    return var_map[v.name]
                return copy.copy(v)

            arg_tmps: list[I.Temp] = []
            for arg in ins.args:
                max_tid += 1
                t = I.Temp(max_tid)
                new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=t, src=arg))
                arg_tmps.append(t)
            for p, t in zip(fn.params, arg_tmps):
                new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=remap_val(I.Var(p.name)), src=t))

            for c_ins in orig_instrs:
                if isinstance(c_ins, I.LabelInstr):
                    new_instrs.append(I.LabelInstr(line=ins.line, col=ins.col, name=lbl_map[c_ins.name]))
                    continue
                if isinstance(c_ins, I.Ret):
                    if ins.dst is not None and c_ins.value is not None:
                        new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=remap_val(c_ins.value)))
                    new_instrs.append(I.Jmp(line=ins.line, col=ins.col, target=end_lbl))
                    continue
                cloned = copy.copy(c_ins)
                _remap_instr(cloned, remap_val, ins.line, ins.col, lbl_map)
                new_instrs.append(cloned)
            new_instrs.append(I.LabelInstr(line=ins.line, col=ins.col, name=end_lbl))
            continue
        new_instrs.append(ins)

    fn.instrs = new_instrs
    return True


def _optimize_tail_recursion(fn: I.IRFunction, addressable: set[str]) -> bool:
    if not fn.params or getattr(fn, "ret_is_float", False):
        return False
    if any(p.name in addressable or p.size > 8 or getattr(p, "is_float", False) for p in fn.params):
        return False

    use_counts: dict[str, int] = {}
    for ins in fn.instrs:
        for v in _iter_uses(ins):
            k = _val_key(v)
            if k:
                use_counts[k] = use_counts.get(k, 0) + 1

    instrs = fn.instrs
    n = len(instrs)
    has_direct = False
    has_acc = False
    for i in range(n):
        ins = instrs[i]
        if i + 1 < n and isinstance(ins, I.Call) and ins.target == fn.name and isinstance(instrs[i + 1], I.Ret):
            ret_ins = instrs[i + 1]
            if ins.dst is None and ret_ins.value is None:
                has_direct = True
            elif (
                isinstance(ins.dst, I.Temp)
                and isinstance(ret_ins.value, I.Temp)
                and ins.dst.id == ret_ins.value.id
                and use_counts.get(f"t:{ins.dst.id}", 0) == 1
            ):
                has_direct = True
        if (
            i + 2 < n
            and isinstance(ins, I.Call)
            and ins.target == fn.name
            and isinstance(ins.dst, I.Temp)
            and use_counts.get(f"t:{ins.dst.id}", 0) == 1
            and isinstance(instrs[i + 1], I.BinOp)
            and not instrs[i + 1].is_float
            and instrs[i + 1].op == "+"
            and isinstance(instrs[i + 1].dst, I.Temp)
            and use_counts.get(f"t:{instrs[i + 1].dst.id}", 0) == 1
            and isinstance(instrs[i + 2], I.Ret)
            and isinstance(instrs[i + 2].value, I.Temp)
            and instrs[i + 2].value.id == instrs[i + 1].dst.id
        ):
            bop = instrs[i + 1]
            if (isinstance(bop.a, I.Temp) and bop.a.id == ins.dst.id) or (
                isinstance(bop.b, I.Temp) and bop.b.id == ins.dst.id
            ):
                has_acc = True

    if not has_direct and not has_acc:
        return False
    if has_direct and has_acc:
        return False

    loop_lbl = "__tco_loop"
    acc_var = I.Var("__tco_acc")
    if has_acc:
        fn.locals.append(I.IRParam(name="__tco_acc", size=8, is_float=False))

    max_tid = 0
    for ins in instrs:
        for v in [getattr(ins, "dst", None), *list(_iter_uses(ins))]:
            if isinstance(v, I.Temp) and v.id > max_tid:
                max_tid = v.id

    def next_temp() -> I.Temp:
        nonlocal max_tid
        max_tid += 1
        return I.Temp(max_tid)

    def emit_param_update(args: list[I.Value], line: int, col: int, out: list[I.Instr]) -> None:
        tmps: list[I.Temp] = []
        for arg in args:
            t = next_temp()
            out.append(I.Mov(line=line, col=col, dst=t, src=arg))
            tmps.append(t)
        for p, t in zip(fn.params, tmps):
            out.append(I.Mov(line=line, col=col, dst=I.Var(p.name), src=t))

    out: list[I.Instr] = []
    if has_acc:
        out.append(I.Mov(dst=acc_var, src=I.Const(0)))
    out.append(I.LabelInstr(name=loop_lbl))

    i = 0
    while i < n:
        ins = instrs[i]
        if has_direct and i + 1 < n and isinstance(ins, I.Call) and ins.target == fn.name and isinstance(instrs[i + 1], I.Ret):
            ret_ins = instrs[i + 1]
            ok = (ins.dst is None and ret_ins.value is None) or (
                isinstance(ins.dst, I.Temp)
                and isinstance(ret_ins.value, I.Temp)
                and ins.dst.id == ret_ins.value.id
                and use_counts.get(f"t:{ins.dst.id}", 0) == 1
            )
            if ok:
                emit_param_update(ins.args, ins.line, ins.col, out)
                out.append(I.Jmp(line=ins.line, col=ins.col, target=loop_lbl))
                i += 2
                continue
        if (
            has_acc
            and i + 2 < n
            and isinstance(ins, I.Call)
            and ins.target == fn.name
            and isinstance(ins.dst, I.Temp)
            and use_counts.get(f"t:{ins.dst.id}", 0) == 1
            and isinstance(instrs[i + 1], I.BinOp)
            and not instrs[i + 1].is_float
            and instrs[i + 1].op == "+"
            and isinstance(instrs[i + 1].dst, I.Temp)
            and use_counts.get(f"t:{instrs[i + 1].dst.id}", 0) == 1
            and isinstance(instrs[i + 2], I.Ret)
            and isinstance(instrs[i + 2].value, I.Temp)
            and instrs[i + 2].value.id == instrs[i + 1].dst.id
        ):
            bop = instrs[i + 1]
            a_is_call = isinstance(bop.a, I.Temp) and bop.a.id == ins.dst.id
            b_is_call = isinstance(bop.b, I.Temp) and bop.b.id == ins.dst.id
            if a_is_call or b_is_call:
                other = bop.b if a_is_call else bop.a
                out.append(I.BinOp(line=ins.line, col=ins.col, op="+", dst=acc_var, a=acc_var, b=other))
                emit_param_update(ins.args, ins.line, ins.col, out)
                out.append(I.Jmp(line=ins.line, col=ins.col, target=loop_lbl))
                i += 3
                continue
        if has_acc and isinstance(ins, I.Ret) and ins.value is not None:
            t_res = next_temp()
            out.append(I.BinOp(line=ins.line, col=ins.col, op="+", dst=t_res, a=ins.value, b=acc_var))
            out.append(I.Ret(line=ins.line, col=ins.col, value=t_res))
            i += 1
            continue
        out.append(ins)
        i += 1

    fn.instrs = out
    return True


def _run_cleanup_passes(fn: I.IRFunction, addressable: set[str], pure_funcs: set[str]) -> None:
    for _ in range(10):
        c1 = _fold_constants(fn)
        c2 = _propagate_immutable_vars(fn, addressable)
        c3 = _propagate_copies(fn, addressable)
        c4 = _eliminate_common_subexprs(fn, addressable, pure_funcs)
        c5 = _propagate_ranges(fn, addressable)
        c6 = _thread_jumps(fn)
        c7 = _eliminate_dead_code(fn, addressable, pure_funcs)
        if not (c1 or c2 or c3 or c4 or c5 or c6 or c7):
            break


def _inline_small_functions(module: I.IRModule, max_instrs: int = 12) -> bool:
    candidates: dict[str, I.IRFunction] = {}
    for fn in module.functions:
        if fn.is_extern or fn.name == "main" or not fn.instrs:
            continue
        if len(fn.instrs) > max_instrs:
            continue
        ret_indices = [idx for idx, ins in enumerate(fn.instrs) if isinstance(ins, I.Ret)]
        if len(ret_indices) != 1 or ret_indices[0] != len(fn.instrs) - 1:
            continue
        has_bad = False
        for ins in fn.instrs:
            if isinstance(ins, (I.AddrOf, I.LabelInstr, I.Jmp, I.JmpIf, I.JmpIfZero)):
                has_bad = True
                break
            if isinstance(ins, I.Call) and ins.target == fn.name:
                has_bad = True
                break
        if not has_bad:
            candidates[fn.name] = fn

    if not candidates:
        return False

    changed = False
    for caller in module.functions:
        if caller.is_extern or not caller.instrs:
            continue
        if any(isinstance(ins, I.Call) and ins.target == caller.name for ins in caller.instrs):
            continue
        max_tid = 0
        existing_vars: set[str] = {p.name for p in caller.params} | {l.name for l in caller.locals}
        for ins in caller.instrs:
            for v in [getattr(ins, "dst", None), *list(_iter_uses(ins))]:
                if isinstance(v, I.Temp) and v.id > max_tid:
                    max_tid = v.id
                elif isinstance(v, I.Var):
                    existing_vars.add(v.name)
        inline_seq = 0
        new_instrs: list[I.Instr] = []
        caller_changed = False
        for ins in caller.instrs:
            if isinstance(ins, I.Call) and ins.target in candidates and ins.target != caller.name:
                callee = candidates[ins.target]
                inline_seq += 1
                prefix = f"_inl{callee.name}{inline_seq}"
                temp_map: dict[int, I.Temp] = {}
                var_map: dict[str, I.Var] = {}

                def remap_val(v: I.Value | None) -> I.Value | None:
                    nonlocal max_tid
                    if isinstance(v, I.Temp):
                        if v.id not in temp_map:
                            max_tid += 1
                            temp_map[v.id] = I.Temp(max_tid)
                        return temp_map[v.id]
                    if isinstance(v, I.Var):
                        if v.name not in var_map:
                            new_name = prefix + v.name
                            var_map[v.name] = I.Var(new_name)
                            if new_name not in existing_vars:
                                existing_vars.add(new_name)
                                caller.locals.append(I.IRParam(name=new_name, size=8, is_float=False))
                        return var_map[v.name]
                    return copy.copy(v)

                for p, arg in zip(callee.params, ins.args):
                    dst_p = remap_val(I.Var(p.name))
                    new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=dst_p, src=arg))
                for c_ins in callee.instrs[:-1]:
                    cloned = copy.copy(c_ins)
                    _remap_instr(cloned, remap_val, ins.line, ins.col, None)
                    new_instrs.append(cloned)
                ret_ins = callee.instrs[-1]
                assert isinstance(ret_ins, I.Ret)
                if ins.dst is not None and ret_ins.value is not None:
                    new_instrs.append(
                        I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=remap_val(ret_ins.value))
                    )
                caller_changed = True
                changed = True
                continue
            new_instrs.append(ins)
        if caller_changed:
            caller.instrs = new_instrs
    return changed


def _i64(val: int) -> int:
    val &= 0xFFFFFFFFFFFFFFFF
    return val - 0x10000000000000000 if val >= 0x8000000000000000 else val


def _collect_pure_functions(module: I.IRModule) -> dict[str, I.IRFunction]:
    raw_pure: dict[str, I.IRFunction] = {}
    forbidden = (I.Load, I.Store, I.AddrOf, I.Alloc, I.Free, I.Syscall, I.LeaField, I.LeaIndex)
    for fn in module.functions:
        if fn.is_extern or fn.name == "main" or not fn.instrs:
            continue
        if getattr(fn, "ret_is_float", False) or any(getattr(p, "is_float", False) for p in fn.params):
            continue
        ok = True
        for ins in fn.instrs:
            if isinstance(ins, forbidden) or getattr(ins, "is_float", False):
                ok = False
                break
            if isinstance(ins, I.Global) or any(isinstance(v, I.Global) for v in _iter_uses(ins)):
                ok = False
                break
            if any(isinstance(v, I.Const) and (v.is_string or v.is_float) for v in _iter_uses(ins)):
                ok = False
                break
        if ok:
            raw_pure[fn.name] = fn

    changed = True
    while changed:
        changed = False
        for name in list(raw_pure.keys()):
            fn = raw_pure[name]
            for ins in fn.instrs:
                if isinstance(ins, I.Call) and ins.target not in raw_pure:
                    del raw_pure[name]
                    changed = True
                    break
    return raw_pure


def _eval_ir_call(
    fn_name: str,
    args: list[int],
    pure_funcs: dict[str, I.IRFunction],
    label_maps: dict[str, dict[str, int]],
    budget: list[int],
    depth: int = 0,
) -> tuple[bool, int]:
    if depth > 256 or fn_name not in pure_funcs:
        return False, 0
    fn = pure_funcs[fn_name]
    instrs = fn.instrs
    labels = label_maps[fn_name]
    env: dict[str, int] = {}
    for p, val in zip(fn.params, args):
        env[f"v:{p.name}"] = _i64(val)

    def read_val(v: I.Value) -> int:
        if isinstance(v, I.Const):
            return _i64(v.value)
        k = _val_key(v)
        return env.get(k, 0) if k else 0

    pc = 0
    n = len(instrs)
    while pc < n:
        budget[0] -= 1
        if budget[0] <= 0:
            return False, 0
        ins = instrs[pc]
        if isinstance(ins, I.LabelInstr):
            pc += 1
            continue
        if isinstance(ins, I.Mov):
            dk = _val_key(ins.dst)
            if dk:
                env[dk] = read_val(ins.src)
            pc += 1
            continue
        if isinstance(ins, I.BinOp):
            a, b = read_val(ins.a), read_val(ins.b)
            op = ins.op
            res = 0
            if op == "+":
                res = _i64(a + b)
            elif op == "-":
                res = _i64(a - b)
            elif op == "*":
                res = _i64(a * b)
            elif op == "/":
                if b == 0:
                    return False, 0
                res = _i64(_idiv(a, b))
            elif op == "%":
                if b == 0:
                    return False, 0
                res = _i64(a - _idiv(a, b) * b)
            elif op == "&":
                res = _i64(a & b)
            elif op == "|":
                res = _i64(a | b)
            elif op == "^":
                res = _i64(a ^ b)
            elif op == "<<":
                res = _i64(a << (b & 63))
            elif op == ">>":
                res = _i64(a >> (b & 63))
            else:
                return False, 0
            dk = _val_key(ins.dst)
            if dk:
                env[dk] = res
            pc += 1
            continue
        if isinstance(ins, I.Cmp):
            a, b = read_val(ins.a), read_val(ins.b)
            op = ins.op
            ok = (
                (a == b) if op == "==" else
                (a != b) if op == "!=" else
                (a < b) if op == "<" else
                (a <= b) if op == "<=" else
                (a > b) if op == ">" else
                (a >= b) if op == ">=" else False
            )
            dk = _val_key(ins.dst)
            if dk:
                env[dk] = 1 if ok else 0
            pc += 1
            continue
        if isinstance(ins, I.UnOp):
            a = read_val(ins.a)
            res = _i64(-a) if ins.op == "-" else (_i64(~a) if ins.op == "~" else 0)
            dk = _val_key(ins.dst)
            if dk:
                env[dk] = res
            pc += 1
            continue
        if isinstance(ins, I.Jmp):
            pc = labels[ins.target]
            continue
        if isinstance(ins, I.JmpIf):
            if read_val(ins.cond) != 0:
                pc = labels[ins.target]
            else:
                pc += 1
            continue
        if isinstance(ins, I.JmpIfZero):
            if read_val(ins.cond) == 0:
                pc = labels[ins.target]
            else:
                pc += 1
            continue
        if isinstance(ins, I.Call):
            call_args = [read_val(a) for a in ins.args]
            ok, sub_res = _eval_ir_call(ins.target, call_args, pure_funcs, label_maps, budget, depth + 1)
            if not ok:
                return False, 0
            dk = _val_key(ins.dst)
            if dk:
                env[dk] = sub_res
            pc += 1
            continue
        if isinstance(ins, I.Ret):
            return True, (read_val(ins.value) if ins.value is not None else 0)
        return False, 0
    return True, 0


def _evaluate_const_calls(module: I.IRModule, max_steps: int = 50_000) -> bool:
    pure_funcs = _collect_pure_functions(module)
    if not pure_funcs:
        return False

    label_maps: dict[str, dict[str, int]] = {}
    for name, fn in pure_funcs.items():
        label_maps[name] = {
            ins.name: idx for idx, ins in enumerate(fn.instrs) if isinstance(ins, I.LabelInstr)
        }

    changed = False
    for fn in module.functions:
        if fn.is_extern or not fn.instrs:
            continue
        new_instrs: list[I.Instr] = []
        fn_changed = False
        for ins in fn.instrs:
            if (
                isinstance(ins, I.Call)
                and ins.target in pure_funcs
                and ins.dst is not None
                and all(_is_const_int(a) for a in ins.args)
            ):
                budget = [max_steps]
                ok, res = _eval_ir_call(
                    ins.target,
                    [a.value for a in ins.args],
                    pure_funcs,
                    label_maps,
                    budget,
                )
                if ok:
                    new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=ins.dst, src=I.Const(res)))
                    fn_changed = True
                    changed = True
                    continue
            new_instrs.append(ins)
        if fn_changed:
            fn.instrs = new_instrs
    return changed


def _memoize_pure_recursive(module: I.IRModule) -> bool:
    pure = _collect_pure_functions(module)
    if not pure:
        return False

    changed = False
    existing_globals = {g.name for g in module.globals}

    for fn_name, fn in list(pure.items()):
        if fn.name == "main" or fn.is_export:
            continue
        if not (1 <= len(fn.params) <= 2):
            continue
        if getattr(fn, "ret_is_float", False):
            continue
        if any(getattr(p, "is_float", False) or p.size > 8 for p in fn.params):
            continue
        if not any(isinstance(ins, I.Call) and ins.target == fn.name for ins in fn.instrs):
            continue
        ret_count = sum(1 for ins in fn.instrs if isinstance(ins, I.Ret))
        if ret_count < 2:
            continue
        if any(isinstance(ins, (I.Alloc, I.Free, I.AddrOf)) for ins in fn.instrs):
            continue

        max_tid = 0
        existing_vars = {p.name for p in fn.params} | {l.name for l in fn.locals}
        existing_labels = {ins.name for ins in fn.instrs if isinstance(ins, I.LabelInstr)}
        for ins in fn.instrs:
            for v in [getattr(ins, "dst", None), *list(_iter_uses(ins))]:
                if isinstance(v, I.Temp) and v.id > max_tid:
                    max_tid = v.id
                elif isinstance(v, I.Var):
                    existing_vars.add(v.name)

        def next_temp():
            nonlocal max_tid
            max_tid += 1
            return I.Temp(max_tid)

        if len(fn.params) == 1:
            p0 = fn.params[0]
            if p0.name not in existing_vars:
                continue
            cache_sz = 4096
            cache_name = f"__memo_{fn.name}_cache"
            valid_name = f"__memo_{fn.name}_valid"
            if cache_name in existing_globals or valid_name in existing_globals:
                continue
            existing_globals.add(cache_name)
            existing_globals.add(valid_name)
            module.globals.append(I.IRGlobal(name=cache_name, size=cache_sz * 8, init=None))
            module.globals.append(I.IRGlobal(name=valid_name, size=cache_sz, init=None))

            entry_lbl_name = f"__memo_entry_{fn.name}"
            hit_lbl_name = f"__memo_hit_{fn.name}"
            miss_lbl_name = f"__memo_miss_{fn.name}"
            if entry_lbl_name in existing_labels or hit_lbl_name in existing_labels or miss_lbl_name in existing_labels:
                continue

            arg_val = I.Var(p0.name)
            t_idx = next_temp()
            t_valid_addr = next_temp()
            t_valid_val = next_temp()
            t_cache_addr = next_temp()
            t_cache_val = next_temp()

            new_instrs: list[I.Instr] = [I.LabelInstr(name=entry_lbl_name)]
            new_instrs.append(I.Mov(dst=t_idx, src=arg_val))
            new_instrs.append(I.Cmp(op="<", dst=next_temp(), a=t_idx, b=I.Const(0)))
            new_instrs.append(I.JmpIf(cond=new_instrs[-1].dst, target=miss_lbl_name))
            new_instrs.append(I.Cmp(op=">=", dst=next_temp(), a=t_idx, b=I.Const(cache_sz)))
            new_instrs.append(I.JmpIf(cond=new_instrs[-1].dst, target=miss_lbl_name))
            new_instrs.append(I.LeaField(dst=t_valid_addr, base=I.Global(valid_name), offset=0))
            new_instrs.append(I.LeaIndex(dst=t_valid_addr, base=t_valid_addr, index=t_idx, elem_size=1))
            new_instrs.append(I.Load(dst=t_valid_val, addr=t_valid_addr, size=1))
            new_instrs.append(I.Cmp(op="!=", dst=next_temp(), a=t_valid_val, b=I.Const(0)))
            new_instrs.append(I.JmpIf(cond=new_instrs[-1].dst, target=hit_lbl_name))
            new_instrs.append(I.LabelInstr(name=miss_lbl_name))

            i = 0
            instrs = fn.instrs
            n = len(instrs)
            while i < n:
                ins = instrs[i]
                if isinstance(ins, I.Ret):
                    result_val = ins.value if ins.value is not None else I.Const(0)
                    t_res = next_temp()
                    new_instrs.append(I.Mov(line=ins.line, col=ins.col, dst=t_res, src=result_val))
                    skip_lbl = f"__memo_skip_{fn.name}_{i}"
                    new_instrs.append(I.Cmp(op="<", dst=next_temp(), a=t_idx, b=I.Const(0)))
                    new_instrs.append(I.JmpIf(cond=new_instrs[-1].dst, target=skip_lbl))
                    new_instrs.append(I.Cmp(op=">=", dst=next_temp(), a=t_idx, b=I.Const(cache_sz)))
                    new_instrs.append(I.JmpIf(cond=new_instrs[-1].dst, target=skip_lbl))
                    new_instrs.append(I.LeaField(dst=t_cache_addr, base=I.Global(cache_name), offset=0))
                    new_instrs.append(I.LeaIndex(dst=t_cache_addr, base=t_cache_addr, index=t_idx, elem_size=8))
                    new_instrs.append(I.Store(addr=t_cache_addr, src=t_res, size=8))
                    new_instrs.append(I.LeaField(dst=t_valid_addr, base=I.Global(valid_name), offset=0))
                    new_instrs.append(I.LeaIndex(dst=t_valid_addr, base=t_valid_addr, index=t_idx, elem_size=1))
                    new_instrs.append(I.Store(addr=t_valid_addr, src=I.Const(1), size=1))
                    new_instrs.append(I.LabelInstr(name=skip_lbl))
                    new_instrs.append(I.Ret(line=ins.line, col=ins.col, value=t_res))
                    i += 1
                    continue
                new_instrs.append(ins)
                i += 1

            new_instrs.append(I.LabelInstr(name=hit_lbl_name))
            new_instrs.append(I.LeaField(dst=t_cache_addr, base=I.Global(cache_name), offset=0))
            new_instrs.append(I.LeaIndex(dst=t_cache_addr, base=t_cache_addr, index=t_idx, elem_size=8))
            new_instrs.append(I.Load(dst=t_cache_val, addr=t_cache_addr, size=8))
            new_instrs.append(I.Ret(value=t_cache_val))

            fn.instrs = new_instrs
            changed = True

    return changed


def _remove_unused_functions(module: I.IRModule) -> None:
    live: set[str] = {
        fn.name for fn in module.functions if fn.is_extern or fn.is_export or fn.name == "main"
    }
    worklist = list(live)
    by_name = {fn.name: fn for fn in module.functions}
    while worklist:
        curr = worklist.pop()
        fn = by_name.get(curr)
        if not fn:
            continue
        for ins in fn.instrs:
            if isinstance(ins, I.Call) and ins.target in by_name and ins.target not in live:
                live.add(ins.target)
                worklist.append(ins.target)
    module.functions = [fn for fn in module.functions if fn.name in live]


def optimize_function(fn: I.IRFunction, pure_funcs: set[str] | None = None) -> None:
    if fn.is_extern or not fn.instrs:
        return
    pf = pure_funcs or set()
    addressable = _collect_addressable(fn)
    _run_cleanup_passes(fn, addressable, pf)
    if _unroll_branching_recursion(fn, addressable):
        _run_cleanup_passes(fn, addressable, pf)
    if _optimize_tail_recursion(fn, addressable):
        _run_cleanup_passes(fn, addressable, pf)


def optimize_module(module: I.IRModule) -> I.IRModule:
    pure_names = set(_collect_pure_functions(module).keys())
    for fn in module.functions:
        optimize_function(fn, pure_names)
    if _inline_small_functions(module):
        pure_names = set(_collect_pure_functions(module).keys())
        for fn in module.functions:
            optimize_function(fn, pure_names)
    if _evaluate_const_calls(module):
        pure_names = set(_collect_pure_functions(module).keys())
        for fn in module.functions:
            optimize_function(fn, pure_names)
    if _memoize_pure_recursive(module):
        pure_names = set(_collect_pure_functions(module).keys())
        for fn in module.functions:
            optimize_function(fn, pure_names)
    _remove_unused_functions(module)
    return module