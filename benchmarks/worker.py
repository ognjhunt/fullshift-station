"""Time the real isolated calibration worker. No device reads, permissions or movement."""
import base64

from run import SEED, measure


def run(args, report, save):
    from station import hardware
    from station.files import Trouble
    try:
        import cv2
        import numpy as np
    except ImportError:
        try:
            hardware.solve(dict(method="scene", jpeg="invalid"))
        except Trouble as e:
            report["measurements"]["without_opencv"] = str(e)
            return
        raise AssertionError("No worker rejection")
    size = args.height
    frame = np.random.default_rng(SEED).integers(0, 200, size=(size, size*16//9), dtype=np.uint8)

    def photo(dx):
        return base64.b64encode(cv2.imencode(".jpg", np.roll(frame, dx, axis=1))[1]).decode()
    first, second, shifted = photo(0), photo(1), photo(60)
    row = report["measurements"]["worker"] = dict(opencv=cv2.__version__, numpy=np.__version__,
                                                  width=frame.shape[1], height=frame.shape[0])
    initial, row["first"] = measure(lambda: hardware.solve(dict(method="scene", first=first, jpeg=second)))
    assert initial["ok"]
    data = dict(method="scene", first=first, jpeg=second, prior=initial["features"], pair=True,
                size=[frame.shape[1], frame.shape[0]])
    answer, row["pair"] = measure(lambda: hardware.solve(data), args.samples)
    assert answer["ok"]
    if args.profile:
        from station import alignment
        from workloads import profile
        verified, row["compute"] = measure(lambda: alignment.check(data), args.samples)
        assert verified == answer
        row["compute"]["profile"] = profile(lambda: alignment.check(data))
    assert not hardware.solve(dict(data, jpeg=shifted))["ok"]
    row["match"] = answer
    save()
