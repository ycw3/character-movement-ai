#!/usr/bin/env python3
"""Turn MikuMikuDance models (.zip archives, folders or .pmx files) into characters LOVR can load.

    python3 tools/import_pmx.py ~/Downloads/*.zip

Each model becomes characters/<id>/ containing
    model.glb   mesh, textures, skeleton, skin weights and facial blend shapes (ordinary glTF)
    rig.lua     what glTF has no place for: append ("grant") bones, IK chains, hair/skirt springs, toon materials
    *.png       toon ramps and sphere maps
    motions/    the movement library, fitted to this character's proportions
    readme-original.txt   the author's terms, which have to travel with the model

Needs Python 3.9+, numpy and Pillow.
"""
import argparse
import io
import json
import math
import re
import struct
import sys
import unicodedata
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path, PurePosixPath

import numpy as np
from PIL import Image

import pmx
from make_motions import write_set

SCALE = 0.08          # metres per MMD unit: a 20 unit tall character is 1.6 m
MAX_JOINTS = 250      # LOVR allows 255 joints per skin

# Morph panels 1-3 are eyebrows, eyes and mouth.  Everything else (panel 4) is a grab bag that can include
# body and clothing changes, so only these known facial effects are taken from it.
EXTRA_MORPHS = {'照れ', '照れ２', '照れ消', '頬赤', '涙', '涙2', '涙3', 'がーん', '青ざめ', 'はぁと', '星目', 'グル目',
                '白目', 'HL消'}
# Dynamic bones that should simply stay put: springs would only add unwanted jiggle.
RIGID_BONES = re.compile('[乳胸]$|^[左右]?[乳胸][0-9０-９_]*$|^[左右]胸_|^尻')

ARM_BONES = re.compile('^[左右](腕|ひじ|手)')

# Colours of MMD's ten built-in toon ramps at the shadowed end.
SHARED_TOONS = [(205, 205, 205), (245, 225, 225), (154, 154, 154), (248, 239, 235), (255, 230, 225),
                (255, 246, 214), (255, 255, 255), (255, 255, 255), (255, 255, 255), (255, 255, 255)]


# ---------------------------------------------------------------------------------------------- sources

class Source:
    """A folder or zip archive, read by relative path without regard to case or slash direction."""

    def __init__(self, path):
        self.path, self.files = Path(path), {}
        if self.path.is_file() and self.path.suffix.lower() == '.zip':
            archive = zipfile.ZipFile(self.path)
            for info in archive.infolist():
                if not info.is_dir():
                    self.files[self.entry_name(info)] = lambda info=info: archive.read(info)
        else:
            root = self.path if self.path.is_dir() else self.path.parent
            for file in root.rglob('*'):
                if file.is_file():
                    self.files[file.relative_to(root).as_posix()] = file.read_bytes
        self.lookup = {self.key(name): name for name in self.files}

    @staticmethod
    def entry_name(info):
        name = info.filename
        if not info.flag_bits & 0x800:      # name isn't flagged as UTF-8: these archives use Shift-JIS or GBK
            try:
                raw = name.encode('cp437')
            except UnicodeEncodeError:
                return name
            for encoding in ('utf-8', 'cp932', 'gbk'):
                try:
                    return raw.decode(encoding)
                except UnicodeDecodeError:
                    pass
        return name

    @staticmethod
    def key(name):
        parts = []
        for part in name.replace('\\', '/').split('/'):
            if part == '..' and parts:
                parts.pop()
            elif part not in ('', '.', '..'):
                parts.append(part)
        return unicodedata.normalize('NFKC', '/'.join(parts)).casefold()

    def read(self, name):
        name = self.lookup.get(self.key(name))
        return self.files[name]() if name else None

    def models(self):
        if self.path.suffix.lower() == '.pmx':
            return [self.path.name]
        names = [n for n in self.files if n.lower().endswith('.pmx')]
        current = [n for n in names if '旧' not in n]     # skip "old version" folders
        return sorted(current or names)

    def readmes(self, folder):
        found = []
        for name in sorted(self.files):
            parent = PurePosixPath(name).parent
            if name.lower().endswith('.txt') and (parent == folder or parent in folder.parents):
                raw = self.files[name]()
                for encoding in ('utf-8-sig', 'cp932', 'utf-16', 'gbk'):
                    try:
                        found.append(raw.decode(encoding).replace('\r\n', '\n'))
                        break
                    except UnicodeDecodeError:
                        pass
        return found


# ---------------------------------------------------------------------------------------------- GLB

class Glb:
    def __init__(self):
        self.blob = bytearray()
        self.json = dict(asset=dict(version='2.0', generator='import_pmx.py'), scene=0, scenes=[], nodes=[], meshes=[],
                         skins=[], materials=[], textures=[], images=[], samplers=[{}], accessors=[], bufferViews=[],
                         buffers=[])

    def view(self, data, target=None):
        self.blob += b'\0' * (-len(self.blob) % 4)
        view = dict(buffer=0, byteOffset=len(self.blob), byteLength=len(data))
        if target:
            view['target'] = target
        self.blob += data
        self.json['bufferViews'].append(view)
        return len(self.json['bufferViews']) - 1

    def accessor(self, array, kind, normalized=False, target=None):
        types = {np.dtype('f4'): 5126, np.dtype('u4'): 5125, np.dtype('u1'): 5121}
        a = dict(bufferView=self.view(array.tobytes(), target), componentType=types[array.dtype], count=len(array), type=kind)
        if normalized:
            a['normalized'] = True
        if kind == 'VEC3':
            a['min'], a['max'] = array.min(0).tolist(), array.max(0).tolist()
        self.json['accessors'].append(a)
        return len(self.json['accessors']) - 1

    def save(self, path):
        self.json['buffers'] = [dict(byteLength=len(self.blob))]
        body = json.dumps({k: v for k, v in self.json.items() if v != []}, ensure_ascii=False, separators=(',', ':')).encode()
        body += b' ' * (-len(body) % 4)
        self.blob += b'\0' * (-len(self.blob) % 4)
        with open(path, 'wb') as f:
            f.write(struct.pack('<4sII', b'glTF', 2, 12 + 8 + len(body) + 8 + len(self.blob)))
            f.write(struct.pack('<I4s', len(body), b'JSON') + body)
            f.write(struct.pack('<I4s', len(self.blob), b'BIN\0') + self.blob)


# ---------------------------------------------------------------------------------------------- Lua

class Raw(str):
    """A string stored as raw bytes, escaped: VMD files identify bones and morphs by Shift-JIS names."""


def lua(value, indent=0):
    if isinstance(value, Raw):
        return '"' + ''.join('\\%03d' % ord(c) for c in value) + '"'
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        return ('%.6f' % value).rstrip('0').rstrip('.') or '0'
    if isinstance(value, str):
        return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '') + '"'
    if isinstance(value, dict):
        items = [f'{k} = {lua(v, indent + 1)}' for k, v in value.items() if v is not None]
    else:
        items = [lua(v, indent + 1) for v in value]
    if indent < 2 and items:
        pad = '  ' * (indent + 1)
        return '{\n' + ''.join(f'{pad}{item},\n' for item in items) + '  ' * indent + '}'
    return '{ ' + ', '.join(items) + ' }' if items else '{}'


def vmd_key(name, size=15):
    return Raw(name.encode('cp932', 'ignore')[:size].decode('latin-1'))


# ---------------------------------------------------------------------------------------------- conversion

def flip(p):
    """MMD is left-handed with characters facing -Z.  Negating Z gives glTF's right-handed, +Z facing space."""
    return np.array([p[0], p[1], -p[2]]) * SCALE


def euler_axes(rot):
    """Rotation matrix for a PMX rigid body (left-handed, applied Z then X then Y)."""
    (x, y, z) = rot
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return ry @ rx @ rz


def slug(text):
    text = unicodedata.normalize('NFKC', text)
    return re.sub('[^a-z0-9]+', '_', text.lower()).strip('_')


def choose_morphs(model):
    """Indices of the facial morphs to keep, including the hidden ones that group morphs refer to."""
    morphs, keep = model['morphs'], set()

    def add(i):
        if i in keep:
            return
        keep.add(i)
        if morphs[i]['type'] == 0:
            for child, _ in morphs[i]['offsets']:
                if 0 <= child < len(morphs):
                    add(child)

    for i, m in enumerate(morphs):
        if m['offsets'] and m['type'] in (0, 1, 2, 8) and (m['panel'] in (1, 2, 3) or m['name'] in EXTRA_MORPHS):
            add(i)
    return sorted(keep)


def choose_id(source, name, taken):
    # Prefer the name the author gave the model; fall back to the file name when it has no Latin letters.
    names = pmx.names(source.files[name]())
    ident = base = slug(names[0]) or slug(names[1]) or slug(PurePosixPath(name).stem) or 'character'
    n = 2
    while ident in taken:
        ident, n = f'{base}_{n}', n + 1
    taken.add(ident)
    return ident


def convert(path, name, ident, out_root, max_texture):
    source = Source(path)
    model = pmx.load(source.files[name]())
    folder = PurePosixPath(name).parent
    out = out_root / ident
    out.mkdir(parents=True, exist_ok=True)

    bones, materials, morphs = model['bones'], model['materials'], model['morphs']
    vertices = model['vertices']
    count = len(vertices)
    position = np.array([v[0] for v in vertices], 'f4') * [1, 1, -1] * SCALE
    normal = np.array([v[1] for v in vertices], 'f4') * [1, 1, -1]
    lengths = np.linalg.norm(normal, axis=1, keepdims=True)
    normal = np.where(lengths > 1e-6, normal / np.maximum(lengths, 1e-6), [0, 1, 0])
    uv = np.array([v[2] for v in vertices], 'f4')
    joints, weights = np.zeros((count, 4), 'i4'), np.zeros((count, 4), 'f8')
    for i, v in enumerate(vertices):
        for j, (bone, weight) in enumerate(zip(v[3], v[4])):
            if bone >= 0 and weight > 0:
                joints[i, j], weights[i, j] = bone, weight
    total = weights.sum(1, keepdims=True)
    weights = np.where(total > 0, weights / np.maximum(total, 1e-9), [1, 0, 0, 0])
    joints[weights == 0] = 0
    triangles = np.array(model['indices'], 'i4').reshape(-1, 3)[:, ::-1]      # mirrored, so reverse the winding

    # ---- morphs
    kept = choose_morphs(model)
    vertex_morphs = [i for i in kept if morphs[i]['type'] == 1]
    moved = np.zeros(count, bool)
    for i in vertex_morphs:
        moved[[v for v, _ in morphs[i]['offsets']]] = True
    revealed = {m for i in kept if morphs[i]['type'] == 8 for m, _, _ in morphs[i]['offsets']}

    # ---- textures
    images = {}

    def image(index):
        if not 0 <= index < len(model['textures']):
            return None
        path = model['textures'][index]
        if path not in images:
            data = source.read(str(folder / path.replace('\\', '/')))
            img = None
            if data:
                try:
                    img = Image.open(io.BytesIO(data))
                    img = img.convert('RGBA' if 'A' in img.getbands() or 'transparency' in img.info else 'RGB')
                except Exception as error:
                    print(f'  ! could not read texture {path}: {error}')
            else:
                print(f'  ! missing texture {path}')
            images[path] = img
        return images[path]

    side_files = {}

    def side_file(kind, img):
        """Toon ramps and sphere maps have no glTF equivalent, so they are saved next to the model."""
        key = (kind, img.mode, img.size, img.tobytes())
        if key not in side_files:
            side_files[key] = f'{kind}{sum(k[0] == kind for k in side_files) + 1}.png'
            img.save(out / side_files[key])
        return side_files[key]

    glb = Glb()
    glb_textures = {}

    def glb_texture(index):
        img = image(index)
        if img is None:
            return None
        path = model['textures'][index]
        if path not in glb_textures:
            if max(img.size) > max_texture:
                ratio = max_texture / max(img.size)
                img = img.resize((max(1, round(img.width * ratio)), max(1, round(img.height * ratio))), Image.LANCZOS)
            buffer = io.BytesIO()
            img.save(buffer, 'PNG', optimize=False)
            glb.json['images'].append(dict(bufferView=glb.view(buffer.getvalue()), mimeType='image/png'))
            glb.json['textures'].append(dict(source=len(glb.json['images']) - 1, sampler=0))
            glb_textures[path] = len(glb.json['textures']) - 1
        return glb_textures[path]

    # ---- group materials into meshes so that each needs few enough joints; morphing ones are kept apart so
    # that only the face pays for blend shapes
    parts, start = [], 0
    for index, m in enumerate(materials):
        faces = triangles[start // 3:(start + m['count']) // 3]
        start += m['count']
        if len(faces) == 0 or (m['diffuse'][3] <= 0 and index not in revealed):
            continue
        used, local = np.unique(faces, return_inverse=True)
        needed = set(np.unique(joints[used][weights[used] > 0]).tolist())
        parts.append(dict(material=index, used=used, faces=local.reshape(-1, 3), joints=needed, morphs=bool(moved[used].any())))

    groups = []
    for part in parts:
        for group in groups:
            if group['morphs'] == part['morphs'] and len(group['joints'] | part['joints']) <= MAX_JOINTS:
                break
        else:
            group = dict(morphs=part['morphs'], joints=set(), parts=[])
            groups.append(group)
        group['joints'] |= part['joints']
        group['parts'].append(part)
    groups.sort(key=lambda g: not g['morphs'])

    # ---- skeleton nodes
    rest = np.array([flip(b['pos']) for b in bones])
    for i, b in enumerate(bones):
        parent = b['parent']
        offset = rest[i] - (rest[parent] if parent >= 0 else 0)
        node = dict(name=b['name'].replace('"', '').replace('\\', '') or f'bone{i}', translation=[round(float(x), 6) for x in offset])
        children = [j for j, c in enumerate(bones) if c['parent'] == i]
        if children:
            node['children'] = children
        glb.json['nodes'].append(node)
    top = [i for i, b in enumerate(bones) if b['parent'] < 0]

    # ---- meshes
    material_info, shapes_of, shape_count = [None] * len(materials), {}, 0
    for g, group in enumerate(groups):
        joint_list = sorted(group['joints'])
        remap = np.zeros(len(bones), 'u1')
        remap[joint_list] = np.arange(len(joint_list))
        inverse = np.tile(np.eye(4, dtype='f4'), (len(joint_list), 1, 1))
        inverse[:, 3, :3] = -rest[joint_list]
        glb.json['skins'].append(dict(joints=joint_list, inverseBindMatrices=glb.accessor(inverse.reshape(-1, 16), 'MAT4')))

        in_group = np.zeros(count, bool)
        for part in group['parts']:
            in_group[part['used']] = True
        targets = [i for i in vertex_morphs if any(in_group[v] for v, _ in morphs[i]['offsets'])] if group['morphs'] else []
        for i in targets:
            shapes_of.setdefault(i, []).append(shape_count + targets.index(i) + 1)
        shape_count += len(targets)

        primitives = []
        for p, part in enumerate(group['parts']):
            m, used = materials[part['material']], part['used']
            quantized = np.floor(weights[used] * 255 + 0.5).astype('i4')
            quantized[np.arange(len(used)), quantized.argmax(1)] += 255 - quantized.sum(1)
            primitive = dict(
                attributes=dict(
                    POSITION=glb.accessor(position[used].astype('f4'), 'VEC3', target=34962),
                    NORMAL=glb.accessor(normal[used].astype('f4'), 'VEC3', target=34962),
                    TEXCOORD_0=glb.accessor(uv[used].astype('f4'), 'VEC2', target=34962),
                    JOINTS_0=glb.accessor(np.where(weights[used] > 0, remap[joints[used]], 0).astype('u1'), 'VEC4', target=34962),
                    WEIGHTS_0=glb.accessor(quantized.astype('u1'), 'VEC4', normalized=True, target=34962)),
                indices=glb.accessor(part['faces'].reshape(-1).astype('u4'), 'SCALAR', target=34963),
                material=len(glb.json['materials']))
            if targets:
                where = np.full(count, -1)
                where[used] = np.arange(len(used))
                primitive['targets'], empty = [], None
                for i in targets:
                    delta = np.zeros((len(used), 3), 'f4')
                    for v, offset in morphs[i]['offsets']:
                        if where[v] >= 0:
                            delta[where[v]] = flip(offset)
                    if delta.any():
                        accessor = glb.accessor(delta, 'VEC3')
                    else:                       # many morphs leave most materials alone: share one block of zeros
                        accessor = empty = glb.accessor(delta, 'VEC3') if empty is None else empty
                    primitive['targets'].append(dict(POSITION=accessor))
            primitives.append(primitive)

            # MMD shades with saturate(diffuse * light + ambient) in gamma space, with a default light of 0.604
            tint = [min(1.0, d * 0.604 + a) for d, a in zip(m['diffuse'][:3], m['ambient'])]
            pbr = dict(baseColorFactor=[round(t ** 2.2, 5) for t in tint] + [1.0], metallicFactor=0.0, roughnessFactor=1.0)
            texture, img = glb_texture(m['texture']), image(m['texture'])
            if texture is not None:
                pbr['baseColorTexture'] = dict(index=texture)
            blend = m['diffuse'][3] < 1 or part['material'] in revealed
            if img is not None and img.mode == 'RGBA' and not blend:
                alpha = np.asarray(img.getchannel('A'))
                centres = uv[used][part['faces']].mean(1)
                at = np.concatenate([uv[used], centres]) % 1.0
                blend = bool((alpha[(at[:, 1] * (img.height - 1)).astype(int), (at[:, 0] * (img.width - 1)).astype(int)] < 250).any())
            glb.json['materials'].append(dict(
                name=m['name'].replace('"', '').replace('\\', ''), pbrMetallicRoughness=pbr,
                doubleSided=bool(m['flags'] & 1), alphaMode='BLEND' if blend else 'OPAQUE'))

            info = dict(name=m['name'], mesh=g + 1, part=p + 1, alpha=m['diffuse'][3])
            if blend:
                info['blend'] = True
            if m['flags'] & 1:
                info['twosided'] = True
            if m['flags'] & 16 and m['edge_size'] > 0 and m['edge_color'][3] > 0:
                info['edge'] = list(m['edge_color']) + [m['edge_size']]
            sphere = image(m['sphere'])
            if m['sphere_mode'] in (1, 2) and sphere is not None:
                info['sphere'], info['spheremode'] = side_file('sphere', sphere.convert('RGB')), m['sphere_mode']
            if m['toon_shared']:
                ramp = np.full((32, 4, 3), 255, 'u1')
                ramp[16:] = SHARED_TOONS[min(m['toon'], 9)]
                toon = Image.fromarray(ramp)
            else:
                toon = image(m['toon'])
            if toon is not None:
                info['toon'] = side_file('toon', toon.convert('RGB'))
            material_info[part['material']] = info

        mesh = dict(name=f'mesh{g + 1}', primitives=primitives)
        if targets:
            mesh['weights'] = [0.0] * len(targets)
            mesh['extras'] = dict(targetNames=[morphs[i]['name'].replace('"', '').replace('\\', '') for i in targets])
        glb.json['meshes'].append(mesh)
        glb.json['nodes'].append(dict(name=f'mesh{g + 1}', mesh=g, skin=g))
        top.append(len(glb.json['nodes']) - 1)
    glb.json['nodes'].append(dict(name=ident, children=top))
    glb.json['scenes'] = [dict(nodes=[len(glb.json['nodes']) - 1])]

    readmes = source.readmes(folder)
    glb.json['asset']['copyright'] = 'Converted from an MMD model; see readme-original.txt for the terms of use'
    glb.json['asset']['extras'] = dict(comment=model['comment'])
    glb.save(out / 'model.glb')

    # ---- rig
    order = sorted(range(len(bones)), key=lambda i: (bool(bones[i]['flags'] & 0x1000), bones[i]['level'], i))
    rig_bones = []
    for i, b in enumerate(bones):
        entry = dict(name=b['name'], key=vmd_key(b['name']), parent=b['parent'] + 1 or None, pos=rest[i].tolist())
        if 'append' in b and 0 <= b['append']['bone'] < len(bones):
            a = b['append']
            entry['append'] = dict(bone=a['bone'] + 1, weight=a['weight'], rotate=a['rotate'], move=a['move'])
        if 'ik' in b:
            ik = b['ik']
            links = []
            for link in ik['links']:
                item = dict(bone=link['bone'] + 1)
                if 'min' in link:               # x and y rotations change sign with the handedness, z does not
                    (ax, ay, az), (bx, by, bz) = link['min'], link['max']
                    item['min'], item['max'] = [-bx, -by, az], [-ax, -ay, bz]
                links.append(item)
            entry['ik'] = dict(target=ik['target'] + 1, loops=min(ik['loops'], 40), step=ik['step'], links=links)
        rig_bones.append(entry)

    rig_morphs = []
    slot = {i: n + 1 for n, i in enumerate(kept)}
    material_slot, rig_materials = {}, []
    for index, info in enumerate(material_info):
        if info:
            rig_materials.append(info)
            material_slot[index] = len(rig_materials)
    for i in kept:
        m = morphs[i]
        entry = dict(name=m['name'], key=vmd_key(m['name']))
        if m['type'] == 0:
            entry['group'] = [[slot[c], w] for c, w in m['offsets'] if c in slot]
        elif m['type'] == 1:
            entry['shapes'] = shapes_of.get(i, [])
        elif m['type'] == 2:
            entry['bones'] = [[b + 1, *flip(p).tolist(), -q[0], -q[1], q[2], q[3]] for b, p, q in m['offsets']]
        else:                                   # operation 0 multiplies, 1 adds; only opacity is used
            entry['materials'] = [[material_slot[c], op, values[3]] for c, op, values in m['offsets'] if c in material_slot]
        rig_morphs.append(entry)

    # ---- springs: every rigid body that follows a bone is a collider, every simulated one makes its bone springy
    colliders, collider_bits, body_of = [], [], {}
    for body in model['bodies']:
        if not 0 <= body['bone'] < len(bones):
            continue
        if body['mode'] != 0:
            body_of.setdefault(body['bone'], body)
            continue
        size, axis = body['size'], euler_axes(body['rot'])
        if body['shape'] == 0:
            radius, half = size[0], np.zeros(3)
        elif body['shape'] == 2:
            radius, half = size[0], axis[:, 1] * size[1] / 2
        else:                                   # box: a capsule along its longest side
            longest = int(np.argmax(size))
            radius = sorted(size)[1]
            half = axis[:, longest] * max(0, size[longest] - radius)
        centre = np.array(body['pos'])
        colliders.append(dict(bone=body['bone'] + 1, a=flip(centre - half).tolist(), b=flip(centre + half).tolist(), radius=radius * SCALE))
        collider_bits.append((body['group'], body['mask']))

    springs = []
    for i in order:
        body = body_of.get(i)
        if not body or RIGID_BONES.search(bones[i]['name']) or bones[i]['parent'] < 0:
            continue
        below = [j for j in body_of if bones[j]['parent'] == i]
        b = bones[i]
        if below:
            tail = np.array(bones[below[0]]['pos'])
        elif b.get('tail_bone', -1) >= 0:
            tail = np.array(bones[b['tail_bone']]['pos'])
        elif 'tail_offset' in b and np.linalg.norm(b['tail_offset']) > 0.05:
            tail = np.array(b['pos']) + b['tail_offset']
        else:
            tail = 2 * np.array(body['pos']) - b['pos']
        if np.linalg.norm(tail - b['pos']) < 0.05:
            continue
        radius = min(body['size']) if body['shape'] == 1 else body['size'][0]
        # Hair rests on the arms, but arms swinging through a skirt would only fling it about
        hair, above = False, i
        while above >= 0 and not hair:
            hair, above = bones[above]['name'] == '頭', bones[above]['parent']
        hits = [n + 1 for n, (group, mask) in enumerate(collider_bits)
                if mask >> body['group'] & 1 and body['mask'] >> group & 1 and colliders[n]['bone'] - 1 != b['parent']
                and (hair or not ARM_BONES.search(bones[colliders[n]['bone'] - 1]['name']))]
        springs.append(dict(bone=i + 1, tail=flip(tail).tolist(), radius=radius * SCALE, hair=hair or None, colliders=hits))

    # ---- landmarks on the face, measured from what the morphs move
    def centre_of(names):
        for i, m in enumerate(morphs):
            offsets = m['offsets']
            if m['name'] in names and m['type'] == 0 and offsets:
                m = next((morphs[c] for c, _ in offsets if morphs[c]['type'] == 1), m)
                offsets = m['offsets']
            if m['name'] in names or m['type'] == 1:
                if m['type'] == 1 and (morphs[i]['name'] in names):
                    size = np.array([np.linalg.norm(o) for _, o in offsets])
                    at = np.array([v for v, _ in offsets])[size > size.max() * 0.3]
                    front = position[at]
                    return front[front[:, 2] > np.median(front[:, 2]) - 0.02].mean(0)
        return None

    index_of = {b['name']: i for i, b in enumerate(bones)}
    landmarks = {}
    for label, names in (('mouth', ('あ', 'え', 'お')), ('eyes', ('まばたき', '笑い'))):
        point = centre_of(names)
        if point is not None:
            landmarks[label] = [0.0, float(point[1]), float(point[2])]
        elif '頭' in index_of:
            landmarks[label] = (rest[index_of['頭']] + [0, 0.06 if label == 'mouth' else 0.12, 0.08]).tolist()

    rig = dict(id=ident, name=model['name'], file=PurePosixPath(name).name, height=float(position[:, 1].max()), scale=SCALE,
               order=[i + 1 for i in order], landmarks=landmarks, bones=rig_bones, materials=rig_materials, morphs=rig_morphs,
               colliders=colliders, springs=springs)
    (out / 'rig.lua').write_text('-- Generated by tools/import_pmx.py; edits are lost on the next import.\nreturn ' + lua(rig) + '\n',
                                 encoding='utf-8')
    notice = (f'This character was converted from the MMD model "{model["name"]}" ({PurePosixPath(name).name}) with import_pmx.py.\n'
              'It is a modified copy.  The original author\'s comment and terms follow and still apply.\n'
              '\n' + '-' * 70 + '\n\n' + model['comment'].replace('\r\n', '\n') + '\n')
    (out / 'readme-original.txt').write_text(notice + ''.join('\n' + '-' * 70 + '\n\n' + t for t in readmes), encoding='utf-8')

    return (f'  {ident}: {count} vertices, {len(bones)} bones, {len(rig_materials)} materials, {shape_count} blend shapes, '
          f'{len(springs)} spring bones, {(out / "model.glb").stat().st_size / 1e6:.1f} MB')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('source', nargs='+', help='.zip archive, folder, or .pmx file')
    parser.add_argument('--out', type=Path, default=Path(__file__).resolve().parent.parent / 'characters')
    parser.add_argument('--max-texture', type=int, default=2048, help='shrink larger textures to this size (default 2048)')
    args = parser.parse_args()
    taken, jobs = set(), []
    for path in args.source:
        source = Source(path)
        names = source.models()
        if not names:
            print(f'! no .pmx file in {path}')
        jobs += [(path, name, choose_id(source, name, taken), args.out, args.max_texture) for name in names]
    if not jobs:
        sys.exit(1)
    print(f'Converting {len(jobs)} models')
    with ProcessPoolExecutor() as pool:
        for job in [pool.submit(convert, *job) for job in jobs]:
            print(job.result(), flush=True)
        print('Fitting the movements to each character')
        for job in [pool.submit(write_set, args.out / job[2] / 'motions', args.out / job[2] / 'rig.lua') for job in jobs]:
            job.result()
    listing = sorted(p.parent.name for p in args.out.glob('*/rig.lua'))
    print(f'{len(listing)} characters in {args.out}: ' + ', '.join(listing))


if __name__ == '__main__':
    main()
