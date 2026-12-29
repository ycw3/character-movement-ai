"""Building blocks for writing movements as code and saving them as VMD files.

A movement is a set of channels (hip height, chest bend, left hand position, ...) with keyframes.  Channels are
interpolated smoothly, a pose is solved for every frame (arms with inverse kinematics), and the result is written as
the standard MMD bones, so the files play on any MMD model and in MMD itself.

Directions are from the character's point of view.  Body offsets are (left, up, forward); arm vectors are
(outward, up, forward) so the same numbers work for both arms.  Distances are MMD units (1 unit = 8 cm), angles degrees.
"""
import math
import re
import struct

FPS = 30

# ------------------------------------------------------------------------------------------------ small vector maths


def add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def scale(a, s): return (a[0] * s, a[1] * s, a[2] * s)
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def length(a): return math.sqrt(dot(a, a))


def norm(a):
    n = length(a)
    return scale(a, 1 / n) if n > 1e-9 else (0.0, 1.0, 0.0)


def mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by + ay * bw + az * bx - ax * bz,
            aw * bz + az * bw + ax * by - ay * bx, aw * bw - ax * bx - ay * by - az * bz)


def conj(q): return (-q[0], -q[1], -q[2], q[3])


def rotate(q, v):
    t = scale(cross(q[:3], v), 2)
    return add(add(v, scale(t, q[3])), cross(q[:3], t))


def qnorm(q):
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q)


def axis_angle(axis, degrees):
    a = norm(axis)
    h = math.radians(degrees) / 2
    s = math.sin(h)
    return (a[0] * s, a[1] * s, a[2] * s, math.cos(h))


def between(a, b):
    a, b = norm(a), norm(b)
    d = dot(a, b)
    if d < -0.99999:
        return axis_angle(cross(a, (0, 0, 1)) if abs(a[2]) < 0.9 else (1, 0, 0), 180)
    return qnorm((*cross(a, b), 1 + d))


def from_basis(a, b):
    """Rotation whose x axis is a and whose y axis is b (b is made perpendicular)."""
    a = norm(a)
    b = norm(sub(b, scale(a, dot(a, b))))
    c = cross(a, b)
    m00, m10, m20 = a
    m01, m11, m21 = b
    m02, m12, m22 = c
    t = m00 + m11 + m22
    if t > 0:
        s = math.sqrt(t + 1) * 2
        q = ((m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s, s / 4)
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1 + m00 - m11 - m22) * 2
        q = (s / 4, (m01 + m10) / s, (m02 + m20) / s, (m21 - m12) / s)
    elif m11 > m22:
        s = math.sqrt(1 + m11 - m00 - m22) * 2
        q = ((m01 + m10) / s, s / 4, (m12 + m21) / s, (m02 - m20) / s)
    else:
        s = math.sqrt(1 + m22 - m00 - m11) * 2
        q = ((m02 + m20) / s, (m12 + m21) / s, s / 4, (m10 - m01) / s)
    return qnorm(q)


def align(a0, b0, a1, b1):
    """Rotation taking direction a0 to a1 exactly and b0 as near to b1 as possible."""
    return mul(from_basis(a1, b1), conj(from_basis(a0, b0)))


def swing_twist(q, axis):
    """Split q into swing * twist, where twist turns about the axis."""
    p = dot(q[:3], axis)
    twist = (axis[0] * p, axis[1] * p, axis[2] * p, q[3])
    if abs(p) < 1e-9 and abs(q[3]) < 1e-9:
        twist = (0.0, 0.0, 0.0, 1.0)
    twist = qnorm(twist)
    if twist[3] < 0:
        twist = tuple(-c for c in twist)
    return mul(q, conj(twist)), twist


def turn(yaw=0, pitch=0, roll=0):
    """Rotation in MMD space: yaw to the character's left, pitch forward, roll (lean) to the left."""
    return mul(mul(axis_angle((0, 1, 0), -yaw), axis_angle((1, 0, 0), -pitch)), axis_angle((0, 0, 1), -roll))


# ------------------------------------------------------------------------------------------------ skeletons

FINGERS = ('親指', '人指', '中指', '薬指', '小指')

# A typical MMD skeleton (left side only; the right is mirrored), used for the shared clips in motions/
GENERIC = {
    'センター': (0, 8, 0), '上半身': (0, 13.0, -.72), '上半身2': (0, 14.4, -.78), '下半身': (0, 13.0, -.72),
    '首': (0, 16.5, -.13), '頭': (0, 17.1, -.12), '左肩': (.23, 16.2, -.22), '左腕': (1.08, 16.1, -.24),
    '左ひじ': (3.07, 14.5, -.29), '左手首': (4.88, 13.12, -.25), '左中指１': (5.68, 12.61, -.27),
    '左親指０': (5.03, 12.9, -.46), '左親指１': (5.26, 12.6, -.6), '左足': (.96, 11.2, .08), '左ひざ': (1.02, 6.5, -.02),
    '左足首': (1.2, 1.65, .45), '左つま先': (1.1, .14, -1.25),
}
GENERIC_LANDMARKS = {'mouth': (0, 17.35, -1.12), 'eyes': (0, 18.25, -1.1)}


class Skeleton:
    def __init__(self, joints=None, landmarks=None):
        self.joints = dict(joints or GENERIC)
        self.landmarks = dict(landmarks or GENERIC_LANDMARKS)
        for name, p in list(self.joints.items()):
            if name[0] == '左':
                self.joints.setdefault('右' + name[1:], (-p[0], p[1], p[2]))
        j = self.joints
        self.arm = {s: length(sub(j[s + 'ひじ'], j[s + '腕'])) + length(sub(j[s + '手首'], j[s + 'ひじ'])) for s in '左右'}
        self.leg = length(sub(j['左ひざ'], j['左足'])) + length(sub(j['左足首'], j['左ひざ']))
        self.k = self.leg / 9.56                # leg length compared with the generic skeleton
        self.landmarks.setdefault('chest', (0, j['左腕'][1] - 1.3, j['上半身2'][2] - 1.25))
        self.landmarks.setdefault('belly', (0, j['上半身'][1] + .2, j['上半身'][2] - 1.05))
        self.landmarks.setdefault('hip', (0, j['左足'][1] + 1.35, j['下半身'][2]))
        self.landmarks.setdefault('neck', (0, j['首'][1] + .2, j['首'][2] - .5))

    @classmethod
    def from_rig(cls, path):
        """Joint positions of an imported character, from its rig.lua."""
        text = path.read_text(encoding='utf-8')
        size = float(re.search(r'^  scale = ([\d.]+)', text, re.M)[1])
        point = r'\{ (-?[\d.]+), (-?[\d.]+), (-?[\d.]+) \}'

        def mmd(m): return (float(m[0]) / size, float(m[1]) / size, -float(m[2]) / size)
        joints = {m[0]: mmd(m[1:]) for m in re.findall(r'\{ name = "([^"]+)", key = .*? pos = ' + point, text)}
        landmarks = {m[0]: mmd(m[1:]) for m in re.findall(r'^    (mouth|eyes) = ' + point, text, re.M)}
        missing = [n for n in GENERIC if n not in joints]
        if missing:
            raise ValueError(f'{path}: not a standard skeleton, missing {", ".join(missing)}')
        return cls(joints, landmarks)


# ------------------------------------------------------------------------------------------------ hand shapes
# Curl of each finger from 0 (straight) to 1 (fist): thumb, index, middle, ring, little; then how far they fan out

SHAPES = {
    'relaxed': (.25, .18, .24, .28, .30, .15), 'flat': (.05, .02, .02, .02, .02, .1), 'open': (-.25, .0, .0, .0, .0, 1),
    'soft': (.15, .10, .14, .18, .22, .35), 'fist': (.95, 1, 1, 1, 1, 0), 'point': (.9, .0, 1, 1, 1, 0),
    'thumb': (-.55, 1, 1, 1, 1, 0), 'peace': (1.0, .0, .0, 1, 1, 1.5), 'grip': (.6, .6, .6, .6, .6, 0),
    'cup': (.45, .38, .42, .46, .5, .1), 'heart': (.1, .62, .66, .7, .74, 0), 'phone': (.55, .55, .55, .6, .62, .1),
    'pinch': (.55, .5, .3, .22, .18, .4), 'claw': (.2, .45, .45, .45, .45, .8),
}

HAND_CHANNELS = ('px', 'py', 'pz', 'ex', 'ey', 'ez', 'qx', 'qy', 'qz', 'qw', 'f0', 'f1', 'f2', 'f3', 'f4', 'fan')


def side_vector(side, v):
    """(outward, up, forward) to MMD space."""
    return (v[0] if side == '左' else -v[0], v[1], -v[2])


class Body:
    """Solves poses for one skeleton."""

    def __init__(self, skeleton):
        self.s = skeleton
        j = skeleton.joints
        front = (0, 0, -1)
        self.rest = {}
        for side in '左右':
            upper = norm(sub(j[side + 'ひじ'], j[side + '腕']))
            fore = norm(sub(j[side + '手首'], j[side + 'ひじ']))
            fingers = norm(sub(j[side + '中指１'], j[side + '手首']))
            sign = 1 if side == '左' else -1
            palm = norm((fingers[1] * sign, -fingers[0] * sign, 0))
            self.rest[side] = dict(upper=upper, fore=fore, hinge=norm(cross(upper, front)), fingers=fingers, palm=palm,
                                   thumb=norm(sub(j[side + '親指１'], j[side + '親指０'])),
                                   a=length(sub(j[side + 'ひじ'], j[side + '腕'])), b=length(sub(j[side + '手首'], j[side + 'ひじ'])))

    # ---- arms

    def reach(self, side, shoulder, wrist, pole):
        """Two-bone IK: directions of the upper arm and forearm, and the axis the elbow bends about."""
        r = self.rest[side]
        line = sub(wrist, shoulder)
        dist = max(abs(r['a'] - r['b']) + .05, min(length(line), (r['a'] + r['b']) * .9985))
        d = norm(line)
        p = norm(sub(pole, scale(d, dot(pole, d))))
        along = (dist * dist + r['a'] ** 2 - r['b'] ** 2) / (2 * dist)
        out = math.sqrt(max(0, r['a'] ** 2 - along ** 2))
        upper = norm(add(scale(d, along), scale(p, out)))
        fore = norm(sub(scale(d, dist), scale(upper, r['a'])))
        return upper, fore, norm(cross(p, d))

    def forearm(self, side, fore, hinge):
        r = self.rest[side]
        return align(r['fore'], r['hinge'], fore, hinge)

    def hand_offset(self, side, point):
        """From the wrist to a point on the hand, in the rest pose."""
        r = self.rest[side]
        size = length(sub(self.s.joints[side + '中指１'], self.s.joints[side + '手首']))
        if point == 'palm':
            return add(scale(r['fingers'], size * 1.05), scale(r['palm'], .28))
        if point == 'tip':
            return scale(r['fingers'], size * 2.05)
        return (0, 0, 0)

    def hand(self, side, pos=None, at=None, palm=None, fingers=None, elbow=(.35, -1, -.45), shape='relaxed', point=None, bend=0):
        """Channels for one arm.

        pos      hand position from the shoulder joint, in arm lengths, or
        at       ('mouth', (out, up, forward)): position in units from a landmark on the body
        palm, fingers   which way they face; left out, the hand simply continues the forearm (bent by `bend`)
        elbow    which way the elbow points
        point    which part of the hand goes there: 'wrist', 'palm' or 'tip' (default wrist for pos, palm for at)
        """
        j, r = self.s.joints, self.rest[side]
        shoulder = j[side + '腕']
        if at:
            goal = add(self.s.landmarks[at[0]], side_vector(side, at[1]))
            point = point or 'palm'
        else:
            goal = add(shoulder, side_vector(side, scale(pos, self.s.arm[side])))
            point = point or 'wrist'
        pole = side_vector(side, elbow)
        if palm or fingers:
            f = side_vector(side, fingers or (0, 1, 0))
            q = align(r['fingers'], r['palm'], f, side_vector(side, palm or (-1, 0, 0)))
            wrist = sub(goal, rotate(q, self.hand_offset(side, point)))
        else:
            wrist, q = goal, None
            for _ in range(6):              # the hand's direction depends on the wrist position and vice versa
                _, fore, hinge = self.reach(side, shoulder, wrist, pole)
                sign = 1 if side == '左' else -1
                q = mul(self.forearm(side, fore, hinge), axis_angle((0, 0, 1), -bend * sign))
                wrist = sub(goal, rotate(q, self.hand_offset(side, point)))
        local = sub(wrist, shoulder)
        values = (*local, *pole, *q, *(SHAPES[shape] if isinstance(shape, str) else shape))
        prefix = 'L' if side == '左' else 'R'
        return {f'{prefix}{c}': v for c, v in zip(HAND_CHANNELS, values)}

    def solve_arm(self, side, c, chest_pos, chest_rot, out):
        prefix = 'L' if side == '左' else 'R'
        g = lambda name: c.get(prefix + name, 0.0)
        j, r = self.s.joints, self.rest[side]
        sign = 1 if side == '左' else -1
        q_hand = mul(chest_rot, qnorm((g('qx'), g('qy'), g('qz'), g('qw') or 1e-6)))
        goal = add(add(chest_pos, rotate(chest_rot, sub(j[side + '腕'], j['上半身2']))), rotate(chest_rot, (g('px'), g('py'), g('pz'))))
        pole = rotate(chest_rot, (g('ex'), g('ey'), g('ez')))

        lift = g('shrug')
        for _ in range(2):
            q_clavicle = mul(axis_angle((0, 1, 0), g('push') * sign), axis_angle((0, 0, 1), lift * sign))
            q_shoulder = mul(chest_rot, q_clavicle)
            joint = add(add(chest_pos, rotate(chest_rot, sub(j[side + '肩'], j['上半身2']))),
                        rotate(q_shoulder, sub(j[side + '腕'], j[side + '肩'])))
            upper, fore, hinge = self.reach(side, joint, goal, pole)
            # The collar bone helps once the arm is raised
            raised = math.degrees(math.asin(max(-1, min(1, dot(upper, rotate(chest_rot, (0, 1, 0)))))))
            lift = g('shrug') + max(0, raised + 15) * .25

        q_upper = align(r['upper'], r['hinge'], upper, hinge)
        q_fore = self.forearm(side, fore, hinge)
        swing, twist = swing_twist(mul(conj(q_shoulder), q_upper), r['upper'])
        local = mul(conj(q_fore), q_hand)
        bend, roll = swing_twist(conj(local), r['fore'])
        out[side + '肩'] = q_clavicle
        out[side + '腕'] = swing
        out[side + '腕捩'] = twist
        out[side + 'ひじ'] = mul(conj(q_upper), q_fore)
        out[side + '手捩'] = conj(roll)
        out[side + '手首'] = conj(bend)

        fan = g('fan')
        for n, finger in enumerate(FINGERS):
            curl = g(f'f{n}')
            if n == 0:
                # The thumb folds across the palm
                axis = cross(r['thumb'], norm(add(scale(r['palm'], .75), (0, 0, .65))))
                for k, amount in zip('０１２', (22, 32, 42)):
                    out[f'{side}親指{k}'] = axis_angle(axis, curl * amount)
            else:
                spread = axis_angle(r['palm'], (2.5 - n) * 5 * fan * -sign)
                for k, amount in zip('１２３', (78, 95, 62)):
                    q = axis_angle((0, 0, 1), -curl * amount * sign)
                    out[f'{side}{finger}{k}'] = mul(spread, q) if k == '１' else q

    # ---- feet

    def solve_foot(self, side, c, out):
        prefix = 'l' if side == '左' else 'r'
        g = lambda name: c.get(prefix + name, 0.0)
        j = self.s.joints
        ankle, toe = j[side + '足首'], j[side + 'つま先']
        yaw, pitch = g('yaw'), g('pitch')
        q_yaw = turn(yaw)
        q = mul(q_yaw, turn(pitch=pitch))
        # Rolling the foot: up on the ball for a positive pitch, back on the heel for a negative one
        pivot = (ankle[0], .1, toe[2] * .75 + ankle[2] * .25) if pitch > 0 else (ankle[0], .1, ankle[2] + .55)
        flat, rolled = rotate(q_yaw, sub(ankle, pivot)), rotate(q, sub(ankle, pivot))
        move = (g('x'), g('y'), -g('f'))
        # free = 1 pitches the foot about the ankle instead of rolling it on the ground
        move = add(move, scale(sub(rolled, flat), 1 - g('free')))
        # Whatever the keys say, toes stay above the floor
        dip = toe[1] - (ankle[1] + move[1] + rotate(q, sub(toe, ankle))[1])
        out[side + '足ＩＫ'] = (add(move, (0, max(0, dip), 0)), q)

    # ---- everything

    def solve(self, c):
        """Channels to {bone: rotation or (position, rotation)}."""
        g = lambda name: c.get(name, 0.0)
        j, out = self.s.joints, {}
        q_center = turn(g('yaw'))
        center = (g('x'), g('y'), -g('f'))
        out['センター'] = (center, q_center)
        whole = turn(pitch=g('pitch'), roll=g('roll'))      # tips the whole body about the waist
        out['下半身'] = mul(whole, turn(g('hip_yaw'), g('hip_pitch'), g('hip_roll')))
        q1 = turn(g('twist') * .45, g('bend') * .45, g('side') * .45)
        q2 = turn(g('twist') * .55, g('bend') * .55, g('side') * .55)
        out['上半身'], out['上半身2'] = mul(whole, q1), q2
        out['首'] = turn(g('turn') * .4, g('nod') * .4, g('tip') * .4)
        out['頭'] = turn(g('turn') * .6, g('nod') * .6, g('tip') * .6)
        out['両目'] = turn(g('eye_turn'), g('eye_nod'))

        origin = add(j['センター'], center)
        q_waist = mul(q_center, out['上半身'])
        waist = add(origin, rotate(q_center, sub(j['上半身'], j['センター'])))
        q_chest = mul(q_waist, q2)
        chest = add(waist, rotate(q_waist, sub(j['上半身2'], j['上半身'])))
        for side in '左右':
            self.solve_arm(side, c, chest, q_chest, out)
            self.solve_foot(side, c, out)
        return out


# ------------------------------------------------------------------------------------------------ keyframed channels

class Channel:
    """Monotone cubic interpolation: smooth, never overshoots a key, and stays put between equal keys."""

    def __init__(self):
        self.keys = {}

    def prepare(self, period=None):
        items = sorted(self.keys.items())
        if period and len(items) > 1:
            items = [(t, v) for t, v in items if t < period - 1e-6]
            items = [(t - period, v) for t, v in items[-2:]] + items + [(t + period, v) for t, v in items[:3]]
        self.t, self.v = [t for t, _ in items], [v for _, v in items]
        n = len(items)
        slopes = [(self.v[i + 1] - self.v[i]) / (self.t[i + 1] - self.t[i]) for i in range(n - 1)]
        self.m = [0.0] * n
        for i in range(1, n - 1):
            a, b = slopes[i - 1], slopes[i]
            if a * b > 0:
                h0, h1 = self.t[i] - self.t[i - 1], self.t[i + 1] - self.t[i]
                w0, w1 = 2 * h1 + h0, h1 + 2 * h0
                self.m[i] = (w0 + w1) / (w0 / a + w1 / b)

    def at(self, t):
        T, V = self.t, self.v
        if t <= T[0]:
            return V[0]
        if t >= T[-1]:
            return V[-1]
        i = 0
        while T[i + 1] < t:
            i += 1
        h = T[i + 1] - T[i]
        s = (t - T[i]) / h
        a, b = V[i], V[i + 1]
        return (a * (1 + 2 * s) * (1 - s) ** 2 + self.m[i] * h * s * (1 - s) ** 2
                + b * s * s * (3 - 2 * s) + self.m[i + 1] * h * s * s * (s - 1))


class Motion:
    """One movement being written.  `key` sets channels at a time; `drive` adds a function of time to a channel."""

    def __init__(self, body, duration, loop=False):
        self.body, self.duration, self.loop = body, duration, loop
        self.channels, self.drives = {}, {}
        self.k = body.s.k

    def L(self, **spec): return self.body.hand('左', **spec)
    def R(self, **spec): return self.body.hand('右', **spec)

    def both(self, **spec): return {**self.L(**spec), **self.R(**spec)}

    def key(self, t, *poses, **values):
        """Poses are dictionaries of channels, such as those from L() and R().  Times are in seconds."""
        merged = {}
        for p in poses:
            merged.update(p)
        merged.update(values)
        for p in 'LR':                          # keep quaternions on the same side as the previous key
            if p + 'qw' in merged and self.channels.get(p + 'qw'):
                names = [p + a for a in ('qx', 'qy', 'qz', 'qw')]
                before = max((k for k in self.channels[names[0]].keys if k <= t), default=None)
                if before is not None and sum(self.channels[n].keys[before] * merged[n] for n in names) < 0:
                    merged.update({n: -merged[n] for n in names})
        for name, value in merged.items():
            self.channels.setdefault(name, Channel()).keys[t] = float(value)
        return self

    def hold(self, start, end, *only):
        """Keeps channels at the value they have at `start` until `end`."""
        for name, channel in self.channels.items():
            if (not only or name.startswith(only)) and channel.keys:
                times = sorted(k for k in channel.keys if k <= start + 1e-6)
                if times:
                    channel.keys.setdefault(start, channel.keys[times[-1]])
                    channel.keys[end] = channel.keys[start]
        return self

    def drive(self, **functions):
        for name, f in functions.items():
            self.drives.setdefault(name, []).append(f)
        return self

    def frames(self):
        count = round(self.duration * FPS)
        for channel in self.channels.values():
            channel.prepare(self.duration if self.loop else None)
        result = []
        for frame in range(count + 1):
            t = frame / FPS
            if self.loop and frame == count:
                t = 0.0
            c = {name: channel.at(t) for name, channel in self.channels.items()}
            for name, functions in self.drives.items():
                c[name] = c.get(name, 0.0) + sum(f(t) for f in functions)
            morphs = {name[2:]: max(0.0, min(1.0, v)) for name, v in c.items() if name.startswith('m_')}
            result.append((self.body.solve(c), morphs))
        return result


# ------------------------------------------------------------------------------------------------ writing VMD

LINEAR = bytes([20] * 8 + [107] * 8) + bytes([20] * 7 + [107] * 8 + [0]) + bytes([20] * 6 + [107] * 8 + [0] * 2) + bytes([20] * 5 + [107] * 8 + [0] * 3)


def thin(values, error, tolerance):
    """Indices of the keys needed for linear interpolation to stay within tolerance (Douglas-Peucker)."""
    keep, stack = {0, len(values) - 1}, [(0, len(values) - 1)]
    while stack:
        a, b = stack.pop()
        worst, where = tolerance, None
        for i in range(a + 1, b):
            e = error(values[a], values[b], (i - a) / (b - a), values[i])
            if e > worst:
                worst, where = e, i
        if where is not None:
            keep.add(where)
            stack += [(a, where), (where, b)]
    return sorted(keep)


def nlerp(a, b, t):
    s = 1 if sum(x * y for x, y in zip(a, b)) >= 0 else -1
    return qnorm(tuple(x * (1 - t) + s * y * t for x, y in zip(a, b)))


def bone_error(a, b, t, value):
    (pa, qa), (pb, qb), (p, q) = a, b, value
    angle = 2 * math.degrees(math.acos(min(1.0, abs(sum(x * y for x, y in zip(nlerp(qa, qb, t), q))))))
    away = length(sub(add(scale(pa, 1 - t), scale(pb, t)), p))
    return max(angle, away * 25)            # 0.01 units weigh the same as a quarter of a degree


def write_vmd(path, frames, model_name='character'):
    tracks, morph_tracks = {}, {}
    for pose, morphs in frames:
        for bone, value in pose.items():
            if not isinstance(value[0], tuple):
                value = ((0.0, 0.0, 0.0), value)
            tracks.setdefault(bone, []).append(value)
        for name, value in morphs.items():
            morph_tracks.setdefault(name, []).append(value)

    bones = []
    for bone, values in tracks.items():
        still = max(bone_error(values[0], values[0], 0, v) for v in values) < .02
        for i in ([0] if still else thin(values, bone_error, .3)):
            bones.append((i, bone, *values[i]))
    faces = []
    for name, values in morph_tracks.items():
        still = max(values) - min(values) < .005
        for i in ([0] if still else thin(values, lambda a, b, t, v: abs(a + (b - a) * t - v), .02)):
            faces.append((i, name, values[i]))
    end = len(frames) - 1
    if not any(b[0] == end for b in bones):     # the length of a clip is the time of its last key
        bones.append((end, 'センター', *tracks['センター'][-1]))
    bones.sort(key=lambda b: b[0])
    faces.sort(key=lambda f: f[0])

    def text(s, size): return s.encode('cp932')[:size].ljust(size, b'\0')
    with open(path, 'wb') as f:
        f.write(b'Vocaloid Motion Data 0002'.ljust(30, b'\0') + text(model_name, 20))
        f.write(struct.pack('<I', len(bones)))
        for frame, bone, p, q in bones:
            f.write(text(bone, 15) + struct.pack('<I7f', frame, *p, *q) + LINEAR)
        f.write(struct.pack('<I', len(faces)))
        for frame, name, value in faces:
            f.write(text(name, 15) + struct.pack('<If', frame, value))
        f.write(struct.pack('<4I', 0, 0, 0, 0))     # no camera, light, shadow or IK switch keys
