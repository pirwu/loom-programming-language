"""
LOOM v1.26.11
Codegen IR -> byte x86-64
"""

from __future__ import annotations

import struct

from . import ir as I
from .errors import LoomError

RAX, RCX, RDX, RBX, RSP, RBP, RSI, RDI = 0, 1, 2, 3, 4, 5, 6, 7
R8, R9, R10, R11, R12, R13, R14, R15 = 8, 9, 10, 11, 12, 13, 14, 15

ARG_REGS = [RCX, RDX, R8, R9]

CC_E, CC_NE = 4, 5
CC_L, CC_LE, CC_G, CC_GE = 12, 14, 15, 13

CMP_CC: dict[str, int] = {
    "==": CC_E, "!=": CC_NE,
    "<": CC_L, "<=": CC_LE,
    ">": CC_G, ">=": CC_GE,
}

CC_B, CC_AE, CC_BE, CC_A = 2, 3, 6, 7
FLOAT_CMP_CC = {"==": CC_E, "!=": CC_NE, "<": CC_B, "<=": CC_BE, ">": CC_A, ">=": CC_AE}

SHADOW = 32

def _modrm(mod: int, reg: int, rm: int) -> int:
    return (mod << 6) | ((reg & 7) << 3) | (rm & 7)

def _rex(w: int = 0, r: int = 0, x: int = 0, b: int = 0) -> int:
    return 0x40 | ((w & 1) << 3) | ((r & 1) << 2) | ((x & 1) << 1) | (b & 1)


class FuncAsm:
    def __init__(self):
        self.code = bytearray()
        self.labels: dict[str, int] = {}
        self.patches: list[tuple[int, str]] = []
        self.string_refs: list[tuple[int, int]] = []
        self.extern_calls: list[tuple[int, str]] = []
        self.local_calls: list[tuple[int, str]] = []
        
    def movq_xmm_from_r(self, xmm: int, reg: int) -> None:
        self.emit(0x66, _rex(w=1, r=(xmm >> 3), b=(reg >> 3)),
                  0x0F, 0x6E, _modrm(3, xmm, reg))

    def movq_r_from_xmm(self, reg: int, xmm: int) -> None:
        self.emit(0x66, _rex(w=1, r=(xmm >> 3), b=(reg >> 3)),
                  0x0F, 0x7E, _modrm(3, xmm, reg))

    def addsd(self, a: int, b: int) -> None:
        self.emit(0xF2, _rex(w=0, r=(a >> 3), b=(b >> 3)),
                  0x0F, 0x58, _modrm(3, a, b))

    def subsd(self, a: int, b: int) -> None:
        self.emit(0xF2, _rex(w=0, r=(a >> 3), b=(b >> 3)),
                  0x0F, 0x5C, _modrm(3, a, b))

    def mulsd(self, a: int, b: int) -> None:
        self.emit(0xF2, _rex(w=0, r=(a >> 3), b=(b >> 3)),
                  0x0F, 0x59, _modrm(3, a, b))

    def divsd(self, a: int, b: int) -> None:
        self.emit(0xF2, _rex(w=0, r=(a >> 3), b=(b >> 3)),
                  0x0F, 0x5E, _modrm(3, a, b))

    def ucomisd(self, a: int, b: int) -> None:
        self.emit(0x66, _rex(w=0, r=(a >> 3), b=(b >> 3)),
                  0x0F, 0x2E, _modrm(3, a, b))

    def cvtsi2sd(self, xmm: int, reg: int) -> None:
        self.emit(0xF2, _rex(w=1, r=(xmm >> 3), b=(reg >> 3)),
                  0x0F, 0x2A, _modrm(3, xmm, reg))

    def cvttsd2si(self, reg: int, xmm: int) -> None:
        self.emit(0xF2, _rex(w=1, r=(reg >> 3), b=(xmm >> 3)),
                  0x0F, 0x2C, _modrm(3, reg, xmm))

    def xorpd(self, a: int, b: int) -> None:
        self.emit(0x66, _rex(w=0, r=(a >> 3), b=(b >> 3)),
                  0x0F, 0x57, _modrm(3, a, b))

    def emit(self, *bs: int) -> int:
        off = len(self.code)
        for b in bs:
            self.code.append(b & 0xFF)
        return off

    def emit_bytes(self, data: bytes) -> int:
        off = len(self.code)
        self.code.extend(data)
        return off

    def define_label(self, name: str) -> None:
        self.labels[name] = len(self.code)

    def jmp_rel32(self) -> int:
        self.emit(0xE9)
        off = len(self.code)
        self.code.extend(b"\x00\x00\x00\x00")
        return off

    def jcc_rel32(self, cc: int) -> int:
        self.emit(0x0F, 0x80 + cc)
        off = len(self.code)
        self.code.extend(b"\x00\x00\x00\x00")
        return off

    def ref_string(self, idx: int, str_offset: int) -> None:
        self.emit(_rex(w=1, r=(RAX >> 3)), 0x8D, _modrm(0, RAX, 5))
        off = len(self.code)
        self.code.extend(struct.pack("<i", str_offset))
        self.string_refs.append((off, idx))

    def lea_rip_string(self, dst: int, idx: int, str_offset: int) -> None:
        self.emit(_rex(w=1, r=(dst >> 3)), 0x8D, _modrm(0, dst, 5))
        off = len(self.code)
        self.code.extend(struct.pack("<i", str_offset))
        self.string_refs.append((off, idx))

    def push_r(self, reg: int) -> None:
        if reg >= 8:
            self.emit(0x41)
        self.emit(0x50 + (reg & 7))

    def pop_r(self, reg: int) -> None:
        if reg >= 8:
            self.emit(0x41)
        self.emit(0x58 + (reg & 7))

    def mov_rr(self, dst: int, src: int) -> None:
        self.emit(_rex(w=1, r=(src >> 3), b=(dst >> 3)), 0x89, _modrm(3, src, dst))

    def mov_ri(self, dst: int, imm: int) -> None:
        self.emit(_rex(w=1, b=(dst >> 3)), 0xB8 + (dst & 7))
        self.emit_bytes(struct.pack("<Q", imm & 0xFFFFFFFFFFFFFFFF))

    def mov_ri32(self, dst: int, imm: int) -> None:
        if imm == 0:
            self.xor_rr(dst, dst)
        elif -0x80000000 <= imm <= 0x7FFFFFFF:
            self.emit(_rex(w=1, b=(dst >> 3)), 0xC7, _modrm(3, 0, dst))
            self.emit_bytes(struct.pack("<i", imm))
        else:
            self.mov_ri(dst, imm)

    def mov_mr(self, base: int, disp: int, src: int) -> None:
        self._emit_modrm_mem(0x89, src, base, disp, rex_w=1)

    def mov_rm(self, dst: int, base: int, disp: int) -> None:
        self._emit_modrm_mem(0x8B, dst, base, disp, rex_w=1)

    def mov_rm8(self, dst: int, base: int, disp: int) -> None:
        self._emit_modrm_mem(0x0F, dst, base, disp, rex_w=0, two_byte_opcode=0xB6)

    def mov_mr8(self, base: int, disp: int, src: int) -> None:
        self._emit_modrm_mem(0x88, src, base, disp, rex_w=0, force_rex=(src >= 4))

    def mov_rm16(self, dst: int, base: int, disp: int) -> None:
        self.emit(0x66)
        self._emit_modrm_mem(0x0F, dst, base, disp, rex_w=0, two_byte_opcode=0xB7)

    def mov_mr16(self, base: int, disp: int, src: int) -> None:
        self.emit(0x66)
        self._emit_modrm_mem(0x89, src, base, disp, rex_w=0)

    def mov_rm32(self, dst: int, base: int, disp: int) -> None:
        self._emit_modrm_mem(0x8B, dst, base, disp, rex_w=0)

    def mov_mr32(self, base: int, disp: int, src: int) -> None:
        self._emit_modrm_mem(0x89, src, base, disp, rex_w=0)

    def add_rr(self, dst: int, src: int) -> None:
        self.emit(_rex(w=1, r=(src >> 3), b=(dst >> 3)), 0x01, _modrm(3, src, dst))

    def sub_rr(self, dst: int, src: int) -> None:
        self.emit(_rex(w=1, r=(src >> 3), b=(dst >> 3)), 0x29, _modrm(3, src, dst))

    def imul_rr(self, dst: int, src: int) -> None:
        self.emit(_rex(w=1, r=(dst >> 3), b=(src >> 3)), 0x0F, 0xAF, _modrm(3, dst, src))

    def cqo(self) -> None:
        self.emit(0x48, 0x99)

    def idiv_r(self, reg: int) -> None:
        self.emit(_rex(w=1, b=(reg >> 3)), 0xF7, _modrm(3, 7, reg))

    def xor_rr(self, dst: int, src: int) -> None:
        self.emit(_rex(w=1, r=(src >> 3), b=(dst >> 3)), 0x31, _modrm(3, src, dst))

    def and_rr(self, dst: int, src: int) -> None:
        self.emit(_rex(w=1, r=(src >> 3), b=(dst >> 3)), 0x21, _modrm(3, src, dst))

    def or_rr(self, dst: int, src: int) -> None:
        self.emit(_rex(w=1, r=(src >> 3), b=(dst >> 3)), 0x09, _modrm(3, src, dst))

    def not_r(self, reg: int) -> None:
        self.emit(_rex(w=1, b=(reg >> 3)), 0xF7, _modrm(3, 2, reg))

    def neg_r(self, reg: int) -> None:
        self.emit(_rex(w=1, b=(reg >> 3)), 0xF7, _modrm(3, 3, reg))

    def shl_r_cl(self, reg: int) -> None:
        self.emit(_rex(w=1, b=(reg >> 3)), 0xD3, _modrm(3, 4, reg))

    def sar_r_cl(self, reg: int) -> None:
        self.emit(_rex(w=1, b=(reg >> 3)), 0xD3, _modrm(3, 7, reg))

    def cmp_rr(self, a: int, b: int) -> None:
        self.emit(_rex(w=1, r=(b >> 3), b=(a >> 3)), 0x39, _modrm(3, b, a))
    
    def cmp_ri(self, reg: int, imm: int) -> None:
        if -128 <= imm <= 127:
            self.emit(_rex(w=1, b=(reg >> 3)), 0x83, _modrm(3, 7, reg), imm & 0xFF)
        else:
            self.emit(_rex(w=1, b=(reg >> 3)), 0x81, _modrm(3, 7, reg))
            self.emit_bytes(struct.pack("<i", imm))

    def test_rr(self, a: int, b: int) -> None:
        self.emit(_rex(w=1, r=(b >> 3), b=(a >> 3)), 0x85, _modrm(3, b, a))

    def setcc(self, cc: int, reg: int) -> None:
        rex = _rex(w=0, b=(reg >> 3))
        if rex != 0x40 or reg >= 4:
            self.emit(rex)
        self.emit(0x0F, 0x90 + cc, _modrm(3, 0, reg))

    def movzx_r8(self, dst: int, src: int) -> None:
        self.emit(_rex(w=1, r=(dst >> 3), b=(src >> 3)),
                  0x0F, 0xB6, _modrm(3, dst, src))

    def lea_rbp(self, dst: int, disp: int) -> None:
        rex = _rex(w=1, r=(dst >> 3), b=(RBP >> 3))
        if disp == 0:
            self.emit(rex, 0x8D, _modrm(1, dst, RBP), 0)
        elif -128 <= disp <= 127:
            self.emit(rex, 0x8D, _modrm(1, dst, RBP), disp & 0xFF)
        else:
            self.emit(rex, 0x8D, _modrm(2, dst, RBP))
            self.emit_bytes(struct.pack("<i", disp))

    def call_local(self, name: str) -> None:
        self.emit(0xE8)
        off = len(self.code)
        self.code.extend(b"\x00\x00\x00\x00")
        self.local_calls.append((off, name))

    def call_extern(self, name: str) -> None:
        self.emit(0xE8)
        off = len(self.code)
        self.code.extend(b"\x00\x00\x00\x00")
        self.extern_calls.append((off, name))

    def ret(self) -> None:
        self.emit(0xC3)

    def sub_ri(self, reg: int, imm: int) -> None:
        if -128 <= imm <= 127:
            self.emit(_rex(w=1, b=(reg >> 3)), 0x83, _modrm(3, 5, reg), imm & 0xFF)
        else:
            self.emit(_rex(w=1, b=(reg >> 3)), 0x81, _modrm(3, 5, reg))
            self.emit_bytes(struct.pack("<i", imm))

    def add_ri(self, reg: int, imm: int) -> None:
        if -128 <= imm <= 127:
            self.emit(_rex(w=1, b=(reg >> 3)), 0x83, _modrm(3, 0, reg), imm & 0xFF)
        else:
            self.emit(_rex(w=1, b=(reg >> 3)), 0x81, _modrm(3, 0, reg))
            self.emit_bytes(struct.pack("<i", imm))
        
    def _emit_modrm_mem(self, opcode: int, reg: int, base: int, disp: int,
                        rex_w: int, two_byte_opcode: int = 0,
                        force_rex: bool = False) -> None:
        need_sib = (base & 7) == 4

        rex = _rex(w=rex_w, r=(reg >> 3), b=(base >> 3))
        if rex_w != 0 or rex != 0x40 or force_rex:
            self.emit(rex)

        if two_byte_opcode:
            self.emit(opcode, two_byte_opcode)
        else:
            self.emit(opcode)

        if disp == 0 and (base & 7) != 5 and not need_sib:
            self.emit(_modrm(0, reg, base))
        elif disp == 0 and need_sib:
            self.emit(_modrm(0, reg, 4))
            self.emit((4 << 3) | (base & 7))
        elif disp == 0 and (base & 7) == 5:
            self.emit(_modrm(1, reg, base), 0)
        elif -128 <= disp <= 127:
            if need_sib:
                self.emit(_modrm(1, reg, 4))
                self.emit((4 << 3) | (base & 7), disp & 0xFF)
            else:
                self.emit(_modrm(1, reg, base), disp & 0xFF)
        else:
            if need_sib:
                self.emit(_modrm(2, reg, 4))
                self.emit((4 << 3) | (base & 7))
            else:
                self.emit(_modrm(2, reg, base))
            self.emit_bytes(struct.pack("<i", disp))
            
    def lea_rip_global(self, dst: int, name: str) -> None:
        self.emit(_rex(w=1, r=(dst >> 3)), 0x8D, _modrm(0, dst, 5))
        off = len(self.code)
        self.code.extend(b"\x00\x00\x00\x00")
        self.extern_calls.append((off, name))

    def mov_rip_global(self, dst: int, name: str) -> None:
        self.emit(_rex(w=1, r=(dst >> 3)), 0x8B, _modrm(0, dst, 5))
        off = len(self.code)
        self.code.extend(b"\x00\x00\x00\x00")
        self.extern_calls.append((off, name))

    def mov_global_r(self, name: str, src: int) -> None:
        self.emit(_rex(w=1, r=(src >> 3)), 0x89, _modrm(0, src, 5))
        off = len(self.code)
        self.code.extend(b"\x00\x00\x00\x00")
        self.extern_calls.append((off, name))

CALLER_SAVED_POOL = [R10, R11, R8, R9]
CALLEE_SAVED_POOL = [RBX, RDI, RSI, R12, R13, R14, R15]


class LiveInterval:
    def __init__(self, key: str, start: int, end: int):
        self.key = key
        self.start = start
        self.end = end
        self.crosses_call = False
        self.reg: int | None = None


class LinearScanAllocator:
    def __init__(self, fn: I.IRFunction, addressable_vars: set[str], var_sizes: dict[str, int]):
        self.fn = fn
        self.addressable_vars = addressable_vars
        self.var_sizes = var_sizes
        self.reg_map: dict[str, int] = {}
        self.used_callee_saved: list[int] = []

    def _val_key(self, v: I.Value | None) -> str | None:
        if isinstance(v, I.Temp):
            return f"t:{v.id}"
        if isinstance(v, I.Var):
            if v.name in self.addressable_vars:
                return None
            if self.var_sizes.get(v.name, 8) > 8:
                return None
            return f"v:{v.name}"
        return None

    def _instr_defs_uses(self, ins: I.Instr) -> tuple[list[str], list[str]]:
        defs: list[str] = []
        uses: list[str] = []

        def add_def(v):
            k = self._val_key(v)
            if k:
                defs.append(k)

        def add_use(v):
            k = self._val_key(v)
            if k:
                uses.append(k)

        if isinstance(ins, I.Mov):
            add_use(ins.src); add_def(ins.dst)
        elif isinstance(ins, (I.BinOp, I.Cmp)):
            add_use(ins.a); add_use(ins.b); add_def(ins.dst)
        elif isinstance(ins, I.UnOp):
            add_use(ins.a); add_def(ins.dst)
        elif isinstance(ins, I.Load):
            add_use(ins.addr); add_def(ins.dst)
        elif isinstance(ins, I.Store):
            add_use(ins.addr); add_use(ins.src)
        elif isinstance(ins, I.AddrOf):
            add_def(ins.dst)
        elif isinstance(ins, I.LeaField):
            add_use(ins.base); add_def(ins.dst)
        elif isinstance(ins, I.LeaIndex):
            add_use(ins.base); add_use(ins.index); add_def(ins.dst)
        elif isinstance(ins, I.Call):
            for a in ins.args:
                add_use(a)
            if ins.dst:
                add_def(ins.dst)
        elif isinstance(ins, I.Syscall):
            add_use(ins.nr)
            for a in ins.args:
                add_use(a)
            if ins.dst:
                add_def(ins.dst)
        elif isinstance(ins, I.Ret):
            if ins.value:
                add_use(ins.value)
        elif isinstance(ins, (I.JmpIf, I.JmpIfZero)):
            add_use(ins.cond)
        elif isinstance(ins, I.Alloc):
            add_use(ins.size); add_def(ins.dst)
        elif isinstance(ins, I.Free):
            add_use(ins.ptr)

        return defs, uses

    def allocate(self) -> tuple[dict[str, int], list[int]]:
        intervals: dict[str, LiveInterval] = {}
        label_pos: dict[str, int] = {}
        call_positions: list[int] = []

        for p in self.fn.params:
            k = self._val_key(I.Var(p.name))
            if k:
                intervals[k] = LiveInterval(k, 0, 0)

        for idx, ins in enumerate(self.fn.instrs):
            pos = idx + 1
            if isinstance(ins, I.LabelInstr):
                label_pos[ins.name] = pos
            if isinstance(ins, (I.Call, I.Alloc, I.Free, I.Syscall)):
                call_positions.append(pos)

            defs, uses = self._instr_defs_uses(ins)
            for k in uses:
                if k not in intervals:
                    intervals[k] = LiveInterval(k, 0, pos)
                else:
                    intervals[k].end = max(intervals[k].end, pos)
            for k in defs:
                if k not in intervals:
                    intervals[k] = LiveInterval(k, pos, pos)
                else:
                    intervals[k].end = max(intervals[k].end, pos)

        for idx, ins in enumerate(self.fn.instrs):
            pos = idx + 1
            target = getattr(ins, "target", None)
            if isinstance(ins, (I.Jmp, I.JmpIf, I.JmpIfZero)) and target in label_pos:
                lpos = label_pos[target]
                if lpos < pos:
                    for iv in intervals.values():
                        if iv.start <= lpos and iv.end >= lpos:
                            iv.end = max(iv.end, pos)

        aliases: dict[str, str] = {}
        def resolve(k: str) -> str:
            while k in aliases:
                k = aliases[k]
            return k

        def_counts: dict[str, int] = {}
        for ins in self.fn.instrs:
            defs, _ = self._instr_defs_uses(ins)
            for d in defs:
                def_counts[d] = def_counts.get(d, 0) + 1

        for idx, ins in enumerate(self.fn.instrs):
            pos = idx + 1
            if isinstance(ins, I.Mov):
                dk = self._val_key(ins.dst)
                sk = self._val_key(ins.src)
                if dk and sk and dk != sk:
                    rd = resolve(dk)
                    rs = resolve(sk)
                    if rd != rs and rd in intervals and rs in intervals:
                        iv_d = intervals[rd]
                        iv_s = intervals[rs]
                        if iv_s.end == pos and iv_d.start == pos and def_counts.get(rd, 0) == 1:
                            iv_s.end = max(iv_s.end, iv_d.end)
                            aliases[rd] = rs
                            del intervals[rd]

        for iv in intervals.values():
            for cpos in call_positions:
                if iv.start < cpos < iv.end:
                    iv.crosses_call = True
                    break

        sorted_ivs = sorted(intervals.values(), key=lambda x: (x.start, x.end))
        active: list[LiveInterval] = []
        free_caller = list(CALLER_SAVED_POOL)
        free_callee = list(CALLEE_SAVED_POOL)
        used_callee_set: set[int] = set()

        def expire_old(current_start: int) -> None:
            still_active = []
            for a in active:
                if a.end < current_start:
                    if a.reg in CALLER_SAVED_POOL:
                        free_caller.append(a.reg)
                    elif a.reg in CALLEE_SAVED_POOL:
                        free_callee.append(a.reg)
                else:
                    still_active.append(a)
            active[:] = still_active

        for iv in sorted_ivs:
            expire_old(iv.start)

            chosen_reg: int | None = None
            if not iv.crosses_call and free_caller:
                chosen_reg = free_caller.pop(0)
            elif free_callee:
                chosen_reg = free_callee.pop(0)
                used_callee_set.add(chosen_reg)
            elif not iv.crosses_call and free_caller:
                chosen_reg = free_caller.pop(0)

            if chosen_reg is not None:
                iv.reg = chosen_reg
                active.append(iv)
                active.sort(key=lambda x: x.end)
            else:
                candidates = [a for a in active if (not iv.crosses_call or a.reg in CALLEE_SAVED_POOL)]
                if candidates and candidates[-1].end > iv.end:
                    victim = candidates[-1]
                    iv.reg = victim.reg
                    victim.reg = None
                    active.remove(victim)
                    active.append(iv)
                    active.sort(key=lambda x: x.end)

        for iv in intervals.values():
            if iv.reg is not None:
                self.reg_map[iv.key] = iv.reg

        for k in list(aliases.keys()):
            root = resolve(k)
            if root in self.reg_map:
                self.reg_map[k] = self.reg_map[root]

        self.used_callee_saved = [r for r in CALLEE_SAVED_POOL if r in used_callee_set]
        return self.reg_map, self.used_callee_saved

class Codegen:
    def __init__(self, module: I.IRModule, filename: str = "<input>"):
        self.module = module
        self.filename = filename
        self.text = bytearray()
        self.rodata = bytearray()
        self.func_offsets: dict[str, int] = {}
        self.extern_symbols: set[str] = set()
        self.relocs: list[tuple[int, str, object]] = []
        self._asm: FuncAsm | None = None
        self._fn: I.IRFunction | None = None
        self._slot: dict[str, int] = {}
        self._reg_map: dict[str, int] = {}
        self._used_callee_saved: list[int] = []
        self._frame_size = 0
        self._string_offsets: list[int] = []
        self.data = bytearray()
        self.data_symbols: dict[str, int] = {}
        self.data_relocs: list[tuple[int, str, int]] = []

    def _val_key(self, v: I.Value) -> str:
        if isinstance(v, I.Const):
            return f"s:{v.value}" if v.is_string else f"c:{v.value}"
        if isinstance(v, I.Global):
            return f"g:{v.name}"
        if isinstance(v, I.Var):
            return f"v:{v.name}"
        if isinstance(v, I.Temp):
            return f"t:{v.id}"
        return repr(v)

    def _assigned_reg(self, v: I.Value) -> int | None:
        if isinstance(v, (I.Var, I.Temp)):
            return self._reg_map.get(self._val_key(v))
        return None

    def _mem_slot(self, v: I.Value) -> int | None:
        if isinstance(v, I.Var):
            return self._slot.get(f"v:{v.name}")
        if isinstance(v, I.Temp):
            return self._slot.get(f"t:{v.id}")
        return None

    def generate(self) -> bytes:
        self._prepare_rodata()
        self._prepare_data()

        for fn in self.module.functions:
            if fn.is_extern:
                continue
            self._gen_function(fn)

        from .coff import build_object
        return build_object(
            text=bytes(self.text),
            rodata=bytes(self.rodata),
            data=bytes(self.data),
            functions=self.func_offsets,
            data_symbols=self.data_symbols,
            externs=sorted(self.extern_symbols),
            relocs=self.relocs,
        )

    def dump_asm(self) -> str:
        out = []
        for i in range(0, len(self.text), 16):
            chunk = self.text[i:i+16]
            hexs = " ".join(f"{b:02x}" for b in chunk)
            out.append(f"{i:08x}  {hexs}")
        return "\n".join(out)

    def _prepare_rodata(self) -> None:
        for s in self.module.strings:
            self._string_offsets.append(len(self.rodata))
            self.rodata.extend(s.encode("utf-8"))
            self.rodata.append(0)

    def _string_rodata_offset(self, idx: int) -> int:
        return self._string_offsets[idx]

    def _prepare_data(self) -> None:
        for g in self.module.globals:
            align = min(g.size if g.size > 0 else 8, 8)
            if align == 0:
                align = 1
            while len(self.data) % align != 0:
                self.data.append(0)
            self.data_symbols[g.name] = len(self.data)
            if g.init is None:
                self.data.extend(b"\x00" * g.size)
            else:
                v = g.init & 0xFFFFFFFFFFFFFFFF
                self.data.extend(struct.pack("<Q", v)[:g.size])

    @staticmethod
    def _instr_values(ins: I.Instr):
        if isinstance(ins, I.Mov):
            yield ins.dst; yield ins.src
        elif isinstance(ins, I.BinOp):
            yield ins.dst; yield ins.a; yield ins.b
        elif isinstance(ins, I.Cmp):
            yield ins.dst; yield ins.a; yield ins.b
        elif isinstance(ins, I.UnOp):
            yield ins.dst; yield ins.a
        elif isinstance(ins, I.Load):
            yield ins.dst; yield ins.addr
        elif isinstance(ins, I.Store):
            yield ins.addr; yield ins.src
        elif isinstance(ins, I.AddrOf):
            yield ins.dst
        elif isinstance(ins, I.LeaField):
            yield ins.dst; yield ins.base
        elif isinstance(ins, I.LeaIndex):
            yield ins.dst; yield ins.base; yield ins.index
        elif isinstance(ins, I.Call):
            if ins.dst: yield ins.dst
            for a in ins.args: yield a
        elif isinstance(ins, I.Syscall):
            if ins.dst: yield ins.dst
            yield ins.nr
            for a in ins.args: yield a
        elif isinstance(ins, I.Ret):
            if ins.value: yield ins.value
        elif isinstance(ins, I.JmpIf):
            yield ins.cond
        elif isinstance(ins, I.JmpIfZero):
            yield ins.cond
        elif isinstance(ins, I.Alloc):
            yield ins.dst; yield ins.size
        elif isinstance(ins, I.Free):
            yield ins.ptr

    def _gen_function(self, fn: I.IRFunction) -> None:
        self._fn = fn
        self._asm = FuncAsm()
        self._slot = {}
        self._reg_map = {}
        self._used_callee_saved = []

        self.func_offsets[fn.name] = len(self.text)

        addressable: set[str] = set()
        max_call_stack = 0
        for ins in fn.instrs:
            if isinstance(ins, I.AddrOf) and ins.var is not None:
                addressable.add(ins.var.name)
            elif isinstance(ins, I.Call):
                stack_args = max(0, len(ins.args) - 4)
                pad = 8 if (stack_args % 2 == 1) else 0
                max_call_stack = max(max_call_stack, SHADOW + 8 * stack_args + pad)
            elif isinstance(ins, (I.Alloc, I.Free)):
                max_call_stack = max(max_call_stack, SHADOW)

        var_sizes: dict[str, int] = {}
        for p in fn.params:
            var_sizes[p.name] = p.size
        for l in fn.locals:
            var_sizes[l.name] = l.size

        allocator = LinearScanAllocator(fn, addressable, var_sizes)
        self._reg_map, self._used_callee_saved = allocator.allocate()

        self._asm.push_r(RBP)
        self._asm.mov_rr(RBP, RSP)

        for reg in self._used_callee_saved:
            self._asm.push_r(reg)

        self._assign_slots(fn)
        self._frame_size += max_call_stack
        saved_bytes = 8 * len(self._used_callee_saved)
        total_stack = saved_bytes + self._frame_size
        if total_stack % 16 != 0:
            self._frame_size += 16 - (total_stack % 16)

        if self._frame_size > 0:
            self._asm.sub_ri(RSP, self._frame_size)

        reg_params = fn.params[:4]
        for i, p in enumerate(reg_params):
            if getattr(p, "is_float", False):
                self._asm.movq_r_from_xmm(ARG_REGS[i], i)

        param_conflict = False
        for i, p in enumerate(reg_params):
            dst_reg = self._reg_map.get(f"v:{p.name}")
            if dst_reg in ARG_REGS[:len(reg_params)] and dst_reg != ARG_REGS[i]:
                param_conflict = True
                break

        if not param_conflict:
            for i, p in enumerate(reg_params):
                dst_reg = self._reg_map.get(f"v:{p.name}")
                if dst_reg is not None:
                    if dst_reg != ARG_REGS[i]:
                        self._asm.mov_rr(dst_reg, ARG_REGS[i])
                else:
                    self._asm.mov_mr(RBP, self._slot[f"v:{p.name}"], ARG_REGS[i])
        else:
            for i in range(len(reg_params)):
                self._asm.push_r(ARG_REGS[i])
            for i in range(len(reg_params) - 1, -1, -1):
                p = reg_params[i]
                dst_reg = self._reg_map.get(f"v:{p.name}")
                if dst_reg is not None:
                    self._asm.pop_r(dst_reg)
                else:
                    self._asm.pop_r(RAX)
                    self._asm.mov_mr(RBP, self._slot[f"v:{p.name}"], RAX)

        for i in range(4, len(fn.params)):
            p = fn.params[i]
            dst_reg = self._reg_map.get(f"v:{p.name}")
            stack_param_off = 16 + 8 * (i - 4)
            if dst_reg is not None:
                self._asm.mov_rm(dst_reg, RBP, stack_param_off)
            else:
                self._asm.mov_rm(RAX, RBP, stack_param_off)
                self._asm.mov_mr(RBP, self._slot[f"v:{p.name}"], RAX)

        temp_uses: dict[int, int] = {}
        for ins in fn.instrs:
            for v in self._instr_values(ins):
                if isinstance(v, I.Temp):
                    temp_uses[v.id] = temp_uses.get(v.id, 0) + 1

        INV_CC = {
            CC_E: CC_NE, CC_NE: CC_E,
            CC_L: CC_GE, CC_GE: CC_L,
            CC_LE: CC_G, CC_G: CC_LE,
        }

        i = 0
        instrs = fn.instrs
        while i < len(instrs):
            ins = instrs[i]
            if (
                i + 1 < len(instrs)
                and isinstance(ins, I.Cmp)
                and not getattr(ins, "is_float", False)
                and isinstance(ins.dst, I.Temp)
                and temp_uses.get(ins.dst.id, 0) == 2
                and isinstance(instrs[i + 1], (I.JmpIf, I.JmpIfZero))
                and isinstance(instrs[i + 1].cond, I.Temp)
                and instrs[i + 1].cond.id == ins.dst.id
            ):
                jmp_ins = instrs[i + 1]
                a_reg = self._assigned_reg(ins.a)
                if a_reg is None:
                    self._load_value(ins.a, RAX)
                    a_reg = RAX
                if isinstance(ins.b, I.Const) and not ins.b.is_string and -0x80000000 <= ins.b.value <= 0x7FFFFFFF:
                    self._asm.cmp_ri(a_reg, ins.b.value)
                else:
                    self._load_value(ins.b, RCX)
                    self._asm.cmp_rr(a_reg, RCX)

                cc = CMP_CC[ins.op]
                if isinstance(jmp_ins, I.JmpIfZero):
                    cc = INV_CC[cc]
                off = self._asm.jcc_rel32(cc)
                self._asm.patches.append((off, jmp_ins.target))
                i += 2
                continue

            self._gen_instr(ins)
            i += 1

        for off, label in self._asm.patches:
            if label not in self._asm.labels:
                raise LoomError(
                    f"codegen: undefined label {label!r} in {fn.name}",
                    self.filename, 0, 0
                )
            rel = self._asm.labels[label] - (off + 4)
            struct.pack_into("<i", self._asm.code, off, rel)

        base = len(self.text)
        for off, s_idx in self._asm.string_refs:
            str_off = self._string_offsets[s_idx]
            self.relocs.append((base + off, "rodata", str_off))
        for off, sym in self._asm.extern_calls:
            self.extern_symbols.add(sym)
            self.relocs.append((base + off, "extern", sym))
        for off, name in self._asm.local_calls:
            self.relocs.append((base + off, "local", name))

        self.text.extend(self._asm.code)

    def _assign_slots(self, fn: I.IRFunction) -> None:
        off = 8 * len(self._used_callee_saved)

        def alloc(size: int) -> int:
            nonlocal off
            size = max(size, 1)
            align = 8 if size >= 8 else (4 if size >= 4 else (2 if size >= 2 else 1))
            off = (off + align - 1) // align * align
            off += size
            return -off

        for p in fn.params:
            key = f"v:{p.name}"
            if key not in self._reg_map:
                self._slot[key] = alloc(max(p.size, 8))
        for l in fn.locals:
            key = f"v:{l.name}"
            if key not in self._reg_map:
                self._slot[key] = alloc(l.size)

        temps: set[int] = set()
        for ins in fn.instrs:
            for v in self._instr_values(ins):
                if isinstance(v, I.Temp):
                    temps.add(v.id)
        for t in sorted(temps):
            key = f"t:{t}"
            if key not in self._reg_map:
                self._slot[key] = alloc(8)

        self._frame_size = off - 8 * len(self._used_callee_saved)

    def _load_value(self, v: I.Value, reg: int) -> None:
        if isinstance(v, I.Const):
            if v.is_string:
                str_off = self._string_offsets[v.value]
                self._asm.lea_rip_string(reg, v.value, str_off)
            else:
                self._asm.mov_ri32(reg, v.value)
            return

        if isinstance(v, I.Global):
            self._asm.mov_rip_global(reg, v.name)
            self.extern_symbols.add(v.name)
            return

        assigned = self._assigned_reg(v)
        if assigned is not None:
            if assigned != reg:
                self._asm.mov_rr(reg, assigned)
            return

        slot = self._mem_slot(v)
        if slot is None:
            raise LoomError(f"codegen: undefined var/temp {v!r}", self.filename, 0, 0)
        self._asm.mov_rm(reg, RBP, slot)

    def _store_value(self, v: I.Value, reg: int) -> None:
        if isinstance(v, I.Global):
            self._asm.mov_global_r(v.name, reg)
            self.extern_symbols.add(v.name)
            return

        assigned = self._assigned_reg(v)
        if assigned is not None:
            if assigned != reg:
                self._asm.mov_rr(assigned, reg)
            return

        slot = self._mem_slot(v)
        if slot is None:
            raise LoomError(f"codegen: cannot store to {v!r}", self.filename, 0, 0)
        self._asm.mov_mr(RBP, slot, reg)

    def _gen_instr(self, ins: I.Instr) -> None:
        if isinstance(ins, I.LabelInstr):
            self._asm.define_label(ins.name)
            return
        if isinstance(ins, I.Mov):
            dst_reg = self._assigned_reg(ins.dst)
            if dst_reg is not None:
                self._load_value(ins.src, dst_reg)
            else:
                self._load_value(ins.src, RAX)
                self._store_value(ins.dst, RAX)
            return
        if isinstance(ins, I.BinOp):
            self._gen_binop(ins); return
        if isinstance(ins, I.Cmp):
            self._gen_cmp(ins); return
        if isinstance(ins, I.UnOp):
            self._gen_unop(ins); return
        if isinstance(ins, I.Ret):
            self._gen_ret(ins); return
        if isinstance(ins, I.Jmp):
            off = self._asm.jmp_rel32()
            self._asm.patches.append((off, ins.target))
            return
        if isinstance(ins, I.JmpIf):
            cond_reg = self._assigned_reg(ins.cond)
            if cond_reg is not None:
                self._asm.test_rr(cond_reg, cond_reg)
            else:
                self._load_value(ins.cond, RAX)
                self._asm.test_rr(RAX, RAX)
            off = self._asm.jcc_rel32(CC_NE)
            self._asm.patches.append((off, ins.target))
            return
        if isinstance(ins, I.JmpIfZero):
            cond_reg = self._assigned_reg(ins.cond)
            if cond_reg is not None:
                self._asm.test_rr(cond_reg, cond_reg)
            else:
                self._load_value(ins.cond, RAX)
                self._asm.test_rr(RAX, RAX)
            off = self._asm.jcc_rel32(CC_E)
            self._asm.patches.append((off, ins.target))
            return
        if isinstance(ins, I.Call):
            self._gen_call(ins); return
        if isinstance(ins, I.AddrOf):
            self._gen_addrof(ins)
            return
        if isinstance(ins, I.Load):
            self._gen_load(ins)
            return
        if isinstance(ins, I.Store):
            self._gen_store(ins)
            return
        if isinstance(ins, I.Alloc):
            self._gen_alloc(ins)
            return
        if isinstance(ins, I.Free):
            self._gen_free(ins)
            return
        if isinstance(ins, I.LeaField):
            dst_reg = self._assigned_reg(ins.dst) or RAX
            self._load_value(ins.base, dst_reg)
            if ins.offset != 0:
                self._asm.add_ri(dst_reg, ins.offset)
            if dst_reg == RAX:
                self._store_value(ins.dst, RAX)
            return
        if isinstance(ins, I.LeaIndex):
            self._load_value(ins.base, RAX)
            self._load_value(ins.index, RCX)
            if ins.elem_size != 1:
                self._asm.mov_ri32(RDX, ins.elem_size)
                self._asm.imul_rr(RCX, RDX)
            self._asm.add_rr(RAX, RCX)
            self._store_value(ins.dst, RAX)
            return
        raise LoomError(
            f"codegen: unsupported IR {type(ins).__name__}",
            self.filename, ins.line, ins.col
        )

    def _gen_binop(self, ins: I.BinOp) -> None:
        if getattr(ins, "is_float", False):
            self._load_value(ins.a, RAX)
            self._asm.movq_xmm_from_r(0, RAX)
            if isinstance(ins.b, I.Const):
                self._asm.mov_ri(RCX, ins.b.value)
            else:
                self._load_value(ins.b, RCX)
            self._asm.movq_xmm_from_r(1, RCX)
            op = ins.op
            if op == "+":    self._asm.addsd(0, 1)
            elif op == "-":  self._asm.subsd(0, 1)
            elif op == "*":  self._asm.mulsd(0, 1)
            elif op == "/":  self._asm.divsd(0, 1)
            self._asm.movq_r_from_xmm(RAX, 0)
            self._store_value(ins.dst, RAX)
            return

        op = ins.op
        dst_reg = self._assigned_reg(ins.dst) or RAX

        if op in ("+", "-") and isinstance(ins.b, I.Const) and not ins.b.is_string:
            imm = ins.b.value
            if -0x80000000 <= imm <= 0x7FFFFFFF:
                self._load_value(ins.a, dst_reg)
                if imm != 0:
                    if op == "+":
                        self._asm.add_ri(dst_reg, imm)
                    else:
                        self._asm.sub_ri(dst_reg, imm)
                if dst_reg == RAX:
                    self._store_value(ins.dst, RAX)
                return

        if op in ("+", "-") and dst_reg != RAX:
            b_reg = self._assigned_reg(ins.b)
            if b_reg != dst_reg:
                self._load_value(ins.a, dst_reg)
                if b_reg is not None:
                    if op == "+": self._asm.add_rr(dst_reg, b_reg)
                    else:         self._asm.sub_rr(dst_reg, b_reg)
                else:
                    self._load_value(ins.b, RCX)
                    if op == "+": self._asm.add_rr(dst_reg, RCX)
                    else:         self._asm.sub_rr(dst_reg, RCX)
                return

        self._load_value(ins.a, RAX)
        self._load_value(ins.b, RCX)

        if op == "+":    self._asm.add_rr(RAX, RCX)
        elif op == "-":  self._asm.sub_rr(RAX, RCX)
        elif op == "*":  self._asm.imul_rr(RAX, RCX)
        elif op == "/":  self._asm.cqo(); self._asm.idiv_r(RCX)
        elif op == "%":  self._asm.cqo(); self._asm.idiv_r(RCX); self._asm.mov_rr(RAX, RDX)
        elif op == "&":  self._asm.and_rr(RAX, RCX)
        elif op == "|":  self._asm.or_rr(RAX, RCX)
        elif op == "^":  self._asm.xor_rr(RAX, RCX)
        elif op == "<<": self._asm.shl_r_cl(RAX)
        elif op == ">>": self._asm.sar_r_cl(RAX)
        else:
            raise LoomError(f"codegen: unknown binop {op!r}",
                            self.filename, ins.line, ins.col)

        self._store_value(ins.dst, RAX)

    def _gen_cmp(self, ins: I.Cmp) -> None:
        if getattr(ins, "is_float", False):
            self._load_value(ins.a, RAX)
            self._asm.movq_xmm_from_r(0, RAX)
            if isinstance(ins.b, I.Const):
                self._asm.mov_ri(RCX, ins.b.value)
            else:
                self._load_value(ins.b, RCX)
            self._asm.movq_xmm_from_r(1, RCX)
            self._asm.ucomisd(0, 1)
            cc = FLOAT_CMP_CC.get(ins.op)
            self._asm.setcc(cc, RAX)
            self._asm.movzx_r8(RAX, RAX)
            self._store_value(ins.dst, RAX)
            return

        self._load_value(ins.a, RAX)
        self._load_value(ins.b, RCX)
        self._asm.cmp_rr(RAX, RCX)
        cc = CMP_CC.get(ins.op)
        if cc is None:
            raise LoomError(f"codegen: unknown cmp {ins.op!r}",
                            self.filename, ins.line, ins.col)
        self._asm.setcc(cc, RAX)
        self._asm.movzx_r8(RAX, RAX)
        self._store_value(ins.dst, RAX)

    def _gen_unop(self, ins: I.UnOp) -> None:
        if getattr(ins, "is_float", False) and ins.op == "-":
            self._load_value(ins.a, RAX)
            self._asm.mov_ri(RCX, 0x8000000000000000)
            self._asm.xor_rr(RAX, RCX)
            self._store_value(ins.dst, RAX)
            return

        dst_reg = self._assigned_reg(ins.dst) or RAX
        self._load_value(ins.a, dst_reg)
        if ins.op == "-":   self._asm.neg_r(dst_reg)
        elif ins.op == "~": self._asm.not_r(dst_reg)
        else:
            raise LoomError(f"codegen: unknown unop {ins.op!r}",
                            self.filename, ins.line, ins.col)
        if dst_reg == RAX:
            self._store_value(ins.dst, RAX)

    def _gen_addrof(self, ins: I.AddrOf) -> None:
        if ins.var is None:
            raise LoomError("codegen: AddrOf without var",
                            self.filename, ins.line, ins.col)
        key = f"v:{ins.var.name}"
        if key not in self._slot:
            raise LoomError(
                f"codegen: address of unknown variable {ins.var.name!r}",
                self.filename, ins.line, ins.col
            )
        dst_reg = self._assigned_reg(ins.dst) or RAX
        self._asm.lea_rbp(dst_reg, self._slot[key])
        if dst_reg == RAX:
            self._store_value(ins.dst, RAX)

    def _gen_load(self, ins: I.Load) -> None:
        src_reg = self._assigned_reg(ins.addr)
        if src_reg is None:
            self._load_value(ins.addr, RAX)
            src_reg = RAX

        dst_reg = self._assigned_reg(ins.dst) or RAX
        size = ins.size
        if size == 1:
            self._asm.mov_rm8(dst_reg, src_reg, 0)
        elif size == 2:
            self._asm.mov_rm16(dst_reg, src_reg, 0)
        elif size == 4:
            self._asm.mov_rm32(dst_reg, src_reg, 0)
        else:
            self._asm.mov_rm(dst_reg, src_reg, 0)

        if dst_reg == RAX:
            self._store_value(ins.dst, RAX)

    def _gen_store(self, ins: I.Store) -> None:
        addr_reg = self._assigned_reg(ins.addr)
        if addr_reg is None:
            self._load_value(ins.addr, RAX)
            addr_reg = RAX

        val_reg = self._assigned_reg(ins.src)
        if val_reg is None:
            self._load_value(ins.src, RCX)
            val_reg = RCX

        size = ins.size
        if size == 1:
            self._asm.mov_mr8(addr_reg, 0, val_reg)
        elif size == 2:
            self._asm.mov_mr16(addr_reg, 0, val_reg)
        elif size == 4:
            self._asm.mov_mr32(addr_reg, 0, val_reg)
        else:
            self._asm.mov_mr(addr_reg, 0, val_reg)

    def _gen_ret(self, ins: I.Ret) -> None:
        if ins.value is not None:
            if getattr(self._fn, "ret_is_float", False):
                if isinstance(ins.value, I.Const):
                    self._asm.mov_ri(RAX, ins.value.value)
                else:
                    self._load_value(ins.value, RAX)
                self._asm.movq_xmm_from_r(0, RAX)
            else:
                self._load_value(ins.value, RAX)

        if self._frame_size > 0:
            self._asm.add_ri(RSP, self._frame_size)

        for reg in reversed(self._used_callee_saved):
            self._asm.pop_r(reg)

        self._asm.pop_r(RBP)
        self._asm.ret()

    def _gen_call(self, ins: I.Call) -> None:
        reg_args = ins.args[:4]
        stack_args = ins.args[4:]

        for i, arg in enumerate(stack_args):
            self._load_value(arg, RAX)
            slot = SHADOW + 8 * i
            self._asm.mov_mr(RSP, slot, RAX)

        if len(reg_args) == 1:
            arg = reg_args[0]
            is_float = (len(ins.arg_types) > 0 and ins.arg_types[0] == "f64")
            if is_float:
                if isinstance(arg, I.Const):
                    self._asm.mov_ri(RAX, arg.value)
                else:
                    self._load_value(arg, RAX)
                self._asm.movq_xmm_from_r(0, RAX)
            else:
                self._load_value(arg, ARG_REGS[0])
        elif len(reg_args) > 1:
            has_conflict = False
            for i, arg in enumerate(reg_args):
                r = self._assigned_reg(arg)
                if r in ARG_REGS[:len(reg_args)] and r != ARG_REGS[i]:
                    has_conflict = True
                    break

            if not has_conflict:
                for i, arg in enumerate(reg_args):
                    is_float = (i < len(ins.arg_types) and ins.arg_types[i] == "f64")
                    if is_float:
                        if isinstance(arg, I.Const):
                            self._asm.mov_ri(RAX, arg.value)
                        else:
                            self._load_value(arg, RAX)
                        self._asm.movq_xmm_from_r(i, RAX)
                    else:
                        self._load_value(arg, ARG_REGS[i])
            else:
                reg_pad = 8 if (len(reg_args) % 2 == 1) else 0
                if reg_pad:
                    self._asm.sub_ri(RSP, reg_pad)
                for i, arg in enumerate(reg_args):
                    is_float = (i < len(ins.arg_types) and ins.arg_types[i] == "f64")
                    if is_float and isinstance(arg, I.Const):
                        self._asm.mov_ri(RAX, arg.value)
                    else:
                        self._load_value(arg, RAX)
                    self._asm.push_r(RAX)
                for i in range(len(reg_args) - 1, -1, -1):
                    is_float = (i < len(ins.arg_types) and ins.arg_types[i] == "f64")
                    self._asm.pop_r(RAX)
                    if is_float:
                        self._asm.movq_xmm_from_r(i, RAX)
                    else:
                        self._asm.mov_rr(ARG_REGS[i], RAX)
                if reg_pad:
                    self._asm.add_ri(RSP, reg_pad)

        if ins.target in self.func_offsets:
            self._asm.call_local(ins.target)
        else:
            self._asm.call_extern(ins.target)
            self.extern_symbols.add(ins.target)

        if ins.dst is not None:
            if getattr(ins, "ret_is_float", False):
                self._asm.movq_r_from_xmm(RAX, 0)
            self._store_value(ins.dst, RAX)

    def _gen_alloc(self, ins: I.Alloc) -> None:
        self._load_value(ins.size, RCX)
        self._asm.call_extern("malloc")
        self.extern_symbols.add("malloc")
        self._store_value(ins.dst, RAX)

    def _gen_free(self, ins: I.Free) -> None:
        self._load_value(ins.ptr, RCX)
        self._asm.call_extern("free")
        self.extern_symbols.add("free")
