"""Immutable disk PCM and bounded readers; memory does not grow with duration."""
from __future__ import absolute_import, division, unicode_literals
import array, collections, hashlib, os, shutil, sys, threading, uuid, wave
from .audio import RATE
from .compat import atomic_write, json_bytes, makedirs, replace
from .errors import require, TenyError
try:iter_range = xrange
except NameError:iter_range = range

BLOCK = 4096

def hash_file(path,cancel=None):
    digest=hashlib.sha256()
    with open(path,'rb') as stream:
        while True:
            if cancel and cancel():raise TenyError('job.cancelled')
            block=stream.read(65536)
            if not block:break
            digest.update(block)
    return digest.hexdigest()

def floats(raw):
    result = array.array('f')
    if hasattr(result, 'frombytes'):result.frombytes(raw)
    else:result.fromstring(raw)
    if sys.byteorder != 'little':result.byteswap()
    return result

def little_bytes(values):
    values = array.array('f', values)
    if sys.byteorder != 'little':values.byteswap()
    return values.tobytes() if hasattr(values, 'tobytes') else values.tostring()

class Samples(object):
    """Compatibility sequence; callers can hash/iterate without a full array."""
    def __init__(self, owner):self.owner = owner
    def __len__(self):return self.owner.frames * 2
    def __getitem__(self, index):
        size = self.owner.frames * 2
        if isinstance(index, slice):
            start, end, step = index.indices(size)
            return array.array('f', (self.owner.at(i // 2, i % 2) for i in iter_range(start, end, step)))
        if index < 0:index += size
        if not 0 <= index < size:raise IndexError(index)
        return self.owner.at(index // 2, index % 2)
    def __iter__(self):
        for raw in self.owner.blocks():
            for value in raw:yield value

class DiskPcm(object):
    def __init__(self, path, frames, fingerprint):
        self.path, self.frames, self.fingerprint = path, int(frames), fingerprint
        self.samples = Samples(self);self.lock = threading.RLock()
        self.cache = collections.OrderedDict()
        require(os.path.getsize(path) == self.frames * 8, 'storage.corrupt_asset')
    def at(self, frame, channel, loop=False):
        if loop and self.frames:frame %= self.frames
        if frame < 0 or frame >= self.frames:return 0.
        require(channel in (0, 1), 'audio.channels')
        index = int(frame) // BLOCK
        with self.lock:
            if index not in self.cache:
                with open(self.path, 'rb') as stream:
                    stream.seek(index * BLOCK * 8);raw = stream.read(BLOCK * 8)
                require(len(raw) % 8 == 0 and len(raw) > (frame % BLOCK) * 8, 'storage.corrupt_asset')
                self.cache[index] = floats(raw)
                while len(self.cache) > 2:self.cache.popitem(last=False)
            return self.cache[index][(int(frame) % BLOCK) * 2 + channel]
    def blocks(self):
        with open(self.path, 'rb') as stream:
            while True:
                raw = stream.read(BLOCK * 8)
                if not raw:return
                require(len(raw) % 8 == 0, 'storage.corrupt_asset')
                yield floats(raw)
    def close(self):
        with self.lock:self.cache.clear()

def prepare(cache, identity, producer, cancel=None, progress=None):
    """Publish a complete PCM transaction, preserving any prior ready cache."""
    from .gateway import load_json
    key = hashlib.sha256(json_bytes({'profile':'disk-pcm-1', 'identity':identity})).hexdigest()
    folder = os.path.join(cache, key)
    def ready():
        receipt = load_json(os.path.join(folder, 'ready.json'), {})
        path = os.path.join(folder, 'samples.f32le')
        if not receipt or not os.path.isfile(path):return None
        require(receipt.get('profile') == 'disk-pcm-1' and receipt.get('frames', -1) * 8 == os.path.getsize(path), 'storage.corrupt_asset')
        require(receipt.get('sha256') == hash_file(path,cancel), 'storage.corrupt_asset')
        return DiskPcm(path, receipt['frames'], receipt['sha256'])
    result = ready()
    if result is not None:return result
    makedirs(cache);staging = folder + '.' + uuid.uuid4().hex + '.pending';makedirs(staging)
    iterator = None
    try:
        count = 0;digest = hashlib.sha256();iterator = iter(producer())
        with open(os.path.join(staging, 'samples.f32le'), 'wb') as output:
            for values in iterator:
                if cancel and cancel():raise TenyError('job.cancelled')
                require(len(values) % 2 == 0, 'audio.channels')
                for offset in range(0, len(values), BLOCK * 2):
                    raw = little_bytes(values[offset:offset + BLOCK * 2])
                    output.write(raw);digest.update(raw);count += len(raw) // 8
                if progress:progress(count, None)
            output.flush();os.fsync(output.fileno())
        if cancel and cancel():raise TenyError('job.cancelled')
        receipt = {'profile':'disk-pcm-1', 'frames':count, 'rate':RATE, 'channels':2, 'sha256':digest.hexdigest()}
        atomic_write(os.path.join(staging, 'ready.json'), json_bytes(receipt))
        if os.path.isdir(folder):
            result = ready();require(result is not None, 'storage.corrupt_asset');return result
        replace(staging, folder)
        return DiskPcm(os.path.join(folder, 'samples.f32le'), count, receipt['sha256'])
    finally:
        if iterator is not None and hasattr(iterator, 'close'):iterator.close()
        if os.path.isdir(staging):shutil.rmtree(staging)

def wave_blocks(path, cancel=None):
    """Same linear resampling as Pcm.wav, one input/output block at a time."""
    stream = wave.open(path, 'rb')
    try:
        channels, width, rate, frames = stream.getnchannels(), stream.getsampwidth(), stream.getframerate(), stream.getnframes()
        require(channels in (1, 2) and width in (1, 2, 3, 4) and rate > 0, 'audio.wave_layout')
        cached = [None, None]
        def value(frame, channel):
            index = frame // BLOCK
            if cached[0] != index:
                stream.setpos(index * BLOCK);cached[:] = [index, bytearray(stream.readframes(BLOCK))]
            offset = ((frame % BLOCK) * channels + min(channel, channels - 1)) * width
            raw = cached[1];require(offset + width <= len(raw), 'audio.wave_layout')
            if width == 1:return (raw[offset] - 128) / 128.
            number = sum(raw[offset+i] << (8*i) for i in range(width))
            if number & (1 << (width*8-1)):number -= 1 << (width*8)
            return number / float(1 << (width*8-1))
        total = frames * RATE // rate
        offset=0
        while offset<total:
            if cancel and cancel():raise TenyError('job.cancelled')
            output = array.array('f')
            for delta in range(min(BLOCK,total-offset)):
                frame=offset+delta
                position = frame * rate / RATE;first = int(position);part = position - first
                for channel in range(2):output.append(value(first, channel)*(1-part) + value(min(first+1, frames-1), channel)*part)
            yield output
            offset+=BLOCK
    finally:stream.close()
