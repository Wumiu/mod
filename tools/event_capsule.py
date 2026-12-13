"""Extract one pinned interpreter's control flow for an isolated x86 fixture.

Only the normal event-list loop is copied. All outgoing calls, the current-RH
global and condition dispatch table are rebound to synthetic helper memory.
No EXE entry point, native game action/condition, DLL, asset or save is loaded.
"""
import hashlib
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'_dev/python_modules'))
import capstone
from capstone.x86 import X86_OP_IMM,X86_OP_MEM
from tools.native_profile import mapped_pe32
from tools.global_values import EXE_SHA256

RVA=0x35eb0
LENGTH=0x34b


def _extract(path, rva, length, targets, abi, immediates=None):
    raw=Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=EXE_SHA256:raise ValueError('unsupported interpreter executable')
    image=mapped_pe32(raw,0x400000);code=bytes(image[rva:rva+length])
    engine=capstone.Cs(capstone.CS_ARCH_X86,capstone.CS_MODE_32);engine.detail=True
    patches=[];covered=0;calls=[];bound_immediates=set();immediates=immediates or {}
    for insn in engine.disasm(code,0x400000+rva):
        offset=insn.address-(0x400000+rva);covered+=insn.size
        if insn.address in immediates:
            expected,key=immediates[insn.address]
            if insn.mnemonic!='mov' or len(insn.operands)!=2 or insn.operands[1].type!=X86_OP_IMM or insn.operands[1].imm!=expected or insn.imm_size!=4:
                raise ValueError('unexpected interpreter immediate callback')
            patches.append({'kind':'absolute','offset':offset+insn.imm_offset,'key':key});bound_immediates.add(insn.address)
        if insn.mnemonic=='call':
            operand=insn.operands[0]
            if operand.type==X86_OP_IMM:
                if operand.imm not in targets or code[offset]!=0xe8 or insn.size!=5:
                    raise ValueError('unapproved outgoing interpreter call')
                key=targets[operand.imm];patches.append({'kind':'relative','offset':offset+1,'key':key});calls.append(key)
            elif insn.op_str!='eax':raise ValueError('unapproved indirect interpreter call')
        elif insn.group(capstone.CS_GRP_JUMP):
            if insn.operands[0].type!=X86_OP_IMM or not 0x400000+rva<=insn.operands[0].imm<0x400000+rva+length:
                raise ValueError('interpreter jump leaves its copied code')
        for operand in insn.operands:
            if operand.type!=X86_OP_MEM or operand.mem.base or not operand.mem.disp:continue
            target=operand.mem.disp&0xffffffff
            # LEA with an index and a small displacement is arithmetic, not an
            # absolute memory load (the UTF-16 setter computes 2*length + 2).
            if insn.mnemonic=='lea' and operand.mem.index and abs(operand.mem.disp)<4096:continue
            if target not in (0x49e5dc,0x49c9cc,0x49e5d4):raise ValueError('unapproved absolute interpreter reference')
            if insn.disp_size!=4:raise ValueError('unexpected interpreter displacement width')
            patches.append({'kind':'absolute','offset':offset+insn.disp_offset,
                'key':{0x49e5dc:'current',0x49c9cc:'conditions',0x49e5d4:'application'}[target]})
    if covered!=length or code[-1]!=0xc3 or set(calls)!=set(targets.values()) or bound_immediates!=set(immediates):
        raise ValueError('incomplete interpreter extraction')
    return {'rva':rva,'length':length,'abi':abi,'exe_sha256':EXE_SHA256,'code_sha256':hashlib.sha256(code).hexdigest(),
            'bytes':list(code),'patches':patches,'external_native_game_calls':0}


def extract(path):
    return _extract(path, RVA, LENGTH,
                    {0x436650:'actions',0x437300:'or_save',0x437420:'or_restore'}, 'fastcall')


def extract_fast_loop(path):
    # RVA 40ab0..40f74 inclusive. Every external dependency is synthetic.
    return _extract(path, 0x40ab0, 0x4c5,
                    {0x421830:'flush',0x421ca0:'evaluate',0x465dc8:'compare',
                     0x440930:'registered_loop',0x436650:'actions',0x436200:'trigger'}, 'mscdecl')


def extract_counter(path):
    # These two routines only call the instance's redraw callback through EAX.
    # The fixture supplies that callback in its own synthetic Counter header.
    result = {}
    for name, rva, length in [('normalize', 0x13850, 0x9a), ('set', 0x138f0, 0x121)]:
        code = _extract(path, rva, length, {}, 'fastcall')
        code['arguments'] = ['pointer', 'pointer'];result[name] = code
    return result


def extract_string(path):
    code = _extract(path, 0x3f950, 0x83, {0x465f98:'allocate',0x464c7f:'resize'}, 'fastcall')
    code['arguments'] = ['pointer', 'pointer']
    return code


def extract_set_lives(path):
    # Includes the original inverted life-slot write and zero/death path. All
    # external evaluation/notification/dispatch callbacks are rebound helpers.
    return _extract(path,0x28a70,0x97,
        {0x421ca0:'evaluate',0x435b20:'death',0x4287b0:'notify'},'mscdecl',
        {0x428ad9:(0x435be0,'death_callback')})


def extract_add_global_index(path):
    # Original action 32: evaluate one-based index, then add its compiled integer
    # amount to the resolved int/double CValue. Only helper-owned arrays exist.
    return _extract(path,0x424e0,0x73,{0x421ca0:'evaluate',0x4048f0:'global_getter'},'mscdecl')


def extract_subtract_global_literal(path):
    return _extract(path,0x42620,0x4b,{0x4048f0:'global_getter'},'mscdecl')
