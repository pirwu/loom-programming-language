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
        if -0x80000000 <= imm <= 0x7FFFFFFF:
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
        self._emit_modrm_mem(0x88, src, base, disp, rex_w=0)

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

    def test_rr(self, a: int, b: int) -> None:
        self.emit(_rex(w=1, r=(b >> 3), b=(a >> 3)), 0x85, _modrm(3, b, a))

    def setcc(self, cc: int, reg: int) -> None:
        rex = _rex(w=0, b=(reg >> 3))
        if rex != 0x40:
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
        self.emit(_rex(w=1, b=(reg >> 3)), 0x81, _modrm(3, 5, reg))
        self.emit_bytes(struct.pack("<i", imm))

    def add_ri(self, reg: int, imm: int) -> None:
        self.emit(_rex(w=1, b=(reg >> 3)), 0x81, _modrm(3, 0, reg))
        self.emit_bytes(struct.pack("<i", imm))
        
    def _emit_modrm_mem(self, opcode: int, reg: int, base: int, disp: int,
                        rex_w: int, two_byte_opcode: int = 0) -> None:
        need_sib = (base & 7) == 4

        rex = _rex(w=rex_w, r=(reg >> 3), b=(base >> 3))
        if rex_w == 0 or rex != 0x40:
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
        self._frame_size = 0
        self._string_offsets: list[int] = []
        self.data = bytearray()
        self.data_symbols: dict[str, int] = {}
        self.data_relocs: list[tuple[int, str, int]] = []
        self._reg_cache: dict[int, str] = {}
        self._val_cache: dict[str, int] = {}
        
    def _val_key(self, v: I.Value) -> str:
        if isinstance(v, I.Const):
            if v.is_string:
                return f"s:{v.value}"
            return f"c:{v.value}"
        if isinstance(v, I.Global):
            return f"g:{v.name}"
        if isinstance(v, I.Var):
            if ("p:" + v.name) in self._slot:
                return "p:" + v.name
            return "v:" + v.name
        if isinstance(v, I.Temp):
            return f"t:{v.id}"
        return repr(v)

    def _mem_slot(self, v: I.Value) -> int | None:
        if isinstance(v, I.Var):
            key = "p:" + v.name
            if key not in self._slot:
                key = "v:" + v.name
            return self._slot.get(key)
        if isinstance(v, I.Temp):
            return self._slot.get(f"t:{v.id}")
        return None

    def _evict_reg(self, reg: int) -> None:
        key = self._reg_cache.pop(reg, None)
        if key is None:
            return
        self._val_cache.pop(key, None)
        
        if key.startswith("g:"):
            self._asm.mov_global_r(key[2:], reg)
            self.extern_symbols.add(key[2:])
        elif key.startswith("p:") or key.startswith("v:") or key.startswith("t:"):
            if key.startswith("t:"):
                tid = int(key[2:])
                slot = self._slot.get("t:" + str(tid))
            else:
                slot = self._slot.get(key)
            
            if slot is not None:
                self._asm.mov_mr(RBP, slot, reg)

    def _flush_dirty(self) -> None:
        for reg in list(self._reg_cache.keys()):
            self._evict_reg(reg)

    def _ensure_in_reg(self, v: I.Value, reg: int) -> None:
        key = self._val_key(v)
        
        if self._val_cache.get(key) == reg:
            return
            
        if isinstance(v, I.Const):
            self._evict_reg(reg)
            if v.is_string:
                str_off = self._string_offsets[v.value]
                self._asm.lea_rip_string(reg, v.value, str_off)
            else:
                self._asm.mov_ri32(reg, v.value)
            return

        if key in self._val_cache:
            src_reg = self._val_cache[key]
            self._evict_reg(reg)
            self._asm.mov_rr(reg, src_reg)
            self._reg_cache[reg] = key
            self._val_cache[key] = reg
            return

        self._evict_reg(reg)
        if isinstance(v, I.Global):
            self._asm.mov_rip_global(reg, v.name)
            self.extern_symbols.add(v.name)
        else:
            slot = self._mem_slot(v)
            if slot is None:
                raise LoomError(f"codegen: undefined var/temp {v!r}", self.filename, 0, 0)
            self._asm.mov_rm(reg, RBP, slot)
        
        self._reg_cache[reg] = key
        self._val_cache[key] = reg

    def _clobber_reg(self, reg: int, write_back: bool = True) -> None:
        if write_back:
            self._evict_reg(reg)
        else:
            key = self._reg_cache.pop(reg, None)
            if key is not None:
                self._val_cache.pop(key, None)

    def _update_cache_dst(self, v: I.Value, reg: int) -> None:
        key = self._val_key(v)
        old_reg = self._val_cache.pop(key, None)
        if old_reg is not None and old_reg != reg:
            self._reg_cache.pop(old_reg, None)
        self._clobber_reg(reg, write_back=True)
        self._reg_cache[reg] = key
        self._val_cache[key] = reg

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
        
    def _gen_function(self, fn: I.IRFunction) -> None:
        self._fn = fn
        self._asm = FuncAsm()
        self._slot = {}
        self._reg_cache = {}
        self._val_cache = {}

        self.func_offsets[fn.name] = len(self.text)

        self._asm.push_r(RBP)
        self._asm.mov_rr(RBP, RSP)
        #self._asm.push_r(RBX)

        self._assign_slots(fn)
        frame = self._frame_size
        if frame % 16 != 0:
            frame += 16 - (frame % 16)
        self._frame_size = frame
        if frame > 0:
            self._asm.sub_ri(RSP, frame)

        for i, p in enumerate(fn.params):
            if i < 4:
                self._asm.mov_mr(RBP, self._slot["p:" + p.name], ARG_REGS[i])
            else:
                self._asm.mov_rm(RAX, RBP, 16 + 8 * (i - 4))
                self._asm.mov_mr(RBP, self._slot["p:" + p.name], RAX)

        for ins in fn.instrs:
            self._gen_instr(ins)

        for off, label in self._asm.patches:
            if label not in self._asm.labels:
                raise LoomError(
                    f"codegen: undefined label {label!r} in {fn.name}",
                    self.filename, 0, 0
                )
            rel = self._asm.labels[label] - (off + 4)
            struct.pack_into("<i", self._asm.code, off, rel)
            
        self._flush_dirty()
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
        off = 0

        def alloc(size: int) -> int:
            nonlocal off
            size = max(size, 1)
            align = 8 if size >= 8 else (4 if size >= 4 else (2 if size >= 2 else 1))
            off = (off + align - 1) // align * align
            off += size
            return -off

        for p in fn.params:
            self._slot["p:" + p.name] = alloc(max(p.size, 8))
        for l in fn.locals:
            self._slot["v:" + l.name] = alloc(l.size)

        temps: set[int] = set()
        for ins in fn.instrs:
            for v in self._instr_values(ins):
                if isinstance(v, I.Temp):
                    temps.add(v.id)
        for t in sorted(temps):
            self._slot["t:" + str(t)] = alloc(8)

        self._frame_size = off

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

    def _load_value(self, v: I.Value, reg: int) -> None:
        self._ensure_in_reg(v, reg)

    def _store_value(self, v: I.Value, reg: int) -> None:
        if isinstance(v, I.Global):
            self._asm.mov_global_r(v.name, reg)
            self.extern_symbols.add(v.name)
            self._update_cache_dst(v, reg)
            return
    
        if isinstance(v, (I.Var, I.Temp)):
            self._update_cache_dst(v, reg)
            return
        
        raise LoomError(f"codegen: cannot store to {v!r}", self.filename, 0, 0)

    def _gen_instr(self, ins: I.Instr) -> None:
        if isinstance(ins, I.LabelInstr):
            self._flush_dirty()
            self._asm.define_label(ins.name)
            return
        if isinstance(ins, I.Mov):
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
            self._flush_dirty()
            off = self._asm.jmp_rel32()
            self._asm.patches.append((off, ins.target))
            return
        if isinstance(ins, I.JmpIf):
            self._load_value(ins.cond, RAX)
            self._flush_dirty()
            self._asm.test_rr(RAX, RAX)
            off = self._asm.jcc_rel32(CC_NE)
            self._asm.patches.append((off, ins.target))
            return
        if isinstance(ins, I.JmpIfZero):
            self._load_value(ins.cond, RAX)
            self._flush_dirty()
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
            self._load_value(ins.base, RAX)
            self._clobber_reg(RAX, write_back=True)
            if ins.offset != 0:
                self._asm.add_ri(RAX, ins.offset)
            self._store_value(ins.dst, RAX)
            return
        if isinstance(ins, I.LeaIndex):
            self._load_value(ins.base, RAX)
            self._clobber_reg(RAX, write_back=True)
            self._load_value(ins.index, RDI)
            if ins.elem_size != 1:
                self._asm.mov_ri32(RDX, ins.elem_size)
                self._asm.imul_rr(RDI, RDX)
            self._asm.add_rr(RAX, RDI)
            self._store_value(ins.dst, RAX)
            return
        raise LoomError(
            f"codegen: unsupported IR {type(ins).__name__}",
            self.filename, ins.line, ins.col
        )

    def _gen_binop(self, ins: I.BinOp) -> None:
        if getattr(ins, "is_float", False):
            self._flush_dirty()
            self._load_value(ins.a, RAX)
            self._asm.movq_xmm_from_r(0, RAX)
            if isinstance(ins.b, I.Const):
                self._asm.mov_ri(RDI, ins.b.value)
            else:
                self._load_value(ins.b, RDI)
            self._asm.movq_xmm_from_r(1, RDI)
            op = ins.op
            if op == "+":    self._asm.addsd(0, 1)
            elif op == "-":  self._asm.subsd(0, 1)
            elif op == "*":  self._asm.mulsd(0, 1)
            elif op == "/":  self._asm.divsd(0, 1)
            self._asm.movq_r_from_xmm(RAX, 0)
            self._clobber_reg(RAX, write_back=True)
            self._store_value(ins.dst, RAX)
            return
            
        self._load_value(ins.a, RAX)
        self._load_value(ins.b, RDI)
        
        self._clobber_reg(RAX, write_back=True)
        self._clobber_reg(RDI, write_back=True)
        
        op = ins.op
        if op == "+":    self._asm.add_rr(RAX, RDI)
        elif op == "-":  self._asm.sub_rr(RAX, RDI)
        elif op == "*":  self._asm.imul_rr(RAX, RDI)
        elif op == "/":  self._asm.cqo(); self._asm.idiv_r(RDI)
        elif op == "%":  self._asm.cqo(); self._asm.idiv_r(RDI); self._asm.mov_rr(RAX, RDX)
        elif op == "&":  self._asm.and_rr(RAX, RDI)
        elif op == "|":  self._asm.or_rr(RAX, RDI)
        elif op == "^":  self._asm.xor_rr(RAX, RDI)
        elif op == "<<":
            self._clobber_reg(RCX, write_back=True)
            self._asm.mov_rr(RCX, RDI)
            self._asm.shl_r_cl(RAX)
        elif op == ">>":
            self._clobber_reg(RCX, write_back=True)
            self._asm.mov_rr(RCX, RDI)
            self._asm.sar_r_cl(RAX)
        else:
            raise LoomError(f"codegen: unknown binop {op!r}",
                            self.filename, ins.line, ins.col)
        
        self._store_value(ins.dst, RAX)

    def _gen_cmp(self, ins: I.Cmp) -> None:
        self._flush_dirty()
        if getattr(ins, "is_float", False):
            self._load_value(ins.a, RAX)
            self._asm.movq_xmm_from_r(0, RAX)
            if isinstance(ins.b, I.Const):
                self._asm.mov_ri(RCX, ins.b.value)
            else:
                self._load_value(ins.b, RCX)
            self._asm.movq_xmm_from_r(1, RCX)
            self._asm.ucomisd(0, 1)
            self._clobber_reg(RAX, write_back=True)
            cc = FLOAT_CMP_CC.get(ins.op)
            self._asm.setcc(cc, RAX)
            self._asm.movzx_r8(RAX, RAX)
            self._store_value(ins.dst, RAX)
            return

        self._load_value(ins.a, RAX)
        self._load_value(ins.b, RCX)
        
        self._clobber_reg(RAX, write_back=True)
        
        self._asm.cmp_rr(RAX, RCX)
        cc = CMP_CC.get(ins.op)
        if cc is None:
            raise LoomError(f"codegen: unknown cmp {ins.op!r}",
                            self.filename, ins.line, ins.col)
        self._asm.setcc(cc, RAX)
        self._asm.movzx_r8(RAX, RAX)
        self._store_value(ins.dst, RAX)

    def _gen_unop(self, ins: I.UnOp) -> None:
        self._load_value(ins.a, RAX)
        self._clobber_reg(RAX, write_back=True)
        if ins.op == "-":   self._asm.neg_r(RAX)
        elif ins.op == "~": self._asm.not_r(RAX)
        else:
            raise LoomError(f"codegen: unknown unop {ins.op!r}",
                            self.filename, ins.line, ins.col)
        self._store_value(ins.dst, RAX)

    
    def _gen_addrof(self, ins: I.AddrOf) -> None:
        if ins.var is None:
            raise LoomError("codegen: AddrOf without var",
                            self.filename, ins.line, ins.col)
        name = ins.var.name
        key = "p:" + name
        if key not in self._slot:
            key = "v:" + name
        if key not in self._slot:
            raise LoomError(
                f"codegen: address of unknown variable {name!r}",
                self.filename, ins.line, ins.col
            )
        self._asm.lea_rbp(RAX, self._slot[key])
        self._store_value(ins.dst, RAX)

    def _gen_load(self, ins: I.Load) -> None:
        self._load_value(ins.addr, RAX)
        self._clobber_reg(RAX, write_back=True)
        
        size = ins.size
        if size == 1:
            self._asm.mov_rm8(RAX, RAX, 0)
        elif size == 2:
            self._asm.mov_rm16(RAX, RAX, 0)
        elif size == 4:
            self._asm.mov_rm32(RAX, RAX, 0)
        else:
            self._asm.mov_rm(RAX, RAX, 0)
        self._store_value(ins.dst, RAX)

    def _gen_store(self, ins: I.Store) -> None:
        self._load_value(ins.addr, RAX)
        self._load_value(ins.src, RDI)
        self._load_value(ins.addr, RAX)
        
        size = ins.size
        if size == 1:
            self._asm.mov_mr8(RAX, 0, RDI)
        elif size == 2:
            self._asm.mov_mr16(RAX, 0, RDI)
        elif size == 4:
            self._asm.mov_mr32(RAX, 0, RDI)
        else:
            self._asm.mov_mr(RAX, 0, RDI)

    def _gen_ret(self, ins: I.Ret) -> None:
        if ins.value is not None:
            self._load_value(ins.value, RAX)
            self._clobber_reg(RAX, write_back=True)
        
        self._flush_dirty()
        
        #self._asm.mov_rm(RBX, RBP, -8)
        self._asm.mov_rr(RSP, RBP)
        self._asm.pop_r(RBP)
        self._asm.ret()

    def _gen_call(self, ins: I.Call) -> None:
        self._flush_dirty()
        self._reg_cache = {}
        self._val_cache = {}

        reg_args = ins.args[:4]
        stack_args = ins.args[4:]

        total_stack = len(stack_args)
        pad = 8 if (total_stack % 2 == 1) else 0
        total = SHADOW + 8 * total_stack + pad

        if total > 0:
            self._asm.sub_ri(RSP, total)

        for i, arg in enumerate(stack_args):
            self._load_value(arg, RAX)
            self._reg_cache = {}
            self._val_cache = {}
            slot = SHADOW + 8 * i
            self._asm.mov_mr(RSP, slot, RAX)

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
            self._reg_cache = {}
            self._val_cache = {}

        if ins.target in self.func_offsets:
            self._asm.call_local(ins.target)
        else:
            self._asm.call_extern(ins.target)
            self.extern_symbols.add(ins.target)

        if total > 0:
            self._asm.add_ri(RSP, total)

        self._reg_cache = {}
        self._val_cache = {}
        
        if ins.dst is not None:
            self._store_value(ins.dst, RAX)
            
    def _gen_alloc(self, ins: I.Alloc) -> None:
        self._flush_dirty()
        self._asm.sub_ri(RSP, SHADOW)
        self._load_value(ins.size, RCX)
        self._asm.call_extern("malloc")
        self.extern_symbols.add("malloc")
        self._asm.add_ri(RSP, SHADOW)
        self._reg_cache = {}
        self._val_cache = {}
        self._store_value(ins.dst, RAX)

    def _gen_free(self, ins: I.Free) -> None:
        self._flush_dirty()
        self._asm.sub_ri(RSP, SHADOW)
        self._load_value(ins.ptr, RCX)
        self._asm.call_extern("free")
        self.extern_symbols.add("free")
        self._asm.add_ri(RSP, SHADOW)
        self._reg_cache = {}
        self._val_cache = {}
