"""How the robot finds its own cameras: the sums alone, with pretend hands and pictures. No arm, no simulation, no screen."""

import math
import random

from .bench import unittest

try:
    import cv2
    import numpy as np
except ImportError:
    raise unittest.SkipTest("Needs numpy and opencv")

from station import selfsee
from station.selfsee import Camera


def camera(place, point, f=450.0, bend=0.0, size=(640, 480), known=False):
    """One that stands at `place` and looks at `point`."""
    ahead = np.subtract(point, place) / np.linalg.norm(np.subtract(point, place))
    right = np.cross(ahead, [1.0, 0, 0] if abs(ahead[2]) > 0.9 else [0, 0, 1.0])
    right /= np.linalg.norm(right)
    found = Camera(size, (f, (size[0] - 1) / 2, (size[1] - 1) / 2) if known else None)
    found.lens[0], found.lens[3] = f, bend
    found.place, found.axes = np.array(place, dtype=float), np.stack([right, np.cross(ahead, right), ahead], axis=1)
    return found


class Hand:
    """A pretend model of the arms: a hand is a box at its place. A pose is (x, y, z, turn, whether the hand is open)."""

    @staticmethod
    def corners(pose):
        x, y, z, turn, _ = pose
        box = np.array([[a, b, c] for a in (-0.02, 0.02) for b in (-0.05, 0.05) for c in (0, 0.07)])
        way = np.array([[math.cos(turn), -math.sin(turn), 0], [math.sin(turn), math.cos(turn), 0], [0, 0, 1]])
        return box @ way.T + [x, y, z]

    def middle(self, arm, *poses):
        return np.mean([self.corners(pose).mean(axis=0) for pose in poses], axis=0)

    def changes(self, seen_by, arm, before, after):
        mask = np.zeros(seen_by.size[::-1], np.uint8)
        if min(seen_by.far(corner) for corner in self.corners(before)) > 0.05:
            cv2.fillConvexPoly(mask, cv2.convexHull(np.round(seen_by.pixels(self.corners(before))).astype(np.int32)), 1)
        return mask.astype(bool)


def places(r, n):
    return [(r.uniform(0.2, 0.5), r.uniform(-0.6, 0.1), r.uniform(0.18, 0.5), r.uniform(-1, 1)) for _ in range(n)]


class Finding(unittest.TestCase):
    def pairs(self, real, n, seed=1, off=0.0, arm=0):
        r, hand = random.Random(seed), Hand()
        return [(arm, (*p, 1), (*p, 0), hand.changes(real.of(arm), arm, tuple(v + r.gauss(0, off) for v in p) + (1,), None) * np.uint8(2))
                for p in ((x, y - 0.5 * arm, *rest) for x, y, *rest in places(r, n))]

    def off(self, real, found):
        """How far off the places on the ground are that the found camera gives, in metres: the middle and the worst."""
        away = []
        for x in np.linspace(0.2, 0.5, 5):
            for y in np.linspace(-0.55, 0.05, 6):
                spot = real.pixels([[x, y, 0.0]])[0]
                if (spot > 0).all() and (spot < real.size).all():
                    way = found.axes @ selfsee.ray(found.lens, *spot)
                    place = found.place - way * found.place[2] / way[2]
                    away.append(math.hypot(place[0] - x, place[1] - y))
        return np.mean(away), max(away)

    def test_where_nothing_changed_nothing_looks_like_a_hand(self):
        """OpenCV compares an empty part of a picture with anything and may call it the same."""
        r = random.Random(3)
        for _ in range(60):
            should = np.zeros((480, 640), np.uint8)
            corners = cv2.boxPoints(((r.uniform(60, 580), r.uniform(60, 420)), (r.uniform(15, 60), r.uniform(10, 30)), r.uniform(0, 90)))
            cv2.fillConvexPoly(should, np.round(corners).astype(np.int32), 1)
            seen = cv2.dilate(np.roll(should, 7, axis=1), np.ones((3, 3), np.uint8)) * 2
            self.assertLess(math.dist(selfsee.slid(should, seen, 40), (7, 0)), 1.5)
        self.assertIsNone(selfsee.slid(should, 0 * seen, 40))

    def test_a_camera_that_nobody_measured_is_found_with_its_lens(self):
        for n, (place, f, bend) in enumerate((((0.4, -0.3, 1.15), 380, -0.06), ((0.42, -0.2, 0.95), 520, 0.0), ((1.25, -0.5, 0.6), 470, 0.0), ((0.4, 0.75, 0.5), 430, -0.04))):
            real, found = camera(place, (0.35, -0.25, 0.05), f, bend), Camera((640, 480))
            self.assertGreaterEqual(selfsee.find(Hand(), found, self.pairs(real, 16, seed=n, off=0.002)), 12)
            middle, worst = self.off(real, found)
            self.assertLess(middle, 0.02, place)
            self.assertLess(worst, 0.03, place)
            self.assertLess(max(selfsee.proof(Hand(), found, self.pairs(real, 4, seed=50 + n))), 0.015)

    def test_the_proof_fails_when_the_camera_is_somewhere_else(self):
        real, found = camera((0.4, -0.3, 1.1), (0.35, -0.25, 0)), Camera((640, 480))
        self.assertTrue(selfsee.find(Hand(), found, self.pairs(real, 16)))
        moved = camera((0.43, -0.3, 1.1), (0.41, -0.25, 0))
        self.assertGreater(max(selfsee.proof(Hand(), found, self.pairs(moved, 4, seed=9))), 0.03)
        nothing = [(*one, seen * 0) for *one, seen in self.pairs(real, 4, seed=9)]
        self.assertEqual(set(selfsee.proof(Hand(), found, nothing)), {math.inf})

    def test_people_who_walk_by_do_not_matter_and_too_little_is_no_answer(self):
        real, found = camera((0.4, -0.3, 1.1), (0.35, -0.25, 0), 450), Camera((640, 480))
        pairs = self.pairs(real, 16)
        for k in range(5):  # somebody is larger than the fingers, now and then
            cv2.rectangle(pairs[3 * k][3], (20 + 90 * k, 5), (110 + 90 * k, 130), 2, -1)
        self.assertGreaterEqual(selfsee.find(Hand(), found, pairs), 9)
        self.assertLess(self.off(real, found)[1], 0.03)
        self.assertEqual(selfsee.find(Hand(), Camera((640, 480)), pairs[:5]), 0)
        r = np.random.default_rng(3)
        noise = [(*one, cv2.circle(np.zeros((480, 640), np.uint8), tuple(int(v) for v in r.uniform(60, 420, 2)), 20, 1, -1)) for *one, _ in self.pairs(real, 16)]
        self.assertLess(selfsee.find(Hand(), Camera((640, 480)), noise), 8)

    def test_a_few_places_that_fit_by_chance_are_not_sure(self):
        """Hands that were only high up do not tell the lens from the distance, however well they fit."""
        real = camera((0.4, -0.3, 1.1), (0.35, -0.25, 0), known=True)
        real.known, r = False, random.Random(2)
        spots = np.array([(x, y, 0.0) for x in (0.22, 0.34, 0.46) for y in (-0.5, -0.3, 0.0)])
        for low, n, sure in ((0.36, 12, False), (0.05, 24, True)):
            there = np.array([(r.uniform(0.2, 0.5), r.uniform(-0.6, 0.1), r.uniform(low, 0.45)) for _ in range(n)])
            real.marks = np.zeros(n, int), there, real.pixels(there)
            self.assertEqual(selfsee.doubt(real, spots, random.Random(1))[1] < 0.02, sure, (low, n))

    def test_the_right_arm_stands_where_the_camera_sees_it(self):
        real = camera((0.4, -0.35, 1.15), (0.36, -0.33, 0), 420)
        real.right, real.foot = np.array([0, -0.61, 0]), np.array([0.018, -0.02, 0.006, math.radians(3)])
        found = Camera((640, 480), None, (0, -0.61, 0))
        pairs = self.pairs(real, 10, seed=5, off=0.002) + self.pairs(real, 10, seed=6, off=0.002, arm=1)
        self.assertGreaterEqual(selfsee.find(Hand(), found, pairs), 15)
        self.assertLess(self.off(real, found)[1], 0.02)
        hand = np.array([0.35, -0.6, 0.1])  # by the right arm, if it stood where it was told
        there = lambda one: selfsee.upright(one.foot[3]) @ (hand - one.right) + one.right + one.foot[:3]
        self.assertLess(math.dist(there(found), there(real)), 0.01)
        self.assertGreater(math.dist(hand, there(real)), 0.015)
        self.assertLess(max(selfsee.proof(Hand(), found, self.pairs(real, 4, seed=8, arm=1))), 0.01)


class Pictures(unittest.TestCase):
    def test_a_shadow_a_lamp_and_the_cameras_own_brightness_are_no_fingers(self):
        r = np.random.default_rng(1)
        ground = cv2.resize(r.uniform([120, 105, 80], [200, 180, 150], (48, 64, 3)), (640, 480), interpolation=cv2.INTER_CUBIC)
        noisy = lambda picture: np.clip(picture + r.normal(0, 2, picture.shape), 0, 255).astype(np.uint8)
        fingers, shade = ground.copy(), ground.copy()
        fingers[200:260, 300:340] = (30, 60, 200)
        shade[60:160, 100:400] *= 0.6
        self.assertIsNone(selfsee.middle(selfsee.moved(noisy(ground), noisy(ground * 1.25))))
        shade[200:260, 300:340] = (30, 60, 200)
        for before, after in ((ground, fingers), (fingers, ground), (ground, fingers * 0.8)):
            spot = selfsee.middle(selfsee.moved(noisy(before), noisy(after)))
            self.assertTrue(np.allclose(spot, (319.5, 229.5), atol=1.5), spot)
        self.assertTrue(np.allclose(selfsee.clusters(selfsee.moved(noisy(ground), noisy(shade)))[0], (319.5, 229.5), atol=1.5))  # the shadow comes after

    def test_a_way_through_a_pixel_goes_back_to_that_pixel(self):
        for bend in (0.0, -0.1, 0.05):
            one = camera((0.4, 0.7, 0.6), (0.3, -0.2, 0), 500, bend)
            for x, y in ((0, 0), (320, 240), (600, 30)):
                self.assertTrue(np.allclose(one.pixels([one.place + one.axes @ selfsee.ray(one.lens, x, y) * 0.7])[0], (x, y), atol=0.05))


class OnAHand(unittest.TestCase):
    LENS = (430.0, 430.0, 319.5, 239.5)

    def looks(self, turn, move, marks=True, n=8):
        """Pictures of a flat ground from a camera that sits differently on its hand than the model says."""
        r = np.random.default_rng(2)
        ground = cv2.GaussianBlur(r.uniform(60, 220, (400, 400, 3)), (0, 0), 1.5) if marks else np.full((400, 400, 3), 150.0)
        ground, found = cv2.resize(cv2.normalize(ground, None, 40, 230, cv2.NORM_MINMAX) if marks else ground, (1600, 1600)), []  # half a millimetre each
        for _ in range(n):
            told = camera(r.uniform([0.25, -0.35, 0.28], [0.45, -0.15, 0.42]), r.uniform([0.28, -0.32, 0], [0.42, -0.18, 0]), 430)
            place, axes = told.place + told.axes @ move, told.axes @ turn
            matrix = np.array([[430, 0, 319.5], [0, 430, 239.5], [0, 0, 1.0]]) @ np.c_[axes.T[:, :2], -axes.T @ place]
            to_ground = np.array([[0.0005, 0, -0.05], [0, 0.0005, -0.65], [0, 0, 1]])
            picture = cv2.warpPerspective(ground, matrix @ to_ground, (640, 480), flags=cv2.INTER_LINEAR)
            y, x = np.mgrid[0:480, 0:640]
            far = -place[2] / (np.stack([(x - 319.5) / 430, (y - 239.5) / 430, np.ones(x.shape)], axis=-1) @ axes[2])
            found.append((told.place, told.axes, np.clip(picture + r.normal(0, 2, picture.shape), 0, 255).astype(np.uint8), far * (1 + r.normal(0, 0.004, far.shape)), self.LENS))
        return found

    def test_a_hand_camera_that_sits_differently_is_put_right_by_what_lies_there(self):
        turn, move = cv2.Rodrigues(np.radians([1.2, -1.5, 1.0]))[0], np.array([0.004, -0.005, 0.003])
        found, shift, before, after = selfsee.mount(self.looks(turn, move))
        self.assertGreater(before, 0.004)
        self.assertLess(after, 0.003)
        point = np.array([0.03, -0.02, 0.25])
        self.assertLess(np.linalg.norm(found @ point + shift - turn @ point - move), 0.004)
        self.assertGreater(np.linalg.norm(point - turn @ point - move), 0.008)

    def test_one_that_sits_as_drawn_stays_and_an_empty_ground_tells_nothing(self):
        *_, before, after = selfsee.mount(self.looks(np.eye(3), np.zeros(3)))
        self.assertLess(before, 0.003)
        self.assertIsNone(selfsee.mount(self.looks(np.eye(3), np.zeros(3), marks=False)))


if __name__ == "__main__":
    unittest.main()
