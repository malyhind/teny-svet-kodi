# -*- coding: utf-8 -*-
# Py-MeltySynth by Nobuaki Tanaka, MIT; see meltysynth-LICENSE.txt.
# Generated from sinshu/py-meltysynth blob a91b741a225adaffe16c975573a3b7ea1de3e413.
# Compatibility edits: annotations/generics/match removed, new-style classes,
# Python 2 byte iteration, strict integer reads, stdlib/enum34 compatibility.
from __future__ import absolute_import, division, unicode_literals
import sys
try:
    from enum import IntEnum
except ImportError:
    from ._enum34 import IntEnum

def _read_number(reader, count, byteorder="little", signed=False):
    data = bytearray(reader.read(count))
    if len(data) != count:
        raise ValueError("Truncated MIDI or SoundFont integer")
    if byteorder == "little":
        data.reverse()
    number = 0
    for byte in data:
        number = (number << 8) | byte
    if signed and data and data[0] & 128:
        number -= 1 << (8 * count)
    return number

import io
import itertools
import math
from array import array
from io import BufferedIOBase

def create_buffer(length):
    return array('d', itertools.repeat(0, length))

class _BinaryReaderEx(object):

    @staticmethod
    def read_int32(reader):
        return _read_number(reader, 4, byteorder='little', signed=True)

    @staticmethod
    def read_uint32(reader):
        return _read_number(reader, 4, byteorder='little', signed=False)

    @staticmethod
    def read_int16(reader):
        return _read_number(reader, 2, byteorder='little', signed=True)

    @staticmethod
    def read_uint16(reader):
        return _read_number(reader, 2, byteorder='little', signed=False)

    @staticmethod
    def read_int8(reader):
        return _read_number(reader, 1, byteorder='little', signed=True)

    @staticmethod
    def read_uint8(reader):
        return _read_number(reader, 1, byteorder='little', signed=False)

    @staticmethod
    def read_int32_big_endian(reader):
        return _read_number(reader, 4, byteorder='big', signed=True)

    @staticmethod
    def read_int16_big_endian(reader):
        return _read_number(reader, 2, byteorder='big', signed=True)

    @staticmethod
    def read_int_variable_length(reader):
        acc = 0
        count = 0
        while True:
            value = _BinaryReaderEx.read_uint8(reader)
            acc = acc << 7 | value & 127
            if value & 128 == 0:
                break
            count += 1
            if count == 4:
                raise Exception('The length of the value must be equal to or less than 4.')
        return acc

    @staticmethod
    def read_four_cc(reader):
        data = bytearray(reader.read(4))
        for i, value in enumerate(data):
            if not (32 <= value and value <= 126):
                data[i] = 63
        return data.decode('ascii')

    @staticmethod
    def read_fixed_length_string(reader, length):
        data = bytearray(reader.read(length))
        actualLength = 0
        for value in data:
            if value == 0:
                break
            actualLength += 1
        return data[0:actualLength].decode('ascii')

    @staticmethod
    def read_int16_array_as_float_array(reader, size):
        count = int(size / 2)
        data = array('h')
        data.fromfile(reader, count)
        if sys.byteorder != 'little':
            data.byteswap()
        return array('f', map(lambda x: x / 32768.0, data))

class _SoundFontMath(object):

    @staticmethod
    def half_pi():
        return math.pi / 2

    @staticmethod
    def non_audible():
        return 0.001

    @staticmethod
    def log_non_audible():
        return math.log(0.001)

    @staticmethod
    def timecents_to_seconds(x):
        return math.pow(2.0, 1.0 / 1200.0 * x)

    @staticmethod
    def cents_to_hertz(x):
        return 8.176 * math.pow(2.0, 1.0 / 1200.0 * x)

    @staticmethod
    def cents_to_multiplying_factor(x):
        return math.pow(2.0, 1.0 / 1200.0 * x)

    @staticmethod
    def decibels_to_linear(x):
        return math.pow(10.0, 0.05 * x)

    @staticmethod
    def linear_to_decibels(x):
        return 20.0 * math.log10(x)

    @staticmethod
    def key_number_to_multiplying_factor(cents, key):
        return _SoundFontMath.timecents_to_seconds(cents * (60 - key))

    @staticmethod
    def exp_cutoff(x):
        if x < _SoundFontMath.log_non_audible():
            return 0.0
        else:
            return math.exp(x)

    @staticmethod
    def clamp(value, min, max):
        if value < min:
            return min
        elif value > max:
            return max
        else:
            return value

class _ArrayMath(object):

    @staticmethod
    def multiply_add(a, x, destination):
        for i in range(len(destination)):
            destination[i] += a * x[i]

    @staticmethod
    def multiply_add_slope(a, step, x, destination):
        for i in range(len(destination)):
            destination[i] += a * x[i]
            a += step

class SoundFontVersion(object):

    def __init__(self, major, minor):
        self._major = major
        self._minor = minor

    @property
    def major(self):
        return self._major

    @property
    def minor(self):
        return self._minor

class SoundFontInfo(object):
    _version = SoundFontVersion(0, 0)
    _target_sound_engine = ''
    _bank_name = ''
    _rom_name = ''
    _rom_version = SoundFontVersion(0, 0)
    _creation_date = ''
    _author = ''
    _target_product = ''
    _copyright = ''
    _comments = ''
    _tools = ''

    def __init__(self, reader):
        chunk_id = _BinaryReaderEx.read_four_cc(reader)
        if chunk_id != 'LIST':
            raise Exception('The LIST chunk was not found.')
        end = _BinaryReaderEx.read_uint32(reader)
        end += reader.tell()
        list_type = _BinaryReaderEx.read_four_cc(reader)
        if list_type != 'INFO':
            raise Exception("The type of the LIST chunk must be 'INFO', but was '" + list_type + "'.")
        while reader.tell() < end:
            id = _BinaryReaderEx.read_four_cc(reader)
            size = _BinaryReaderEx.read_uint32(reader)
            _match_value_1 = id
            if _match_value_1 == 'ifil':
                self._version = SoundFontVersion(_BinaryReaderEx.read_uint16(reader), _BinaryReaderEx.read_uint16(reader))
            elif _match_value_1 == 'isng':
                self._target_sound_engine = _BinaryReaderEx.read_fixed_length_string(reader, size)
            elif _match_value_1 == 'INAM':
                self._bank_name = _BinaryReaderEx.read_fixed_length_string(reader, size)
            elif _match_value_1 == 'irom':
                self._rom_name = _BinaryReaderEx.read_fixed_length_string(reader, size)
            elif _match_value_1 == 'iver':
                self._rom_version = SoundFontVersion(_BinaryReaderEx.read_uint16(reader), _BinaryReaderEx.read_uint16(reader))
            elif _match_value_1 == 'ICRD':
                self._creation_date = _BinaryReaderEx.read_fixed_length_string(reader, size)
            elif _match_value_1 == 'IENG':
                self._author = _BinaryReaderEx.read_fixed_length_string(reader, size)
            elif _match_value_1 == 'IPRD':
                self._target_product = _BinaryReaderEx.read_fixed_length_string(reader, size)
            elif _match_value_1 == 'ICOP':
                self._copyright = _BinaryReaderEx.read_fixed_length_string(reader, size)
            elif _match_value_1 == 'ICMT':
                self._comments = _BinaryReaderEx.read_fixed_length_string(reader, size)
            elif _match_value_1 == 'ISFT':
                self._tools = _BinaryReaderEx.read_fixed_length_string(reader, size)
            else:
                raise Exception("The INFO list contains an unknown ID '" + id + "'.")

    @property
    def version(self):
        return self._version

    @property
    def target_sound_engine(self):
        return self._target_sound_engine

    @property
    def bank_name(self):
        return self._bank_name

    @property
    def rom_name(self):
        return self._rom_name

    @property
    def rom_version(self):
        return self._rom_version

    @property
    def creation_date(self):
        return self._creation_date

    @property
    def author(self):
        return self._author

    @property
    def target_product(self):
        return self._target_product

    @property
    def copyright(self):
        return self._copyright

    @property
    def comments(self):
        return self._comments

    @property
    def tools(self):
        return self._tools

class _SoundFontSampleData(object):

    def __init__(self, reader):
        chunk_id = _BinaryReaderEx.read_four_cc(reader)
        if chunk_id != 'LIST':
            raise Exception('The LIST chunk was not found.')
        end = _BinaryReaderEx.read_uint32(reader)
        end += reader.tell()
        list_type = _BinaryReaderEx.read_four_cc(reader)
        if list_type != 'sdta':
            raise Exception("The type of the LIST chunk must be 'sdta', but was '" + list_type + "'.")
        bits_per_sample = 0
        samples = None
        while reader.tell() < end:
            id = _BinaryReaderEx.read_four_cc(reader)
            size = _BinaryReaderEx.read_uint32(reader)
            _match_value_2 = id
            if _match_value_2 == 'smpl':
                bits_per_sample = 16
                samples = _BinaryReaderEx.read_int16_array_as_float_array(reader, size)
            elif _match_value_2 == 'sm24':
                reader.seek(size, io.SEEK_CUR)
            else:
                raise Exception("The INFO list contains an unknown ID '" + id + "'.")
        if samples is None:
            raise Exception('No valid sample data was found.')
        self._bits_per_sample = bits_per_sample
        self._samples = samples

    @property
    def bits_per_sample(self):
        return self._bits_per_sample

    @property
    def samples(self):
        return self._samples

class _GeneratorType(IntEnum):
    START_ADDRESS_OFFSET = 0
    END_ADDRESS_OFFSET = 1
    START_LOOP_ADDRESS_OFFSET = 2
    END_LOOP_ADDRESS_OFFSET = 3
    START_ADDRESS_COARSE_OFFSET = 4
    MODULATION_LFO_TO_PITCH = 5
    VIBRATO_LFO_TO_PITCH = 6
    MODULATION_ENVELOPE_TO_PITCH = 7
    INITIAL_FILTER_CUTOFF_FREQUENCY = 8
    INITIAL_FILTER_Q = 9
    MODULATION_LFO_TO_FILTER_CUTOFF_FREQUENCY = 10
    MODULATION_ENVELOPE_TO_FILTER_CUTOFF_FREQUENCY = 11
    END_ADDRESS_COARSE_OFFSET = 12
    MODULATION_LFO_TO_VOLUME = 13
    UNUSED_1 = 14
    CHORUS_EFFECTS_SEND = 15
    REVERB_EFFECTS_SEND = 16
    PAN = 17
    UNUSED_2 = 18
    UNUSED_3 = 19
    UNUSED_4 = 20
    DELAY_MODULATION_LFO = 21
    FREQUENCY_MODULATION_LFO = 22
    DELAY_VIBRATO_LFO = 23
    FREQUENCY_VIBRATO_LFO = 24
    DELAY_MODULATION_ENVELOPE = 25
    ATTACK_MODULATION_ENVELOPE = 26
    HOLD_MODULATION_ENVELOPE = 27
    DECAY_MODULATION_ENVELOPE = 28
    SUSTAIN_MODULATION_ENVELOPE = 29
    RELEASE_MODULATION_ENVELOPE = 30
    KEY_NUMBER_TO_MODULATION_ENVELOPE_HOLD = 31
    KEY_NUMBER_TO_MODULATION_ENVELOPE_DECAY = 32
    DELAY_VOLUME_ENVELOPE = 33
    ATTACK_VOLUME_ENVELOPE = 34
    HOLD_VOLUME_ENVELOPE = 35
    DECAY_VOLUME_ENVELOPE = 36
    SUSTAIN_VOLUME_ENVELOPE = 37
    RELEASE_VOLUME_ENVELOPE = 38
    KEY_NUMBER_TO_VOLUME_ENVELOPE_HOLD = 39
    KEY_NUMBER_TO_VOLUME_ENVELOPE_DECAY = 40
    INSTRUMENT = 41
    RESERVED_1 = 42
    KEY_RANGE = 43
    VELOCITY_RANGE = 44
    START_LOOP_ADDRESS_COARSE_OFFSET = 45
    KEY_NUMBER = 46
    VELOCITY = 47
    INITIAL_ATTENUATION = 48
    RESERVED_2 = 49
    END_LOOP_ADDRESS_COARSE_OFFSET = 50
    COARSE_TUNE = 51
    FINE_TUNE = 52
    SAMPLE_ID = 53
    SAMPLE_MODES = 54
    RESERVED_3 = 55
    SCALE_TUNING = 56
    EXCLUSIVE_CLASS = 57
    OVERRIDING_ROOT_KEY = 58
    UNUSED_5 = 59
    UNUSED_END = 60

class _Generator(object):

    def __init__(self, reader):
        self._generator_type = _GeneratorType(_BinaryReaderEx.read_uint16(reader))
        self._value = _BinaryReaderEx.read_int16(reader)

    @staticmethod
    def read_from_chunk(reader, size):
        if int(size % 4) != 0:
            raise Exception('The generator list is invalid.')
        count = int(size / 4) - 1
        generators = list()
        for _ in range(count):
            generators.append(_Generator(reader))
        _Generator(reader)
        return generators

    @property
    def generator_type(self):
        return self._generator_type

    @property
    def value(self):
        return self._value

class _Modulator(object):

    @staticmethod
    def discard_data(reader, size):
        if int(size % 10) != 0:
            raise Exception('The modulator list is invalid.')
        reader.seek(size, io.SEEK_CUR)

class _SampleType(IntEnum):
    NONE = 0
    MONO = 1
    RIGHT = 2
    LEFT = 4
    LINKED = 8
    ROM_MONO = 32769
    ROM_RIGHT = 32770
    ROM_LEFT = 32772
    ROM_LINKED = 32776

class SampleHeader(object):

    def __init__(self, reader):
        self._name = _BinaryReaderEx.read_fixed_length_string(reader, 20)
        self._start = _BinaryReaderEx.read_int32(reader)
        self._end = _BinaryReaderEx.read_int32(reader)
        self._start_loop = _BinaryReaderEx.read_int32(reader)
        self._end_loop = _BinaryReaderEx.read_int32(reader)
        self._sample_rate = _BinaryReaderEx.read_int32(reader)
        self._original_pitch = _BinaryReaderEx.read_uint8(reader)
        self._pitch_correction = _BinaryReaderEx.read_int8(reader)
        self._link = _BinaryReaderEx.read_uint16(reader)
        self._sample_type = _SampleType(_BinaryReaderEx.read_uint16(reader))

    @staticmethod
    def _read_from_chunk(reader, size):
        if int(size % 46) != 0:
            raise Exception('The sample header list is invalid.')
        count = int(size / 46) - 1
        headers = list()
        for _ in range(count):
            headers.append(SampleHeader(reader))
        SampleHeader(reader)
        return headers

    @property
    def name(self):
        return self._name

    @property
    def start(self):
        return self._start

    @property
    def end(self):
        return self._end

    @property
    def start_loop(self):
        return self._start_loop

    @property
    def end_loop(self):
        return self._end_loop

    @property
    def sample_rate(self):
        return self._sample_rate

    @property
    def original_pitch(self):
        return self._original_pitch

    @property
    def pitch_correction(self):
        return self._pitch_correction

class _ZoneInfo(object):

    def __init__(self, reader):
        self._generator_index = _BinaryReaderEx.read_uint16(reader)
        self._modulator_index = _BinaryReaderEx.read_uint16(reader)

    @staticmethod
    def read_from_chunk(reader, size):
        if int(size % 4) != 0:
            raise Exception('The zone list is invalid.')
        count = int(size / 4)
        zones = list()
        for i in range(count):
            zones.append(_ZoneInfo(reader))
        for i in range(count - 1):
            zones[i]._generator_count = zones[i + 1]._generator_index - zones[i]._generator_index
            zones[i]._modulator_count = zones[i + 1]._modulator_index - zones[i]._modulator_index
        return zones

    @property
    def generator_index(self):
        return self._generator_index

    @property
    def modulator_index(self):
        return self._modulator_index

    @property
    def generator_count(self):
        return self._generator_count

    @property
    def modulator_count(self):
        return self._modulator_count

class _Zone(object):

    def __init__(self, generators):
        self._generators = generators

    @staticmethod
    def create(infos, generators):
        if len(infos) <= 1:
            raise Exception('No valid zone was found.')
        count = len(infos) - 1
        zones = list()
        for i in range(count):
            info = infos[i]
            gs = list()
            for j in range(info.generator_count):
                gs.append(generators[info.generator_index + j])
            zones.append(_Zone(gs))
        return zones

    @staticmethod
    def empty():
        return _Zone(list())

    @property
    def generators(self):
        return self._generators

class _PresetInfo(object):

    def __init__(self, reader):
        self._name = _BinaryReaderEx.read_fixed_length_string(reader, 20)
        self._patch_number = _BinaryReaderEx.read_uint16(reader)
        self._bank_number = _BinaryReaderEx.read_uint16(reader)
        self._zone_start_index = _BinaryReaderEx.read_uint16(reader)
        self._library = _BinaryReaderEx.read_int32(reader)
        self._genre = _BinaryReaderEx.read_int32(reader)
        self._morphology = _BinaryReaderEx.read_int32(reader)

    @staticmethod
    def read_from_chunk(reader, size):
        if int(size % 38) != 0:
            raise Exception('The preset list is invalid.')
        count = int(size / 38)
        presets = list()
        for i in range(count):
            presets.append(_PresetInfo(reader))
        for i in range(count - 1):
            presets[i]._zone_end_index = presets[i + 1].zone_start_index - 1
        return presets

    @property
    def name(self):
        return self._name

    @property
    def patch_number(self):
        return self._patch_number

    @property
    def bank_number(self):
        return self._bank_number

    @property
    def zone_start_index(self):
        return self._zone_start_index

    @property
    def zone_end_index(self):
        return self._zone_end_index

    @property
    def library(self):
        return self._library

    @property
    def genre(self):
        return self._genre

    @property
    def morphology(self):
        return self._morphology

class _InstrumentInfo(object):

    def __init__(self, reader):
        self._name = _BinaryReaderEx.read_fixed_length_string(reader, 20)
        self._zone_start_index = _BinaryReaderEx.read_uint16(reader)

    @staticmethod
    def read_from_chunk(reader, size):
        if int(size % 22) != 0:
            raise Exception('The instrument list is invalid.')
        count = int(size / 22)
        instruments = list()
        for i in range(count):
            instruments.append(_InstrumentInfo(reader))
        for i in range(count - 1):
            instruments[i]._zone_end_index = instruments[i + 1]._zone_start_index - 1
        return instruments

    @property
    def name(self):
        return self._name

    @property
    def zone_start_index(self):
        return self._zone_start_index

    @property
    def zone_end_index(self):
        return self._zone_end_index

class Instrument(object):

    def __init__(self, info, zones, samples):
        self._name = info.name
        zone_count = info.zone_end_index - info.zone_start_index + 1
        if zone_count <= 0:
            raise Exception("The instrument '" + info.name + "' has no zone.")
        zone_span = zones[info.zone_start_index:info.zone_start_index + zone_count]
        self._regions = InstrumentRegion._create(self, zone_span, samples)

    @staticmethod
    def _create(infos, zones, samples):
        if len(infos) <= 1:
            raise Exception('No valid instrument was found.')
        count = len(infos) - 1
        instruments = list()
        for i in range(count):
            instruments.append(Instrument(infos[i], zones, samples))
        return instruments

    @property
    def name(self):
        return self._name

    @property
    def regions(self):
        return self._regions

class LoopMode(IntEnum):
    NO_LOOP = 0
    CONTINUOUS = 1
    LOOP_UNTIL_NOTE_OFF = 3

class InstrumentRegion(object):

    def __init__(self, instrument, global_zone, local_zone, samples):
        self._gs = array('h', itertools.repeat(0, 61))
        self._gs[_GeneratorType.INITIAL_FILTER_CUTOFF_FREQUENCY] = 13500
        self._gs[_GeneratorType.DELAY_MODULATION_LFO] = -12000
        self._gs[_GeneratorType.DELAY_VIBRATO_LFO] = -12000
        self._gs[_GeneratorType.DELAY_MODULATION_ENVELOPE] = -12000
        self._gs[_GeneratorType.ATTACK_MODULATION_ENVELOPE] = -12000
        self._gs[_GeneratorType.HOLD_MODULATION_ENVELOPE] = -12000
        self._gs[_GeneratorType.DECAY_MODULATION_ENVELOPE] = -12000
        self._gs[_GeneratorType.RELEASE_MODULATION_ENVELOPE] = -12000
        self._gs[_GeneratorType.DELAY_VOLUME_ENVELOPE] = -12000
        self._gs[_GeneratorType.ATTACK_VOLUME_ENVELOPE] = -12000
        self._gs[_GeneratorType.HOLD_VOLUME_ENVELOPE] = -12000
        self._gs[_GeneratorType.DECAY_VOLUME_ENVELOPE] = -12000
        self._gs[_GeneratorType.RELEASE_VOLUME_ENVELOPE] = -12000
        self._gs[_GeneratorType.KEY_RANGE] = 32512
        self._gs[_GeneratorType.VELOCITY_RANGE] = 32512
        self._gs[_GeneratorType.KEY_NUMBER] = -1
        self._gs[_GeneratorType.VELOCITY] = -1
        self._gs[_GeneratorType.SCALE_TUNING] = 100
        self._gs[_GeneratorType.OVERRIDING_ROOT_KEY] = -1
        for generator in global_zone.generators:
            self._set_parameter(generator)
        for generator in local_zone.generators:
            self._set_parameter(generator)
        id = self._gs[_GeneratorType.SAMPLE_ID]
        if not (0 <= id and id < len(samples)):
            raise Exception("The instrument '" + instrument.name + "' contains an invalid sample ID '" + str(id) + "'.")
        self._sample = samples[id]

    @staticmethod
    def _create(instrument, zones, samples):
        if len(zones[0].generators) == 0 or zones[0].generators[-1].generator_type != _GeneratorType.SAMPLE_ID:
            global_zone = zones[0]
            count = len(zones) - 1
            regions = list()
            for i in range(count):
                regions.append(InstrumentRegion(instrument, global_zone, zones[i + 1], samples))
            return regions
        else:
            count = len(zones)
            regions = list()
            for i in range(count):
                regions.append(InstrumentRegion(instrument, _Zone.empty(), zones[i], samples))
            return regions

    def _set_parameter(self, generator):
        index = int(generator.generator_type)
        if 0 <= index and index < len(self._gs):
            self._gs[index] = generator.value

    def contains(self, key, velocity):
        contains_key = self.key_range_start <= key and key <= self.key_range_end
        contains_velocity = self.velocity_range_start <= velocity and velocity <= self.velocity_range_end
        return contains_key and contains_velocity

    @property
    def sample(self):
        return self._sample

    @property
    def sample_start(self):
        return self._sample.start + self.start_address_offset

    @property
    def sample_end(self):
        return self._sample.end + self.end_address_offset

    @property
    def sample_start_loop(self):
        return self._sample.start_loop + self.start_loop_address_offset

    @property
    def sample_end_loop(self):
        return self._sample.end_loop + self.end_loop_address_offset

    @property
    def start_address_offset(self):
        return 32768 * self._gs[_GeneratorType.START_ADDRESS_COARSE_OFFSET] + self._gs[_GeneratorType.START_ADDRESS_OFFSET]

    @property
    def end_address_offset(self):
        return 32768 * self._gs[_GeneratorType.END_ADDRESS_COARSE_OFFSET] + self._gs[_GeneratorType.END_ADDRESS_OFFSET]

    @property
    def start_loop_address_offset(self):
        return 32768 * self._gs[_GeneratorType.START_LOOP_ADDRESS_COARSE_OFFSET] + self._gs[_GeneratorType.START_LOOP_ADDRESS_OFFSET]

    @property
    def end_loop_address_offset(self):
        return 32768 * self._gs[_GeneratorType.END_LOOP_ADDRESS_COARSE_OFFSET] + self._gs[_GeneratorType.END_LOOP_ADDRESS_OFFSET]

    @property
    def modulation_lfo_to_pitch(self):
        return self._gs[_GeneratorType.MODULATION_LFO_TO_PITCH]

    @property
    def vibrato_lfo_to_pitch(self):
        return self._gs[_GeneratorType.VIBRATO_LFO_TO_PITCH]

    @property
    def modulation_envelope_to_pitch(self):
        return self._gs[_GeneratorType.MODULATION_ENVELOPE_TO_PITCH]

    @property
    def initial_filter_cutoff_frequency(self):
        return _SoundFontMath.cents_to_hertz(self._gs[_GeneratorType.INITIAL_FILTER_CUTOFF_FREQUENCY])

    @property
    def initial_filter_q(self):
        return 0.1 * self._gs[_GeneratorType.INITIAL_FILTER_Q]

    @property
    def modulation_lfo_to_filter_cutoff_frequency(self):
        return self._gs[_GeneratorType.MODULATION_LFO_TO_FILTER_CUTOFF_FREQUENCY]

    @property
    def modulation_envelope_to_filter_cutoff_frequency(self):
        return self._gs[_GeneratorType.MODULATION_ENVELOPE_TO_FILTER_CUTOFF_FREQUENCY]

    @property
    def modulation_lfo_to_volume(self):
        return 0.1 * self._gs[_GeneratorType.MODULATION_LFO_TO_VOLUME]

    @property
    def chorus_effects_send(self):
        return 0.1 * self._gs[_GeneratorType.CHORUS_EFFECTS_SEND]

    @property
    def reverb_effects_send(self):
        return 0.1 * self._gs[_GeneratorType.REVERB_EFFECTS_SEND]

    @property
    def pan(self):
        return 0.1 * self._gs[_GeneratorType.PAN]

    @property
    def delay_modulation_lfo(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.DELAY_MODULATION_LFO])

    @property
    def frequency_modulation_lfo(self):
        return _SoundFontMath.cents_to_hertz(self._gs[_GeneratorType.FREQUENCY_MODULATION_LFO])

    @property
    def delay_vibrato_lfo(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.DELAY_VIBRATO_LFO])

    @property
    def frequency_vibrato_lfo(self):
        return _SoundFontMath.cents_to_hertz(self._gs[_GeneratorType.FREQUENCY_VIBRATO_LFO])

    @property
    def delay_modulation_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.DELAY_MODULATION_ENVELOPE])

    @property
    def attack_modulation_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.ATTACK_MODULATION_ENVELOPE])

    @property
    def hold_modulation_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.HOLD_MODULATION_ENVELOPE])

    @property
    def decay_modulation_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.DECAY_MODULATION_ENVELOPE])

    @property
    def sustain_modulation_envelope(self):
        return 0.1 * self._gs[_GeneratorType.SUSTAIN_MODULATION_ENVELOPE]

    @property
    def release_modulation_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.RELEASE_MODULATION_ENVELOPE])

    @property
    def key_number_to_modulation_envelope_hold(self):
        return self._gs[_GeneratorType.KEY_NUMBER_TO_MODULATION_ENVELOPE_HOLD]

    @property
    def key_number_to_modulation_envelope_decay(self):
        return self._gs[_GeneratorType.KEY_NUMBER_TO_MODULATION_ENVELOPE_DECAY]

    @property
    def delay_volume_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.DELAY_VOLUME_ENVELOPE])

    @property
    def attack_volume_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.ATTACK_VOLUME_ENVELOPE])

    @property
    def hold_volume_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.HOLD_VOLUME_ENVELOPE])

    @property
    def decay_volume_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.DECAY_VOLUME_ENVELOPE])

    @property
    def sustain_volume_envelope(self):
        return 0.1 * self._gs[_GeneratorType.SUSTAIN_VOLUME_ENVELOPE]

    @property
    def release_volume_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self._gs[_GeneratorType.RELEASE_VOLUME_ENVELOPE])

    @property
    def key_number_to_volume_envelope_hold(self):
        return self._gs[_GeneratorType.KEY_NUMBER_TO_VOLUME_ENVELOPE_HOLD]

    @property
    def key_number_to_volume_envelope_decay(self):
        return self._gs[_GeneratorType.KEY_NUMBER_TO_VOLUME_ENVELOPE_DECAY]

    @property
    def key_range_start(self):
        return self._gs[_GeneratorType.KEY_RANGE] & 255

    @property
    def key_range_end(self):
        return self._gs[_GeneratorType.KEY_RANGE] >> 8 & 255

    @property
    def velocity_range_start(self):
        return self._gs[_GeneratorType.VELOCITY_RANGE] & 255

    @property
    def velocity_range_end(self):
        return self._gs[_GeneratorType.VELOCITY_RANGE] >> 8 & 255

    @property
    def initial_attenuation(self):
        return 0.1 * self._gs[_GeneratorType.INITIAL_ATTENUATION]

    @property
    def coarse_tune(self):
        return self._gs[_GeneratorType.COARSE_TUNE]

    @property
    def fine_tune(self):
        return self._gs[_GeneratorType.FINE_TUNE] + self._sample.pitch_correction

    @property
    def sample_modes(self):
        return LoopMode(self._gs[_GeneratorType.SAMPLE_MODES]) if self._gs[_GeneratorType.SAMPLE_MODES] != 2 else LoopMode.NO_LOOP

    @property
    def scale_tuning(self):
        return self._gs[_GeneratorType.SCALE_TUNING]

    @property
    def exclusive_class(self):
        return self._gs[_GeneratorType.EXCLUSIVE_CLASS]

    @property
    def root_key(self):
        return self._gs[_GeneratorType.OVERRIDING_ROOT_KEY] if self._gs[_GeneratorType.OVERRIDING_ROOT_KEY] != -1 else self._sample.original_pitch

class Preset(object):

    def __init__(self, info, zones, instruments):
        self._name = info.name
        self._patch_number = info.patch_number
        self._bank_number = info.bank_number
        self._library = info.library
        self._genre = info.genre
        self._morphology = info.morphology
        zone_count = info.zone_end_index - info.zone_start_index + 1
        if zone_count <= 0:
            raise Exception("The preset '" + info.name + "' has no zone.")
        zone_span = zones[info.zone_start_index:info.zone_start_index + zone_count]
        self._regions = PresetRegion._create(self, zone_span, instruments)

    @staticmethod
    def _create(infos, zones, instruments):
        if len(infos) <= 1:
            raise Exception('No valid preset was found.')
        count = len(infos) - 1
        presets = list()
        for i in range(count):
            presets.append(Preset(infos[i], zones, instruments))
        return presets

    @property
    def name(self):
        return self._name

    @property
    def patch_number(self):
        return self._patch_number

    @property
    def bank_number(self):
        return self._bank_number

    @property
    def library(self):
        return self._library

    @property
    def genre(self):
        return self._genre

    @property
    def morphology(self):
        return self._morphology

    @property
    def regions(self):
        return self._regions

class PresetRegion(object):

    def __init__(self, preset, global_zone, local_zone, instruments):
        self._gs = array('h', itertools.repeat(0, 61))
        self._gs[_GeneratorType.KEY_RANGE] = 32512
        self._gs[_GeneratorType.VELOCITY_RANGE] = 32512
        for generator in global_zone.generators:
            self._set_parameter(generator)
        for generator in local_zone.generators:
            self._set_parameter(generator)
        id = self._gs[_GeneratorType.INSTRUMENT]
        if not (0 <= id and id < len(instruments)):
            raise Exception("The preset '" + preset.name + "' contains an invalid instrument ID '" + str(id) + "'.")
        self._instrument = instruments[id]

    @staticmethod
    def _create(preset, zones, instruments):
        if len(zones[0].generators) == 0 or zones[0].generators[-1].generator_type != _GeneratorType.INSTRUMENT:
            global_zone = zones[0]
            count = len(zones) - 1
            regions = list()
            for i in range(count):
                regions.append(PresetRegion(preset, global_zone, zones[i + 1], instruments))
            return regions
        else:
            count = len(zones)
            regions = list()
            for i in range(count):
                regions.append(PresetRegion(preset, _Zone.empty(), zones[i], instruments))
            return regions

    def _set_parameter(self, generator):
        index = int(generator.generator_type)
        if 0 <= index and index < len(self._gs):
            self._gs[index] = generator.value

    def contains(self, key, velocity):
        contains_key = self.key_range_start <= key and key <= self.key_range_end
        contains_velocity = self.velocity_range_start <= velocity and velocity <= self.velocity_range_end
        return contains_key and contains_velocity

    @property
    def instrument(self):
        return self._instrument

    @property
    def modulation_lfo_to_pitch(self):
        return self._gs[_GeneratorType.MODULATION_LFO_TO_PITCH]

    @property
    def vibrato_lfo_to_pitch(self):
        return self._gs[_GeneratorType.VIBRATO_LFO_TO_PITCH]

    @property
    def modulation_envelope_to_pitch(self):
        return self._gs[_GeneratorType.MODULATION_ENVELOPE_TO_PITCH]

    @property
    def initial_filter_cutoff_frequency(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.INITIAL_FILTER_CUTOFF_FREQUENCY])

    @property
    def initial_filter_q(self):
        return 0.1 * self._gs[_GeneratorType.INITIAL_FILTER_Q]

    @property
    def modulation_lfo_to_filter_cutoff_frequency(self):
        return self._gs[_GeneratorType.MODULATION_LFO_TO_FILTER_CUTOFF_FREQUENCY]

    @property
    def modulation_envelope_to_filter_cutoff_frequency(self):
        return self._gs[_GeneratorType.MODULATION_ENVELOPE_TO_FILTER_CUTOFF_FREQUENCY]

    @property
    def modulation_lfo_to_volume(self):
        return 0.1 * self._gs[_GeneratorType.MODULATION_LFO_TO_VOLUME]

    @property
    def chorus_effects_send(self):
        return 0.1 * self._gs[_GeneratorType.CHORUS_EFFECTS_SEND]

    @property
    def reverb_effects_send(self):
        return 0.1 * self._gs[_GeneratorType.REVERB_EFFECTS_SEND]

    @property
    def pan(self):
        return 0.1 * self._gs[_GeneratorType.PAN]

    @property
    def delay_modulation_lfo(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.DELAY_MODULATION_LFO])

    @property
    def frequency_modulation_lfo(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.FREQUENCY_MODULATION_LFO])

    @property
    def delay_vibrato_lfo(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.DELAY_VIBRATO_LFO])

    @property
    def frequency_vibrato_lfo(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.FREQUENCY_VIBRATO_LFO])

    @property
    def delay_modulation_envelope(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.DELAY_MODULATION_ENVELOPE])

    @property
    def attack_modulation_envelope(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.ATTACK_MODULATION_ENVELOPE])

    @property
    def hold_modulation_envelope(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.HOLD_MODULATION_ENVELOPE])

    @property
    def decay_modulation_envelope(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.DECAY_MODULATION_ENVELOPE])

    @property
    def sustain_modulation_envelope(self):
        return 0.1 * self._gs[_GeneratorType.SUSTAIN_MODULATION_ENVELOPE]

    @property
    def release_modulation_envelope(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.RELEASE_MODULATION_ENVELOPE])

    @property
    def key_number_to_modulation_envelope_hold(self):
        return self._gs[_GeneratorType.KEY_NUMBER_TO_MODULATION_ENVELOPE_HOLD]

    @property
    def key_number_to_modulation_envelope_decay(self):
        return self._gs[_GeneratorType.KEY_NUMBER_TO_MODULATION_ENVELOPE_DECAY]

    @property
    def delay_volume_envelope(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.DELAY_VOLUME_ENVELOPE])

    @property
    def attack_volume_envelope(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.ATTACK_VOLUME_ENVELOPE])

    @property
    def hold_volume_envelope(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.HOLD_VOLUME_ENVELOPE])

    @property
    def decay_volume_envelope(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.DECAY_VOLUME_ENVELOPE])

    @property
    def sustain_volume_envelope(self):
        return 0.1 * self._gs[_GeneratorType.SUSTAIN_VOLUME_ENVELOPE]

    @property
    def release_volume_envelope(self):
        return _SoundFontMath.cents_to_multiplying_factor(self._gs[_GeneratorType.RELEASE_VOLUME_ENVELOPE])

    @property
    def key_number_to_volume_envelope_hold(self):
        return self._gs[_GeneratorType.KEY_NUMBER_TO_VOLUME_ENVELOPE_HOLD]

    @property
    def key_number_to_volume_envelope_decay(self):
        return self._gs[_GeneratorType.KEY_NUMBER_TO_VOLUME_ENVELOPE_DECAY]

    @property
    def key_range_start(self):
        return self._gs[_GeneratorType.KEY_RANGE] & 255

    @property
    def key_range_end(self):
        return self._gs[_GeneratorType.KEY_RANGE] >> 8 & 255

    @property
    def velocity_range_start(self):
        return self._gs[_GeneratorType.VELOCITY_RANGE] & 255

    @property
    def velocity_range_end(self):
        return self._gs[_GeneratorType.VELOCITY_RANGE] >> 8 & 255

    @property
    def initial_attenuation(self):
        return 0.1 * self._gs[_GeneratorType.INITIAL_ATTENUATION]

    @property
    def coarse_tune(self):
        return self._gs[_GeneratorType.COARSE_TUNE]

    @property
    def fine_tune(self):
        return self._gs[_GeneratorType.FINE_TUNE]

    @property
    def scale_tuning(self):
        return self._gs[_GeneratorType.SCALE_TUNING]

class _SoundFontParameters(object):

    def __init__(self, reader):
        chunk_id = _BinaryReaderEx.read_four_cc(reader)
        if chunk_id != 'LIST':
            raise Exception('The LIST chunk was not found.')
        end = _BinaryReaderEx.read_int32(reader)
        end += reader.tell()
        list_type = _BinaryReaderEx.read_four_cc(reader)
        if list_type != 'pdta':
            raise Exception("The type of the LIST chunk must be 'pdta', but was '" + list_type + "'.")
        preset_infos = None
        preset_bag = None
        preset_generators = None
        instrument_infos = None
        instrument_bag = None
        instrument_generators = None
        sample_headers = None
        while reader.tell() < end:
            id = _BinaryReaderEx.read_four_cc(reader)
            size = _BinaryReaderEx.read_uint32(reader)
            _match_value_3 = id
            if _match_value_3 == 'phdr':
                preset_infos = _PresetInfo.read_from_chunk(reader, size)
            elif _match_value_3 == 'pbag':
                preset_bag = _ZoneInfo.read_from_chunk(reader, size)
            elif _match_value_3 == 'pmod':
                _Modulator.discard_data(reader, size)
            elif _match_value_3 == 'pgen':
                preset_generators = _Generator.read_from_chunk(reader, size)
            elif _match_value_3 == 'inst':
                instrument_infos = _InstrumentInfo.read_from_chunk(reader, size)
            elif _match_value_3 == 'ibag':
                instrument_bag = _ZoneInfo.read_from_chunk(reader, size)
            elif _match_value_3 == 'imod':
                _Modulator.discard_data(reader, size)
            elif _match_value_3 == 'igen':
                instrument_generators = _Generator.read_from_chunk(reader, size)
            elif _match_value_3 == 'shdr':
                sample_headers = SampleHeader._read_from_chunk(reader, size)
            else:
                raise Exception("The INFO list contains an unknown ID '" + id + "'.")
        if preset_infos is None:
            raise Exception('The PHDR sub-chunk was not found.')
        if preset_bag is None:
            raise Exception('The PBAG sub-chunk was not found.')
        if preset_generators is None:
            raise Exception('The PGEN sub-chunk was not found.')
        if instrument_infos is None:
            raise Exception('The INST sub-chunk was not found.')
        if instrument_bag is None:
            raise Exception('The IBAG sub-chunk was not found.')
        if instrument_generators is None:
            raise Exception('The IGEN sub-chunk was not found.')
        if sample_headers is None:
            raise Exception('The SHDR sub-chunk was not found.')
        self._sample_headers = sample_headers
        instrument_zones = _Zone.create(instrument_bag, instrument_generators)
        self._instruments = Instrument._create(instrument_infos, instrument_zones, sample_headers)
        preset_zones = _Zone.create(preset_bag, preset_generators)
        self._presets = Preset._create(preset_infos, preset_zones, self._instruments)

    @property
    def sample_headers(self):
        return self._sample_headers

    @property
    def presets(self):
        return self._presets

    @property
    def instruments(self):
        return self._instruments

class SoundFont(object):

    def __init__(self, reader):
        chunk_id = _BinaryReaderEx.read_four_cc(reader)
        if chunk_id != 'RIFF':
            raise Exception('The RIFF chunk was not found.')
        _BinaryReaderEx.read_uint32(reader)
        form_type = _BinaryReaderEx.read_four_cc(reader)
        if form_type != 'sfbk':
            raise Exception("The type of the RIFF chunk must be 'sfbk', but was '" + form_type + "'.")
        self._info = SoundFontInfo(reader)
        sample_data = _SoundFontSampleData(reader)
        self._bits_per_sample = sample_data.bits_per_sample
        self._wave_data = sample_data.samples
        parameters = _SoundFontParameters(reader)
        self._sample_headers = parameters.sample_headers
        self._presets = parameters.presets
        self._instruments = parameters.instruments

    @classmethod
    def from_file(cls, file_path):
        with open(file_path, 'rb') as f:
            return cls(f)

    @property
    def info(self):
        return self._info

    @property
    def wave_data(self):
        return self._wave_data

    @property
    def sample_headers(self):
        return self._sample_headers

    @property
    def presets(self):
        return self._presets

    @property
    def instruments(self):
        return self._instruments

class _RegionPair(object):

    def __init__(self, preset, instrument):
        self._preset = preset
        self._instrument = instrument

    def get_value(self, generator_type):
        return self._preset._gs[generator_type] + self._instrument._gs[generator_type]

    @property
    def preset(self):
        return self._preset

    @property
    def instrument(self):
        return self._instrument

    @property
    def sample_start(self):
        return self._instrument.sample_start

    @property
    def sample_end(self):
        return self._instrument.sample_end

    @property
    def sample_start_loop(self):
        return self._instrument.sample_start_loop

    @property
    def sample_end_loop(self):
        return self._instrument.sample_end_loop

    @property
    def start_address_offset(self):
        return self._instrument.start_address_offset

    @property
    def end_address_offset(self):
        return self._instrument.end_address_offset

    @property
    def start_loop_address_offset(self):
        return self._instrument.start_loop_address_offset

    @property
    def end_loop_address_offset(self):
        return self._instrument.end_loop_address_offset

    @property
    def modulation_lfo_to_pitch(self):
        return self.get_value(_GeneratorType.MODULATION_LFO_TO_PITCH)

    @property
    def vibrato_lfo_to_pitch(self):
        return self.get_value(_GeneratorType.VIBRATO_LFO_TO_PITCH)

    @property
    def modulation_envelope_to_pitch(self):
        return self.get_value(_GeneratorType.MODULATION_ENVELOPE_TO_PITCH)

    @property
    def initial_filter_cutoff_frequency(self):
        return _SoundFontMath.cents_to_hertz(self.get_value(_GeneratorType.INITIAL_FILTER_CUTOFF_FREQUENCY))

    @property
    def initial_filter_q(self):
        return 0.1 * self.get_value(_GeneratorType.INITIAL_FILTER_Q)

    @property
    def modulation_lfo_to_filter_cutoff_frequency(self):
        return self.get_value(_GeneratorType.MODULATION_LFO_TO_FILTER_CUTOFF_FREQUENCY)

    @property
    def modulation_envelope_to_filter_cutoff_frequency(self):
        return self.get_value(_GeneratorType.MODULATION_ENVELOPE_TO_FILTER_CUTOFF_FREQUENCY)

    @property
    def modulation_lfo_to_volume(self):
        return 0.1 * self.get_value(_GeneratorType.MODULATION_LFO_TO_VOLUME)

    @property
    def chorus_effects_send(self):
        return 0.1 * self.get_value(_GeneratorType.CHORUS_EFFECTS_SEND)

    @property
    def reverb_effects_send(self):
        return 0.1 * self.get_value(_GeneratorType.REVERB_EFFECTS_SEND)

    @property
    def pan(self):
        return 0.1 * self.get_value(_GeneratorType.PAN)

    @property
    def delay_modulation_lfo(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.DELAY_MODULATION_LFO))

    @property
    def frequency_modulation_lfo(self):
        return _SoundFontMath.cents_to_hertz(self.get_value(_GeneratorType.FREQUENCY_MODULATION_LFO))

    @property
    def delay_vibrato_lfo(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.DELAY_VIBRATO_LFO))

    @property
    def frequency_vibrato_lfo(self):
        return _SoundFontMath.cents_to_hertz(self.get_value(_GeneratorType.FREQUENCY_VIBRATO_LFO))

    @property
    def delay_modulation_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.DELAY_MODULATION_ENVELOPE))

    @property
    def attack_modulation_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.ATTACK_MODULATION_ENVELOPE))

    @property
    def hold_modulation_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.HOLD_MODULATION_ENVELOPE))

    @property
    def decay_modulation_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.DECAY_MODULATION_ENVELOPE))

    @property
    def sustain_modulation_envelope(self):
        return 0.1 * self.get_value(_GeneratorType.SUSTAIN_MODULATION_ENVELOPE)

    @property
    def release_modulation_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.RELEASE_MODULATION_ENVELOPE))

    @property
    def key_number_to_modulation_envelope_hold(self):
        return self.get_value(_GeneratorType.KEY_NUMBER_TO_MODULATION_ENVELOPE_HOLD)

    @property
    def key_number_to_modulation_envelope_decay(self):
        return self.get_value(_GeneratorType.KEY_NUMBER_TO_MODULATION_ENVELOPE_DECAY)

    @property
    def delay_volume_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.DELAY_VOLUME_ENVELOPE))

    @property
    def attack_volume_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.ATTACK_VOLUME_ENVELOPE))

    @property
    def hold_volume_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.HOLD_VOLUME_ENVELOPE))

    @property
    def decay_volume_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.DECAY_VOLUME_ENVELOPE))

    @property
    def sustain_volume_envelope(self):
        return 0.1 * self.get_value(_GeneratorType.SUSTAIN_VOLUME_ENVELOPE)

    @property
    def release_volume_envelope(self):
        return _SoundFontMath.timecents_to_seconds(self.get_value(_GeneratorType.RELEASE_VOLUME_ENVELOPE))

    @property
    def key_number_to_volume_envelope_hold(self):
        return self.get_value(_GeneratorType.KEY_NUMBER_TO_VOLUME_ENVELOPE_HOLD)

    @property
    def key_number_to_volume_envelope_decay(self):
        return self.get_value(_GeneratorType.KEY_NUMBER_TO_VOLUME_ENVELOPE_DECAY)

    @property
    def initial_attenuation(self):
        return 0.1 * self.get_value(_GeneratorType.INITIAL_ATTENUATION)

    @property
    def coarse_tune(self):
        return self.get_value(_GeneratorType.COARSE_TUNE)

    @property
    def fine_tune(self):
        return self.get_value(_GeneratorType.FINE_TUNE) + self._instrument.sample.pitch_correction

    @property
    def sample_modes(self):
        return self._instrument.sample_modes

    @property
    def scale_tuning(self):
        return self.get_value(_GeneratorType.SCALE_TUNING)

    @property
    def exclusive_class(self):
        return self._instrument.exclusive_class

    @property
    def root_key(self):
        return self._instrument.root_key

class _Oscillator(object):

    def __init__(self, synthesizer):
        self._synthesizer = synthesizer

    def start(self, data, loop_mode, sample_rate, start, end, start_loop, end_loop, root_key, coarse_tune, fine_tune, scale_tuning):
        self._data = data
        self._loop_mode = loop_mode
        self._sample_rate = sample_rate
        self._start = start
        self._end = end
        self._start_loop = start_loop
        self._end_loop = end_loop
        self._root_key = root_key
        self._tune = coarse_tune + 0.01 * fine_tune
        self._pitch_change_scale = 0.01 * scale_tuning
        self._sample_rate_ratio = sample_rate / self._synthesizer.sample_rate
        if loop_mode == LoopMode.NO_LOOP:
            self._looping = False
        else:
            self._looping = True
        self._position = start

    def release(self):
        if self._loop_mode == LoopMode.LOOP_UNTIL_NOTE_OFF:
            self._looping = False

    def process(self, block, pitch):
        pitch_change = self._pitch_change_scale * (pitch - self._root_key) + self._tune
        pitch_ratio = self._sample_rate_ratio * math.pow(2.0, pitch_change / 12.0)
        return self.fill_block(block, pitch_ratio)

    def fill_block(self, block, pitch_ratio):
        if self._looping:
            return self.fill_block_continuous(block, pitch_ratio)
        else:
            return self.fill_block_no_loop(block, pitch_ratio)

    def fill_block_no_loop(self, block, pitch_ratio):
        for t in range(len(block)):
            index = int(self._position)
            if index >= self._end:
                if t > 0:
                    for u in range(t, len(block)):
                        block[u] = 0
                    return True
                else:
                    return False
            x1 = self._data[index]
            x2 = self._data[index + 1]
            a = self._position - index
            block[t] = x1 + a * (x2 - x1)
            self._position += pitch_ratio
        return True

    def fill_block_continuous(self, block, pitch_ratio):
        end_loop_position = float(self._end_loop)
        loop_length = self._end_loop - self._start_loop
        for t in range(len(block)):
            if self._position >= end_loop_position:
                self._position -= loop_length
            index1 = int(self._position)
            index2 = index1 + 1
            if index2 >= self._end_loop:
                index2 -= loop_length
            x1 = self._data[index1]
            x2 = self._data[index2]
            a = self._position - index1
            block[t] = x1 + a * (x2 - x1)
            self._position += pitch_ratio
        return True

class _EnvelopeStage(IntEnum):
    DELAY = 0
    ATTACK = 1
    HOLD = 2
    DECAY = 3
    RELEASE = 4

class _VolumeEnvelope(object):

    def __init__(self, synthesizer):
        self._synthesizer = synthesizer

    def start(self, delay, attack, hold, decay, sustain, release):
        self._attack_slope = 1 / attack
        self._decay_slope = -9.226 / decay
        self._release_slope = -9.226 / release
        self._attack_start_time = delay
        self._hold_start_time = self._attack_start_time + attack
        self._decay_start_time = self._hold_start_time + hold
        self._release_start_time = 0
        self._sustain_level = _SoundFontMath.clamp(sustain, 0, 1)
        self._release_level = 0
        self._processed_sample_count = 0
        self._stage = _EnvelopeStage.DELAY
        self._value = 0
        self.process(0)

    def release(self):
        self._stage = _EnvelopeStage.RELEASE
        self._release_start_time = float(self._processed_sample_count) / self._synthesizer.sample_rate
        self._release_level = self._value

    def process(self, sample_count):
        self._processed_sample_count += sample_count
        current_time = float(self._processed_sample_count) / self._synthesizer.sample_rate
        while self._stage <= _EnvelopeStage.HOLD:
            _match_value_4 = self._stage
            if _match_value_4 == _EnvelopeStage.DELAY:
                end_time = self._attack_start_time
            elif _match_value_4 == _EnvelopeStage.ATTACK:
                end_time = self._hold_start_time
            elif _match_value_4 == _EnvelopeStage.HOLD:
                end_time = self._decay_start_time
            else:
                raise Exception('Invalid envelope stage.')
            if current_time < end_time:
                break
            else:
                self._stage = _EnvelopeStage(self._stage.value + 1)
        _match_value_5 = self._stage
        if _match_value_5 == _EnvelopeStage.DELAY:
            self._value = 0
            self._priority = 4 + self._value
            return True
        elif _match_value_5 == _EnvelopeStage.ATTACK:
            self._value = self._attack_slope * (current_time - self._attack_start_time)
            self._priority = 3 + self._value
            return True
        elif _match_value_5 == _EnvelopeStage.HOLD:
            self._value = 1
            self._priority = 2 + self._value
            return True
        elif _match_value_5 == _EnvelopeStage.DECAY:
            self._value = max(_SoundFontMath.exp_cutoff(self._decay_slope * (current_time - self._decay_start_time)), self._sustain_level)
            self._priority = 1 + self._value
            return self._value > _SoundFontMath.non_audible()
        elif _match_value_5 == _EnvelopeStage.RELEASE:
            self._value = self._release_level * _SoundFontMath.exp_cutoff(self._release_slope * (current_time - self._release_start_time))
            self._priority = self._value
            return self._value > _SoundFontMath.non_audible()

    @property
    def value(self):
        return self._value

    @property
    def priority(self):
        return self._priority

class _ModulationEnvelope(object):

    def __init__(self, synthesizer):
        self._synthesizer = synthesizer

    def start(self, delay, attack, hold, decay, sustain, release):
        self._attack_slope = 1 / attack
        self._decay_slope = 1 / decay
        self._release_slope = 1 / release
        self._attack_start_time = delay
        self._hold_start_time = self._attack_start_time + attack
        self._decay_start_time = self._hold_start_time + hold
        self._decay_end_time = self._decay_start_time + decay
        self._release_end_time = release
        self._sustain_level = _SoundFontMath.clamp(sustain, 0, 1)
        self._release_level = 0
        self._processed_sample_count = 0
        self._stage = _EnvelopeStage.DELAY
        self._value = 0
        self.process(0)

    def release(self):
        self._stage = _EnvelopeStage.RELEASE
        self._release_end_time += float(self._processed_sample_count) / self._synthesizer.sample_rate
        self._release_level = self._value

    def process(self, sample_count):
        self._processed_sample_count += sample_count
        current_time = float(self._processed_sample_count) / self._synthesizer.sample_rate
        while self._stage <= _EnvelopeStage.HOLD:
            _match_value_6 = self._stage
            if _match_value_6 == _EnvelopeStage.DELAY:
                end_time = self._attack_start_time
            elif _match_value_6 == _EnvelopeStage.ATTACK:
                end_time = self._hold_start_time
            elif _match_value_6 == _EnvelopeStage.HOLD:
                end_time = self._decay_start_time
            else:
                raise Exception('Invalid envelope stage.')
            if current_time < end_time:
                break
            else:
                self._stage = _EnvelopeStage(self._stage.value + 1)
        _match_value_7 = self._stage
        if _match_value_7 == _EnvelopeStage.DELAY:
            self._value = 0
            return True
        elif _match_value_7 == _EnvelopeStage.ATTACK:
            self._value = self._attack_slope * (current_time - self._attack_start_time)
            return True
        elif _match_value_7 == _EnvelopeStage.HOLD:
            self._value = 1
            return True
        elif _match_value_7 == _EnvelopeStage.DECAY:
            self._value = max(self._decay_slope * (self._decay_end_time - current_time), self._sustain_level)
            return self._value > _SoundFontMath.non_audible()
        elif _match_value_7 == _EnvelopeStage.RELEASE:
            self._value = max(self._release_level * self._release_slope * (self._release_end_time - current_time), 0)
            return self._value > _SoundFontMath.non_audible()

    @property
    def value(self):
        return self._value

class _Lfo(object):

    def __init__(self, synthesizer):
        self._synthesizer = synthesizer

    def start(self, delay, frequency):
        if frequency > 0.001:
            self._active = True
            self._delay = delay
            self._period = 1.0 / frequency
            self._processed_sample_count = 0
            self._value = 0
        else:
            self._active = False
            self._value = 0

    def process(self):
        if not self._active:
            return
        self._processed_sample_count += self._synthesizer.block_size
        current_time = float(self._processed_sample_count) / self._synthesizer.sample_rate
        if current_time < self._delay:
            self._value = 0
        else:
            phase = (current_time - self._delay) % self._period / self._period
            if phase < 0.25:
                self._value = 4 * phase
            elif phase < 0.75:
                self._value = 4 * (0.5 - phase)
            else:
                self._value = 4 * (phase - 1.0)

    @property
    def value(self):
        return self._value

class _RegionEx(object):

    @staticmethod
    def start_oscillator(oscillator, data, region):
        sample_rate = region.instrument.sample.sample_rate
        loop_mode = region.sample_modes
        start = region.sample_start
        end = region.sample_end
        start_loop = region.sample_start_loop
        end_Loop = region.sample_end_loop
        root_key = region.root_key
        coarse_tune = region.coarse_tune
        fine_tune = region.fine_tune
        scale_tuning = region.scale_tuning
        oscillator.start(data, loop_mode, sample_rate, start, end, start_loop, end_Loop, root_key, coarse_tune, fine_tune, scale_tuning)

    @staticmethod
    def start_volume_envelope(envelope, region, key, velocity):
        delay = region.delay_volume_envelope
        attack = region.attack_volume_envelope
        hold = region.hold_volume_envelope * _SoundFontMath.key_number_to_multiplying_factor(region.key_number_to_volume_envelope_hold, key)
        decay = region.decay_volume_envelope * _SoundFontMath.key_number_to_multiplying_factor(region.key_number_to_volume_envelope_decay, key)
        sustain = _SoundFontMath.decibels_to_linear(-region.sustain_volume_envelope)
        release = max(region.release_volume_envelope, 0.01)
        envelope.start(delay, attack, hold, decay, sustain, release)

    @staticmethod
    def start_modulation_envelope(envelope, region, key, velocity):
        delay = region.delay_modulation_envelope
        attack = region.attack_modulation_envelope * ((145 - velocity) / 144.0)
        hold = region.hold_modulation_envelope * _SoundFontMath.key_number_to_multiplying_factor(region.key_number_to_modulation_envelope_hold, key)
        decay = region.decay_modulation_envelope * _SoundFontMath.key_number_to_multiplying_factor(region.key_number_to_modulation_envelope_decay, key)
        sustain = 1.0 - region.sustain_modulation_envelope / 100.0
        release = region.release_modulation_envelope
        envelope.start(delay, attack, hold, decay, sustain, release)

    @staticmethod
    def start_vibrato(lfo, region, key, velocity):
        lfo.start(region.delay_vibrato_lfo, region.frequency_vibrato_lfo)

    @staticmethod
    def start_modulation(lfo, region, key, velocity):
        lfo.start(region.delay_modulation_lfo, region.frequency_modulation_lfo)

class _BiQuadFilter(object):

    def __init__(self, synthesizer):
        self._synthesizer = synthesizer
        self._resonance_peak_offset = 1.0 - 1.0 / math.sqrt(2.0)

    def clear_buffer(self):
        self._x1 = 0
        self._x2 = 0
        self._y1 = 0
        self._y2 = 0

    def set_low_pass_filter(self, cutoff_frequency, resonance):
        if cutoff_frequency < 0.499 * self._synthesizer.sample_rate:
            self._active = True
            q = resonance - self._resonance_peak_offset / (1 + 6 * (resonance - 1))
            w = 2 * math.pi * cutoff_frequency / self._synthesizer.sample_rate
            cosw = math.cos(w)
            alpha = math.sin(w) / (2 * q)
            b0 = (1 - cosw) / 2
            b1 = 1 - cosw
            b2 = (1 - cosw) / 2
            a0 = 1 + alpha
            a1 = -2 * cosw
            a2 = 1 - alpha
            self.set_coefficients(a0, a1, a2, b0, b1, b2)
        else:
            self._active = False

    def process(self, block):
        if self._active:
            for t in range(len(block)):
                input = block[t]
                output = self._a0 * input + self._a1 * self._x1 + self._a2 * self._x2 - self._a3 * self._y1 - self._a4 * self._y2
                self._x2 = self._x1
                self._x1 = input
                self._y2 = self._y1
                self._y1 = output
                block[t] = output
        else:
            self._x2 = block[len(block) - 2]
            self._x1 = block[len(block) - 1]
            self._y2 = self._x2
            self._y1 = self._x1

    def set_coefficients(self, a0, a1, a2, b0, b1, b2):
        self._a0 = b0 / a0
        self._a1 = b1 / a0
        self._a2 = b2 / a0
        self._a3 = a1 / a0
        self._a4 = a2 / a0

class _Channel(object):

    def __init__(self, synthesizer, is_percussion_channel):
        self._synthesizer = synthesizer
        self._is_percussion_channel = is_percussion_channel
        self.reset()

    def reset(self):
        self._bank_number = 128 if self._is_percussion_channel else 0
        self._patch_number = 0
        self._modulation = 0
        self._volume = 100 << 7
        self._pan = 64 << 7
        self._expression = 127 << 7
        self._hold_pedal = False
        self._reverb_send = 40
        self._chorus_send = 0
        self._rpn = -1
        self._pitch_bend_range = 2 << 7
        self._coarse_tune = 0
        self._fine_tune = 8192
        self._pitch_bend = 0

    def reset_all_controllers(self):
        self._modulation = 0
        self._expression = 127 << 7
        self._hold_pedal = False
        self._rpn = -1
        self._pitch_bend = 0

    def set_bank(self, value):
        self._bank_number = value
        if self._is_percussion_channel:
            self._bank_number += 128

    def set_patch(self, value):
        self._patch_number = value

    def set_modulation_coarse(self, value):
        self._modulation = self._modulation & 127 | value << 7

    def set_modulation_fine(self, value):
        self._modulation = self._modulation & 65408 | value

    def set_volume_coarse(self, value):
        self._volume = self._volume & 127 | value << 7

    def set_volume_fine(self, value):
        self._volume = self._volume & 65408 | value

    def set_pan_coarse(self, value):
        self._pan = self._pan & 127 | value << 7

    def set_pan_fine(self, value):
        self._pan = self._pan & 65408 | value

    def set_expression_coarse(self, value):
        self._expression = self._expression & 127 | value << 7

    def set_expression_fine(self, value):
        self._expression = self._expression & 65408 | value

    def set_hold_pedal(self, value):
        self._hold_pedal = value >= 64

    def set_reverb_send(self, value):
        self._reverb_send = value

    def set_chorus_send(self, value):
        self._chorus_send = value

    def set_rpn_coarse(self, value):
        self._rpn = self._rpn & 127 | value << 7

    def set_rpn_fine(self, value):
        self._vrpn = self._rpn & 65408 | value

    def data_entry_coarse(self, value):
        _match_value_8 = self._rpn
        if _match_value_8 == 0:
            self._pitch_bend_range = self._pitch_bend_range & 127 | value << 7
        elif _match_value_8 == 1:
            self._fine_tune = self._fine_tune & 127 | value << 7
        elif _match_value_8 == 2:
            self._coarse_tune = value - 64
        else:
            pass

    def data_entry_fine(self, value):
        _match_value_9 = self._rpn
        if _match_value_9 == 0:
            self._pitch_bend_range = self._pitch_bend_range & 65408 | value
        elif _match_value_9 == 1:
            self._fine_tune = self._fine_tune & 65408 | value
        else:
            pass

    def set_pitch_bend(self, value1, value2):
        self._pitch_bend = 1.0 / 8192.0 * ((value1 | value2 << 7) - 8192)

    @property
    def is_percussion_channel(self):
        return self._is_percussion_channel

    @property
    def bank_number(self):
        return self._bank_number

    @property
    def patch_number(self):
        return self._patch_number

    @property
    def modulation(self):
        return 50.0 / 16383.0 * self._modulation

    @property
    def volume(self):
        return 1.0 / 16383.0 * self._volume

    @property
    def pan(self):
        return 100.0 / 16383.0 * self._pan - 50.0

    @property
    def expression(self):
        return 1.0 / 16383.0 * self._expression

    @property
    def hold_pedal(self):
        return self._hold_pedal

    @property
    def reverb_send(self):
        return 1.0 / 127.0 * self._reverb_send

    @property
    def chorus_send(self):
        return 1.0 / 127.0 * self._chorus_send

    @property
    def pitch_bend_range(self):
        return (self._pitch_bend_range >> 7) + 0.01 * (self._pitch_bend_range & 127)

    @property
    def tune(self):
        return self._coarse_tune + 1.0 / 8192.0 * (self._fine_tune - 8192)

    @property
    def pitch_bend(self):
        return self.pitch_bend_range * self._pitch_bend

class _VoiceState(IntEnum):
    PLAYING = 0
    RELEASE_REQUESTED = 1
    RELEASED = 2

class _Voice(object):

    def __init__(self, synthesizer):
        self._synthesizer = synthesizer
        self._vol_env = _VolumeEnvelope(synthesizer)
        self._mod_env = _ModulationEnvelope(synthesizer)
        self._vib_lfo = _Lfo(synthesizer)
        self._mod_lfo = _Lfo(synthesizer)
        self._oscillator = _Oscillator(synthesizer)
        self._filter = _BiQuadFilter(synthesizer)
        self._block = create_buffer(synthesizer.block_size)
        self._current_mix_gain_left = 0
        self._current_mix_gain_right = 0
        self._current_reverb_send = 0
        self._current_chorus_send = 0

    def start(self, region, channel, key, velocity):
        self._exclusive_class = region.exclusive_class
        self._channel = channel
        self._key = key
        self._velocity = velocity
        if velocity > 0:
            sample_attenuation = 0.4 * region.initial_attenuation
            filter_attenuation = 0.5 * region.initial_filter_q
            decibels = 2 * _SoundFontMath.linear_to_decibels(velocity / 127.0) - sample_attenuation - filter_attenuation
            self._note_gain = _SoundFontMath.decibels_to_linear(decibels)
        else:
            self._note_gain = 0
        self._cutoff = region.initial_filter_cutoff_frequency
        self._resonance = _SoundFontMath.decibels_to_linear(region.initial_filter_q)
        self._vib_lfo_to_pitch = 0.01 * region.vibrato_lfo_to_pitch
        self._mod_lfo_to_pitch = 0.01 * region.modulation_lfo_to_pitch
        self._mod_env_to_pitch = 0.01 * region.modulation_envelope_to_pitch
        self._mod_lfo_to_cutoff = region.modulation_lfo_to_filter_cutoff_frequency
        self._mod_env_to_cutoff = region.modulation_envelope_to_filter_cutoff_frequency
        self._dynamic_cutoff = self._mod_lfo_to_cutoff != 0 or self._mod_env_to_cutoff != 0
        self._mod_lfo_to_volume = region.modulation_lfo_to_volume
        self._dynamic_volume = self._mod_lfo_to_volume > 0.05
        self._instrument_pan = _SoundFontMath.clamp(region.pan, -50, 50)
        self._instrument_reverb = 0.01 * region.reverb_effects_send
        self._instrument_chorus = 0.01 * region.chorus_effects_send
        _RegionEx.start_volume_envelope(self._vol_env, region, key, velocity)
        _RegionEx.start_modulation_envelope(self._mod_env, region, key, velocity)
        _RegionEx.start_vibrato(self._vib_lfo, region, key, velocity)
        _RegionEx.start_modulation(self._mod_lfo, region, key, velocity)
        _RegionEx.start_oscillator(self._oscillator, self._synthesizer.sound_font.wave_data, region)
        self._filter.clear_buffer()
        self._filter.set_low_pass_filter(self._cutoff, self._resonance)
        self._smoothed_cutoff = self._cutoff
        self._voice_state = _VoiceState.PLAYING
        self._voice_length = 0

    def end(self):
        if self._voice_state == _VoiceState.PLAYING:
            self._voice_state = _VoiceState.RELEASE_REQUESTED

    def kill(self):
        self._note_gain = 0

    def process(self):
        if self._note_gain < _SoundFontMath.non_audible():
            return False
        channel_info = self._synthesizer._channels[self._channel]
        self.release_if_necessary(channel_info)
        if not self._vol_env.process(self._synthesizer.block_size):
            return False
        self._mod_env.process(self._synthesizer.block_size)
        self._vib_lfo.process()
        self._mod_lfo.process()
        vib_pitch_change = (0.01 * channel_info.modulation + self._vib_lfo_to_pitch) * self._vib_lfo.value
        mod_pitch_change = self._mod_lfo_to_pitch * self._mod_lfo.value + self._mod_env_to_pitch * self._mod_env.value
        channel_pitch_change = channel_info.tune + channel_info.pitch_bend
        pitch = self._key + vib_pitch_change + mod_pitch_change + channel_pitch_change
        if not self._oscillator.process(self._block, pitch):
            return False
        if self._dynamic_cutoff:
            cents = self._mod_lfo_to_cutoff * self._mod_lfo.value + self._mod_env_to_cutoff * self._mod_env.value
            factor = _SoundFontMath.cents_to_multiplying_factor(cents)
            new_cutoff = factor * self._cutoff
            lower_limit = 0.5 * self._smoothed_cutoff
            upper_limit = 2.0 * self._smoothed_cutoff
            if new_cutoff < lower_limit:
                self._smoothed_cutoff = lower_limit
            elif new_cutoff > upper_limit:
                self._smoothed_cutoff = upper_limit
            else:
                self._smoothed_cutoff = new_cutoff
            self._filter.set_low_pass_filter(self._smoothed_cutoff, self._resonance)
        self._filter.process(self._block)
        self._previous_mix_gain_left = self._current_mix_gain_left
        self._previous_mix_gain_right = self._current_mix_gain_right
        self._previous_reverb_send = self._current_reverb_send
        self._previous_chorus_send = self._current_chorus_send
        ve = channel_info.volume * channel_info.expression
        channel_gain = ve * ve
        mix_gain = self._note_gain * channel_gain * self._vol_env.value
        if self._dynamic_volume:
            decibels = self._mod_lfo_to_volume * self._mod_lfo.value
            mix_gain *= _SoundFontMath.decibels_to_linear(decibels)
        angle = math.pi / 200.0 * (channel_info.pan + self._instrument_pan + 50.0)
        if angle <= 0:
            self._current_mix_gain_left = mix_gain
            self._current_mix_gain_right = 0
        elif angle >= _SoundFontMath.half_pi():
            self._current_mix_gain_left = 0
            self._current_mix_gain_right = mix_gain
        else:
            self._current_mix_gain_left = mix_gain * math.cos(angle)
            self._current_mix_gain_right = mix_gain * math.sin(angle)
        self._current_reverb_send = _SoundFontMath.clamp(channel_info.reverb_send + self._instrument_reverb, 0, 1)
        self._current_chorus_send = _SoundFontMath.clamp(channel_info.chorus_send + self._instrument_chorus, 0, 1)
        if self._voice_length == 0:
            self._previous_mix_gain_left = self._current_mix_gain_left
            self._previous_mix_gain_right = self._current_mix_gain_right
            self._previous_reverb_send = self._current_reverb_send
            self._previous_chorus_send = self._current_chorus_send
        self._voice_length += self._synthesizer.block_size
        return True

    def release_if_necessary(self, channel_info):
        if self._voice_length < self._synthesizer._minimum_voice_duration:
            return
        if self._voice_state == _VoiceState.RELEASE_REQUESTED and (not channel_info.hold_pedal):
            self._vol_env.release()
            self._mod_env.release()
            self._oscillator.release()
            self._voice_state = _VoiceState.RELEASED

    @property
    def priority(self):
        if self._note_gain < _SoundFontMath.non_audible():
            return 0
        else:
            return self._vol_env.priority

    @property
    def block(self):
        return self._block

    @property
    def previous_mix_gain_left(self):
        return self._previous_mix_gain_left

    @property
    def previous_mix_gain_right(self):
        return self._previous_mix_gain_right

    @property
    def current_mix_gain_left(self):
        return self._current_mix_gain_left

    @property
    def current_mix_gain_right(self):
        return self._current_mix_gain_right

    @property
    def previous_reverb_send(self):
        return self._previous_reverb_send

    @property
    def previous_chorus_send(self):
        return self._previous_chorus_send

    @property
    def current_reverb_send(self):
        return self._current_reverb_send

    @property
    def current_chorus_send(self):
        return self._current_chorus_send

    @property
    def exclusive_class(self):
        return self._exclusive_class

    @property
    def channel(self):
        return self._channel

    @property
    def key(self):
        return self._key

    @property
    def velocity(self):
        return self._velocity

    @property
    def voice_length(self):
        return self._voice_length

class _VoiceCollection(object):

    def __init__(self, synthesizer, max_active_voice_count):
        self._synthesizer = synthesizer
        self._voices = list()
        for _ in range(max_active_voice_count):
            self._voices.append(_Voice(synthesizer))
        self._active_voice_count = 0

    def request_new(self, region, channel):
        exclusive_class = region.exclusive_class
        if exclusive_class != 0:
            for i in range(self._active_voice_count):
                voice = self._voices[i]
                if voice.exclusive_class == exclusive_class and voice.channel == channel:
                    return voice
        if self._active_voice_count < len(self._voices):
            free = self._voices[self._active_voice_count]
            self._active_voice_count += 1
            return free
        candidate = self._voices[0]
        lowest_priority = 1000000.0
        for i in range(self._active_voice_count):
            voice = self._voices[i]
            priority = voice.priority
            if priority < lowest_priority:
                lowest_priority = priority
                candidate = voice
            elif priority == lowest_priority:
                if voice.voice_length > candidate.voice_length:
                    candidate = voice
        return candidate

    def process(self):
        i = 0
        while True:
            if i == self._active_voice_count:
                return
            if self._voices[i].process():
                i += 1
            else:
                self._active_voice_count -= 1
                tmp = self._voices[i]
                self._voices[i] = self._voices[self._active_voice_count]
                self._voices[self._active_voice_count] = tmp

    def clear(self):
        self._active_voice_count = 0

    @property
    def active_voice_count(self):
        return self._active_voice_count

class SynthesizerSettings(object):
    _DEFAULT_BLOCK_SIZE = 64
    _DEFAULT_MAXIMUM_POLYPHONY = 64
    _DEFAULT_ENABLE_REVERB_AND_CHORUS = True

    def __init__(self, sample_rate):
        SynthesizerSettings._check_sample_rate(sample_rate)
        self._sample_rate = sample_rate
        self._block_size = SynthesizerSettings._DEFAULT_BLOCK_SIZE
        self._maximum_polyphony = SynthesizerSettings._DEFAULT_MAXIMUM_POLYPHONY
        self._enable_reverb_and_chorus = SynthesizerSettings._DEFAULT_ENABLE_REVERB_AND_CHORUS

    @staticmethod
    def _check_sample_rate(value):
        if not (16000 <= value and value <= 192000):
            raise Exception('The sample rate must be between 16000 and 192000.')

    @staticmethod
    def _check_block_size(value):
        if not (8 <= value and value <= 1024):
            raise Exception('The block size must be between 8 and 1024.')

    @staticmethod
    def _check_maximum_polyphony(value):
        if not (8 <= value and value <= 256):
            raise Exception('The maximum number of polyphony must be between 8 and 256.')

    @property
    def sample_rate(self):
        return self._sample_rate

    @sample_rate.setter
    def sample_rate(self, value):
        SynthesizerSettings._check_sample_rate(value)
        self._sample_rate = value

    @property
    def block_size(self):
        return self._block_size

    @block_size.setter
    def block_size(self, value):
        SynthesizerSettings._check_block_size(value)
        self._block_size = value

    @property
    def maximum_polyphony(self):
        return self._maximum_polyphony

    @maximum_polyphony.setter
    def maximum_polyphony(self, value):
        SynthesizerSettings._check_maximum_polyphony(value)
        self._maximum_polyphony = value

    @property
    def enable_reverb_and_chorus(self):
        return self._enable_reverb_and_chorus

    @enable_reverb_and_chorus.setter
    def enable_reverb_and_chorus(self, value):
        self._enable_reverb_and_chorus = value

class Synthesizer(object):
    _CHANNEL_COUNT = 16
    _PERCUSSION_CHANNEL = 9

    def __init__(self, sound_font, settings):
        self._sound_font = sound_font
        self._sample_rate = settings.sample_rate
        self._block_size = settings.block_size
        self._maximum_polyphony = settings.maximum_polyphony
        self._enable_reverb_and_chorus = settings.enable_reverb_and_chorus
        self._minimum_voice_duration = int(self._sample_rate / 500)
        self._preset_lookup = dict()
        min_preset_id = 10000000000
        for preset in self._sound_font.presets:
            preset_id = preset.bank_number << 16 | preset.patch_number
            self._preset_lookup[preset_id] = preset
            if preset_id < min_preset_id:
                self._default_preset = preset
                min_preset_id = preset_id
        self._channels = list()
        for i in range(Synthesizer._CHANNEL_COUNT):
            self._channels.append(_Channel(self, i == Synthesizer._PERCUSSION_CHANNEL))
        self._voices = _VoiceCollection(self, self._maximum_polyphony)
        self._block_left = create_buffer(self._block_size)
        self._block_right = create_buffer(self._block_size)
        self._inverse_block_size = 1.0 / self._block_size
        self._block_read = self._block_size
        self._master_volume = 0.5

    def process_midi_message(self, channel, command, data1, data2):
        if not (0 <= channel and channel < len(self._channels)):
            return
        channel_info = self._channels[channel]
        _match_value_10 = command
        if _match_value_10 == 128:
            self.note_off(channel, data1)
        elif _match_value_10 == 144:
            self.note_on(channel, data1, data2)
        elif _match_value_10 == 176:
            _match_value_11 = data1
            if _match_value_11 == 0:
                channel_info.set_bank(data2)
            elif _match_value_11 == 1:
                channel_info.set_modulation_coarse(data2)
            elif _match_value_11 == 33:
                channel_info.set_modulation_fine(data2)
            elif _match_value_11 == 6:
                channel_info.data_entry_coarse(data2)
            elif _match_value_11 == 38:
                channel_info.data_entry_fine(data2)
            elif _match_value_11 == 7:
                channel_info.set_volume_coarse(data2)
            elif _match_value_11 == 39:
                channel_info.set_volume_fine(data2)
            elif _match_value_11 == 10:
                channel_info.set_pan_coarse(data2)
            elif _match_value_11 == 42:
                channel_info.set_pan_fine(data2)
            elif _match_value_11 == 11:
                channel_info.set_expression_coarse(data2)
            elif _match_value_11 == 43:
                channel_info.set_expression_fine(data2)
            elif _match_value_11 == 64:
                channel_info.set_hold_pedal(data2)
            elif _match_value_11 == 91:
                channel_info.set_reverb_send(data2)
            elif _match_value_11 == 93:
                channel_info.set_chorus_send(data2)
            elif _match_value_11 == 101:
                channel_info.set_rpn_coarse(data2)
            elif _match_value_11 == 100:
                channel_info.set_rpn_fine(data2)
            elif _match_value_11 == 120:
                self.note_off_all_channel(channel, True)
            elif _match_value_11 == 121:
                self.reset_all_controllers_channel(channel)
            elif _match_value_11 == 123:
                self.note_off_all_channel(channel, False)
            else:
                pass
        elif _match_value_10 == 192:
            channel_info.set_patch(data1)
        elif _match_value_10 == 224:
            channel_info.set_pitch_bend(data1, data2)
        else:
            pass

    def note_off(self, channel, key):
        if not (0 <= channel and channel < len(self._channels)):
            return
        for i in range(self._voices.active_voice_count):
            voice = self._voices._voices[i]
            if voice.channel == channel and voice.key == key:
                voice.end()

    def note_on(self, channel, key, velocity):
        if velocity == 0:
            self.note_off(channel, key)
            return
        if not (0 <= channel and channel < len(self._channels)):
            return
        channel_info = self._channels[channel]
        preset_id = channel_info.bank_number << 16 | channel_info.patch_number
        preset = self._sound_font.presets[0]
        if preset_id in self._preset_lookup:
            preset = self._preset_lookup[preset_id]
        else:
            gm_preset_id = channel_info.patch_number if channel_info.bank_number < 128 else 128 << 16
            if gm_preset_id in self._preset_lookup:
                preset = self._preset_lookup[gm_preset_id]
            else:
                preset = self._default_preset
        for preset_region in preset.regions:
            if preset_region.contains(key, velocity):
                for instrument_region in preset_region.instrument.regions:
                    if instrument_region.contains(key, velocity):
                        region_pair = _RegionPair(preset_region, instrument_region)
                        voice = self._voices.request_new(instrument_region, channel)
                        voice.start(region_pair, channel, key, velocity)

    def note_off_all(self, immediate):
        if immediate:
            self._voices.clear()
        else:
            for i in range(self._voices.active_voice_count):
                self._voices._voices[i].end()

    def note_off_all_channel(self, channel, immediate):
        if immediate:
            for i in range(self._voices.active_voice_count):
                if self._voices._voices[i].channel == channel:
                    self._voices._voices[i].kill()
        else:
            for i in range(self._voices.active_voice_count):
                if self._voices._voices[i].channel == channel:
                    self._voices._voices[i].end()

    def reset_all_controllers(self):
        for channel in self._channels:
            channel.reset_all_controllers()

    def reset_all_controllers_channel(self, channel):
        if not (0 <= channel and channel < len(self._channels)):
            return
        self._channels[channel].reset_all_controllers()

    def reset(self):
        self._voices.clear()
        for channel in self._channels:
            channel.reset()
        self._block_read = self._block_size

    def render(self, left, right, offset=None, count=None):
        if len(left) != len(right):
            raise Exception('The output buffers for the left and right must be the same length.')
        if offset is None:
            offset = 0
        elif count is None:
            raise Exception("'count' must be set if 'offset' is set.")
        if count is None:
            count = len(left)
        wrote = 0
        while wrote < count:
            if self._block_read == self._block_size:
                self._render_block()
                self._block_read = 0
            src_rem = self._block_size - self._block_read
            dst_rem = count - wrote
            rem = min(src_rem, dst_rem)
            for t in range(rem):
                left[offset + wrote + t] = self._block_left[self._block_read + t]
                right[offset + wrote + t] = self._block_right[self._block_read + t]
            self._block_read += rem
            wrote += rem

    def _render_block(self):
        self._voices.process()
        for t in range(self._block_size):
            self._block_left[t] = 0
            self._block_right[t] = 0
        for i in range(self._voices.active_voice_count):
            voice = self._voices._voices[i]
            previous_gain_left = self._master_volume * voice.previous_mix_gain_left
            current_gain_left = self._master_volume * voice.current_mix_gain_left
            self._write_block(previous_gain_left, current_gain_left, voice.block, self._block_left)
            previous_gain_right = self._master_volume * voice.previous_mix_gain_right
            current_gain_right = self._master_volume * voice.current_mix_gain_right
            self._write_block(previous_gain_right, current_gain_right, voice.block, self._block_right)

    def _write_block(self, previous_gain, current_gain, source, destination):
        if max(previous_gain, current_gain) < _SoundFontMath.non_audible():
            return
        if abs(current_gain - previous_gain) < 0.001:
            _ArrayMath.multiply_add(current_gain, source, destination)
        else:
            step = self._inverse_block_size * (current_gain - previous_gain)
            _ArrayMath.multiply_add_slope(previous_gain, step, source, destination)

    @property
    def block_size(self):
        return self._block_size

    @property
    def maximum_polyphony(self):
        return self._maximum_polyphony

    @property
    def channel_count(self):
        return Synthesizer._CHANNEL_COUNT

    @property
    def percussion_channel(self):
        return Synthesizer._PERCUSSION_CHANNEL

    @property
    def sound_font(self):
        return self._sound_font

    @property
    def sample_rate(self):
        return self._sample_rate

    @property
    def active_voice_count(self):
        return self._voices.active_voice_count

    @property
    def master_volume(self):
        return self._master_volume

    @master_volume.setter
    def master_volume(self, value):
        self._master_volume = value

class _MidiMessageType(IntEnum):
    NORMAL = 0
    TEMPO_CHANGE = 252
    END_OF_TRACK = 255

class _MidiMessage(object):

    def __init__(self, channel, command, data1, data2):
        self._data = bytearray()
        self._data.append(channel & 255)
        self._data.append(command & 255)
        self._data.append(data1 & 255)
        self._data.append(data2 & 255)

    @staticmethod
    def common1(status, data1):
        channel = status & 15
        command = status & 240
        data2 = 0
        return _MidiMessage(channel, command, data1, data2)

    @staticmethod
    def common2(status, data1, data2):
        channel = status & 15
        command = status & 240
        return _MidiMessage(channel, command, data1, data2)

    @staticmethod
    def tempo_change(tempo):
        command = tempo >> 16
        data1 = tempo >> 8
        data2 = tempo
        return _MidiMessage(_MidiMessageType.TEMPO_CHANGE, command, data1, data2)

    @staticmethod
    def end_of_track():
        return _MidiMessage(_MidiMessageType.END_OF_TRACK, 0, 0, 0)

    @property
    def type(self):
        _match_value_12 = self.channel
        if isinstance(_match_value_12, int) and _match_value_12 == _MidiMessageType.TEMPO_CHANGE:
            return _MidiMessageType.TEMPO_CHANGE
        elif isinstance(_match_value_12, int) and _match_value_12 == _MidiMessageType.END_OF_TRACK:
            return _MidiMessageType.END_OF_TRACK
        else:
            return _MidiMessageType.NORMAL

    @property
    def channel(self):
        return self._data[0]

    @property
    def command(self):
        return self._data[1]

    @property
    def data1(self):
        return self._data[2]

    @property
    def data2(self):
        return self._data[3]

    @property
    def tempo(self):
        return 60000000.0 / (self.command << 16 | self.data1 << 8 | self.data2)

class MidiFile(object):

    def __init__(self, reader):
        chunk_type = _BinaryReaderEx.read_four_cc(reader)
        if chunk_type != 'MThd':
            raise Exception("The chunk type must be 'MThd', but was '" + chunk_type + "'.")
        size = _BinaryReaderEx.read_int32_big_endian(reader)
        if size != 6:
            raise Exception('The MThd chunk has invalid data.')
        format = _BinaryReaderEx.read_int16_big_endian(reader)
        if not (format == 0 or format == 1):
            raise Exception('The format ' + str(format) + ' is not supported.')
        self._track_count = _BinaryReaderEx.read_int16_big_endian(reader)
        self._resolution = _BinaryReaderEx.read_int16_big_endian(reader)
        message_lists = list()
        tick_lists = list()
        for _ in range(self._track_count):
            message_list, tick_list = MidiFile._read_track(reader)
            message_lists.append(message_list)
            tick_lists.append(tick_list)
        messages, times = MidiFile._merge_tracks(message_lists, tick_lists, self._resolution)
        self._messages = messages
        self._times = times

    @classmethod
    def from_file(cls, file_path):
        with open(file_path, 'rb') as f:
            return cls(f)

    @staticmethod
    def _read_track(reader):
        chunk_type = _BinaryReaderEx.read_four_cc(reader)
        if chunk_type != 'MTrk':
            raise Exception("The chunk type must be 'MTrk', but was '" + chunk_type + "'.")
        end = _BinaryReaderEx.read_int32_big_endian(reader)
        end += reader.tell()
        messages = list()
        ticks = list()
        tick = 0
        last_status = 0
        while True:
            delta = _BinaryReaderEx.read_int_variable_length(reader)
            first = _BinaryReaderEx.read_uint8(reader)
            tick += delta
            if first & 128 == 0:
                command = last_status & 240
                if command == 192 or command == 208:
                    messages.append(_MidiMessage.common1(last_status, first))
                    ticks.append(tick)
                else:
                    data2 = _BinaryReaderEx.read_uint8(reader)
                    messages.append(_MidiMessage.common2(last_status, first, data2))
                    ticks.append(tick)
                continue
            _match_value_13 = first
            if _match_value_13 == 240:
                MidiFile.discard_data(reader)
            elif _match_value_13 == 247:
                MidiFile.discard_data(reader)
            elif _match_value_13 == 255:
                _match_value_14 = _BinaryReaderEx.read_uint8(reader)
                if _match_value_14 == 47:
                    _BinaryReaderEx.read_uint8(reader)
                    messages.append(_MidiMessage.end_of_track())
                    ticks.append(tick)
                    if reader.tell() < end:
                        reader.seek(end, io.SEEK_SET)
                    return (messages, ticks)
                elif _match_value_14 == 81:
                    messages.append(_MidiMessage.tempo_change(MidiFile.read_tempo(reader)))
                    ticks.append(tick)
                else:
                    MidiFile.discard_data(reader)
            else:
                command = first & 240
                if command == 192 or command == 208:
                    data1 = _BinaryReaderEx.read_uint8(reader)
                    messages.append(_MidiMessage.common1(first, data1))
                    ticks.append(tick)
                else:
                    data1 = _BinaryReaderEx.read_uint8(reader)
                    data2 = _BinaryReaderEx.read_uint8(reader)
                    messages.append(_MidiMessage.common2(first, data1, data2))
                    ticks.append(tick)
            last_status = first

    @staticmethod
    def _merge_tracks(message_lists, tick_lists, resolution):
        merged_messages = list()
        merged_times = list()
        indices = list(itertools.repeat(0, len(message_lists)))
        current_tick = 0
        current_time = 0.0
        tempo = 120.0
        while True:
            min_tick = 10000000000
            min_index = -1
            for ch in range(len(tick_lists)):
                if indices[ch] < len(tick_lists[ch]):
                    tick = tick_lists[ch][indices[ch]]
                    if tick < min_tick:
                        min_tick = tick
                        min_index = ch
            if min_index == -1:
                break
            next_tick = tick_lists[min_index][indices[min_index]]
            delta_tick = next_tick - current_tick
            delta_time = 60.0 / (resolution * tempo) * delta_tick
            current_tick += delta_tick
            current_time += delta_time
            message = message_lists[min_index][indices[min_index]]
            if message.type == _MidiMessageType.TEMPO_CHANGE:
                tempo = message.tempo
            else:
                merged_messages.append(message)
                merged_times.append(current_time)
            indices[min_index] += 1
        return (merged_messages, merged_times)

    @staticmethod
    def read_tempo(reader):
        size = _BinaryReaderEx.read_int_variable_length(reader)
        if size != 3:
            raise Exception('Failed to read the tempo value.')
        b1 = _BinaryReaderEx.read_uint8(reader)
        b2 = _BinaryReaderEx.read_uint8(reader)
        b3 = _BinaryReaderEx.read_uint8(reader)
        return b1 << 16 | b2 << 8 | b3

    @staticmethod
    def discard_data(reader):
        size = _BinaryReaderEx.read_int_variable_length(reader)
        reader.seek(size, io.SEEK_CUR)

    @property
    def length(self):
        return self._times[-1]

class MidiFileSequencer(object):

    def __init__(self, synthesizer):
        self._synthesizer = synthesizer

    def play(self, midi_file, loop):
        self._midi_file = midi_file
        self._loop = loop
        self._block_wrote = self._synthesizer.block_size
        self._current_time = 0.0
        self._msg_index = 0
        self._block_left = create_buffer(self._synthesizer.block_size)
        self._block_right = create_buffer(self._synthesizer.block_size)
        self._synthesizer.reset()

    def stop(self):
        self._midi_file = None
        self._synthesizer.reset()

    def render(self, left, right, offset=None, count=None):
        if len(left) != len(right):
            raise Exception('The output buffers for the left and right must be the same length.')
        if offset is None:
            offset = 0
        elif count is None:
            raise Exception("'count' must be set if 'offset' is set.")
        if count is None:
            count = len(left)
        wrote = 0
        while wrote < count:
            if self._block_wrote == self._synthesizer.block_size:
                self._process_events()
                self._block_wrote = 0
                self._current_time += self._synthesizer.block_size / self._synthesizer.sample_rate
            src_rem = self._synthesizer.block_size - self._block_wrote
            dst_rem = count - wrote
            rem = min(src_rem, dst_rem)
            self._synthesizer.render(left, right, offset + wrote, rem)
            self._block_wrote += rem
            wrote += rem

    def _process_events(self):
        if self._midi_file is None:
            return
        while self._msg_index < len(self._midi_file._messages):
            time = self._midi_file._times[self._msg_index]
            msg = self._midi_file._messages[self._msg_index]
            if time <= self._current_time:
                if msg.type == _MidiMessageType.NORMAL:
                    self._synthesizer.process_midi_message(msg.channel, msg.command, msg.data1, msg.data2)
                self._msg_index += 1
            else:
                break
        if self._msg_index == len(self._midi_file._messages) and self._loop:
            self._current_time = 0.0
            self._msg_index = 0
            self._synthesizer.note_off_all(False)
