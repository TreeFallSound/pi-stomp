from pistomp.native.pair_ring import INDEX_MASK, SLOTS, PairFrame, PairReader


def _push(frame: PairFrame, first: float, second: float) -> None:
    slot = frame.pairs[frame.write_index % SLOTS]
    slot[0], slot[1] = first, second
    frame.write_index = (frame.write_index + 1) & INDEX_MASK


def test_reads_each_pair_once_in_order() -> None:
    frame = PairFrame()
    reader = PairReader(frame)
    assert reader.read() == []
    for k in range(3):
        _push(frame, k, k + 0.5)
    assert reader.read() == [(0, 0.5), (1, 1.5), (2, 2.5)]
    assert reader.read() == []


def test_overflow_keeps_the_newest_across_an_index_wrap() -> None:
    frame = PairFrame()
    frame.write_index = INDEX_MASK - 2
    reader = PairReader(frame)
    for k in range(2 * SLOTS):
        _push(frame, k, 0.0)
    assert [first for first, _ in reader.read()] == list(range(SLOTS + 1, 2 * SLOTS))
