"""Optional stereo and aligned depth instruments. No controller, network, files, job or motion calls.

Use surveyed reference points in the base and tool coordinate frames (mm).
Manufacturer software can provide the two sets of image points directly.
The JPEG adapter supports installations equipped with matching ArUco plates.
The right camera transform maps left-camera millimetres into the right camera.
"""
import json
import math
from pathlib import Path
import sys

if __package__:
    from .alignment import decode
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from alignment import decode

import cv2
import numpy as np

cv2.setNumThreads(1)


def expect(ok):
    if not ok:
        raise ValueError("unconfirmed camera geometry")


def array(value, shape):
    value = np.array(value)
    expect(value.dtype.kind in "ifu" and value.shape == shape and np.isfinite(value).all())
    return value.astype(np.float64)


def rigid(known, measured):
    """Recover the orientation and origin of a rigid object without refitting its scale."""
    center, target = known.mean(axis=0), measured.mean(axis=0)
    a, b = known-center, measured-target
    u, s, vt = np.linalg.svd(a.T @ b)
    expect(s[1] > 0 and s[1] > .01*s[0])
    rotation = vt.T @ np.diag([1., 1., np.linalg.det(vt.T @ u.T)]) @ u.T
    offset = target - rotation @ center
    residual = np.linalg.norm(known @ rotation.T + offset - measured, axis=1)
    expect(np.max(residual) <= 1.)
    return rotation, offset


def angle(rotation):
    return math.degrees(math.acos(float(np.clip((np.trace(rotation)-1)/2, -1., 1.))))


class SurveyedMarkers:
    count = 2

    def __init__(self, spec, bodies=("base", "tool")):
        self.roles = tuple(spec["roles"])
        expect(len(self.roles) == self.count == len(set(self.roles))
               and all(isinstance(k, str) and k for k in self.roles))
        self.lenses = {}
        for role in self.roles:
            entry = spec["lenses"][role]
            size = entry["size"]
            expect(len(size) == 2 and all(type(n) is int and n >= 100 for n in size))
            k = array(entry["matrix"], (3, 3))
            dist = entry["distortion"]
            expect(len(dist) in (4, 5, 8, 12, 14))
            expect(0 < k[0, 0] and 0 < k[1, 1] and k[0, 1] == k[1, 0] == 0
                   and 0 < k[0, 2] < size[0] and 0 < k[1, 2] < size[1]
                   and np.array_equal(k[2], [0, 0, 1]))
            self.lenses[role] = (tuple(size), k, array(dist, (len(dist),)))
        self.models = {}
        for name in bodies:
            points = spec[name]["pointsMm"]
            expect(4 <= len(points) <= 64)
            model = array(points, (len(points), 3))
            expect(len(np.unique(model, axis=0)) == len(model))
            self.models[name] = model
        self.spec = spec

    def landmarks(self, frames):
        """One detection pass per native monochrome image for all surveyed bodies."""
        ids = {n:self.spec[n]["marker"] for n in self.models}
        expect(all(type(v) is int and 0 <= v < 50 for v in ids.values())
               and len(set(ids.values())) == len(ids) and all(len(v)==4 for v in self.models.values()))
        dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
        settings = cv2.aruco.DetectorParameters()
        settings.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        detector = cv2.aruco.ArucoDetector(dictionary, settings)
        tracked = {name:{} for name in ids}
        for role in self.roles:
            frame = frames[role]
            expect(frame.shape[::-1] == self.lenses[role][0])
            corners, found, _ = detector.detectMarkers(frame)
            expect(found is not None)
            for name, label in ids.items():
                indexes = np.flatnonzero(found.ravel()==label)
                expect(len(indexes) == 1)
                xy = corners[indexes[0]].reshape(4,2)
                expect(cv2.contourArea(xy) > 900)
                tracked[name][role] = xy
        return tracked


class AlignedDepth(SurveyedMarkers):
    """Aligned, undistorted or calibrated color pixels and metric optical-axis depths."""
    count = 1

    def __init__(self, spec, bodies):
        super().__init__(spec, bodies)
        self.unit = spec["mmPerUnit"]
        self.residual = spec["maxResidualMm"]
        expect(type(self.unit) in (int, float) and 0 < self.unit <= 1)
        expect(type(self.residual) in (int, float) and 0 < self.residual <= 1)

    def deproject(self, coords, depth):
        # For a plane, inverse optical-axis depth is affine in the normalized
        # image coordinates. Sample inside the marker to avoid background edges.
        role, = self.roles
        (w, h), matrix, distortion = self.lenses[role]
        xy = array(coords[role], (4, 2))
        expect(np.all(xy > 1) and np.all(xy < [w-2, h-2]))
        square = np.float32([[0,0],[1,0],[1,1],[0,1]])
        transform = cv2.getPerspectiveTransform(square, xy.astype(np.float32))
        grid = np.float64([[x/6, y/6] for y in range(1,6) for x in range(1,6)])
        pixels = np.rint(cv2.perspectiveTransform(grid[:,None,:], transform).reshape(-1,2))
        expect(np.all(pixels >= 0) and np.all(pixels < [w,h]) and len(np.unique(pixels, axis=0)) == 25)
        u, v = pixels.astype(np.int32).T
        raw = depth[v, u]
        expect(np.all((raw > 0) & (raw < 65535)))
        z = raw.astype(np.float64) * self.unit
        points = np.vstack((pixels, xy))
        rays = cv2.undistortPoints(points[:,None,:], matrix, distortion).reshape(-1,2)
        rays = np.column_stack((rays, np.ones(len(points))))
        plane, _, rank, _ = np.linalg.lstsq(rays[:-4], 1/z, rcond=None)
        inverse = rays @ plane
        expect(rank == 3 and np.all(inverse > 0) and np.isfinite(inverse).all())
        expect(np.max(np.abs(z - 1/inverse[:-4])) <= self.residual)
        return rays[-4:] / inverse[-4:,None]


class Stereo(SurveyedMarkers):
    def __init__(self, spec, bodies=("base", "tool")):
        super().__init__(spec, bodies)
        r, t = array(spec["rotation"], (3, 3)), array(spec["translationMm"], (3,))
        expect(np.allclose(r.T @ r, np.eye(3), atol=1e-5) and abs(np.linalg.det(r)-1) < 1e-5
               and np.linalg.norm(t) > 0)
        self.r, self.t = r, t
        self.matrices = (np.eye(3, 4), np.column_stack((r, t)))

    def triangulate(self, coords, count):
        rays, observations = [], []
        for role in self.roles:
            (w, h), k, distortion = self.lenses[role]
            xy = array(coords[role], (count, 2))
            expect(np.all(xy > 1) and np.all(xy < [w-2, h-2])
                   and len(np.unique(xy, axis=0)) == count)
            normalized = cv2.undistortPoints(xy[:,None,:], k, distortion).reshape(-1,2)
            rays.append(normalized.T)
            observations.append(xy)
        points = cv2.triangulatePoints(*self.matrices, *rays)
        expect(np.isfinite(points).all() and np.all(abs(points[3]) > 1e-9))
        xyz = (points[:3] / points[3]).T
        # Small intersection angles make a sub-pixel error look like appreciable travel.
        ray2 = xyz + self.r.T @ self.t
        denominator = np.linalg.norm(xyz, axis=1) * np.linalg.norm(ray2, axis=1)
        expect(np.all(denominator > 0) and np.all(np.linalg.norm(np.cross(xyz, ray2), axis=1) / denominator > .15))
        for role, matrix, original in zip(self.roles, self.matrices, observations):
            _, k, distortion = self.lenses[role]
            frame = xyz @ matrix[:,:3].T + matrix[:,3]
            expect(np.all(frame[:, 2] > 0))
            projected = cv2.projectPoints(np.ascontiguousarray(frame), np.zeros(3), np.zeros(3), k, distortion)[0]
            expect(np.max(np.linalg.norm(original - projected.reshape(-1,2), axis=1)) <= .75)
        return xyz

    def pose(self, observations):
        """Use either measured landmarks or the standard marker reader. No target input."""
        frames = []
        for name in ("base", "tool"):
            model = self.models[name]
            frames.append(rigid(model, self.triangulate(observations[name], len(model))))
        (b, origin), (tool, tip) = frames
        return (b, origin), (b.T @ tool, b.T @ (tip-origin))

    def markers(self, images):
        """In this adapter each plate has four surveyed corners in printed marker order."""
        return self.pose(self.landmarks({role: decode(images[role]) for role in self.roles}))

    @staticmethod
    def travel(first, last):
        # A bumped rig must be checked again before accepting a new pair.
        ((b0, o0), (r0, p0)), ((b1, o1), (r1, p1)) = first, last
        expect(angle(b1 @ b0.T) <= .5 and np.linalg.norm(o1-o0) <= 1.)
        delta = p1-p0
        # Elevation of the tool's local X axis above the robot's XY plane.
        def pitch(r):
            expect(math.hypot(r[0,0], r[1,0]) > .15)
            return math.degrees(math.atan2(r[2,0], math.hypot(r[0,0], r[1,0])))
        return dict(x=float(delta[0]), y=float(delta[1]), z=float(delta[2]), pitch=pitch(r1)-pitch(r0))


def compute(fields):
    try:
        rig = Stereo(fields["geometry"])
        pair = fields["images"]
        if len(pair) == 1:
            base, tool = rig.markers(pair[0])
            result = {"base":[q.tolist() for q in base], "tool":[q.tolist() for q in tool]}
        else:
            expect(len(pair) == 2 and all(pair[0][k] != pair[1][k] for k in rig.roles))
            result = {"travel":rig.travel(*(rig.markers(x) for x in pair))}
        return json.dumps(result, allow_nan=False)
    except (ValueError, TypeError, OverflowError, KeyError, IndexError, AttributeError, cv2.error, np.linalg.LinAlgError):
        return '{"error":"unconfirmed"}'


if __name__ == "__main__":
    if sys.argv[-1:] == ["--session"]:
        # One observer, at most four captures and one travel comparison.
        # Every request has all its own images and geometry.
        print("ready", flush=True)
        for _ in range(5):
            line = sys.stdin.buffer.readline(16 * 1024 * 1024)
            if not line.endswith(b"\n"):
                break
            print(compute(json.loads(line)), flush=True)
            del line
    else:
        if sys.argv[-1:] == ["--ready"]:
            print("ready", flush=True)
        print(compute(json.load(sys.stdin)), flush=True)
