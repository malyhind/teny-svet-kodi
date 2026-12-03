# -*- coding: utf-8 -*-
"""ttLib.tables.ttProgram.py -- Assembler/disassembler for TrueType bytecode programs."""
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools.misc.textTools import num2binary, binary2num, readHex
import array
import re
import logging
log = logging.getLogger(__name__)
streamInstructions = [(64, 'NPUSHB', 0, 'PushNBytes', 0, -1), (65, 'NPUSHW', 0, 'PushNWords', 0, -1), (176, 'PUSHB', 3, 'PushBytes', 0, -1), (184, 'PUSHW', 3, 'PushWords', 0, -1)]
instructions = [(127, 'AA', 0, 'AdjustAngle', 1, 0), (100, 'ABS', 0, 'Absolute', 1, 1), (96, 'ADD', 0, 'Add', 2, 1), (39, 'ALIGNPTS', 0, 'AlignPts', 2, 0), (60, 'ALIGNRP', 0, 'AlignRelativePt', -1, 0), (90, 'AND', 0, 'LogicalAnd', 2, 1), (43, 'CALL', 0, 'CallFunction', 1, 0), (103, 'CEILING', 0, 'Ceiling', 1, 1), (37, 'CINDEX', 0, 'CopyXToTopStack', 1, 1), (34, 'CLEAR', 0, 'ClearStack', -1, 0), (79, 'DEBUG', 0, 'DebugCall', 1, 0), (115, 'DELTAC1', 0, 'DeltaExceptionC1', -1, 0), (116, 'DELTAC2', 0, 'DeltaExceptionC2', -1, 0), (117, 'DELTAC3', 0, 'DeltaExceptionC3', -1, 0), (93, 'DELTAP1', 0, 'DeltaExceptionP1', -1, 0), (113, 'DELTAP2', 0, 'DeltaExceptionP2', -1, 0), (114, 'DELTAP3', 0, 'DeltaExceptionP3', -1, 0), (36, 'DEPTH', 0, 'GetDepthStack', 0, 1), (98, 'DIV', 0, 'Divide', 2, 1), (32, 'DUP', 0, 'DuplicateTopStack', 1, 2), (89, 'EIF', 0, 'EndIf', 0, 0), (27, 'ELSE', 0, 'Else', 0, 0), (45, 'ENDF', 0, 'EndFunctionDefinition', 0, 0), (84, 'EQ', 0, 'Equal', 2, 1), (87, 'EVEN', 0, 'Even', 1, 1), (44, 'FDEF', 0, 'FunctionDefinition', 1, 0), (78, 'FLIPOFF', 0, 'SetAutoFlipOff', 0, 0), (77, 'FLIPON', 0, 'SetAutoFlipOn', 0, 0), (128, 'FLIPPT', 0, 'FlipPoint', -1, 0), (130, 'FLIPRGOFF', 0, 'FlipRangeOff', 2, 0), (129, 'FLIPRGON', 0, 'FlipRangeOn', 2, 0), (102, 'FLOOR', 0, 'Floor', 1, 1), (70, 'GC', 1, 'GetCoordOnPVector', 1, 1), (136, 'GETINFO', 0, 'GetInfo', 1, 1), (145, 'GETVARIATION', 0, 'GetVariation', 0, -1), (13, 'GFV', 0, 'GetFVector', 0, 2), (12, 'GPV', 0, 'GetPVector', 0, 2), (82, 'GT', 0, 'GreaterThan', 2, 1), (83, 'GTEQ', 0, 'GreaterThanOrEqual', 2, 1), (137, 'IDEF', 0, 'InstructionDefinition', 1, 0), (88, 'IF', 0, 'If', 1, 0), (142, 'INSTCTRL', 0, 'SetInstrExecControl', 2, 0), (57, 'IP', 0, 'InterpolatePts', -1, 0), (15, 'ISECT', 0, 'MovePtToIntersect', 5, 0), (48, 'IUP', 1, 'InterpolateUntPts', 0, 0), (28, 'JMPR', 0, 'Jump', 1, 0), (121, 'JROF', 0, 'JumpRelativeOnFalse', 2, 0), (120, 'JROT', 0, 'JumpRelativeOnTrue', 2, 0), (42, 'LOOPCALL', 0, 'LoopAndCallFunction', 2, 0), (80, 'LT', 0, 'LessThan', 2, 1), (81, 'LTEQ', 0, 'LessThenOrEqual', 2, 1), (139, 'MAX', 0, 'Maximum', 2, 1), (73, 'MD', 1, 'MeasureDistance', 2, 1), (46, 'MDAP', 1, 'MoveDirectAbsPt', 1, 0), (192, 'MDRP', 5, 'MoveDirectRelPt', 1, 0), (62, 'MIAP', 1, 'MoveIndirectAbsPt', 2, 0), (140, 'MIN', 0, 'Minimum', 2, 1), (38, 'MINDEX', 0, 'MoveXToTopStack', 1, 1), (224, 'MIRP', 5, 'MoveIndirectRelPt', 2, 0), (75, 'MPPEM', 0, 'MeasurePixelPerEm', 0, 1), (76, 'MPS', 0, 'MeasurePointSize', 0, 1), (58, 'MSIRP', 1, 'MoveStackIndirRelPt', 2, 0), (99, 'MUL', 0, 'Multiply', 2, 1), (101, 'NEG', 0, 'Negate', 1, 1), (85, 'NEQ', 0, 'NotEqual', 2, 1), (92, 'NOT', 0, 'LogicalNot', 1, 1), (108, 'NROUND', 2, 'NoRound', 1, 1), (86, 'ODD', 0, 'Odd', 1, 1), (91, 'OR', 0, 'LogicalOr', 2, 1), (33, 'POP', 0, 'PopTopStack', 1, 0), (69, 'RCVT', 0, 'ReadCVT', 1, 1), (125, 'RDTG', 0, 'RoundDownToGrid', 0, 0), (122, 'ROFF', 0, 'RoundOff', 0, 0), (138, 'ROLL', 0, 'RollTopThreeStack', 3, 3), (104, 'ROUND', 2, 'Round', 1, 1), (67, 'RS', 0, 'ReadStore', 1, 1), (61, 'RTDG', 0, 'RoundToDoubleGrid', 0, 0), (24, 'RTG', 0, 'RoundToGrid', 0, 0), (25, 'RTHG', 0, 'RoundToHalfGrid', 0, 0), (124, 'RUTG', 0, 'RoundUpToGrid', 0, 0), (119, 'S45ROUND', 0, 'SuperRound45Degrees', 1, 0), (126, 'SANGW', 0, 'SetAngleWeight', 1, 0), (133, 'SCANCTRL', 0, 'ScanConversionControl', 1, 0), (141, 'SCANTYPE', 0, 'ScanType', 1, 0), (72, 'SCFS', 0, 'SetCoordFromStackFP', 2, 0), (29, 'SCVTCI', 0, 'SetCVTCutIn', 1, 0), (94, 'SDB', 0, 'SetDeltaBaseInGState', 1, 0), (134, 'SDPVTL', 1, 'SetDualPVectorToLine', 2, 0), (95, 'SDS', 0, 'SetDeltaShiftInGState', 1, 0), (11, 'SFVFS', 0, 'SetFVectorFromStack', 2, 0), (4, 'SFVTCA', 1, 'SetFVectorToAxis', 0, 0), (8, 'SFVTL', 1, 'SetFVectorToLine', 2, 0), (14, 'SFVTPV', 0, 'SetFVectorToPVector', 0, 0), (52, 'SHC', 1, 'ShiftContourByLastPt', 1, 0), (50, 'SHP', 1, 'ShiftPointByLastPoint', -1, 0), (56, 'SHPIX', 0, 'ShiftZoneByPixel', -1, 0), (54, 'SHZ', 1, 'ShiftZoneByLastPoint', 1, 0), (23, 'SLOOP', 0, 'SetLoopVariable', 1, 0), (26, 'SMD', 0, 'SetMinimumDistance', 1, 0), (10, 'SPVFS', 0, 'SetPVectorFromStack', 2, 0), (2, 'SPVTCA', 1, 'SetPVectorToAxis', 0, 0), (6, 'SPVTL', 1, 'SetPVectorToLine', 2, 0), (118, 'SROUND', 0, 'SuperRound', 1, 0), (16, 'SRP0', 0, 'SetRefPoint0', 1, 0), (17, 'SRP1', 0, 'SetRefPoint1', 1, 0), (18, 'SRP2', 0, 'SetRefPoint2', 1, 0), (31, 'SSW', 0, 'SetSingleWidth', 1, 0), (30, 'SSWCI', 0, 'SetSingleWidthCutIn', 1, 0), (97, 'SUB', 0, 'Subtract', 2, 1), (0, 'SVTCA', 1, 'SetFPVectorToAxis', 0, 0), (35, 'SWAP', 0, 'SwapTopStack', 2, 2), (19, 'SZP0', 0, 'SetZonePointer0', 1, 0), (20, 'SZP1', 0, 'SetZonePointer1', 1, 0), (21, 'SZP2', 0, 'SetZonePointer2', 1, 0), (22, 'SZPS', 0, 'SetZonePointerS', 1, 0), (41, 'UTP', 0, 'UnTouchPt', 1, 0), (112, 'WCVTF', 0, 'WriteCVTInFUnits', 2, 0), (68, 'WCVTP', 0, 'WriteCVTInPixels', 2, 0), (66, 'WS', 0, 'WriteStore', 2, 0)]

def bitRepr(value, bits):
    s = ''
    for i in range(bits):
        s = '01'[value & 1] + s
        value = value >> 1
    return s
_mnemonicPat = re.compile('[A-Z][A-Z0-9]*$')

def _makeDict(instructionList):
    opcodeDict = {}
    mnemonicDict = {}
    for op, mnemonic, argBits, name, pops, pushes in instructionList:
        assert _mnemonicPat.match(mnemonic)
        mnemonicDict[mnemonic] = (op, argBits, name)
        if argBits:
            argoffset = op
            for i in range(1 << argBits):
                opcodeDict[op + i] = (mnemonic, argBits, argoffset, name)
        else:
            opcodeDict[op] = (mnemonic, 0, 0, name)
    return (opcodeDict, mnemonicDict)
streamOpcodeDict, streamMnemonicDict = _makeDict(streamInstructions)
opcodeDict, mnemonicDict = _makeDict(instructions)

class tt_instructions_error(Exception):

    def __init__(self, error):
        self.error = error

    def __str__(self):
        return 'TT instructions error: %s' % repr(self.error)
_comment = '/\\*.*?\\*/'
_instruction = '([A-Z][A-Z0-9]*)\\s*\\[(.*?)\\]'
_number = '-?[0-9]+'
_token = '(%s)|(%s)|(%s)' % (_instruction, _number, _comment)
_tokenRE = re.compile(_token)
_whiteRE = re.compile('\\s*')
_pushCountPat = re.compile('[A-Z][A-Z0-9]*\\s*\\[.*?\\]\\s*/\\* ([0-9]+).*?\\*/')
_indentRE = re.compile('^FDEF|IF|ELSE\\[ \\]\\t.+')
_unindentRE = re.compile('^ELSE|ENDF|EIF\\[ \\]\\t.+')

def _skipWhite(data, pos):
    m = _whiteRE.match(data, pos)
    newPos = m.regs[0][1]
    assert newPos >= pos
    return newPos

class Program(object):

    def __init__(self):
        pass

    def fromBytecode(self, bytecode):
        self.bytecode = array.array('B', bytecode)
        if hasattr(self, 'assembly'):
            del self.assembly

    def fromAssembly(self, assembly):
        self.assembly = assembly
        if hasattr(self, 'bytecode'):
            del self.bytecode

    def getBytecode(self):
        if not hasattr(self, 'bytecode'):
            self._assemble()
        return _tobytes(self.bytecode)

    def getAssembly(self, preserve=True):
        if not hasattr(self, 'assembly'):
            self._disassemble(preserve=preserve)
        return self.assembly

    def toXML(self, writer, ttFont):
        if not hasattr(ttFont, 'disassembleInstructions') or ttFont.disassembleInstructions:
            try:
                assembly = self.getAssembly()
            except:
                import traceback
                tmp = StringIO()
                traceback.print_exc(file=tmp)
                msg = 'An exception occurred during the decompilation of glyph program:\n\n'
                msg += tmp.getvalue()
                log.error(msg)
                writer.begintag('bytecode')
                writer.newline()
                writer.comment(msg.strip())
                writer.newline()
                writer.dumphex(self.getBytecode())
                writer.endtag('bytecode')
                writer.newline()
            else:
                if not assembly:
                    return
                writer.begintag('assembly')
                writer.newline()
                i = 0
                indent = 0
                nInstr = len(assembly)
                while i < nInstr:
                    instr = assembly[i]
                    if _unindentRE.match(instr):
                        indent -= 1
                    writer.write(writer.indentwhite * indent)
                    writer.write(instr)
                    writer.newline()
                    m = _pushCountPat.match(instr)
                    i = i + 1
                    if m:
                        nValues = int(m.group(1))
                        line = []
                        j = 0
                        for j in range(nValues):
                            if j and (not j % 25):
                                writer.write(writer.indentwhite * indent)
                                writer.write(' '.join(line))
                                writer.newline()
                                line = []
                            line.append(assembly[i + j])
                        writer.write(writer.indentwhite * indent)
                        writer.write(' '.join(line))
                        writer.newline()
                        i = i + j + 1
                    if _indentRE.match(instr):
                        indent += 1
                writer.endtag('assembly')
                writer.newline()
        else:
            bytecode = self.getBytecode()
            if not bytecode:
                return
            writer.begintag('bytecode')
            writer.newline()
            writer.dumphex(bytecode)
            writer.endtag('bytecode')
            writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        if name == 'assembly':
            self.fromAssembly(strjoin(content))
            self._assemble()
            del self.assembly
        else:
            assert name == 'bytecode'
            self.fromBytecode(readHex(content))

    def _assemble(self):
        assembly = getattr(self, 'assembly', [])
        if isinstance(assembly, type([])):
            assembly = ' '.join(assembly)
        bytecode = []
        push = bytecode.append
        lenAssembly = len(assembly)
        pos = _skipWhite(assembly, 0)
        while pos < lenAssembly:
            m = _tokenRE.match(assembly, pos)
            if m is None:
                raise tt_instructions_error('Syntax error in TT program (%s)' % assembly[pos - 5:pos + 15])
            dummy, mnemonic, arg, number, comment = m.groups()
            pos = m.regs[0][1]
            if comment:
                pos = _skipWhite(assembly, pos)
                continue
            arg = arg.strip()
            if mnemonic.startswith('INSTR'):
                op = int(mnemonic[5:])
                push(op)
            elif mnemonic not in ('PUSH', 'NPUSHB', 'NPUSHW', 'PUSHB', 'PUSHW'):
                op, argBits, name = mnemonicDict[mnemonic]
                if len(arg) != argBits:
                    raise tt_instructions_error('Incorrect number of argument bits (%s[%s])' % (mnemonic, arg))
                if arg:
                    arg = binary2num(arg)
                    push(op + arg)
                else:
                    push(op)
            else:
                args = []
                pos = _skipWhite(assembly, pos)
                while pos < lenAssembly:
                    m = _tokenRE.match(assembly, pos)
                    if m is None:
                        raise tt_instructions_error('Syntax error in TT program (%s)' % assembly[pos:pos + 15])
                    dummy, _mnemonic, arg, number, comment = m.groups()
                    if number is None and comment is None:
                        break
                    pos = m.regs[0][1]
                    pos = _skipWhite(assembly, pos)
                    if comment is not None:
                        continue
                    args.append(int(number))
                nArgs = len(args)
                if mnemonic == 'PUSH':
                    nWords = 0
                    while nArgs:
                        while nWords < nArgs and nWords < 255 and (not 0 <= args[nWords] <= 255):
                            nWords += 1
                        nBytes = 0
                        while nWords + nBytes < nArgs and nBytes < 255 and (0 <= args[nWords + nBytes] <= 255):
                            nBytes += 1
                        if nBytes < 2 and nWords + nBytes < 255 and (nWords + nBytes != nArgs):
                            nWords += nBytes
                            continue
                        if nWords:
                            if nWords <= 8:
                                op, argBits, name = streamMnemonicDict['PUSHW']
                                op = op + nWords - 1
                                push(op)
                            else:
                                op, argBits, name = streamMnemonicDict['NPUSHW']
                                push(op)
                                push(nWords)
                            for value in args[:nWords]:
                                assert -32768 <= value < 32768, 'PUSH value out of range %d' % value
                                push(value >> 8 & 255)
                                push(value & 255)
                        if nBytes:
                            pass
                            if nBytes <= 8:
                                op, argBits, name = streamMnemonicDict['PUSHB']
                                op = op + nBytes - 1
                                push(op)
                            else:
                                op, argBits, name = streamMnemonicDict['NPUSHB']
                                push(op)
                                push(nBytes)
                            for value in args[nWords:nWords + nBytes]:
                                push(value)
                        nTotal = nWords + nBytes
                        args = args[nTotal:]
                        nArgs -= nTotal
                        nWords = 0
                else:
                    words = mnemonic[-1] == 'W'
                    op, argBits, name = streamMnemonicDict[mnemonic]
                    if mnemonic[0] != 'N':
                        assert nArgs <= 8, nArgs
                        op = op + nArgs - 1
                        push(op)
                    else:
                        assert nArgs < 256
                        push(op)
                        push(nArgs)
                    if words:
                        for value in args:
                            assert -32768 <= value < 32768, 'PUSHW value out of range %d' % value
                            push(value >> 8 & 255)
                            push(value & 255)
                    else:
                        for value in args:
                            assert 0 <= value < 256, 'PUSHB value out of range %d' % value
                            push(value)
            pos = _skipWhite(assembly, pos)
        if bytecode:
            assert max(bytecode) < 256 and min(bytecode) >= 0
        self.bytecode = array.array('B', bytecode)

    def _disassemble(self, preserve=False):
        assembly = []
        i = 0
        bytecode = getattr(self, 'bytecode', [])
        numBytecode = len(bytecode)
        while i < numBytecode:
            op = bytecode[i]
            try:
                mnemonic, argBits, argoffset, name = opcodeDict[op]
            except KeyError:
                if op in streamOpcodeDict:
                    values = []
                    while bytecode[i] in streamOpcodeDict:
                        op = bytecode[i]
                        mnemonic, argBits, argoffset, name = streamOpcodeDict[op]
                        words = mnemonic[-1] == 'W'
                        if argBits:
                            nValues = op - argoffset + 1
                        else:
                            i = i + 1
                            nValues = bytecode[i]
                        i = i + 1
                        assert nValues > 0
                        if not words:
                            for j in range(nValues):
                                value = bytecode[i]
                                values.append(repr(value))
                                i = i + 1
                        else:
                            for j in range(nValues):
                                value = bytecode[i] << 8 | bytecode[i + 1]
                                if value >= 32768:
                                    value = value - 65536
                                values.append(repr(value))
                                i = i + 2
                        if preserve:
                            break
                    if not preserve:
                        mnemonic = 'PUSH'
                    nValues = len(values)
                    if nValues == 1:
                        assembly.append('%s[ ]\t/* 1 value pushed */' % mnemonic)
                    else:
                        assembly.append('%s[ ]\t/* %s values pushed */' % (mnemonic, nValues))
                    assembly.extend(values)
                else:
                    assembly.append('INSTR%d[ ]' % op)
                    i = i + 1
            else:
                if argBits:
                    assembly.append(mnemonic + '[%s]\t/* %s */' % (num2binary(op - argoffset, argBits), name))
                else:
                    assembly.append(mnemonic + '[ ]\t/* %s */' % name)
                i = i + 1
        self.assembly = assembly

    def __bool__(self):
        """
		>>> p = Program()
		>>> bool(p)
		False
		>>> bc = array.array("B", [0])
		>>> p.fromBytecode(bc)
		>>> bool(p)
		True
		>>> p.bytecode.pop()
		0
		>>> bool(p)
		False

		>>> p = Program()
		>>> asm = ['SVTCA[0]']
		>>> p.fromAssembly(asm)
		>>> bool(p)
		True
		>>> p.assembly.pop()
		'SVTCA[0]'
		>>> bool(p)
		False
		"""
        return hasattr(self, 'assembly') and len(self.assembly) > 0 or (hasattr(self, 'bytecode') and len(self.bytecode) > 0)
    __nonzero__ = __bool__

    def __eq__(self, other):
        if type(self) != type(other):
            return NotImplemented
        return self.__dict__ == other.__dict__

    def __ne__(self, other):
        result = self.__eq__(other)
        return result if result is NotImplemented else not result

def _test():
    """
		>>> _test()
		True
	"""
    bc = b'@;:9876543210/.-,+*)(\'&%$#"! \x1f\x1e\x1d\x1c\x1b\x1a\x19\x18\x17\x16\x15\x14\x13\x12\x11\x10\x0f\x0e\r\x0c\x0b\n\t\x08\x07\x06\x05\x04\x03\x02\x01\x00,\x01\xb0\x18CXEj\xb0\x19C`\xb0F#D#\x10 \xb0FN\xf0M/\xb0\x00\x12\x1b!#\x113Y-,\x01\xb0\x18CX\xb0\x05+\xb0\x00\x13K\xb0\x14PX\xb1\x00@8Y\xb0\x06+\x1b!#\x113Y-,\x01\xb0\x18CXN\xb0\x03%\x10\xf2!\xb0\x00\x12M\x1b E\xb0\x04%\xb0\x04%#Jad\xb0(RX!#\x10\xd6\x1b\xb0\x03%\x10\xf2!\xb0\x00\x12YY-,\xb0\x1aCX!!\x1b\xb0\x02%\xb0\x02%I\xb0\x03%\xb0\x03%Ja d\xb0\x10PX!!!\x1b\xb0\x03%\xb0\x03%I\xb0\x00PX\xb0\x00PX\xb8\xff\xe28!\x1b\xb0\x108!Y\x1b\xb0\x00RX\xb0\x1e8!\x1b\xb8\xff\xf08!YYYY-,\x01\xb0\x18CX\xb0\x05+\xb0\x00\x13K\xb0\x14PX\xb9\x00\x00\xff\xc08Y\xb0\x06+\x1b!#\x113Y-,N\x01\x8a\x10\xb1F\x19CD\xb0\x00\x14\xb1\x00F\xe2\xb0\x00\x15\xb9\x00\x00\xff\xf08\x00\xb0\x00<\xb0(+\xb0\x02%\x10\xb0\x00<-,\x01\x18\xb0\x00/\xb0\x01\x14\xf2\xb0\x01\x13\xb0\x01\x15M\xb0\x00\x12-,\x01\xb0\x18CX\xb0\x05+\xb0\x00\x13\xb9\x00\x00\xff\xe08\xb0\x06+\x1b!#\x113Y-,\x01\xb0\x18CXEdj#Edi\xb0\x19Cd``\xb0F#D#\x10 \xb0F\xf0/\xb0\x00\x12\x1b!! \x8a \x8aRX\x113\x1b!!YY-,\x01\xb1\x0b\nC#Ce\n-,\x00\xb1\n\x0bC#C\x0b-,\x00\xb0F#p\xb1\x01F>\x01\xb0F#p\xb1\x02FE:\xb1\x02\x00\x08\r-,\xb0\x12+\xb0\x02%E\xb0\x02%Ej\xb0@\x8b`\xb0\x02%#D!!!-,\xb0\x13+\xb0\x02%E\xb0\x02%Ej\xb8\xff\xc0\x8c`\xb0\x02%#D!!!-,\xb0\x00\xb0\x12+!!!-,\xb0\x00\xb0\x13+!!!-,\x01\xb0\x06C\xb0\x07Ce\n-, i\xb0@a\xb0\x00\x8b \xb1,\xc0\x8a\x8c\xb8\x10\x00b`+\x0cd#da\\X\xb0\x03aY-,\xb1\x00\x03%EhT\xb0\x1cKPZX\xb0\x03%E\xb0\x03%E`h \xb0\x04%#D\xb0\x04%#D\x1b\xb0\x03% Eh \x8a#D\xb0\x03%Eh`\xb0\x03%#DY-,\xb0\x03% Eh \x8a#D\xb0\x03%Edhe`\xb0\x04%\xb0\x01`#D-,\xb0\tCX\x87!\xc0\x1b\xb0\x12CX\x87E\xb0\x11+\xb0G#D\xb0Gz\xe4\x1b\x03\x8aE\x18i \xb0G#D\x8a\x8a\x87 \xb0\xa0QX\xb0\x11+\xb0G#D\xb0Gz\xe4\x1b!\xb0Gz\xe4YYY\x18-, \x8aE#Eh`D-,EjB-,\x01\x18/-,\x01\xb0\x18CX\xb0\x04%\xb0\x04%Id#Edi\xb0@\x8ba \xb0\x80bj\xb0\x02%\xb0\x02%a\x8c\xb0\x19C`\xb0F#D!\x8a\x10\xb0F\xf6!\x1b!!!!Y-,\x01\xb0\x18CX\xb0\x02%E\xb0\x02%Ed`j\xb0\x03%Eja \xb0\x04%Ej \x8a\x8be\xb0\x04%#D\x8c\xb0\x03%#D!!\x1b EjD EjDY-,\x01 E\xb0\x00U\xb0\x18CZXEh#Ei\xb0@\x8ba \xb0\x80bj \x8a#a \xb0\x03%\x8be\xb0\x04%#D\x8c\xb0\x03%#D!!\x1b!!\xb0\x19+Y-,\x01\x8a\x8aEd#EdadB-,\xb0\x04%\xb0\x04%\xb0\x19+\xb0\x18CX\xb0\x04%\xb0\x04%\xb0\x03%\xb0\x1b+\x01\xb0\x02%C\xb0@T\xb0\x02%C\xb0\x00TZX\xb0\x03% E\xb0@aDY\xb0\x02%C\xb0\x00T\xb0\x02%C\xb0@TZX\xb0\x04% E\xb0@`DYY!!!!-,\x01KRXC\xb0\x02%E#aD\x1b!!Y-,\x01KRXC\xb0\x02%E#`D\x1b!!Y-,KRXED\x1b!!Y-,\x01 \xb0\x03%#I\xb0@`\xb0 c \xb0\x00RX#\xb0\x02%8#\xb0\x02%e8\x00\x8ac8\x1b!!!!!Y\x01-,KPXED\x1b!!Y-,\x01\xb0\x05%\x10# \x8a\xf5\x00\xb0\x01`#\xed\xec-,\x01\xb0\x05%\x10# \x8a\xf5\x00\xb0\x01a#\xed\xec-,\x01\xb0\x06%\x10\xf5\x00\xed\xec-,F#F`\x8a\x8aF# F\x8a`\x8aa\xb8\xff\x80b# \x10#\x8a\xb1KK\x8apE` \xb0\x00PX\xb0\x01a\xb8\xff\xba\x8b\x1b\xb0F\x8cY\xb0\x10`h\x01:-, E\xb0\x03%FRX\xb0\x02%F ha\xb0\x03%\xb0\x03%?#!8\x1b!\x11Y-, E\xb0\x03%FPX\xb0\x02%F ha\xb0\x03%\xb0\x03%?#!8\x1b!\x11Y-,\x00\xb0\x07C\xb0\x06C\x0b-,\x8a\x10\xec-,\xb0\x0cCX!\x1b F\xb0\x00RX\xb8\xff\xf08\x1b\xb0\x108YY-, \xb0\x00UX\xb8\x10\x00c\xb0\x03%Ed\xb0\x03%Eda\xb0\x00SX\xb0\x02\x1b\xb0@a\xb0\x03Y%EiSXED\x1b!!Y\x1b!\xb0\x02%E\xb0\x02%Ead\xb0(QXED\x1b!!YY-,!!\x0cd#d\x8b\xb8@\x00b-,!\xb0\x80QX\x0cd#d\x8b\xb8 \x00b\x1b\xb2\x00@/+Y\xb0\x02`-,!\xb0\xc0QX\x0cd#d\x8b\xb8\x15Ub\x1b\xb2\x00\x80/+Y\xb0\x02`-,\x0cd#d\x8b\xb8@\x00b`#!-,KSX\xb0\x04%\xb0\x04%Id#Edi\xb0@\x8ba \xb0\x80bj\xb0\x02%\xb0\x02%a\x8c\xb0F#D!\x8a\x10\xb0F\xf6!\x1b!\x8a\x11#\x12 9/Y-,\xb0\x02%\xb0\x02%Id\xb0\xc0TX\xb8\xff\xf88\xb0\x088\x1b!!Y-,\xb0\x13CX\x03\x1b\x02Y-,\xb0\x13CX\x02\x1b\x03Y-,\xb0\n+#\x10 <\xb0\x17+-,\xb0\x02%\xb8\xff\xf08\xb0(+\x8a\x10# \xd0#\xb0\x10+\xb0\x05CX\xc0\x1b<Y \x10\x11\xb0\x00\x12\x01-,KS#KQZX8\x1b!!Y-,\x01\xb0\x02%\x10\xd0#\xc9\x01\xb0\x01\x13\xb0\x00\x14\x10\xb0\x01<\xb0\x01\x16-,\x01\xb0\x00\x13\xb0\x01\xb0\x03%I\xb0\x03\x178\xb0\x01\x13-,KS#KQZX E\x8a`D\x1b!!Y-, 9/-'
    p = Program()
    p.fromBytecode(bc)
    asm = p.getAssembly(preserve=True)
    p.fromAssembly(asm)
    print(bc == p.getBytecode())
if __name__ == '__main__':
    import sys
    import doctest
    sys.exit(doctest.testmod().failed)
