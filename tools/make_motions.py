#!/usr/bin/env python3
"""Writes the movement library: 50 movements as VMD files.

    python3 tools/make_motions.py            shared clips in motions/, for any MMD skeleton
    python3 tools/make_motions.py --fit      also a set per imported character, solved for its proportions, so
                                             hands really meet when clapping and really reach the chin when thinking

Every movement is a function below.  To add one, write a function with the @movement decorator and rerun.
"""
import argparse
import math
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from motionlib import Body, Motion, Skeleton, rotate, sub, turn, write_vmd

ROOT = Path(__file__).resolve().parent.parent
TAU = 2 * math.pi
MOVEMENTS = []


def movement(ident, label, category, duration, **meta):
    """meta: loop, next (what follows), look (how much the head may track the player), speed (m/s), turn (degrees)"""
    def register(function):
        MOVEMENTS.append(dict(id=ident, label=label, category=category, duration=duration, make=function, **meta))
        return function
    return register


# ---------------------------------------------------------------------------------------------------- shared pieces

def face(**weights):
    """Facial morphs.  Characters ignore morphs they don't have, so both common names for a smile can be set."""
    return {'m_' + name: value for name, value in weights.items()}


def smile(amount):
    return {'m_口角上げ': amount, 'm_にこ': amount * .8, 'm_にこり': amount * .5}


FEET = dict(lx=-.35, rx=.35, lyaw=7, ryaw=-7)


def stand(m):
    arms = m.both(pos=(.27, -.93, .04), elbow=(.55, -.2, -1), bend=6)
    return {**arms, **FEET, **{n: 0 for n in (
        'x', 'y', 'f', 'yaw', 'pitch', 'roll', 'hip_yaw', 'hip_pitch', 'hip_roll', 'bend', 'twist', 'side', 'nod', 'turn', 'tip',
        'eye_turn', 'eye_nod', 'Lshrug', 'Rshrug', 'Lpush', 'Rpush', 'ly', 'lf', 'lpitch', 'lfree', 'ry', 'rf', 'rpitch', 'rfree')}}


def breathe(m, amount=1.0):
    cycles = max(1, round(m.duration / 3.6))
    wave = lambda t: math.sin(TAU * cycles * t / m.duration)
    m.drive(bend=lambda t: -.9 * amount * wave(t), Lshrug=lambda t: .8 * amount * wave(t), Rshrug=lambda t: .8 * amount * wave(t),
            nod=lambda t: .5 * amount * wave(t))


def once(m, amount=1.0):
    """Standard start and end for a standing, one-off gesture."""
    m.key(0, stand(m))
    m.key(m.duration, stand(m))
    breathe(m, amount)


def pulse(t, start, end, ease=.15):
    """0 outside [start, end], 1 inside, with soft edges."""
    if t <= start or t >= end:
        return 0.0
    s = min(1, (t - start) / ease, (end - t) / ease)
    return s * s * (3 - 2 * s)


def place_foot(m, side, yaw, x=0.0, f=0.0):
    """Channels that put a foot where it would be after turning the whole body by yaw."""
    p, name = ('l', '左') if side == 'l' else ('r', '右')
    ankle = m.body.s.joints[name + '足首']
    moved = rotate(turn(yaw), (ankle[0] + FEET[p + 'x'] + x, ankle[1], ankle[2] - f))
    offset = sub(moved, ankle)
    return {p + 'x': offset[0], p + 'f': -offset[2], p + 'yaw': FEET[p + 'yaw'] + yaw}


def smooth(s):
    s = max(0.0, min(1.0, s))
    return s * s * (3 - 2 * s)


def gait(m, speed, stance, lift, sway=.28, bob=.16, drop=.38, narrow=.55, bend=2, arm=(.2, -.93, .3), arm_bend=.1, twist=7,
         heel=38, strike=16, elbow=(.4, -.3, -1), shape='relaxed', backward=False, hip=5):
    """A walk or run cycle in place, for ground moving past at `speed` (m/s).  stance is the share of the cycle a
    foot is down; less than half means there are moments with both feet in the air."""
    T, k = m.duration, m.k
    reach = speed / .08 * stance * T / 2                      # half the distance a foot covers while planted
    sign = -1 if backward else 1

    def foot(p):
        """(forward, height, pitch) through one cycle, touching down at p = 0."""
        p %= 1
        if p < stance:
            s = p / stance
            f = reach * (1 - 2 * s)
            down = -strike * (1 - smooth(s / .22))
            off = heel * smooth((s - .55) / .45) ** 1.4
            return f, 0.0, down + off
        s = (p - stance) / (1 - stance)
        e = s * s * (3 - 2 * s) * .75 + s * .25                # leaves and lands moving with the ground
        f = reach * (2 * e - 1)
        height = lift * k * math.sin(math.pi * s ** .8) ** 1.2
        pitch = heel * (1 - smooth(s / .75)) - strike * smooth((s - .5) / .5)
        return f, height, pitch

    for p, offset, out in (('l', 0.0, -1), ('r', .5, 1)):
        phase = lambda t, o=offset: (t / T * sign + o) % 1
        m.key(0, **{p + 'x': out * narrow, p + 'yaw': -out * 4, p + 'free': 0})
        m.drive(**{p + 'f': lambda t, ph=phase: foot(ph(t))[0], p + 'y': lambda t, ph=phase: foot(ph(t))[1],
                   p + 'pitch': lambda t, ph=phase: foot(ph(t))[2]})

    wave = lambda t, turns=1, shift=0.0: math.cos(TAU * (turns * (t / T * sign) - shift))
    middle = stance / 2                                         # left foot under the body
    m.key(0, y=-drop * k, bend=bend, f=0, x=0, tip=0, nod=-bend * .5)
    m.drive(
        x=lambda t: sway * wave(t, 1, middle), y=lambda t: bob * k * wave(t, 2, middle),
        hip_yaw=lambda t: -hip * wave(t, 1, .02), hip_roll=lambda t: -2.6 * wave(t, 1, middle - .08),
        twist=lambda t: twist * wave(t, 1, .02), turn=lambda t: -twist * .75 * wave(t, 1, .02),
        side=lambda t: 1.6 * wave(t, 1, middle - .08), bend=lambda t: .8 * wave(t, 2, .1), nod=lambda t: -.8 * wave(t, 2, .1))

    out, up, swing = arm
    for side, hand, shift in (('L', m.L, .5), ('R', m.R, 0.0)):  # each arm swings with the opposite leg
        for i in range(8):
            t = T * i / 8
            c = wave(t, 1, shift + .02)
            forward = swing * c + swing * .12
            m.key(t, hand(pos=(out - max(0, c) * .1, up + arm_bend * (.45 + .55 * c) + abs(c) * .03, forward), elbow=elbow, shape=shape, bend=5))


# ------------------------------------------------------------------------------------------------------- locomotion

@movement('idle', 'Idle', 'Moving', 7.2, loop=True, look=1)
def idle(m):
    m.key(0, stand(m))
    breathe(m)
    slow = lambda t, phase=0.0: math.sin(TAU * t / m.duration + phase) - math.sin(phase)
    m.drive(x=lambda t: .3 * slow(t), hip_roll=lambda t: -1.8 * slow(t), side=lambda t: 1.6 * slow(t),
            tip=lambda t: 1.5 * slow(t), turn=lambda t: 1.5 * slow(t, .8), hip_yaw=lambda t: 1.2 * slow(t))


@movement('walk', 'Walk', 'Moving', 1.0667, loop=True, look=.5, speed=1.05)
def walk(m):
    gait(m, 1.05, .61, 1.15)


@movement('run', 'Run', 'Moving', .6667, loop=True, look=.3, speed=2.9)
def run(m):
    gait(m, 2.9, .34, 3.4, sway=.12, bob=.5, drop=.95, narrow=.7, bend=11, arm=(.16, -.62, .32), arm_bend=.36, twist=12, heel=55,
         strike=8, elbow=(.45, -.35, -1), shape='grip', hip=9)


@movement('walk_back', 'Walk backward', 'Moving', 1.1333, loop=True, look=.6, speed=-.7)
def walk_back(m):
    gait(m, .7, .62, .95, bend=-1, arm=(.24, -.93, .16), twist=4, heel=28, strike=8, backward=True)


def side_step(m, direction):
    T, k, speed = m.duration, m.k, .42
    m.key(0, stand(m), y=-.55 * k)
    m.key(0, m.both(pos=(.33, -.88, .1), elbow=(.6, -.2, -1), bend=8))
    stance, reach = .6, speed / .08 * .6 * T / 2

    def foot(p):
        p %= 1
        if p < stance:
            return reach * (1 - 2 * p / stance), 0.0
        s = (p - stance) / (1 - stance)
        return reach * (2 * smooth(s) - 1), .8 * k * math.sin(math.pi * s)
    lead, follow = ('l', 'r') if direction > 0 else ('r', 'l')
    for p, offset in ((lead, 0.0), (follow, .5)):
        m.drive(**{p + 'x': lambda t, o=offset: direction * foot(t / T + o)[0], p + 'y': lambda t, o=offset: foot(t / T + o)[1],
                   p + 'pitch': lambda t, o=offset: foot(t / T + o)[1] * 9})
    m.key(0, lx=.1, rx=-.1)
    wave = lambda t, turns=1, shift=0.0: math.cos(TAU * (turns * t / T - shift))
    m.drive(x=lambda t: direction * .3 * wave(t, 1, .1), y=lambda t: .16 * k * wave(t, 2, .3), side=lambda t: direction * 2 * wave(t, 1, .1),
            hip_roll=lambda t: -direction * 2.5 * wave(t, 1, .1), twist=lambda t: 1.5 * wave(t))


@movement('step_left', 'Step left', 'Moving', .8667, loop=True, look=.8, speed=.42)
def step_left(m):
    side_step(m, 1)


@movement('step_right', 'Step right', 'Moving', .8667, loop=True, look=.8, speed=.42)
def step_right(m):
    side_step(m, -1)


def quarter_turn(m, angle):
    first, second = ('l', 'r') if angle > 0 else ('r', 'l')
    s = 1 if angle > 0 else -1
    m.key(0, stand(m))
    m.key(.12, turn=22 * s, eye_turn=6 * s, twist=6 * s)
    m.key(.1, yaw=0)
    m.key(.85, yaw=angle * .97)
    m.key(.5, turn=16 * s, twist=9 * s, y=-.35)
    m.key(.1, place_foot(m, first, 0), **{first + 'y': 0, first + 'pitch': 0})
    m.key(.32, **{first + 'y': .8, first + 'pitch': 14})
    m.key(.55, place_foot(m, first, angle), **{first + 'y': 0, first + 'pitch': 0})
    m.key(.5, place_foot(m, second, 0), **{second + 'y': 0, second + 'pitch': 12})
    m.key(.72, **{second + 'y': .8, second + 'pitch': 16})
    m.key(.98, place_foot(m, second, angle), **{second + 'y': 0, second + 'pitch': 0})
    end = stand(m)
    for p in 'lr':
        end.update(place_foot(m, p, angle))
    end['yaw'] = angle
    m.key(m.duration, end)


@movement('turn_left', 'Turn left', 'Moving', 1.1333, turn=90, look=0)
def turn_left(m):
    quarter_turn(m, 90)


@movement('turn_right', 'Turn right', 'Moving', 1.1333, turn=-90, look=0)
def turn_right(m):
    quarter_turn(m, -90)


@movement('jump', 'Jump', 'Moving', 1.5, look=.4)
def jump(m):
    k = m.k
    m.key(0, stand(m))
    m.key(.36, m.both(pos=(.3, -.78, -.45), elbow=(.3, .3, -1), shape='grip'), y=-2.7 * k, f=-.7, bend=27, hip_pitch=10, nod=-14, lpitch=0, rpitch=0,
          ly=0, ry=0, lfree=0, rfree=0)
    m.key(.54, m.both(pos=(.35, .1, .7), elbow=(.6, -.6, -.2), shape='open'), y=.35 * k, f=.1, bend=0, hip_pitch=0, nod=-8, lpitch=44, rpitch=44, ly=0, ry=0)
    m.key(.62, y=1.6 * k, ly=2.3 * k, ry=2.1 * k)
    m.key(.78, m.both(pos=(.42, .78, .25), elbow=(1, .1, -.1), shape='open'), smile(.9), face(あ=.5, 笑い=.7), y=5.0 * k, bend=-7, nod=-4, ly=6.3 * k, ry=5.4 * k,
          lpitch=50, rpitch=42, lf=-2.4, rf=-.6, lfree=1, rfree=1)
    m.key(1.02, m.both(pos=(.6, -.2, .35), elbow=(.6, -.2, -.6), shape='open'), y=-.7 * k, bend=9, ly=0, ry=0, lpitch=22, rpitch=22, lf=0, rf=0, lfree=0, rfree=0)
    m.key(1.14, y=-2.1 * k, f=-.5, bend=20, hip_pitch=6, nod=-8, lpitch=0, rpitch=0)
    m.key(1.5, stand(m), smile(0), face(あ=0, 笑い=0))


@movement('crouch', 'Crouch', 'Moving', 3.6, loop=True, look=.8)
def crouch(m):
    k = m.k
    m.key(0, stand(m), m.both(pos=(-.05, -.5, .62), elbow=(.8, -.6, .1), palm=(-.3, -1, 0), fingers=(-.8, -.1, .6)), y=-7.0 * k, f=.6 * k, bend=30, hip_pitch=6,
          nod=-22, lpitch=36, rpitch=36, lx=-.2, rx=.2, lyaw=12, ryaw=-12)
    breathe(m)


@movement('sneak', 'Sneak', 'Moving', 1.4667, loop=True, look=.4, speed=.55)
def sneak(m):
    gait(m, .55, .64, 1.7, sway=.3, bob=.12, drop=2.7, narrow=.45, bend=26, arm=(.1, -.45, .1), twist=5, heel=34, strike=-6, hip=4)
    for t in (0, m.duration / 2):
        s = 1 if t == 0 else -1
        for hand, d in ((m.L, 1), (m.R, -1)):
            m.key(t, hand(pos=(.12, -.34, .55 + .08 * s * d), elbow=(.8, -.7, -.3), palm=(-.2, -.8, .5), fingers=(-.2, .35, .9), shape='claw'))
    for side in 'LR':                       # the hands above replace the arm swing
        for name, channel in m.channels.items():
            if name.startswith(side):
                channel.keys = {t: v for t, v in channel.keys.items() if t in (0, m.duration / 2)}
    m.key(0, nod=-20)


# ---------------------------------------------------------------------------------------------------------- posture

def lap(m):
    return m.both(at=('belly', (.55, -1.75, 2.5)), palm=(-.1, -1, 0), fingers=(-.55, -.15, .8), elbow=(.75, -.6, -.6), shape='soft')


def seated(m):
    k = m.k
    return {**stand(m), **lap(m), 'y': -4.75 * k, 'f': -4.5 * k, 'bend': 3, 'hip_pitch': -4, 'lx': -.45, 'rx': .45, 'lyaw': 2, 'ryaw': -2, 'lf': -.1, 'rf': .25}


@movement('sit_down', 'Sit down', 'Posture', 1.7, next='sit_idle', look=.3, prop='stool')
def sit_down(m):
    k = m.k
    m.key(0, stand(m))
    m.key(.35, turn=18, nod=8, y=-.5 * k, f=-.6, bend=9)
    m.key(.85, m.both(pos=(.2, -.72, .42), elbow=(.6, -.3, -.8)), y=-3.0 * k, f=-3.0 * k, bend=33, hip_pitch=12, turn=6, nod=-10)
    m.key(1.25, lap(m), y=-4.95 * k, f=-4.6 * k, bend=14, hip_pitch=2, nod=-4)
    m.key(1.7, seated(m))


@movement('sit_idle', 'Sit', 'Posture', 7.2, loop=True, look=1, prop='stool')
def sit_idle(m):
    m.key(0, seated(m))
    breathe(m)
    slow = lambda t: math.sin(TAU * t / m.duration)
    m.drive(side=lambda t: 1.4 * slow(t), tip=lambda t: 1.8 * slow(t), twist=lambda t: 1.2 * slow(t))
    m.drive(lpitch=lambda t: 9 * pulse(t, 3.0, 3.8, .4) + 9 * pulse(t, 3.9, 4.7, .4))


@movement('stand_up', 'Stand up', 'Posture', 1.6, look=.4, prop='stool')
def stand_up(m):
    k = m.k
    m.key(0, seated(m))
    m.key(.5, m.both(pos=(.12, -.68, .5), elbow=(.7, -.3, -.7)), y=-4.6 * k, f=-3.4 * k, bend=38, hip_pitch=14, nod=-16, lf=-.4, rf=0)
    m.key(1.0, y=-1.6 * k, f=-1.0 * k, bend=20, hip_pitch=6, nod=-8)
    m.key(1.6, stand(m))


def kneeling(m):
    k = m.k
    return {**stand(m), **lap(m), 'y': -8.75 * k, 'f': .1, 'bend': 2, 'ly': -1.05, 'ry': -1.05, 'lpitch': 128, 'rpitch': 128, 'lfree': 1, 'rfree': 1,
            'lx': -.45, 'rx': .45, 'lyaw': 0, 'ryaw': 0, 'lf': 0, 'rf': 0}


@movement('kneel', 'Kneel', 'Posture', 2.0, next=False, look=.8)
def kneel(m):
    k = m.k
    m.key(0, stand(m))
    m.key(.7, m.both(pos=(.15, -.75, .45), elbow=(.7, -.3, -.7)), y=-4.6 * k, f=-.2, bend=22, nod=-6, lpitch=52, rpitch=52, lfree=0, rfree=0)
    m.key(1.2, y=-7.0 * k, f=.5 * k, bend=15, lpitch=88, rpitch=88, lfree=.4, rfree=.4)
    m.key(1.45, lfree=1, rfree=1, lpitch=112, rpitch=112, ly=-.6, ry=-.6)
    m.key(2.0, kneeling(m))


def lying(m):
    k = m.k
    return {**stand(m), **m.both(pos=(.34, -.9, .0), elbow=(1, 0, -.1), palm=(-.4, 0, -1), fingers=(.15, -1, 0), shape='relaxed'),
            'y': -(m.body.s.joints['上半身'][1] - 1.35), 'f': -4.0 * k, 'pitch': -90, 'bend': 3, 'nod': 6, 'lf': 8.1 * k, 'rf': 8.1 * k,
            'ly': -.6, 'ry': -.6, 'lpitch': -52, 'rpitch': -52, 'lfree': 1, 'rfree': 1, 'lx': -.3, 'rx': .3, 'lyaw': 14, 'ryaw': -14}


def lie_down_keys(m):
    k = m.k
    m.key(0, stand(m))
    m.key(.75, m.both(pos=(.3, -.75, .4), elbow=(.7, -.3, -.7)), y=-4.8 * k, f=-1.6 * k, bend=34, hip_pitch=8, nod=-10, lpitch=0, rpitch=0, lf=0, rf=0,
          ly=0, ry=0, lfree=0, rfree=0, pitch=0)
    m.key(1.45, m.both(pos=(.45, -.8, -.38), elbow=(.5, .2, -1), palm=(0, -1, 0), fingers=(.6, 0, -.8), shape='open'), y=-9.95 * k, f=-3.8 * k, bend=24, hip_pitch=-8,
          pitch=-16, nod=4, lf=1.2 * k, rf=1.4 * k)
    m.key(2.1, y=-10.7 * k, pitch=-52, bend=20, nod=16, lf=4.6 * k, rf=5.4 * k, ly=0, ry=0, lpitch=-14, rpitch=-20)
    m.key(3.0, lying(m))


@movement('lie_down', 'Lie down', 'Posture', 3.0, next='sleep', look=0)
def lie_down(m):
    lie_down_keys(m)


@movement('sleep', 'Sleep', 'Posture', 4.8, loop=True, look=0)
def sleep(m):
    m.key(0, lying(m), face(まばたき=1, お=.12), turn=9, tip=3)
    wave = lambda t: math.sin(TAU * t / m.duration)
    m.drive(bend=lambda t: -1.6 * wave(t), Lshrug=lambda t: 1.4 * wave(t), Rshrug=lambda t: 1.4 * wave(t), nod=lambda t: 1.2 * wave(t))


@movement('get_up', 'Get up', 'Posture', 3.0, look=0)
def get_up(m):
    lie_down_keys(m)
    for channel in m.channels.values():     # the same path, travelled backward
        channel.keys = {round(m.duration - t, 4): v for t, v in channel.keys.items()}


# --------------------------------------------------------------------------------------------------------- gestures

@movement('wave', 'Wave', 'Gesture', 2.6, look=1)
def wave(m):
    once(m)
    at = lambda lean: m.R(at=('eyes', (2.75 + lean * .5, -.5, .75)), palm=(0, .05, 1), fingers=(lean, 1, .05), elbow=(.75, -1, -.2), shape='open')
    m.key(.5, at(.1), smile(.9), tip=5, side=3, x=.2)
    for i, t in enumerate((.72, .94, 1.16, 1.38, 1.6, 1.82)):
        m.key(t, at(.48 if i % 2 == 0 else -.3))
    m.key(1.9, smile(.9), face(笑い=0), tip=5, side=3, x=.2)
    m.key(1.2, face(笑い=.8))
    m.key(2.6, smile(0), face(笑い=0))
    m.key(0, smile(0), face(笑い=0))


@movement('wave_big', 'Big wave', 'Gesture', 2.8, look=1)
def wave_big(m):
    k = m.k
    once(m, 0)
    m.key(0, smile(0), face(笑い=0, あ=0))
    for i in range(6):
        s = 1 if i % 2 == 0 else -1
        t = .5 + i * .3
        for hand, d in ((m.L, 1), (m.R, -1)):
            m.key(t, hand(pos=(.34 - .26 * s * d * -1, .84, .2), palm=(0, 0, 1), fingers=(.45 * s * d + .1, 1, 0), elbow=(1, -.1, 0), shape='open'))
        m.key(t, side=7 * s, x=.45 * s, hip_roll=-3 * s, tip=-3 * s)
        m.key(t, y=0, lpitch=14, rpitch=14)
        if i < 5:
            m.key(t + .15, y=-.7 * k, lpitch=0, rpitch=0)
    m.key(.5, smile(1), face(笑い=.9, あ=.7))
    m.key(2.1, smile(1), face(笑い=.9, あ=.6))
    m.key(2.8, smile(0), face(笑い=0, あ=0), lpitch=0, rpitch=0)


@movement('bow', 'Bow', 'Gesture', 2.6, look=0)
def bow(m):
    once(m, .5)
    front = m.both(at=('hip', (.3, -1.5, 2.2)), palm=(.1, 0, -1), fingers=(-.75, -1, .1), elbow=(1, -.3, -.3), shape='flat')
    together = dict(lx=-.75, rx=.75, lyaw=4, ryaw=-4)
    m.key(0, face(まばたき=0))
    m.key(.45, front, together, bend=0, nod=0)
    m.key(1.05, front, face(まばたき=.85), bend=47, hip_pitch=9, f=-1.5, nod=8)
    m.key(1.6, front, face(まばたき=.85), bend=47, hip_pitch=9, f=-1.5, nod=8)
    m.key(2.2, front, together, face(まばたき=0), bend=0, hip_pitch=0, f=0, nod=0)


@movement('nod', 'Nod yes', 'Gesture', 1.6, look=.5)
def nod(m):
    once(m, .5)
    m.key(0, smile(0))
    m.key(.28, nod=20, bend=2.5)
    m.key(.55, smile(.5), nod=-2, bend=0)
    m.key(.82, nod=17, bend=2)
    m.key(1.1, nod=-1, bend=0)
    m.key(1.6, smile(0))


@movement('shake_head', 'Shake head no', 'Gesture', 1.9, look=.3)
def shake_head(m):
    once(m, .5)
    m.key(0, face(困る=0))
    for t, a in ((.3, 24), (.6, -24), (.9, 21), (1.2, -18), (1.48, 8)):
        m.key(t, turn=a, twist=a * .08)
    m.key(.4, face(困る=.7), nod=4)
    m.key(1.3, face(困る=.7), nod=4)
    m.key(1.9, face(困る=0))


@movement('point', 'Point', 'Gesture', 2.2, look=.2)
def point(m):
    once(m)
    m.key(.3, m.R(pos=(.12, -.35, .5), palm=(-.6, -.6, 0), fingers=(0, .1, 1), elbow=(.8, -.8, -.4), shape='grip'))
    aim = m.R(pos=(-.04, .02, .975), palm=(-.35, -1, 0), fingers=(-.03, .04, 1), elbow=(.6, -1, 0), shape='point')
    m.key(.62, aim, twist=13, turn=-10, f=.25, bend=2)
    m.key(1.5, aim, twist=13, turn=-10, f=.25, bend=2)


@movement('beckon', 'Come here', 'Gesture', 2.6, look=1)
def beckon(m):
    once(m)
    m.key(0, smile(0))
    out = m.R(pos=(.08, -.16, .74), palm=(-.15, 1, .1), fingers=(-.05, .12, 1), elbow=(.5, -1, 0), shape='flat')
    pull = m.R(pos=(.08, .0, .5), palm=(-.15, .35, -1), fingers=(-.1, 1, .25), elbow=(.5, -1, 0), shape=(.2, .5, .55, .6, .65, 0))
    m.key(.45, out, smile(.7), bend=4)
    for i in range(3):
        m.key(.7 + i * .5, pull, bend=2)
        m.key(.95 + i * .5, out, bend=5)
    m.key(2.1, smile(.7))
    m.key(2.6, smile(0))


@movement('stop', 'Stop', 'Gesture', 2.0, look=.9)
def stop(m):
    once(m)
    m.key(0, face(真面目=0))
    m.key(.25, m.R(pos=(.15, -.2, .4), palm=(0, 0, 1), fingers=(0, 1, 0), elbow=(.6, -1, -.2), shape='flat'))
    push = m.R(pos=(-.02, .06, .88), palm=(0, .05, 1), fingers=(.02, 1, -.05), elbow=(.6, -1, 0), shape='open')
    m.key(.5, push, face(真面目=.9), twist=10, turn=-8, bend=1, f=.2)
    m.key(1.4, push, face(真面目=.9), twist=10, turn=-8, bend=1, f=.2)
    m.key(2.0, face(真面目=0))


@movement('thumbs_up', 'Thumbs up', 'Gesture', 2.2, look=1)
def thumbs_up(m):
    once(m)
    m.key(0, smile(0), face(ウィンク=0, ウインク=0))
    up = m.R(pos=(.02, -.2, .68), palm=(-1, 0, 0), fingers=(-.15, .1, 1), elbow=(.7, -1, -.1), shape='thumb')
    m.key(.5, up, smile(1), tip=-6, side=-2, twist=7)
    m.key(.62, m.R(pos=(.02, -.17, .72), palm=(-1, 0, 0), fingers=(-.15, .1, 1), elbow=(.7, -1, -.1), shape='thumb'))
    m.key(.75, up, face(ウィンク=1, ウインク=1))
    m.key(1.5, up, smile(1), face(ウィンク=1, ウインク=1), tip=-6, side=-2, twist=7)
    m.key(2.2, smile(0), face(ウィンク=0, ウインク=0))


@movement('peace', 'Peace sign', 'Gesture', 2.4, look=1)
def peace(m):
    once(m)
    m.key(0, smile(0), face(笑い=0))
    sign = m.R(at=('eyes', (2.1, -.75, 1.35)), palm=(.05, 0, 1), fingers=(.3, 1, .05), elbow=(.7, -1, -.2), shape='peace')
    hip = m.L(at=('hip', (1.75, .1, .5)), palm=(-1, 0, -.1), fingers=(-.5, -.6, .8), elbow=(1, 0, -.4), shape='soft')
    pose = dict(tip=-9, side=-5, x=.45, hip_roll=-6, twist=5, rpitch=16, rf=.5, ryaw=-16)
    m.key(.5, sign, hip, smile(1), pose)
    m.key(.75, face(笑い=.9))
    m.key(1.75, sign, hip, smile(1), face(笑い=.9), pose)
    m.key(2.4, smile(0), face(笑い=0))


@movement('clap', 'Clap', 'Gesture', 1.4667, loop=True, look=1)
def clap(m):
    m.key(0, stand(m), smile(.9), face(笑い=.6))
    beat = m.duration / 4
    pose = lambda gap: m.both(at=('chest', (gap, .15, 2.4)), palm=(-1, 0, .1), fingers=(-.1, .8, .75), elbow=(.8, -1, -.2), shape='flat')
    for i in range(4):
        m.key(i * beat, pose(.06))
        m.key((i + .5) * beat, pose(1.05))
    m.drive(nod=lambda t: 1.5 * math.cos(TAU * t / beat), y=lambda t: -.08 + .08 * math.cos(TAU * t / beat),
            side=lambda t: 1.5 * math.sin(TAU * t / m.duration))


@movement('handshake', 'Shake hands', 'Gesture', 3.0, look=1)
def handshake(m):
    once(m)
    m.key(0, smile(0))
    at = lambda up: m.R(pos=(-.1, -.36 + up, .66), palm=(-1, .1, 0), fingers=(-.12, .05, 1), elbow=(.5, -1, -.3), shape='cup')
    m.key(.55, m.R(pos=(-.08, -.36, .66), palm=(-1, .1, 0), fingers=(-.12, .05, 1), elbow=(.5, -1, -.3), shape='flat'), smile(.8), bend=5, twist=8, turn=-6, f=.3)
    m.key(.9, at(0))
    for i, t in enumerate((1.08, 1.26, 1.44, 1.62, 1.8, 1.98)):
        m.key(t, at(.055 if i % 2 == 0 else -.045))
    m.key(2.2, at(0), smile(.8), bend=5, twist=8, turn=-6, f=.3)
    m.key(1.2, nod=5)
    m.key(1.6, nod=0)
    m.key(3.0, smile(0))


@movement('high_five', 'High five', 'Gesture', 2.0, look=.8)
def high_five(m):
    once(m)
    m.key(0, smile(0), face(笑い=0, あ=0))
    ready = m.R(pos=(.16, .5, .42), palm=(0, 0, 1), fingers=(.05, 1, -.1), elbow=(.8, -.6, -.1), shape='open')
    hit = m.R(pos=(.02, .52, .78), palm=(0, -.15, 1), fingers=(0, 1, .15), elbow=(.8, -.7, 0), shape='open')
    m.key(.5, ready, smile(1), twist=-6, bend=-3)
    m.key(.85, ready, twist=-8, bend=-3, lpitch=0)
    m.key(1.02, hit, face(笑い=.8, あ=.6), twist=12, bend=5, f=.6, lpitch=0, rpitch=16)
    m.key(1.25, m.R(pos=(.08, .5, .6), palm=(0, 0, 1), fingers=(.05, 1, 0), elbow=(.8, -.6, 0), shape='open'), smile(1), twist=5, bend=1)
    m.key(2.0, smile(0), face(笑い=0, あ=0))


@movement('salute', 'Salute', 'Gesture', 2.2, look=.6)
def salute(m):
    once(m, .5)
    m.key(0, face(真面目=0))
    brow = m.R(at=('eyes', (.95, .75, .35)), palm=(.05, -.9, .45), fingers=(-.85, .55, .1), elbow=(1, -.25, .1), shape='flat', point='tip')
    straight = dict(lx=-.8, rx=.8, bend=-3, nod=2)
    m.key(.4, brow, face(真面目=.8), straight)
    m.key(1.5, brow, face(真面目=.8), straight)
    m.key(1.8, m.R(pos=(.4, -.3, .55), palm=(-.5, -.6, 0), fingers=(-.2, .2, 1), elbow=(.8, -.6, -.2), shape='flat'))
    m.key(2.2, face(真面目=0))


@movement('shrug', 'Shrug', 'Gesture', 2.0, look=.9)
def shrug(m):
    once(m, .4)
    m.key(0, face(困る=0, ん=0, m=0))
    out = m.both(pos=(.42, -.42, .42), palm=(.1, 1, .15), fingers=(.8, .05, .7), elbow=(.25, -1, -.5), shape='open')
    m.key(.45, out, face(困る=.9, ん=.5), Lshrug=17, Rshrug=17, tip=-9, nod=3)
    m.key(1.15, out, face(困る=.9, ん=.5), Lshrug=15, Rshrug=15, tip=-9, nod=3)
    m.key(2.0, face(困る=0, ん=0))


@movement('blow_kiss', 'Blow a kiss', 'Gesture', 2.6, look=1)
def blow_kiss(m):
    once(m)
    m.key(0, smile(0), face(う=0, ウィンク=0, ウインク=0, まばたき=0))
    lips = m.R(at=('mouth', (.1, -.15, .3)), palm=(-.35, -.15, -1), fingers=(-.75, .9, 0), elbow=(.7, -1, .1), shape='flat', point='tip')
    m.key(.55, lips, face(う=.9, まばたき=.7), nod=5, tip=4)
    m.key(.9, lips, face(う=.9, まばたき=.7), nod=5, tip=4)
    away = m.R(pos=(.16, -.02, .82), palm=(-.1, 1, .1), fingers=(-.1, .15, 1), elbow=(.6, -1, 0), shape='flat')
    m.key(1.3, away, smile(.9), face(う=.2, まばたき=0, ウィンク=1, ウインク=1), nod=-5, tip=-6, twist=9, bend=4, f=.35)
    m.key(1.9, away, smile(.9), face(う=0, ウィンク=1, ウインク=1), nod=-5, tip=-6, twist=9, bend=3, f=.35)
    m.key(2.6, smile(0), face(ウィンク=0, ウインク=0))


@movement('heart', 'Heart', 'Gesture', 2.6, look=1)
def heart(m):
    once(m)
    m.key(0, smile(0), face(笑い=0))
    # The big version: arms make the outline of a heart, fingertips meeting on top of the head
    pose = lambda up: m.both(pos=(.13, .8 + up, .03), palm=(-.6, -.8, 0), fingers=(-.8, -.6, .05), elbow=(1, .1, 0), shape='flat')
    m.key(.35, m.both(pos=(.5, .35, .25), palm=(-.6, -.3, .5), fingers=(.1, 1, .1), elbow=(1, -.4, 0), shape='soft'))
    m.key(.75, pose(.03), smile(1), tip=0, side=0, y=0, lpitch=0, rpitch=0)
    m.key(1.0, pose(0), face(笑い=.9), tip=8, side=6, x=.3)
    m.key(1.4, pose(0), tip=-7, side=-6, x=-.3)
    m.key(1.9, pose(0), smile(1), face(笑い=.9), tip=5, side=4, x=.2)
    m.key(2.6, smile(0), face(笑い=0))


# ---------------------------------------------------------------------------------------------------------- feelings

@movement('laugh', 'Laugh', 'Feeling', 2.8, look=.4)
def laugh(m):
    once(m, 0)
    m.key(0, smile(0), face(笑い=0, あ=0))
    mouth = m.R(at=('mouth', (.35, -.75, 1.25)), palm=(-.35, .25, -1), fingers=(-.85, .8, 0), elbow=(.6, -1, .1), shape='soft')
    belly = m.L(at=('belly', (.2, .1, 1.1)), palm=(-.1, 0, -1), fingers=(-1, -.1, .1), elbow=(1, -.4, 0), shape='soft')
    m.key(.45, mouth, belly, smile(1), face(笑い=1, あ=.6), bend=5, nod=-6)
    m.key(1.0, bend=15, nod=8, side=3)
    m.key(1.6, bend=4, nod=-7, side=-3)
    m.key(2.15, mouth, belly, smile(1), face(笑い=1, あ=.5), bend=11, nod=4, side=0)
    m.key(2.8, smile(0), face(笑い=0, あ=0))
    shake = lambda t: pulse(t, .3, 2.4, .3) * math.sin(TAU * 4.5 * t)
    m.drive(bend=lambda t: 1.5 * shake(t), Lshrug=lambda t: 3 * shake(t), Rshrug=lambda t: 3 * shake(t), y=lambda t: .06 * shake(t), m_あ=lambda t: .18 * shake(t))


@movement('cry', 'Cry', 'Feeling', 3.0, loop=True, look=0)
def cry(m):
    eyes = lambda up, d: m.both(at=('eyes', (.5 + d, -.75 + up, .95)), palm=(-.45, -.1, -1), fingers=(-.45, .95, .1), elbow=(.4, -1, .35), shape=(.5, .75, .8, .85, .9, 0))
    m.key(0, stand(m), eyes(0, 0), {**face(困る=1, 涙=1, まばたき=.8), 'm_∧': .6}, bend=12, nod=15, lyaw=-4, ryaw=4)
    for i in range(1, 6):
        m.key(i * .5, eyes(.13 if i % 2 else 0, .12 if i % 2 else 0))
    sob = lambda t: max(0, math.sin(TAU * t / .75)) * (1 if t < 1.5 else .35)
    m.drive(Lshrug=lambda t: 5 * sob(t), Rshrug=lambda t: 5 * sob(t), bend=lambda t: -2 * sob(t), side=lambda t: 1.5 * math.sin(TAU * t / 3), m_あ=lambda t: .2 * sob(t))


@movement('angry', 'Angry', 'Feeling', 2.4, loop=True, look=.9)
def angry(m):
    under = m.R(at=('chest', (-.3, -.75, .5)), palm=(-.35, .1, -1), fingers=(-1, .3, -.55), elbow=(1, -.75, 0), shape='flat', point='wrist')
    over = m.L(at=('chest', (-.25, -1.15, 1.0)), palm=(-.5, .2, -1), fingers=(-1, .45, -.5), elbow=(1, -.75, .05), shape='soft', point='wrist')
    m.key(0, stand(m), under, over, {**face(怒り=1, じと目=.25), 'm_∧': .7}, x=.45, hip_roll=-4, side=3, nod=4, tip=-3, twist=-3, rf=.8, ryaw=-20)
    breathe(m, 1.2)
    tap = lambda t: sum(pulse(t, a, a + .3, .12) for a in (.2, .55, .9, 1.25))
    m.drive(rpitch=lambda t: -15 * tap(t))


@movement('cheer', 'Cheer', 'Feeling', 2.0, look=.6)
def cheer(m):
    k = m.k
    once(m, 0)
    m.key(0, smile(0), face(笑い=0, あ=0))
    up = m.both(pos=(.3, .86, .14), palm=(-.2, 0, 1), fingers=(.05, 1, 0), elbow=(1, .2, .1), shape='fist')
    down = m.both(pos=(.16, -.1, .36), palm=(-1, 0, .1), fingers=(0, .9, .4), elbow=(.8, -1, 0), shape='fist')
    m.key(.3, down, y=-1.7 * k, bend=12, nod=2, lpitch=0, rpitch=0, ly=0, ry=0)
    for start in (.3, .98):
        m.key(start + .14, y=.3, lpitch=34, rpitch=34, ly=0, ry=0)
        m.key(start + .3, up, y=2.4 * k, bend=-5, nod=-9, ly=2.1 * k, ry=2.1 * k, lpitch=32, rpitch=32)
        m.key(start + .47, y=0, ly=0, ry=0, lpitch=20, rpitch=20)
        m.key(start + .6, m.both(pos=(.3, .5, .3), palm=(-.4, 0, 1), fingers=(0, 1, .1), elbow=(1, -.5, .1), shape='fist'), y=-1.4 * k, bend=6, nod=-2, lpitch=0, rpitch=0)
    m.key(.5, smile(1), face(笑い=1, あ=.9))
    m.key(1.5, smile(1), face(笑い=1, あ=.7))
    m.key(2.0, smile(0), face(笑い=0, あ=0))


@movement('think', 'Think', 'Feeling', 4.8, loop=True, look=.15)
def think(m):
    chin = m.R(at=('mouth', (.3, -.45, .5)), palm=(-.5, .35, -.8), fingers=(-.5, .95, .05), elbow=(.25, -1, .3), shape=(.1, .3, .75, .85, .9, 0), point='tip')
    prop = m.L(at=('belly', (-.05, .35, .75)), palm=(-.2, .7, -.75), fingers=(-1, .05, -.05), elbow=(1, -.7, 0), shape='soft', point='wrist')
    m.key(0, stand(m), chin, prop, face(真面目=.5, 困る=.25, ん=.4), tip=-8, nod=3, x=-.4, hip_roll=4, side=-3, lf=.5, lyaw=16)
    m.key(1.0, turn=0, eye_turn=0, eye_nod=0)
    m.key(1.6, turn=9, nod=-7, eye_turn=5, eye_nod=-5)
    m.key(3.2, turn=11, nod=-8, eye_turn=6, eye_nod=-5)
    m.key(3.9, turn=0, nod=3, eye_turn=0, eye_nod=0)
    breathe(m)


@movement('surprised', 'Surprised', 'Feeling', 2.0, look=.8)
def surprised(m):
    once(m, 0)
    m.key(0, face(びっくり=0, お=0, 上=0))
    jolt = m.both(pos=(.26, .02, .42), palm=(-.15, 0, 1), fingers=(.15, 1, .1), elbow=(.8, -.9, -.2), shape='open')
    m.key(.08, bend=3)
    m.key(.26, jolt, face(びっくり=.9, お=.8, 上=.8), y=.35, f=-1.0, bend=-9, nod=-3, Lshrug=9, Rshrug=9, lpitch=20, rpitch=20)
    m.key(.45, y=-.5, lpitch=0, rpitch=0, f=-1.0, bend=-5, Lshrug=6, Rshrug=6)
    m.key(1.3, jolt, face(びっくり=.8, お=.5, 上=.8), y=-.3, f=-.9, bend=-4, nod=0, Lshrug=5, Rshrug=5)
    m.key(2.0, face(びっくり=0, お=0, 上=0))


@movement('shy', 'Shy', 'Feeling', 4.0, loop=True, look=.25)
def shy(m):
    clasp = m.both(at=('hip', (.22, -1.45, 2.3)), palm=(.0, .1, -1), fingers=(-.7, -1, .15), elbow=(1, -.4, -.3), shape='cup')
    m.key(0, stand(m), clasp, face(照れ=1, 頬赤=1, 困る=.6), smile(.4), nod=13, turn=-12, eye_nod=3, lyaw=-9, ryaw=9, lx=-.5, rx=.5, Lshrug=4, Rshrug=4)
    m.key(1.5, turn=-16)
    m.key(2.1, turn=6, nod=6)
    m.key(2.9, turn=6, nod=6)
    m.key(3.5, turn=-12, nod=13)
    wave = lambda t: math.sin(TAU * t / 2)
    m.drive(twist=lambda t: 6 * wave(t), hip_yaw=lambda t: 5 * wave(t), x=lambda t: .18 * wave(t))
    breathe(m, .8)


@movement('sigh', 'Sigh', 'Feeling', 3.2, look=.2)
def sigh(m):
    once(m, 0)
    m.key(0, face(困る=0, お=0, じと目=0))
    m.key(.8, face(困る=.5), bend=-6, nod=-7, Lshrug=9, Rshrug=9, y=.05)
    m.key(1.6, m.both(pos=(.17, -.94, .17), elbow=(.6, -.3, -1), bend=8), face(困る=.9, お=.45, じと目=.6), bend=17, nod=20, Lshrug=-5, Rshrug=-5, Lpush=9, Rpush=9, y=-.3)
    m.key(2.4, face(困る=.9, お=0, じと目=.6), bend=17, nod=22, Lshrug=-5, Rshrug=-5, Lpush=9, Rpush=9, y=-.3)
    m.key(3.2, face(困る=0, じと目=0))


# --------------------------------------------------------------------------------------------------------- everyday

@movement('talk', 'Talk', 'Everyday', 6.4, loop=True, look=1)
def talk(m):
    m.key(0, stand(m), smile(.35))
    # Both hands, then one at a time, returning to rest between phrases
    m.key(.7, m.both(pos=(.2, -.5, .5), palm=(-.35, .9, .1), fingers=(.15, .1, 1), elbow=(.5, -1, -.4), shape='soft'), nod=5, bend=3)
    m.key(1.1, m.both(pos=(.3, -.46, .52), palm=(-.2, 1, .1), fingers=(.35, .15, 1), elbow=(.5, -1, -.4), shape='open'), nod=-2)
    m.key(1.6, m.both(pos=(.22, -.52, .48), palm=(-.4, .85, .1), fingers=(.15, .1, 1), elbow=(.5, -1, -.4), shape='soft'), nod=3, tip=3)
    m.key(2.4, stand_arm(m, 'L'), m.R(pos=(.14, -.3, .52), palm=(-.7, .2, .5), fingers=(-.1, .75, .7), elbow=(.6, -1, -.3), shape='pinch'), twist=5, tip=4)
    for i in range(4):
        m.key(2.7 + i * .25, m.R(pos=(.14, -.3 + (.06 if i % 2 == 0 else -.03), .54), palm=(-.7, .2, .5), fingers=(-.1, .75, .7), elbow=(.6, -1, -.3), shape='pinch'),
              nod=5 if i % 2 else 0)
    m.key(4.1, stand_arm(m, 'R'), stand_arm(m, 'L'), twist=0, tip=-2, nod=0)
    m.key(4.7, m.L(pos=(.36, -.42, .46), palm=(0, 1, .2), fingers=(.6, .1, .8), elbow=(.4, -1, -.4), shape='open'), twist=5, tip=-5, side=2)
    m.key(5.4, m.L(pos=(.34, -.46, .46), palm=(0, 1, .2), fingers=(.6, .05, .8), elbow=(.4, -1, -.4), shape='open'), twist=5, tip=-4, side=2, nod=4)
    m.key(6.1, stand_arm(m, 'L'), twist=0, tip=0, side=0, nod=0)
    # Mouth shapes at about six syllables a second, with pauses between the phrases
    phrases = [(.25, 'あいうえおあえいあ'), (2.05, 'おあいえうあおえあい'), (4.35, 'えあおいあうえあ')]
    vowels = 'あいうえお'
    for v in vowels:
        m.key(0, **{'m_' + v: 0})
    for start, text in phrases:
        for i, v in enumerate(text):
            t = start + i * .165
            for other in vowels:
                m.key(t, **{'m_' + other: (.75 if v in 'あお' else .6) * (.8 + .2 * math.sin(i * 2.1)) if other == v else 0})
        for v in vowels:
            m.key(start - .1, **{'m_' + v: 0})
            m.key(start + len(text) * .165, **{'m_' + v: 0})
    breathe(m, .7)


def stand_arm(m, side):
    return {n: v for n, v in stand(m).items() if n[0] == side}


@movement('look_around', 'Look around', 'Everyday', 4.4, look=0)
def look_around(m):
    once(m)
    m.key(.7, turn=42, eye_turn=9, twist=12, nod=-2, hip_yaw=4)
    m.key(1.5, turn=46, eye_turn=6, twist=14, nod=2, hip_yaw=4)
    m.key(2.3, turn=-40, eye_turn=-9, twist=-12, nod=-3, hip_yaw=-4)
    m.key(3.1, turn=-46, eye_turn=-6, twist=-14, nod=1, hip_yaw=-4)
    m.key(3.7, turn=-10, eye_turn=0, twist=-3, nod=-8, hip_yaw=0)


@movement('stretch', 'Stretch', 'Everyday', 4.4, look=0)
def stretch(m):
    once(m, 0)
    m.key(0, face(まばたき=0, 笑い=0, う=0))
    m.key(.6, m.both(at=('chest', (.25, .6, 2.4)), palm=(-.2, .1, 1), fingers=(-1, .15, .1), elbow=(1, -.4, 0), shape='cup'))
    top = lambda up: m.both(pos=(-.12, .9 + up, .06), palm=(-.1, 1, 0), fingers=(-1, .15, .15), elbow=(1, .2, .2), shape='cup')
    m.key(1.4, top(0), face(笑い=.8), bend=-7, nod=-9)
    m.key(2.1, top(.06), face(笑い=1, う=.4), bend=-13, nod=-14, y=.4, lpitch=27, rpitch=27, Lshrug=6, Rshrug=6)
    m.key(2.7, top(.06), face(笑い=1, う=.4), bend=-13, nod=-14, y=.4, lpitch=27, rpitch=27, Lshrug=6, Rshrug=6, side=7)
    m.key(3.3, m.both(pos=(.75, .3, .1), palm=(0, -1, 0), fingers=(1, .2, 0), elbow=(.3, -1, -.3), shape='open'), face(笑い=.3, う=0), bend=-2, nod=0, y=0, lpitch=0,
          rpitch=0, Lshrug=0, Rshrug=0, side=0)
    m.key(4.4, face(笑い=0))


@movement('yawn', 'Yawn', 'Everyday', 3.4, look=.1)
def yawn(m):
    once(m, 0)
    m.key(0, face(まばたき=0, あ=0, 困る=0))
    cover = m.R(at=('mouth', (.3, -.35, 1.15)), palm=(-.4, .1, -1), fingers=(-.8, .85, 0), elbow=(.6, -1, .1), shape='soft')
    m.key(.7, cover, face(まばたき=.6, あ=.3, 困る=.3), nod=-4, bend=-2)
    m.key(1.3, face(まばたき=1, あ=1, 困る=.7), nod=-15, bend=-7, Lshrug=9, Rshrug=9)
    m.key(2.0, cover, face(まばたき=1, あ=.95, 困る=.7), nod=-14, bend=-6, Lshrug=8, Rshrug=8)
    m.key(2.6, face(まばたき=.4, あ=0, 困る=.2), nod=5, bend=4, Lshrug=-2, Rshrug=-2)
    m.key(3.4, face(まばたき=0, 困る=0))


@movement('pick_up', 'Pick something up', 'Everyday', 3.0, look=.1)
def pick_up(m):
    k = m.k
    once(m, 0)
    m.key(.35, nod=18, bend=6)
    low = dict(y=-6.3 * k, f=-.7 * k, bend=40, hip_pitch=10, lpitch=22, rpitch=30, rf=-1.6, lf=.6)
    m.key(1.0, m.R(pos=(-.05, -.78, .56), palm=(-.6, -.5, -.3), fingers=(-.1, -1, .45), elbow=(.7, -.2, -.6), shape='open'),
          m.L(pos=(-.05, -.42, .58), palm=(-.2, -1, 0), fingers=(-.6, -.1, .8), elbow=(.8, -.6, 0), shape='soft'), low, nod=6)
    m.key(1.3, m.R(pos=(-.05, -.82, .54), palm=(-.6, -.5, -.3), fingers=(-.1, -1, .45), elbow=(.7, -.2, -.6), shape='grip'), low, nod=8)
    m.key(1.45, low)
    hold = m.R(pos=(-.05, -.33, .5), palm=(-.6, .75, .1), fingers=(-.45, .1, 1), elbow=(.6, -1, -.4), shape='cup')
    m.key(2.1, hold, stand_arm(m, 'L'), FEET, y=0, f=0, bend=5, hip_pitch=0, lpitch=0, rpitch=0, rf=0, lf=0, nod=16)
    m.key(2.5, hold, nod=14, bend=3)


@movement('drink', 'Drink', 'Everyday', 3.8, look=.2)
def drink(m):
    once(m)
    m.key(0, face(う=0, まばたき=0))
    ready = m.R(pos=(-.02, -.36, .5), palm=(-1, .0, .1), fingers=(-.25, .1, 1), elbow=(.6, -1, -.4), shape='grip')
    sip = lambda tilt: m.R(at=('mouth', (.3, -.55 + tilt * .3, 1.2)), palm=(-1, .1, -.3), fingers=(-.55, .1 + tilt, .75), elbow=(.75, -.8 + tilt * .3, .1), shape='grip')
    m.key(.6, ready, nod=6)
    m.key(1.25, sip(0), face(う=.5), nod=-2)
    m.key(1.8, sip(.5), face(う=.5, まばたき=.8), nod=-16, bend=-4)
    m.key(2.5, sip(.6), face(う=.5, まばたき=.8), nod=-18, bend=-5)
    m.key(3.0, ready, face(う=0, まばたき=0), nod=2, bend=0)


@movement('dance', 'Dance', 'Everyday', 4.0, loop=True, look=.4)
def dance(m):
    k, beat = m.k, .5
    m.key(0, stand(m), smile(1), y=-.8 * k)
    # Eight counts: step side to side, arms alternating high and low, then rolling the hands and pointing up
    high = lambda hand: hand(pos=(.34, .82, .2), palm=(.1, 0, 1), fingers=(.25, 1, 0), elbow=(1, 0, 0), shape='open')
    low = lambda hand: hand(pos=(.55, -.62, .2), palm=(0, -1, .2), fingers=(.9, -.2, .3), elbow=(.4, .1, -1), shape='flat')
    near = lambda hand, up: hand(at=('chest', (.75, up, 2.2)), palm=(-.6, 0, -.7), fingers=(-.8, .6, .1), elbow=(1, -.6, 0), shape='grip')
    for i in range(8):
        s = 1 if i % 2 == 0 else -1
        t = i * beat
        m.key(t, x=1.05 * s, hip_roll=-7 * s, side=8 * s, hip_yaw=7 * s, twist=-6 * s, tip=5 * s, turn=5 * s)
        if i < 4:
            m.key(t, high(m.L if s > 0 else m.R), low(m.R if s > 0 else m.L))
        elif i < 6:
            m.key(t, near(m.L, .9 if s > 0 else -.3), near(m.R, -.3 if s > 0 else .9))
            m.key(t + beat / 2, near(m.L, -.3 if s > 0 else .9), near(m.R, .9 if s > 0 else -.3))
        else:
            m.key(t, high(m.R), m.L(at=('hip', (1.75, .1, .5)), palm=(-1, 0, -.1), fingers=(-.5, -.6, .8), elbow=(1, 0, -.4), shape='soft'))
        lead, trail = ('l', 'r') if s > 0 else ('r', 'l')
        m.key(t, **{lead + 'pitch': 0, trail + 'pitch': 26, lead + 'x': 1.0 * s, trail + 'x': .25 * s, lead + 'y': 0, trail + 'y': 0})
        m.key(t + beat / 2, **{trail + 'y': .5, lead + 'y': 0, trail + 'pitch': 14})
    m.drive(y=lambda t: .45 * k * math.cos(TAU * t / beat) * -1, nod=lambda t: 3 * math.cos(TAU * t / beat))
    m.key(0, face(笑い=.0))
    m.key(2.0, face(笑い=.9))
    m.key(3.0, face(笑い=.9))
    m.key(3.5, face(笑い=0))


# ------------------------------------------------------------------------------------------------------------ output

def build(spec, body):
    motion = Motion(body, spec['duration'], spec.get('loop', False))
    spec['make'](motion)
    return motion.frames()


def write_set(folder, rig=None, only=None):
    """All movements for one skeleton."""
    folder.mkdir(parents=True, exist_ok=True)
    body = Body(Skeleton.from_rig(rig) if rig else Skeleton())
    chosen = [spec for spec in MOVEMENTS if not only or spec['id'] in only]
    for spec in chosen:
        write_vmd(folder / (spec['id'] + '.vmd'), build(spec, body))
    return f'{len(chosen)} movements in {folder}'


def write_index(path):
    lines = ['-- Generated by tools/make_motions.py.  Times are in the clips; this is how they are used.', 'return {']
    for spec in MOVEMENTS:
        fields = [f'id = "{spec["id"]}"', f'label = "{spec["label"]}"', f'category = "{spec["category"]}"']
        for name in ('loop', 'next', 'look', 'speed', 'turn', 'prop'):
            if name in spec:
                value = spec[name]
                fields.append(f'{name} = ' + (str(value).lower() if isinstance(value, bool) else f'"{value}"' if isinstance(value, str) else str(value)))
        lines.append('  { ' + ', '.join(fields) + ' },')
    path.write_text('\n'.join(lines + ['}', '']), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--fit', nargs='*', metavar='CHARACTER', help='also write fitted sets, for the characters named or else all of them')
    parser.add_argument('--only', help='comma separated movements to rebuild')
    args = parser.parse_args()
    only = args.only and args.only.split(',')
    jobs = [(ROOT / 'motions', None, only)]
    if args.fit is not None:
        jobs += [(rig.parent / 'motions', rig, only) for rig in sorted((ROOT / 'characters').glob('*/rig.lua'))
                 if not args.fit or rig.parent.name in args.fit]
    with ProcessPoolExecutor() as pool:
        for result in [pool.submit(write_set, *job) for job in jobs]:
            print(result.result(), flush=True)
    write_index(ROOT / 'motions' / 'index.lua')


if __name__ == '__main__':
    main()
