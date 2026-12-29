"""Reader for PMX 2.0/2.1 (MikuMikuDance) model files.  Data is returned exactly as stored:
left-handed coordinates, Y up, characters facing -Z, about 20 units tall."""
import struct


class _Reader:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def get(self, fmt):
        fmt = '<' + fmt
        values = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += struct.calcsize(fmt)
        return values if len(values) > 1 else values[0]


def names(data):
    """Just the model's (local, English) names, without reading the rest of the file."""
    pos, encoding, found = 9 + data[8], 'utf-16-le' if data[9] == 0 else 'utf-8', []
    for _ in range(2):
        size = struct.unpack_from('<i', data, pos)[0]
        found.append(data[pos + 4:pos + 4 + size].decode(encoding, 'replace'))
        pos += 4 + size
    return found


def load(data):
    r = _Reader(data)
    if data[:4] != b'PMX ':
        raise ValueError('not a PMX file')
    r.pos = 4
    version = r.get('f')
    count = r.get('B')
    globals_ = data[r.pos:r.pos + count]
    r.pos += count
    encoding = 'utf-16-le' if globals_[0] == 0 else 'utf-8'
    extra_uvs = globals_[1]
    VERTEX, TEXTURE, MATERIAL, BONE, MORPH, BODY = range(2, 8)

    def text():
        n = r.get('i')
        s = data[r.pos:r.pos + n].decode(encoding, 'replace')
        r.pos += n
        return s

    def index(kind):
        size = globals_[kind]
        if kind == VERTEX:
            return r.get({1: 'B', 2: 'H', 4: 'i'}[size])
        return r.get({1: 'b', 2: 'h', 4: 'i'}[size])

    model = dict(version=version, name=text(), name_en=text(), comment=text(), comment_en=text())

    vertices = model['vertices'] = []
    for _ in range(r.get('i')):
        pos, normal, uv = r.get('3f'), r.get('3f'), r.get('2f')
        r.pos += 16 * extra_uvs
        kind = r.get('B')
        if kind == 0:                       # BDEF1
            joints, weights = (index(BONE),), (1.0,)
        elif kind in (1, 3):                # BDEF2 / SDEF (treated as linear)
            joints = (index(BONE), index(BONE))
            w = r.get('f')
            weights = (w, 1 - w)
            if kind == 3:
                r.pos += 36
        else:                               # BDEF4 / QDEF
            joints = tuple(index(BONE) for _ in range(4))
            weights = r.get('4f')
        edge = r.get('f')
        vertices.append((pos, normal, uv, joints, weights, edge))

    model['indices'] = [index(VERTEX) for _ in range(r.get('i'))]
    model['textures'] = [text() for _ in range(r.get('i'))]

    materials = model['materials'] = []
    for _ in range(r.get('i')):
        m = dict(name=text(), name_en=text(), diffuse=r.get('4f'), specular=r.get('4f'), ambient=r.get('3f'),
                 flags=r.get('B'), edge_color=r.get('4f'), edge_size=r.get('f'),
                 texture=index(TEXTURE), sphere=index(TEXTURE), sphere_mode=r.get('B'))
        m['toon_shared'] = r.get('B')
        m['toon'] = r.get('B') if m['toon_shared'] else index(TEXTURE)
        m['memo'], m['count'] = text(), r.get('i')
        materials.append(m)

    bones = model['bones'] = []
    for _ in range(r.get('i')):
        b = dict(name=text(), name_en=text(), pos=r.get('3f'), parent=index(BONE), level=r.get('i'))
        flags = b['flags'] = r.get('H')
        if flags & 0x0001:
            b['tail_bone'] = index(BONE)
        else:
            b['tail_offset'] = r.get('3f')
        if flags & 0x0300:
            b['append'] = dict(bone=index(BONE), weight=r.get('f'), rotate=bool(flags & 0x100), move=bool(flags & 0x200))
        if flags & 0x0400:
            b['axis'] = r.get('3f')
        if flags & 0x0800:
            r.pos += 24
        if flags & 0x2000:
            r.pos += 4
        if flags & 0x0020:
            ik = b['ik'] = dict(target=index(BONE), loops=r.get('i'), step=r.get('f'), links=[])
            for _ in range(r.get('i')):
                link = dict(bone=index(BONE))
                if r.get('B'):
                    link['min'], link['max'] = r.get('3f'), r.get('3f')
                ik['links'].append(link)
        bones.append(b)

    morphs = model['morphs'] = []
    for _ in range(r.get('i')):
        m = dict(name=text(), name_en=text(), panel=r.get('B'), type=r.get('B'))
        kind, offsets = m['type'], []
        for _ in range(r.get('i')):
            if kind in (0, 9):              # group / flip
                offsets.append((index(MORPH), r.get('f')))
            elif kind == 1:                 # vertex
                offsets.append((index(VERTEX), r.get('3f')))
            elif kind == 2:                 # bone
                offsets.append((index(BONE), r.get('3f'), r.get('4f')))
            elif 3 <= kind <= 7:            # uv
                offsets.append((index(VERTEX), r.get('4f')))
            elif kind == 8:                 # material
                offsets.append((index(MATERIAL), r.get('B'), r.get('28f')))
            else:                           # impulse
                index(BODY)
                r.pos += 25
        m['offsets'] = offsets
        morphs.append(m)

    for _ in range(r.get('i')):             # display frames
        text(), text(), r.get('B')
        for _ in range(r.get('i')):
            index(MORPH if r.get('B') else BONE)

    model['bodies'] = [
        dict(name=text(), name_en=text(), bone=index(BONE), group=r.get('B'), mask=r.get('H'), shape=r.get('B'),
             size=r.get('3f'), pos=r.get('3f'), rot=r.get('3f'), mass=r.get('f'), damping=r.get('2f'),
             bounce=r.get('f'), friction=r.get('f'), mode=r.get('B'))
        for _ in range(r.get('i'))]
    model['joints'] = [
        dict(name=text(), name_en=text(), type=r.get('B'), a=index(BODY), b=index(BODY), pos=r.get('3f'), rot=r.get('3f'),
             move_min=r.get('3f'), move_max=r.get('3f'), turn_min=r.get('3f'), turn_max=r.get('3f'), spring=r.get('6f'))
        for _ in range(r.get('i'))]
    return model
