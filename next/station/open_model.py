"""An open policy on a computer that Fullshift runs, for two arms.

It speaks the websocket protocol of Physical Intelligence's openpi `scripts/serve_policy.py`, which serves π0.5
and its fine-tuned versions. Their own client package asks for an older NumPy than I2RT's SDK, so the few lines
of the protocol are here. The controller environment needs numpy, msgpack, pillow and websockets.

The server says which model it runs when a connection opens. A server that names another version than the
approved one gets no picture.
"""

import io
import re
from urllib.parse import urlsplit

from . import intelligence

PROTOCOL = "openpi-websocket.1"
SIZE = 224
WAIT = 10  # seconds to open a connection


def _address(server):
    """Pictures leave this computer encrypted, or not at all."""
    parts = urlsplit(server) if isinstance(server, str) else None
    if (
        not parts
        or not parts.hostname
        or not re.fullmatch(r"[a-z0-9.-]{1,80}", parts.hostname)
        or parts.username is not None
        or parts.query
        or parts.fragment
        or not (parts.scheme == "wss" or parts.scheme == "ws" and parts.hostname in ("127.0.0.1", "localhost"))
    ):
        raise ValueError("Use the approved wss address of the model's computer.")
    return parts.hostname


def _pack(value):
    import msgpack
    import numpy as np

    def array(x):
        if isinstance(x, np.ndarray):
            return {b"__ndarray__": True, b"data": x.tobytes(), b"dtype": x.dtype.str, b"shape": x.shape}
        raise TypeError("Only numbers, words and arrays are sent.")

    return msgpack.packb(value, default=array)


def _unpack(data):
    import msgpack
    import numpy as np

    def array(x):
        if b"__ndarray__" in x:
            kind = np.dtype(x[b"dtype"])
            if kind.kind not in "fiu":
                raise ValueError("Unexpected data from the model.")
            return np.frombuffer(x[b"data"], dtype=kind).reshape(x[b"shape"])
        if b"__npgeneric__" in x:
            return x[b"data"]
        return x

    if not isinstance(data, bytes):  # the server answers an error in words
        raise ValueError("The model's computer reported an error.")
    return msgpack.unpackb(data, object_hook=array, strict_map_key=False)


def _picture(data):
    """JPEG bytes to the square, letterboxed RGB planes that the policy was trained on."""
    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
        if max(image.size) > 4096:
            raise ValueError("That picture is too large.")
        image = image.convert("RGB")
        share = SIZE / max(image.size)
        small = image.resize([max(1, round(side * share)) for side in image.size], Image.Resampling.BILINEAR)
    square = Image.new("RGB", (SIZE, SIZE))
    square.paste(small, ((SIZE - small.width) // 2, (SIZE - small.height) // 2))
    return np.asarray(square).transpose(2, 0, 1).copy()


class OpenProvider:
    def __init__(self, server, key, version, wait):
        from websockets.sync.client import connect

        _address(server)
        self.wait = wait
        self.socket = connect(
            server,
            additional_headers={"Authorization": "Api-Key " + key} if key else None,
            compression=None,
            open_timeout=WAIT,
            close_timeout=1,
            max_size=2**22,
        )
        try:
            about = _unpack(self.socket.recv(timeout=WAIT))
            if not isinstance(about, dict) or about.get("version") != version:
                raise ValueError("That computer runs another model than the approved one.")
        except BaseException:
            self.close()
            raise

    def predict(self, sample):
        import numpy as np

        self.socket.send(
            _pack(
                {
                    "images": {name: _picture(data) for name, data in sample.images.items()},
                    "state": np.asarray(sample.state, dtype=np.float32),
                    "prompt": sample.instruction,
                }
            )
        )
        answer = _unpack(self.socket.recv(timeout=self.wait))
        rows = answer.get("actions") if isinstance(answer, dict) else None
        if getattr(rows, "ndim", 0) != 2 or not np.isfinite(rows).all():
            raise ValueError("The model gave no movement.")
        return intelligence.Prediction([[float(x) for x in row] for row in rows])

    def close(self):
        self.socket.close()


class OpenRun(intelligence.PolicyRun):
    """The managed adapter for a pair of I2RT YAM arms.

    `model_version` is what the server must announce: give the served training configuration
    `policy_metadata={"version": ...}` and use a new version for every new set of weights.
    """

    def __init__(self, runner, *, server, model, model_version, key=None, describe_only=False, **options):
        receiver = _address(server)
        if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[\x21-\x7e]{1,512}", key)):
            raise ValueError("Check the key of the model's computer.")
        identity = intelligence.Model(
            "Open model", model, model_version, PROTOCOL, ("i2rt",), arms=(2,), seconds=2.0, paced=True
        )

        def connect():
            return OpenProvider(server, key, model_version, options["max_age"])

        super().__init__(
            runner, model=identity, connect=connect, receiver=receiver, describe_only=describe_only, **options
        )

    @classmethod
    def describe(cls, runner, **options):
        """Calculate the exact configuration for approval without opening a connection or moving anything."""
        return cls(runner, consent=False, describe_only=True, **options).engine.profile
