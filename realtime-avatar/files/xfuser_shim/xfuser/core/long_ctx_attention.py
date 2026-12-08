"""Builder² stand-in for xfuser (see distributed.py): only used with torch.distributed initialised (multi-GPU)."""


class xFuserLongContextAttention:  # noqa: N801
    def __init__(self, *a, **k):
        raise RuntimeError('xfuser shim: multi-GPU is not supported here')
