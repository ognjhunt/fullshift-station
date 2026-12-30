"""The arms get to know a place by themselves: with the maker's own model of the arms, boxes for the place, and cameras that
are a few lines of geometry. The arms are at once where they are told to be. Draws nothing.

    pip install i2rt==1.4.11 opencv-python open3d-cpu ompl
"""

import json
import math
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

try:
    import i2rt  # noqa: F401
    import mujoco  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Needs the maker's SDK")

try:
    import ompl
except ImportError:
    ompl = None

from .test_scene import LENS, TABLE, Eye, cv2, facing, np, picture  # skips this file too without Open3D

from station import agent, detour, regions, robot, scene
from station.arms import FR3, YAM
from station.around import Around
from station.jobfile import JobFile
from station.pair import Held
from station.scene import CELL, Skin
from station.yam import Gap, Reach

ROOM = (YAM.room[0], YAM.room[1], (-0.04, 1.1))
FLOOR, TOP = ((0.42, 0.70), (-0.42, 0.12), (0.03, 0.05)), ((0.42, 0.70), (-0.42, 0.12), (0.35, 0.37))
WALL = ((-3, 3), (-3.1, -3), (-1, 3)), ((-3, 3), (3, 3.1), (-1, 3)), ((3, 3.1), (-3, 3), (-1, 3)), ((-3.1, -3), (-3, 3), (-1, 3))


class Still:
    """The two arms, as `station.pair` gives them to the hands of an AI, but at once where they should be."""

    clock = staticmethod(time.monotonic)

    def __init__(self, gap, reach, truth):
        self.apart, self.row, self.home, self.arms, self.fault = gap, YAM.row, tuple(YAM.start), (), None
        self.pose, self.truth, self.touched, self.gone = list(self.home), truth, [], []

    def by_word(self, attempt):
        pass

    def commanded(self, attempt):
        return tuple(self.pose)

    def measured(self):
        return tuple(self.pose)

    def left(self, attempt):
        return 0

    def needs_chunk(self, attempt):
        return True

    def observe(self, attempt):
        return 0, self.pose, {}

    def done(self, attempt):
        return max(abs(a - b) for a, b in zip(self.pose, self.home)) < 0.01

    def submit(self, attempt, sequence, captured, hz, rows, follow=False):
        if not all(map(self.apart, rows)):
            raise Held("The next movement would bring the arms too close to something.")
        self.gone += rows
        self.touched += [why for row in rows[::4] + [rows[-1]] for why in [self.truth(row)] if why]
        self.pose = list(rows[-1])
        return True


class Eyes:
    """Cameras on both hands that measure the distance to boxes, each 5 mm and half a degree off."""

    words, views = "Two cameras on the hands.", ("wrist", "wrist2")

    def __init__(self, reach, world):
        self.reach, self.world, self.pair = reach, world, None
        self.eyes = {view: Eye(n) for n, view in enumerate(self.views, 1)}

    def look(self):
        self.seen = {}
        for view, body in (("wrist", "left_camera"), ("wrist2", "right_camera")):
            (place, axes), eye = self.reach.frame(self.pair.pose, body), self.eyes[view]
            far = picture([*self.world, *WALL], place, axes)
            blur = cv2.GaussianBlur(eye.chance.normal(size=far.shape).astype(np.float32), (0, 0), 1.5) * 5.2
            self.seen[view] = far + blur * 0.012 * far ** 2, LENS, place + axes @ eye.off, axes @ eye.lean
        return {view: cv2.imencode(".jpg", np.zeros((240, 320, 3), np.uint8))[1].tobytes() for view in self.eyes}

    def shot(self, view):
        return self.seen[view]


class GettingToKnow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)

    def make(self, world):
        gap = Gap(gap=0.04, room=ROOM)
        reach = Reach(gap)
        eyes = Eyes(reach, world)
        around = Around(gap, reach, eyes, {0: "wrist", 1: "wrist2"})
        skin = around.room.skin

        def truth(pose):
            points = skin(pose)[0][~skin.foot]
            for box in eyes.world:
                inside = np.all([(points[:, k] > side[0]) & (points[:, k] < side[1]) for k, side in enumerate(box)], axis=0)
                if inside.any():
                    return points[inside][0].round(3).tolist()

        eyes.pair = Still(gap, reach, truth)
        return agent.Hands(eyes.pair, reach, eyes, "a", JobFile(Path(self.folder.name) / "job"), around=around), around, eyes

    def test_it_looks_around_a_shelf_and_then_works_in_it(self):
        hands, around, eyes = self.make([TABLE, FLOOR, TOP])
        gap, scene = around.gap, around.scene
        over = np.array([[0.5, -0.15, z] for z in (0.12, 0.2)])  # in the shelf, between its floors
        self.assertTrue(scene.tight(over).all())
        looks = around.know(hands, looks=26)
        self.assertGreater(looks, 6)
        self.assertEqual((eyes.pair.touched, eyes.pair.done("a")), ([], True))
        self.assertFalse(scene.tight(over).any())
        floor = regions.surface(scene, (0.55, -0.15, 0.05))
        self.assertAlmostEqual(floor["place"][2], 0.05, delta=0.01)
        self.assertAlmostEqual(floor["free"], 0.30, delta=0.03)

        # From now on the driver's own check knows of the shelf, which nobody has measured with a ruler.
        into, _ = around.reach.path(list(YAM.start), {0: ((0.36, -0.1, 0.2), 0, -10, 0)})
        inside, _ = around.reach.path(into[-1], {0: ((0.52, -0.12, 0.2), 0, -10, 0)})
        self.assertIsNone(gap.why(inside[-1]))
        through, _ = around.reach.path(inside[-1], {0: ((0.52, -0.12, 0.33), 0, -10, 0)})
        self.assertRegex(gap.why(through[-1]), "the left (hand|arm) would (touch something|go where no camera has measured)")
        self.assertFalse(gap(through[-1]))

        # The hand goes in, and comes out the way it came, as straight up is a board.
        for step in ({"x": 0.36, "y": -0.1, "z": 0.2, "down": 0}, {"x": 0.52, "y": -0.12, "down": 0}):
            answer, wrong = hands.call("move", {"steps": [{"left": step}]})
            self.assertFalse(wrong, answer[0])
        eyes.pair.gone = []
        answer, wrong = hands.call("finish", {"done": False, "note": "out again"})
        self.assertFalse(wrong, answer)
        self.assertEqual((eyes.pair.touched, eyes.pair.done("a")), ([], True))

    def test_fingers_come_near_to_things_only_where_they_arrive_or_grip(self):
        hands, around, eyes = self.make([TABLE])
        around.know(hands)
        tips = (0.42, -0.10, 0.010)
        low = around.reach.path(list(YAM.start), {0: (tips, 60, around.reach.bearing(0, tips), 0)})[0][-1]
        self.assertRegex(around.gap.why(low), "the left hand would")
        around.room.ends = [tips]
        self.assertIsNone(around.gap.why(low))
        around.room.ends = [(0.42, -0.30, 0.010)]  # on its way to a place 20 cm further it would sweep over the table
        self.assertRegex(around.gap.why(low), "the left hand would")

    def test_an_open_hand_gets_down_round_a_thing_whose_far_side_nobody_saw(self):
        block = ((0.36, 0.40), (-0.12, -0.08), (0.0, 0.04))
        hands, around, eyes = self.make([TABLE, block])
        around.know(hands, looks=26)
        self.assertFalse(hands.call("move", {"steps": [{"left": {"x": 0.38, "y": -0.10, "z": 0.12, "down": 60}}]})[1])
        cells = np.argwhere(np.ones(around.scene.shape, bool)) * CELL + around.scene.low
        near = ((cells > (0.33, -0.16, -1)) & (cells < (0.43, -0.04, 0.04))).all(axis=1).reshape(around.scene.shape)
        around.scene.within |= near  # as behind an edge that was only seen from one side
        down = {"left": {"z": 0.02}}
        around.room.holds = {0: 0.03}
        with unittest.mock.patch.object(hands, "_holds", lambda arm: arm == 0), unittest.mock.patch.object(detour, "detour", return_value=None):
            self.assertTrue(hands.call("move", {"steps": [down]})[1])  # a full hand does not come to grip
        answer, wrong = hands.call("move", {"steps": [down]})
        self.assertFalse(wrong, answer[0])

    def test_what_a_hand_holds_is_kept_off_the_edge_of_a_higher_table(self):
        high, block = ((0.46, 0.75), (-0.4, 0.4), (0.0, 0.12)), ((0.34, 0.38), (-0.14, -0.10), (0.0, 0.04))
        hands, around, eyes = self.make([TABLE, high, block])
        around.know(hands, looks=40)
        grip = [{"left": {"x": 0.36, "y": -0.12, "z": 0.10, "down": 60}}, {"left": {"z": 0.02}}, {"left": {"open": 0}}, {"left": {"z": 0.12}}]
        into = {"left": {"x": 0.58, "y": -0.12, "z": 0.135, "down": 45}}  # the fingertips clear the edge, and the block below them would not
        self.assertFalse(hands.call("move", {"steps": grip[:2]})[1])
        with unittest.mock.patch.object(detour, "detour", return_value=None):
            answer, wrong = hands.call("move", {"steps": [*grip[2:], into]})
            self.assertTrue(wrong)
            self.assertRegex(answer[0], "Step 3: what the left hand holds would touch something")
            over = [{"left": {"x": 0.36, "z": 0.24}}, {"left": {"x": 0.56, "y": -0.12, "z": 0.24, "down": 40}}, {"left": {"z": 0.15}}, {"left": {"open": 94}}]
            answer, wrong = hands.call("move", {"steps": [*grip[2:], *over]})
            self.assertFalse(wrong, answer[0])  # from over it straight down it can be put there

    def test_it_comes_home_the_way_it_came_also_where_the_map_was_forgotten_since(self):
        hands, around, eyes = self.make([TABLE, FLOOR, TOP])
        around.know(hands, looks=26)
        for step in ({"x": 0.36, "y": -0.1, "z": 0.2, "down": 0}, {"x": 0.52, "y": -0.12, "down": 0}):
            answer, wrong = hands.call("move", {"steps": [{"left": step}]})
            self.assertFalse(wrong, answer[0])
        around.scene.forget((0.2, -0.5, 0.0), (0.75, 0.3, 0.6))
        answer, wrong = hands.call("finish", {"done": False, "note": "out again"})
        self.assertFalse(wrong, answer)
        self.assertEqual((eyes.pair.touched, eyes.pair.done("a")), ([], True))

    @unittest.skipUnless(ompl, "Needs OMPL")
    def test_a_way_round_what_stands_in_between(self):
        gap = Gap(gap=0.04, room=ROOM)
        reach, skin = Reach(gap), Skin(gap)
        post = np.array([[0.38, 0.0]])
        checked = []

        def clear(pose):
            checked.append(pose)
            points = skin(pose)[0][~skin.foot]
            return np.linalg.norm(points[:, :2] - post, axis=1).min() > 0.04 and gap(pose)

        to = lambda pose, y: reach.path(pose, {0: ((0.42, y, 0.2), 45, reach.bearing(0, (0.42, y, 0.2)), 0)})[0][-1]
        begin = to(list(YAM.start), 0.2)
        goal = to(begin, -0.2)
        straight = reach.timed(begin, [goal], 0.4, 30, 0.04)
        self.assertFalse(all(map(clear, straight)))
        way = detour.detour(reach, clear, begin, goal, 0)
        self.assertEqual(way[-1], goal)
        for a, b in zip([begin, *way], way):
            self.assertTrue(all(map(clear, reach.timed(a, [b], 0.4, 30, 0.04))))
        inside = to(begin, 0.0)  # with the hand around the post
        checked.clear()
        self.assertIsNone(detour.detour(reach, clear, begin, inside, 0))
        self.assertLess(len(checked), 5)  # and at once

    def test_a_cart_that_somebody_moved_is_found_again(self):
        cart = lambda y: ((0.36, 0.62), (y - 0.16, y + 0.16), (0.05, 0.08))
        hands, around, eyes = self.make([TABLE, cart(-0.10)])

        class Brain:
            asked = 0

            def _ask(self, talk, tools, wait, stopped):  # it points at the middle of the cart in the first picture
                Brain.asked += 1
                (_, lens, *_), (_, shot, _) = around.scene.shots["wrist"], around.pictures()[0]
                right, down, ahead = shot[3].T @ (np.array([0.49, -0.10, 0.08]) - shot[2])
                point = [(down / ahead * lens[1] + lens[3]) / 240 * 1000, (right / ahead * lens[0] + lens[2]) / 320 * 1000]
                return {"tool_calls": [{"function": {"arguments": json.dumps({"places": [dict(name="cart", picture=1, point=point, can_move=True)]})}}]}, [1, 1]

        around.know(hands, Brain(), "Put it on the cart", looks=16)
        self.assertEqual(list(around.places), ["cart"])
        self.assertLess(math.dist(around.places["cart"]["place"], (0.49, -0.10, 0.08)), 0.03)
        self.assertIn("cart: middle at x 0.4", around.words)
        eyes.world[1] = cart(-0.02)  # eight centimetres to the left
        around.know(hands, Brain(), "", looks=16)
        self.assertEqual((Brain.asked, eyes.pair.touched), (2, []))
        self.assertLess(math.dist(around.places["cart"]["place"], (0.49, -0.02, 0.08)), 0.03)
        self.assertGreater(around.places["cart"]["moved"], 0.05)

    def inside(self, around, box):
        """How many cells that the map calls empty are really inside of this box."""
        at = np.argwhere(around.scene.empty) * CELL + around.scene.low
        return int(np.all([(at[:, k] > side[0] + 1e-4) & (at[:, k] < side[1] - 1e-4) for k, side in enumerate(box)], axis=0).sum())

    def test_a_glass_pane_that_the_ai_points_at_is_not_run_into(self):
        hands, around, eyes = self.make([TABLE, FLOOR, TOP])
        pane = np.array([[0.40, y, z] for y, z in ((-0.42, 0.05), (0.12, 0.05), (0.12, 0.35), (-0.42, 0.35))])  # a door that only the test knows of

        asked = []

        class Brain:
            def _ask(self, talk, tools, wait, stopped):
                asked.append(len(eyes.pair.gone))
                seen = []
                for n, (_, (_, lens, place, axes), _) in enumerate(around.pictures(), 1):
                    right, down, ahead = ((pane - place) @ axes).T
                    if (ahead > 0.05).all():
                        x, y = right / ahead * lens[0] + lens[2], down / ahead * lens[1] + lens[3]
                        seen.append(dict(name="pane", picture=n, corners=[[b / 240 * 1000, a / 320 * 1000] for a, b in zip(x, y)]))
                return {"tool_calls": [{"function": {"arguments": json.dumps({"places": [], "see_through": seen})}}]}, [1, 1]

        door, skin, touched = ((0.395, 0.40), (-0.42, 0.12), (0.05, 0.35)), around.room.skin, []

        def truth(pose):
            points = skin(pose)[0][~skin.foot]
            touched.extend(points[np.all([(points[:, k] > side[0]) & (points[:, k] < side[1]) for k, side in enumerate(door)], axis=0)])

        eyes.pair.truth = truth
        self.assertTrue(around.know(hands, Brain()))
        self.assertEqual((asked[0], len(touched)), (0, 0))  # it is asked before anything moves, so not while it looks around either
        before = around.reach.path(list(YAM.start), {0: ((0.30, -0.1, 0.2), 0, -10, 0)})[0][-1]
        there = around.reach.path(before, {0: ((0.52, -0.12, 0.2), 0, -10, 0)})[0][-1]
        self.assertRegex(around.gap.why(there), "glass or a mirror")
        around.scene.closed[:] = False
        around.scene._sort()
        self.assertIsNone(around.gap.why(there))  # without that word it would have gone through

    def test_a_camera_that_stands_still_and_sees_much_is_no_place_to_go_and_look_from(self):
        hands, around, eyes = self.make([TABLE, FLOOR, TOP])
        place, look, shot = np.array([0.2, -0.2, 1.05]), eyes.look, eyes.shot
        axes = facing(place, (0.5, -0.15, 0.1))
        eyes.views = ("above", *eyes.views)
        eyes.look = lambda: {"above": cv2.imencode(".jpg", np.zeros((240, 320, 3), np.uint8))[1].tobytes(), **look()}
        wrong = np.full((240, 320), 0.6, np.float32)  # such a camera may be 2 or 3 cm off, and then the arms themselves would be things in their way
        eyes.shot = lambda view: (wrong, LENS, place, axes) if view == "above" else shot(view)
        around.know(hands, looks=20)
        ghost = place + axes @ [0, 0, 0.6]
        self.assertFalse(around.scene.solid[around.scene._cells(ghost[None])[0]][0])
        self.assertGreater(len(around.posts), 2)
        away = around.explorer.way(0, around.posts[0])
        self.assertLessEqual(len(away), len(around.explorer.steps(0, around.posts[0])))
        for a, b in zip([0, *away], away):
            self.assertIsNone(around.explorer.blocked(around.explorer.been[a], around.explorer.been[b], []))

    def test_what_nobody_called_movable_is_noticed_too_when_it_was_changed(self):
        cart, crate = ((0.36, 0.62), (-0.26, 0.06), (0.05, 0.08)), ((0.36, 0.48), (-0.2, 0.0), (0.0, 0.35))
        hands, around, eyes = self.make([TABLE, cart])
        first = around.know(hands, looks=16)
        self.assertLess(around.know(hands, looks=16), 6)  # nothing was changed, so a few looks are enough
        eyes.world[1] = crate  # somebody rolled the cart away and put a tall crate there
        again = around.know(hands, looks=16)
        self.assertGreater(again, 3)
        self.assertLessEqual(again, first)
        self.assertEqual((eyes.pair.touched, self.inside(around, crate), eyes.pair.done("a")), ([], 0, True))

    def test_somebody_s_arm_in_the_picture_is_forgotten_and_one_that_goes_on_ends_it(self):
        hands, around, eyes = self.make([TABLE])
        look, arm, seen = eyes.look, lambda y: ((0.30, 0.38), (y - 0.04, y + 0.04), (0.12, 0.9)), []

        def busy(first, last, wave=0.12):
            def looks():
                seen.append(0)
                eyes.world[1:] = [arm(0.05 + wave * math.sin(1.7 * len(seen)))] if first <= len(seen) <= last else []
                return look()
            return looks

        eyes.look = busy(4, 5, 0)
        self.assertTrue(around.know(hands, looks=16))
        self.assertFalse(around.scene.tight(np.array([[0.34, 0.05, z] for z in (0.2, 0.3)])).any())
        hands, around, eyes = self.make([TABLE])
        look = eyes.look
        seen.clear()
        eyes.look = busy(3, 99)
        with self.assertRaisesRegex(ValueError, "nothing moves in front of the robot"):
            around.know(hands, looks=30)
        self.assertEqual((eyes.pair.touched, eyes.pair.done("a")), ([], True))

    def test_nothing_is_left_of_a_cart_that_was_rolled_away(self):
        table, cart = ((-1, 0.32), (-2, 2), (-0.04, 0.0)), ((0.36, 0.62), (-0.26, 0.06), (0.0, 0.03))
        hands, around, eyes = self.make([table, cart])
        around.know(hands)
        top = np.array([[[x, y, z] for z in (0.01, 0.02, 0.03, 0.04)] for x in (0.42, 0.50, 0.56) for y in (-0.2, -0.1, 0.0)])
        on = lambda: around.scene.solid[around.scene._cells(top)[0]].any(axis=1).mean()
        self.assertGreater(on(), 0.8)
        del eyes.world[1]  # where it stood there is only the floor now, too far away to be measured well
        around.know(hands)
        self.assertEqual((on(), eyes.pair.touched), (0, []))

    def test_a_camera_that_was_knocked_ends_it_with_a_sentence(self):
        hands, around, eyes = self.make([TABLE, FLOOR, TOP])
        around.know(hands, looks=14)
        eye = eyes.eyes["wrist"]
        eye.off, eye.lean = eye.off + [0, 0.03, 0.0], cv2.Rodrigues(np.radians([-5.0, 0, 0]))[0] @ eye.lean
        with self.assertRaisesRegex(ValueError, "camera on the left hand"):
            around.know(hands, looks=14)
        self.assertEqual((eyes.pair.touched, eyes.pair.done("a"), around.known), ([], True, False))

    def test_only_what_is_near_the_hand_needs_room_that_a_camera_saw_on_any_arm(self):
        for arm in (YAM, FR3):  # an arm of seven joints has its elbow where the wrist of others begins
            skin = Skin(Gap(gap=0.04, right=arm.right, room=arm.room, arm=arm, one=arm.alone))
            points = skin(list(arm.start))[0]
            off = np.linalg.norm(points - skin.data.site_xpos[skin.sites[0]], axis=1)[skin.outer & ~skin.right]
            self.assertTrue(0.15 < off.max() < 0.36, (arm.name, off.max()))

    def test_no_corner_of_a_hand_is_far_from_a_point_that_is_checked(self):
        for arm in (YAM, FR3):
            gap = Gap(gap=0.04, right=arm.right, room=arm.room, arm=arm, one=arm.alone)
            skin, m = Skin(gap), gap.model
            for g in range(m.ngeom):
                name = m.body(m.geom_bodyid[g]).name
                if m.geom_contype[g] and name in ("left_gripper", "left_tip_left", "left_tip_right", "left_camera"):
                    shell, known = scene._shell(scene._open3d(), gap.mujoco, m, g), skin.at[skin.bodies == m.geom_bodyid[g]]
                    off = np.linalg.norm(shell[::7, None] - known[None], axis=2).min(axis=1).max()
                    self.assertLess(off, 0.015, (arm.name, name))

    def test_the_room_where_a_hand_is_while_its_fingers_work_low_is_worth_as_much(self):
        hands, around, eyes = self.make([TABLE])

        class Brain:  # it names nothing, so the looks that were kept for named places are there for everything
            def _ask(self, *_):
                return {"tool_calls": []}, [1, 1]

        looks = around.know(hands, Brain(), looks=24)
        self.assertGreater(looks, 18)
        close = around.explorer._close(None)
        at = lambda z: close[tuple(((np.array([0.4, 0.0, z]) - around.scene.low) / 0.05).astype(int))]
        self.assertEqual((at(0.1), at(0.25), at(0.5)), (1.0, 1.0, 0.25))

    def test_a_robot_whose_cameras_tell_no_distances_works_as_before(self):
        gap = Gap(gap=0.04, room=ROOM)
        eyes = lambda *tell: SimpleNamespace(views=("above", "wrist", "wrist2"), tells=tell.__contains__, sits=dict(wrist="left_camera", wrist2="right_camera").get)
        self.assertIsNone(robot.around_of(gap, eyes("above")))  # or nearly everything would count as not seen
        self.assertEqual(robot.around_of(gap, eyes("above", "wrist")).on, {0: "wrist"})

    def test_a_person_s_stop_ends_the_looking(self):
        hands, around, eyes = self.make([TABLE])
        stopped = threading.Event()
        stopped.set()
        self.assertEqual(around.know(hands, stopped=stopped), 0)
        self.assertEqual((eyes.pair.done("a"), around.known), (True, False))  # so the next start looks around from the beginning


if __name__ == "__main__":
    unittest.main()
