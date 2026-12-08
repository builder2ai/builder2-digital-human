"""Builder² stand-in for xfuser on a single-GPU Windows PC. SoulX-FlashHead imports xfuser at module level but only
uses it for multi-GPU sequence parallel; on one GPU these are never called."""


def get_sequence_parallel_rank():
    return 0


def get_sequence_parallel_world_size():
    return 1


def get_sp_group():
    raise RuntimeError('xfuser shim: multi-GPU is not supported here')


def get_world_group():
    raise RuntimeError('xfuser shim: multi-GPU is not supported here')


def init_distributed_environment(*a, **k):
    raise RuntimeError('xfuser shim: multi-GPU is not supported here')


def initialize_model_parallel(*a, **k):
    raise RuntimeError('xfuser shim: multi-GPU is not supported here')
